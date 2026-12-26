-- M38: duyệt một lần ở cuối (docs/agent-flow.md §3.4, §9.2). Bộ đã duyệt là một dòng design_approvals;
-- sửa bản nháp sau đó không chạm tới nó. Duyệt từng stage và mở lại stage không còn.

create table public.design_approvals (
    id uuid primary key default gen_random_uuid(),
    seq bigint generated always as identity,
    project_id uuid not null references public.projects(id),
    request_id text not null check (request_id <> ''),
    -- {stage: {"plan_id", "version", "payload_hash"}} của bốn stage thiết kế
    bundle jsonb not null check (jsonb_typeof(bundle) = 'object'),
    reviewer text not null,
    acknowledged jsonb not null default '[]'::jsonb check (jsonb_typeof(acknowledged) = 'array'),
    status text not null default 'applying' check (status in ('applying', 'applied', 'failed')),
    error jsonb,
    created_at timestamptz not null default now(),
    finished_at timestamptz,
    unique (project_id, request_id)
);
create index design_approvals_project on public.design_approvals (project_id, seq desc);
create unique index design_approvals_one_applying
    on public.design_approvals (project_id) where status = 'applying';

alter table public.design_approvals enable row level security;
revoke all on table public.design_approvals from public, anon, authenticated, service_role;
grant select on table public.design_approvals to service_role;

-- p_bundle: bốn bản nháp kỹ sư đang nhìn thấy. Đạt mọi điều kiện: ghi một dòng 'applying' và chuyển bốn
-- stage sang 'applying'. Gọi lại khi đang ghi IFC dở với cùng bộ: trả dòng đó để chạy tiếp.
create function public.design_finalize(
    p_project_id uuid, p_bundle jsonb, p_reviewer text, p_request_id text, p_acknowledged jsonb
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    stages constant text[] := array['devices', 'panels', 'routing', 'sizing'];
    reads constant jsonb := '{"devices": [], "panels": ["devices"], "routing": ["devices", "panels"],
                              "sizing": ["panels", "routing"]}';
    approval public.design_approvals;
    project_row public.project_state;
    state_row public.stage_states;
    target public.design_revisions;
    normal jsonb := '{}'::jsonb;
    failed jsonb := '[]'::jsonb;
    playbook text;
    stage_name text;
    source_name text;
    item jsonb;
begin
    if coalesce(p_request_id, '') = '' or coalesce(p_reviewer, '') = '' then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "missing_request_id"}');
    end if;
    foreach stage_name in array stages loop
        item := p_bundle -> stage_name;
        if item is null or item ->> 'plan_id' is null or item ->> 'version' is null
           or item ->> 'payload_hash' is null then
            return public.runtime_conflict('INVALID_TOOL_CALL', jsonb_build_object(
                'reason', 'incomplete_bundle', 'stage', stage_name
            ));
        end if;
        normal := normal || jsonb_build_object(stage_name, jsonb_build_object(
            'plan_id', (item ->> 'plan_id')::uuid, 'version', (item ->> 'version')::bigint,
            'payload_hash', item ->> 'payload_hash'
        ));
    end loop;
    perform public.runtime_lock(p_project_id);

    select * into approval from public.design_approvals
    where project_id = p_project_id and request_id = p_request_id;
    if approval.id is not null and approval.bundle <> normal then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "request_id_reused"}');
    end if;
    if approval.id is null or approval.status = 'failed' then
        select * into approval from public.design_approvals
        where project_id = p_project_id and status <> 'failed' order by seq desc limit 1;
    end if;
    if approval.id is not null and approval.bundle = normal then
        return jsonb_build_object('status', 'existing', 'approval', to_jsonb(approval));
    end if;
    if approval.status = 'applying' then
        return public.runtime_conflict('INVALID_TRANSITION', '{"reason": "finalize_in_progress"}');
    end if;

    -- 1. Đúng bản nháp mới nhất mà kỹ sư đang nhìn thấy; không stage nào đang chạy.
    foreach stage_name in array stages loop
        item := normal -> stage_name;
        select * into state_row from public.stage_states
        where project_id = p_project_id and stage = stage_name;
        select * into target from public.design_revisions
        where project_id = p_project_id and stage = stage_name
          and plan_id = (item ->> 'plan_id')::uuid and version = (item ->> 'version')::bigint;
        if target.id is null or target.payload_hash <> item ->> 'payload_hash'
           or state_row.draft_version is distinct from target.version then
            return public.runtime_conflict('VERSION_CONFLICT', jsonb_build_object(
                'reason', 'not_latest_draft', 'stage', stage_name,
                'current_version', state_row.draft_version
            ));
        end if;
        if state_row.status in ('running', 'applying') then
            return public.runtime_conflict('INVALID_TRANSITION', jsonb_build_object(
                'reason', 'stage_busy', 'stage', stage_name, 'status', state_row.status
            ));
        end if;
    end loop;

    -- 2. Bộ khớp (§3.2): cùng model, bảng hỏi, playbook và ghim đúng version của nhau.
    select * into project_row from public.project_state where project_id = p_project_id;
    if project_row.project_id is null then
        return public.runtime_conflict('STALE_SOURCE', '{"reason": "model_revision"}');
    end if;
    foreach stage_name in array stages loop
        item := normal -> stage_name;
        select * into target from public.design_revisions
        where project_id = p_project_id and stage = stage_name
          and version = (item ->> 'version')::bigint;
        select * into state_row from public.stage_states
        where project_id = p_project_id and stage = stage_name;
        if target.source_refs ->> 'model_revision' is distinct from project_row.model_revision then
            return public.runtime_conflict('STALE_SOURCE', jsonb_build_object(
                'reason', 'model_revision', 'stage', stage_name
            ));
        end if;
        if (target.source_refs ->> 'questionnaire_revision')::bigint
           is distinct from project_row.questionnaire_revision then
            return public.runtime_conflict('STALE_SOURCE', jsonb_build_object(
                'reason', 'questionnaire_revision', 'stage', stage_name
            ));
        end if;
        if stage_name = 'devices' then
            playbook := target.source_refs ->> 'playbook_revision';
        elsif target.source_refs ->> 'playbook_revision' is distinct from playbook then
            return public.runtime_conflict('STALE_SOURCE', jsonb_build_object(
                'reason', 'playbook_revision', 'stage', stage_name
            ));
        end if;
        for source_name in select jsonb_array_elements_text(reads -> stage_name) loop
            if not exists (
                select 1
                from jsonb_array_elements(coalesce(target.source_refs -> 'upstream', '[]')) ref
                where ref ->> 'stage' = source_name
                  and ref ->> 'plan_id' = normal -> source_name ->> 'plan_id'
                  and (ref ->> 'version')::bigint = (normal -> source_name ->> 'version')::bigint
            ) then
                return public.runtime_conflict('STALE_SOURCE', jsonb_build_object(
                    'reason', 'upstream', 'stage', stage_name, 'source', source_name
                ));
            end if;
        end loop;
        if state_row.status = 'stale' then
            return public.runtime_conflict('STALE_SOURCE', jsonb_build_object(
                'reason', 'needs_update', 'stage', stage_name
            ));
        end if;
        if target.validation ->> 'validated_payload_hash' is distinct from target.payload_hash then
            return public.runtime_conflict('STALE_SOURCE', jsonb_build_object(
                'reason', 'validation_hash_mismatch', 'stage', stage_name
            ));
        end if;
        -- 3. Không còn lỗi; gom cả bốn stage để kỹ sư thấy hết một lần.
        if not coalesce((target.validation ->> 'valid')::boolean, false) then
            failed := failed || jsonb_build_array(jsonb_build_object(
                'stage', stage_name,
                'errors', (
                    select count(*)
                    from jsonb_array_elements(coalesce(target.validation -> 'issues', '[]')) i
                    where i ->> 'severity' = 'error'
                )
            ));
        end if;
    end loop;
    if jsonb_array_length(failed) > 0 then
        return public.runtime_conflict('INVALID_TRANSITION', jsonb_build_object(
            'reason', 'validation_invalid', 'stages', failed
        ));
    end if;

    -- Cùng request_id sau một lượt đã đóng vì lỗi: mở lại chính dòng đó.
    insert into public.design_approvals (project_id, request_id, bundle, reviewer, acknowledged)
    values (p_project_id, p_request_id, normal, p_reviewer, coalesce(p_acknowledged, '[]'::jsonb))
    on conflict (project_id, request_id) do update set
        status = 'applying', error = null, finished_at = null, reviewer = excluded.reviewer,
        acknowledged = excluded.acknowledged
    returning * into approval;
    update public.stage_states set status = 'applying', stale_reason = null, updated_at = now()
    where project_id = p_project_id and stage = any(stages);
    return jsonb_build_object('status', 'created', 'approval', to_jsonb(approval));
end;
$$;

-- Ghi IFC xong: p_files = {stage: [{"kind", "file_id", "content_hash"}]}; bốn revision thành 'approved'.
-- p_error khác null: lỗi chắc chắn lặp lại, đóng lượt duyệt và cho sửa tiếp; bộ đã duyệt trước đó giữ nguyên.
create function public.design_finalize_done(
    p_project_id uuid, p_approval_id uuid, p_files jsonb, p_error jsonb
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    approval public.design_approvals;
    item record;
    file jsonb;
begin
    perform public.runtime_lock(p_project_id);
    select * into approval from public.design_approvals
    where id = p_approval_id and project_id = p_project_id;
    if approval.id is null then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "unknown_approval"}');
    end if;
    if approval.status = 'applied' then
        return jsonb_build_object('status', 'existing', 'approval', to_jsonb(approval));
    end if;
    if approval.status <> 'applying' then
        return public.runtime_conflict('INVALID_TRANSITION', '{"reason": "approval_closed"}');
    end if;

    for item in
        select b.key as stage, (b.value ->> 'plan_id')::uuid as plan_id,
               (b.value ->> 'version')::bigint as version
        from jsonb_each(approval.bundle) b
    loop
        if p_error is null then
            for file in
                select * from jsonb_array_elements(coalesce(p_files -> item.stage, '[]'::jsonb))
            loop
                insert into public.artifacts (
                    project_id, stage, plan_id, version, kind, file_id, status, content_hash
                ) values (
                    p_project_id, item.stage, item.plan_id, item.version, file ->> 'kind',
                    (file ->> 'file_id')::uuid, 'ready', file ->> 'content_hash'
                )
                on conflict (project_id, stage, plan_id, version, kind, file_id)
                    where file_id is not null
                do update set status = 'ready', content_hash = excluded.content_hash, error = null;
            end loop;
            -- Revision đã duyệt ở bộ trước giữ nguyên người và lúc duyệt đầu tiên.
            update public.design_revisions set
                review_status = 'approved', reviewed_by = approval.reviewer, reviewed_at = now(),
                applied_at = now()
            where project_id = p_project_id and stage = item.stage and version = item.version
              and review_status <> 'approved';
            update public.stage_states set
                approved_plan_id = item.plan_id, approved_version = item.version
            where project_id = p_project_id and stage = item.stage;
        end if;
        update public.stage_states set
            status = case when draft_version = approved_version then 'approved' else 'in_review' end,
            updated_at = now()
        where project_id = p_project_id and stage = item.stage and status = 'applying';
    end loop;
    update public.design_approvals set
        status = case when p_error is null then 'applied' else 'failed' end,
        error = p_error, finished_at = now()
    where id = approval.id
    returning * into approval;
    return jsonb_build_object('status', approval.status, 'approval', to_jsonb(approval));
end;
$$;

revoke all on function public.design_finalize(uuid, jsonb, text, text, jsonb)
    from public, anon, authenticated;
revoke all on function public.design_finalize_done(uuid, uuid, jsonb, jsonb)
    from public, anon, authenticated;
grant execute on function public.design_finalize(uuid, jsonb, text, text, jsonb) to service_role;
grant execute on function public.design_finalize_done(uuid, uuid, jsonb, jsonb) to service_role;

-- Không còn đường duyệt hay mở lại từng stage. Giữ hàm cũ, chỉ rút quyền gọi.
revoke execute on function public.design_approve_revision(uuid, text, uuid, bigint, text)
    from service_role;
revoke execute on function public.stage_mark_applied(uuid, text, uuid, bigint, jsonb)
    from service_role;
revoke execute on function public.stage_reopen(uuid, text, bigint, text) from service_role;

-- Dữ liệu cũ (§9.2). Duyệt từng stage dở dang: trả về bản nháp, duyệt lại ở cuối.
update public.stage_states set status = 'in_review', updated_at = now() where status = 'applying';
-- Đủ bốn stage đã duyệt, đã ghi IFC và ghim đúng nhau: coi là một bộ đã duyệt, vẫn xuất được.
insert into public.design_approvals (
    project_id, request_id, bundle, reviewer, status, created_at, finished_at
)
select s.project_id, 'legacy',
       jsonb_object_agg(r.stage, jsonb_build_object(
           'plan_id', r.plan_id, 'version', r.version, 'payload_hash', r.payload_hash
       )),
       coalesce(max(r.reviewed_by), 'legacy'), 'applied', max(r.reviewed_at), max(r.applied_at)
from public.stage_states s
join public.design_revisions r
    on r.project_id = s.project_id and r.stage = s.stage
   and r.plan_id = s.approved_plan_id and r.version = s.approved_version
where s.stage in ('devices', 'panels', 'routing', 'sizing')
  and r.review_status = 'approved' and r.applied_at is not null
group by s.project_id
having count(*) = 4
   and not exists (
       select 1
       from public.stage_states later
       join public.design_revisions row_later
           on row_later.project_id = later.project_id and row_later.stage = later.stage
          and row_later.version = later.approved_version
       cross join lateral jsonb_array_elements(
           coalesce(row_later.source_refs -> 'upstream', '[]')
       ) ref
       join public.stage_states source
           on source.project_id = later.project_id and source.stage = ref ->> 'stage'
       where later.project_id = s.project_id
         and later.stage in ('panels', 'routing', 'sizing')
         and source.approved_version is distinct from (ref ->> 'version')::bigint
   );
