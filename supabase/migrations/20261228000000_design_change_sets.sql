-- M37: lưu cả đợt sửa trong một transaction, kèm danh sách thay đổi (docs/agent-flow.md §3.3, §5.2).
-- Bảng chỉ thêm: service_role chỉ có quyền đọc, mọi ghi đi qua design_save_batch.

create table public.design_change_sets (
    id uuid primary key,
    seq bigint generated always as identity,
    project_id uuid not null references public.projects(id),
    actor text not null check (actor in ('engineer', 'agent', 'system')),
    basis text not null check (
        basis in ('own_initiative', 'engineer_request', 'proposal', 'recompute')
    ),
    request_message_id text,
    versions jsonb not null check (jsonb_typeof(versions) = 'object'),
    changes jsonb not null check (jsonb_typeof(changes) = 'array'),
    undo_of uuid references public.design_change_sets(id),
    created_at timestamptz not null default now()
);
create index design_change_sets_project on public.design_change_sets (project_id, seq desc);
create unique index design_change_sets_one_undo
    on public.design_change_sets (undo_of) where undo_of is not null;

alter table public.design_change_sets enable row level security;
revoke all on table public.design_change_sets from public, anon, authenticated, service_role;
grant select on table public.design_change_sets to service_role;

-- p_base: {"versions": {stage: version|null}, "model_revision", "questionnaire_revision"}: nguồn lúc
--   bắt đầu tính. Khóa không có thì không kiểm. Nguồn đã đổi: VERSION_CONFLICT, không lưu gì.
-- p_items: [{"stage", "row", "expected_version"}] theo thứ tự lưu, cùng dạng design_save_revision.
-- p_change_set: {"id", "actor", "basis", "request_message_id", "versions", "changes", "undo_of"}.
-- Gọi lại cùng id: trả đợt đã lưu, không ghi thêm.
create function public.design_save_batch(
    p_project_id uuid, p_base jsonb, p_items jsonb, p_change_set jsonb
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    change_row public.design_change_sets;
    project_row public.project_state;
    change_id uuid := (p_change_set ->> 'id')::uuid;
    undone uuid := (p_change_set ->> 'undo_of')::uuid;
    source record;
    item jsonb;
    result jsonb;
    current_version bigint;
    busy text;
    saved jsonb := '[]'::jsonb;
begin
    if change_id is null then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "missing_change_set_id"}');
    end if;
    if jsonb_typeof(p_items) is distinct from 'array' or jsonb_array_length(p_items) = 0 then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "empty_batch"}');
    end if;
    perform public.runtime_lock(p_project_id);

    select * into change_row from public.design_change_sets where id = change_id;
    if change_row.id is not null then
        if change_row.project_id <> p_project_id then
            return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "change_set_id_reused"}');
        end if;
        return jsonb_build_object(
            'status', 'existing', 'change_set', to_jsonb(change_row), 'rows', '[]'::jsonb
        );
    end if;

    select * into project_row from public.project_state where project_id = p_project_id;
    if p_base ? 'model_revision'
       and p_base ->> 'model_revision' is distinct from project_row.model_revision then
        return public.runtime_conflict(
            'VERSION_CONFLICT', '{"reason": "source_changed", "stage": "model"}'
        );
    end if;
    if p_base ? 'questionnaire_revision'
       and (p_base ->> 'questionnaire_revision')::bigint
           is distinct from project_row.questionnaire_revision then
        return public.runtime_conflict(
            'VERSION_CONFLICT', '{"reason": "source_changed", "stage": "questionnaire"}'
        );
    end if;
    for source in
        select key, value::bigint as version
        from jsonb_each_text(coalesce(p_base -> 'versions', '{}'::jsonb))
    loop
        select draft_version into current_version from public.stage_states
        where project_id = p_project_id and stage = source.key;
        if coalesce(current_version, 0) <> coalesce(source.version, 0) then
            return public.runtime_conflict('VERSION_CONFLICT', jsonb_build_object(
                'reason', 'source_changed', 'stage', source.key,
                'current_version', coalesce(current_version, 0)
            ));
        end if;
    end loop;

    if undone is not null then
        if not exists (
            select 1 from public.design_change_sets where id = undone and project_id = p_project_id
        ) then
            return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "unknown_change_set"}');
        end if;
        if exists (select 1 from public.design_change_sets where undo_of = undone) then
            return public.runtime_conflict('INVALID_TRANSITION', '{"reason": "already_undone"}');
        end if;
    end if;
    -- Sửa trong phiên của host thì stage đang running là bình thường; tính lại và hoàn tác thì không.
    if undone is not null or p_change_set ->> 'basis' = 'recompute' then
        select s.stage into busy from public.stage_states s
        where s.project_id = p_project_id and s.status in ('running', 'applying')
          and s.stage in (select i ->> 'stage' from jsonb_array_elements(p_items) i)
        limit 1;
        if busy is not null then
            return public.runtime_conflict('INVALID_TRANSITION', jsonb_build_object(
                'reason', 'stage_busy', 'stage', busy
            ));
        end if;
    end if;

    begin
        for item in
            select value from jsonb_array_elements(p_items) with ordinality order by ordinality
        loop
            result := public.design_save_revision(
                p_project_id, item ->> 'stage', item -> 'row', (item ->> 'expected_version')::bigint
            );
            if result ->> 'status' = 'existing' then
                result := public.runtime_conflict('VERSION_CONFLICT', jsonb_build_object(
                    'reason', 'request_id_reused', 'stage', item ->> 'stage'
                ));
            end if;
            if result ? 'conflict' then
                -- Bỏ mọi revision đã ghi trong khối này rồi trả conflict như các RPC khác.
                raise exception using errcode = 'P0C01', message = result::text;
            end if;
            saved := saved || jsonb_build_array(jsonb_build_object(
                'stage', item ->> 'stage',
                'plan_id', result -> 'row' -> 'plan_id',
                'version', result -> 'row' -> 'version'
            ));
        end loop;
        insert into public.design_change_sets (
            id, project_id, actor, basis, request_message_id, versions, changes, undo_of
        ) values (
            change_id, p_project_id, p_change_set ->> 'actor', p_change_set ->> 'basis',
            p_change_set ->> 'request_message_id', p_change_set -> 'versions',
            p_change_set -> 'changes', undone
        ) returning * into change_row;
    exception when sqlstate 'P0C01' then
        return sqlerrm::jsonb;
    end;
    return jsonb_build_object('status', 'created', 'change_set', to_jsonb(change_row), 'rows', saved);
end;
$$;

revoke all on function public.design_save_batch(uuid, jsonb, jsonb, jsonb)
    from public, anon, authenticated;
grant execute on function public.design_save_batch(uuid, jsonb, jsonb, jsonb) to service_role;
