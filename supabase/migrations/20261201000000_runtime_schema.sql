-- F001 — Schema runtime (docs/architecture.md §4.2–§4.4).
-- Thay SQLite runtime bằng bảng trên Supabase. Chỉ service_role (backend) có quyền.
-- Ghi nhiều bảng cùng lúc chỉ qua RPC (một transaction, khóa advisory theo project).
-- Bảng cũ phien_ban_phuong_an_bo_tri, panel_design_contexts, phien_ban_phuong_an_tu_dien
-- CHƯA xóa: code Phase 1/2 cũ còn dùng (chuyển ở F010/F017, xóa ở F032).

-- ---------------------------------------------------------------------------
-- 1. Bảng hiện có
-- ---------------------------------------------------------------------------

-- TODO(F032): bỏ cột projects.phase khi không còn code đọc/ghi
-- (database/project_store.py::mark_ifc_loaded vẫn ghi). Nguồn sự thật: project_state.phase.

alter table public.project_files drop constraint if exists project_files_file_kind_check;
alter table public.project_files add constraint project_files_file_kind_check check (
    file_kind in (
        'architecture', 'electrical',  -- 'electrical': IFC Phase 1 cũ (TODO(F011): bỏ)
        'layer_devices', 'layer_panels', 'layer_routing', 'working_model', 'export_ifc',
        'sld_svg', 'cable_schedule_csv', 'boq_csv', 'playbook_snapshot'
    )
);
alter table public.project_files alter column ifc_schema drop not null;
alter table public.project_files add column if not exists content_type text;

-- Đổi tên bảng questionnaire; project_id text -> uuid + FK. Dòng không phải uuid: dừng rõ ràng.
alter table public.phase1_questionnaire_revisions rename to questionnaire_revisions;
alter table public.phase1_custom_devices rename to project_custom_devices;

do $$
begin
    if exists (
        select 1 from public.questionnaire_revisions
        where project_id !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ) or exists (
        select 1 from public.project_custom_devices
        where project_id !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ) then
        raise exception 'F001: questionnaire_revisions/project_custom_devices có project_id không phải uuid; chuyển dữ liệu thủ công trước khi áp migration';
    end if;
end;
$$;

alter table public.questionnaire_revisions
    alter column project_id type uuid using project_id::uuid,
    add column if not exists created_at timestamptz not null default now(),
    add constraint questionnaire_revisions_project_fk
        foreign key (project_id) references public.projects(id);
alter table public.project_custom_devices
    alter column project_id type uuid using project_id::uuid,
    add column if not exists created_at timestamptz not null default now(),
    add constraint project_custom_devices_project_fk
        foreign key (project_id) references public.projects(id);

-- ---------------------------------------------------------------------------
-- 2. Bảng runtime mới
-- ---------------------------------------------------------------------------

create table public.project_state (
    project_id uuid primary key references public.projects(id),
    state_revision bigint not null check (state_revision > 0),
    phase text not null check (phase in (
        'IFC_LOADED', 'QUESTIONNAIRE', 'PLACING_DEVICES', 'REVIEW_DEVICES', 'APPLYING_DEVICES',
        'DEVICES_APPROVED', 'PLACING_PANELS', 'REVIEW_PANELS', 'APPLYING_PANELS',
        'PANELS_APPROVED', 'ROUTING', 'REVIEW_ROUTING', 'ROUTING_APPROVED', 'SIZING',
        'REVIEW_SIZING', 'APPLYING_DESIGN', 'DESIGN_APPROVED', 'EXPORTING', 'EXPORTED'
    )),
    architecture_file_id uuid not null,
    model_revision text not null check (length(model_revision) > 0),
    questionnaire_revision bigint check (questionnaire_revision > 0),
    supply_profile_id text,
    last_error jsonb,
    updated_at timestamptz not null default now(),
    foreign key (project_id, architecture_file_id) references public.project_files(project_id, id)
);

create table public.stage_states (
    project_id uuid not null references public.projects(id),
    stage text not null check (
        stage in ('questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export')
    ),
    status text not null default 'not_started' check (status in (
        'not_started', 'running', 'in_review', 'applying', 'approved', 'stale', 'failed'
    )),
    draft_plan_id uuid,
    draft_version bigint check (draft_version > 0),
    approved_plan_id uuid,
    approved_version bigint check (approved_version > 0),
    stale_reason jsonb,
    updated_at timestamptz not null default now(),
    primary key (project_id, stage),
    check ((draft_plan_id is null) = (draft_version is null)),
    check ((approved_plan_id is null) = (approved_version is null))
);

create table public.design_contexts (
    project_id uuid not null references public.projects(id),
    stage text not null check (
        stage in ('questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export')
    ),
    context_id text not null check (length(context_id) between 1 and 128),
    snapshot jsonb not null check (jsonb_typeof(snapshot) = 'object'),
    source_refs jsonb not null check (jsonb_typeof(source_refs) = 'object'),
    is_current boolean not null default true,
    created_at timestamptz not null default now(),
    primary key (project_id, stage, context_id)
);
create unique index design_contexts_one_current
    on public.design_contexts(project_id, stage) where is_current;

create table public.design_revisions (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.projects(id),
    stage text not null check (
        stage in ('questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export')
    ),
    plan_id uuid not null,
    version bigint not null check (version > 0),
    parent_version bigint check (parent_version > 0),
    restored_from jsonb check (restored_from is null or jsonb_typeof(restored_from) = 'object'),
    request_id text not null check (length(request_id) between 1 and 128),
    payload jsonb not null,
    payload_hash text not null check (payload_hash ~ '^[0-9a-f]{64}$'),
    schema_version int not null check (schema_version > 0),
    source_refs jsonb not null check (jsonb_typeof(source_refs) = 'object'),
    validation jsonb not null check (jsonb_typeof(validation) = 'object'),
    diff jsonb not null check (jsonb_typeof(diff) = 'object'),
    design_reasons jsonb not null default '[]'::jsonb check (jsonb_typeof(design_reasons) = 'array'),
    created_by text not null check (created_by in ('agent', 'engineer', 'system')),
    review_status text not null default 'pending_review' check (
        review_status in ('draft', 'pending_review', 'approved', 'rejected', 'superseded')
    ),
    reviewed_by text,
    reviewed_at timestamptz,
    applied_at timestamptz,
    created_at timestamptz not null default now(),
    unique (project_id, stage, plan_id, version),
    unique (project_id, stage, version),  -- MVP: một plan cho mỗi stage (§5.1)
    unique (project_id, stage, request_id),
    check (
        review_status <> 'approved' or (
            coalesce((validation ->> 'valid')::boolean, false)
            and validation ->> 'validated_payload_hash' = payload_hash
        )
    ),
    check (applied_at is null or review_status = 'approved')
);

create table public.artifacts (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.projects(id),
    stage text not null check (
        stage in ('questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export')
    ),
    plan_id uuid not null,
    version bigint not null check (version > 0),
    kind text not null check (kind in (
        'sld_preliminary', 'sld_final', 'cable_schedule', 'boq', 'ifc_layer', 'ifc_export'
    )),
    file_id uuid,
    status text not null default 'pending' check (status in ('pending', 'ready', 'failed')),
    content_hash text check (content_hash is null or content_hash ~ '^[0-9a-f]{64}$'),
    error jsonb,
    created_at timestamptz not null default now(),
    foreign key (project_id, file_id) references public.project_files(project_id, id),
    check (status <> 'ready' or file_id is not null)
);
create unique index artifacts_file_once
    on public.artifacts(project_id, stage, plan_id, version, kind, file_id)
    where file_id is not null;

create table public.change_proposals (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.projects(id),
    created_by text not null check (created_by in ('agent', 'engineer')),
    source_stage text not null check (
        source_stage in ('questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export')
    ),
    target_stage text not null check (
        target_stage in ('questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export')
    ),
    reason text not null check (length(reason) between 10 and 1000),
    evidence jsonb not null check (jsonb_typeof(evidence) = 'array'),
    suggested_actions jsonb not null check (jsonb_typeof(suggested_actions) = 'array'),
    status text not null default 'pending' check (status in ('pending', 'accepted', 'rejected')),
    decided_at timestamptz,
    created_at timestamptz not null default now(),
    check ((status = 'pending') = (decided_at is null))
);

create table public.pipeline_events (
    project_id uuid not null references public.projects(id),
    run_id uuid not null,
    seq bigint not null check (seq >= 0),
    type text not null check (length(type) between 1 and 64),
    payload jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    primary key (project_id, run_id, seq)
);

create table public.agent_turns (
    id bigint generated always as identity primary key,
    project_id uuid not null references public.projects(id),
    stage text not null check (
        stage in ('questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export')
    ),
    role text not null check (role in ('user', 'assistant')),
    content text not null,
    created_at timestamptz not null default now()
);
create index agent_turns_by_stage on public.agent_turns(project_id, stage, id desc);

-- ---------------------------------------------------------------------------
-- 3. Bất biến lịch sử
-- ---------------------------------------------------------------------------

create function public.design_revisions_guard() returns trigger
language plpgsql
set search_path = ''
as $$
begin
    if (new.id, new.project_id, new.stage, new.plan_id, new.version, new.parent_version,
        new.restored_from, new.request_id, new.payload, new.payload_hash, new.schema_version,
        new.source_refs, new.validation, new.diff, new.design_reasons, new.created_by,
        new.created_at)
       is distinct from
       (old.id, old.project_id, old.stage, old.plan_id, old.version, old.parent_version,
        old.restored_from, old.request_id, old.payload, old.payload_hash, old.schema_version,
        old.source_refs, old.validation, old.diff, old.design_reasons, old.created_by,
        old.created_at) then
        raise exception 'design_revisions là bất biến; tạo version mới thay vì sửa'
            using errcode = 'P0001';
    end if;
    if old.review_status in ('approved', 'rejected', 'superseded')
       and new.review_status is distinct from old.review_status then
        raise exception 'không đổi review_status của revision đã %', old.review_status
            using errcode = 'P0001';
    end if;
    if old.review_status = 'approved' and (
        new.reviewed_by is distinct from old.reviewed_by
        or new.reviewed_at is distinct from old.reviewed_at
        or (old.applied_at is not null and new.applied_at is distinct from old.applied_at)
    ) then
        raise exception 'revision đã duyệt là bất biến' using errcode = 'P0001';
    end if;
    return new;
end;
$$;
create trigger design_revisions_guard before update on public.design_revisions
    for each row execute function public.design_revisions_guard();

create function public.change_proposals_guard() returns trigger
language plpgsql
set search_path = ''
as $$
begin
    if old.status <> 'pending' and new.status is distinct from old.status then
        raise exception 'proposal đã % không thể đổi trạng thái', old.status using errcode = 'P0001';
    end if;
    return new;
end;
$$;
create trigger change_proposals_guard before update on public.change_proposals
    for each row execute function public.change_proposals_guard();

-- ---------------------------------------------------------------------------
-- 4. RPC (§4.3). Trả {status, ...} hoặc {conflict: {code, ...}} với mã §8.5.
-- ---------------------------------------------------------------------------

create function public.runtime_lock(p_project_id uuid) returns void
language sql
set search_path = ''
as $$
    select pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('runtime:' || p_project_id::text, 0)
    );
$$;

create function public.runtime_conflict(p_code text, p_details jsonb default '{}'::jsonb)
returns jsonb
language sql
immutable
set search_path = ''
as $$
    select pg_catalog.jsonb_build_object(
        'conflict', pg_catalog.jsonb_build_object('code', p_code) || coalesce(p_details, '{}'::jsonb)
    );
$$;

create function public.project_state_save(
    p_project_id uuid, p_expected_revision bigint, p_patch jsonb
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    current_row public.project_state;
    saved public.project_state;
    allowed text[] := array[
        'phase', 'architecture_file_id', 'model_revision', 'questionnaire_revision',
        'supply_profile_id', 'last_error'
    ];
    unknown text;
begin
    if jsonb_typeof(p_patch) is distinct from 'object' then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "patch_not_object"}');
    end if;
    select key into unknown from jsonb_object_keys(p_patch) as key
    where key <> all(allowed) limit 1;
    if unknown is not null then
        return public.runtime_conflict(
            'INVALID_TOOL_CALL', jsonb_build_object('reason', 'unknown_field', 'field', unknown)
        );
    end if;
    perform public.runtime_lock(p_project_id);
    select * into current_row from public.project_state where project_id = p_project_id;

    if current_row.project_id is null then
        if coalesce(p_expected_revision, 0) <> 0 then
            return public.runtime_conflict(
                'VERSION_CONFLICT', '{"current_revision": 0}'::jsonb
            );
        end if;
        insert into public.project_state (
            project_id, state_revision, phase, architecture_file_id, model_revision,
            questionnaire_revision, supply_profile_id, last_error
        ) values (
            p_project_id, 1, coalesce(p_patch ->> 'phase', 'IFC_LOADED'),
            (p_patch ->> 'architecture_file_id')::uuid, p_patch ->> 'model_revision',
            (p_patch ->> 'questionnaire_revision')::bigint, p_patch ->> 'supply_profile_id',
            case when jsonb_typeof(p_patch -> 'last_error') = 'null' then null
                 else p_patch -> 'last_error' end
        ) returning * into saved;
        insert into public.stage_states (project_id, stage)
        select p_project_id, s
        from unnest(array['questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export']) as s
        on conflict (project_id, stage) do nothing;
        return jsonb_build_object('status', 'created', 'row', to_jsonb(saved));
    end if;

    if p_expected_revision is distinct from current_row.state_revision then
        return public.runtime_conflict(
            'VERSION_CONFLICT', jsonb_build_object('current_revision', current_row.state_revision)
        );
    end if;
    update public.project_state set
        state_revision = state_revision + 1,
        phase = case when p_patch ? 'phase' then p_patch ->> 'phase' else phase end,
        architecture_file_id = case when p_patch ? 'architecture_file_id'
            then (p_patch ->> 'architecture_file_id')::uuid else architecture_file_id end,
        model_revision = case when p_patch ? 'model_revision'
            then p_patch ->> 'model_revision' else model_revision end,
        questionnaire_revision = case when p_patch ? 'questionnaire_revision'
            then (p_patch ->> 'questionnaire_revision')::bigint else questionnaire_revision end,
        supply_profile_id = case when p_patch ? 'supply_profile_id'
            then p_patch ->> 'supply_profile_id' else supply_profile_id end,
        last_error = case when p_patch ? 'last_error' then
            case when jsonb_typeof(p_patch -> 'last_error') = 'null' then null
                 else p_patch -> 'last_error' end
            else last_error end,
        updated_at = now()
    where project_id = p_project_id
    returning * into saved;
    return jsonb_build_object('status', 'updated', 'row', to_jsonb(saved));
end;
$$;

create function public.design_save_revision(
    p_project_id uuid, p_stage text, p_row jsonb, p_expected_version bigint
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    existing public.design_revisions;
    latest public.design_revisions;
    saved public.design_revisions;
    new_plan_id uuid;
    review text := coalesce(p_row ->> 'review_status', 'pending_review');
begin
    if p_stage not in ('questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export') then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "unknown_stage"}');
    end if;
    if review not in ('draft', 'pending_review') then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "invalid_review_status"}');
    end if;
    if coalesce(p_row ->> 'request_id', '') = '' then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "missing_request_id"}');
    end if;
    perform public.runtime_lock(p_project_id);

    -- Idempotent theo request_id: cùng hash -> trả bản đã có; khác hash -> conflict.
    select * into existing from public.design_revisions
    where project_id = p_project_id and stage = p_stage and request_id = p_row ->> 'request_id';
    if existing.id is not null then
        if existing.payload_hash = p_row ->> 'payload_hash' then
            return jsonb_build_object('status', 'existing', 'row', to_jsonb(existing));
        end if;
        return public.runtime_conflict('VERSION_CONFLICT', jsonb_build_object(
            'reason', 'request_id_reused', 'version', existing.version
        ));
    end if;

    select * into latest from public.design_revisions
    where project_id = p_project_id and stage = p_stage
    order by version desc limit 1;
    if coalesce(p_expected_version, 0) <> coalesce(latest.version, 0) then
        return public.runtime_conflict('VERSION_CONFLICT', jsonb_build_object(
            'reason', 'expected_version', 'current_version', coalesce(latest.version, 0)
        ));
    end if;
    if latest.id is not null then
        new_plan_id := latest.plan_id;
        if p_row ? 'plan_id' and p_row ->> 'plan_id' is not null
           and (p_row ->> 'plan_id')::uuid <> latest.plan_id then
            return public.runtime_conflict('VERSION_CONFLICT', jsonb_build_object(
                'reason', 'plan_id_mismatch', 'plan_id', latest.plan_id
            ));
        end if;
    else
        new_plan_id := coalesce((p_row ->> 'plan_id')::uuid, gen_random_uuid());
    end if;

    update public.design_revisions set review_status = 'superseded'
    where project_id = p_project_id and stage = p_stage
      and review_status in ('draft', 'pending_review');

    insert into public.design_revisions (
        project_id, stage, plan_id, version, parent_version, restored_from, request_id,
        payload, payload_hash, schema_version, source_refs, validation, diff, design_reasons,
        created_by, review_status
    ) values (
        p_project_id, p_stage, new_plan_id, coalesce(latest.version, 0) + 1, latest.version,
        case when jsonb_typeof(p_row -> 'restored_from') = 'object'
             then p_row -> 'restored_from' end,
        p_row ->> 'request_id', p_row -> 'payload', p_row ->> 'payload_hash',
        (p_row ->> 'schema_version')::int, p_row -> 'source_refs', p_row -> 'validation',
        p_row -> 'diff', coalesce(p_row -> 'design_reasons', '[]'::jsonb),
        p_row ->> 'created_by', review
    ) returning * into saved;

    insert into public.stage_states (project_id, stage, draft_plan_id, draft_version)
    values (p_project_id, p_stage, saved.plan_id, saved.version)
    on conflict (project_id, stage) do update set
        draft_plan_id = excluded.draft_plan_id,
        draft_version = excluded.draft_version,
        updated_at = now();
    return jsonb_build_object('status', 'created', 'row', to_jsonb(saved));
end;
$$;

create function public.design_approve_revision(
    p_project_id uuid, p_stage text, p_plan_id uuid, p_version bigint, p_reviewer text
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    target public.design_revisions;
    latest_version bigint;
    state_row public.stage_states;
    project_row public.project_state;
    ref jsonb;
    upstream_state public.stage_states;
    saved public.design_revisions;
begin
    perform public.runtime_lock(p_project_id);
    select * into state_row from public.stage_states
    where project_id = p_project_id and stage = p_stage;
    select * into target from public.design_revisions
    where project_id = p_project_id and stage = p_stage
      and plan_id = p_plan_id and version = p_version;
    if target.id is null or state_row.project_id is null then
        return public.runtime_conflict('VERSION_CONFLICT', '{"reason": "revision_not_found"}');
    end if;

    -- Gọi lại sau crash ở APPLYING: trả cùng kết quả, không ghi gì thêm.
    if target.review_status = 'approved' and state_row.approved_plan_id = p_plan_id
       and state_row.approved_version = p_version then
        return jsonb_build_object(
            'status', 'already_approved', 'row', to_jsonb(target), 'stage_state', to_jsonb(state_row)
        );
    end if;

    select max(version) into latest_version from public.design_revisions
    where project_id = p_project_id and stage = p_stage;
    if p_version <> latest_version or target.review_status <> 'pending_review' then
        return public.runtime_conflict('VERSION_CONFLICT', jsonb_build_object(
            'reason', 'not_latest_draft', 'current_version', latest_version
        ));
    end if;
    if state_row.status <> 'in_review' then
        return public.runtime_conflict('INVALID_TRANSITION', jsonb_build_object(
            'reason', 'stage_not_in_review', 'status', state_row.status
        ));
    end if;
    if not coalesce((target.validation ->> 'valid')::boolean, false) then
        return public.runtime_conflict('INVALID_TRANSITION', '{"reason": "validation_invalid"}');
    end if;
    if target.validation ->> 'validated_payload_hash' is distinct from target.payload_hash then
        return public.runtime_conflict('STALE_SOURCE', '{"reason": "validation_hash_mismatch"}');
    end if;

    -- SourceRefs phải còn khớp: model/questionnaire hiện tại và approved revisions phía trước.
    select * into project_row from public.project_state where project_id = p_project_id;
    if project_row.project_id is not null then
        if target.source_refs ->> 'model_revision' is distinct from project_row.model_revision then
            return public.runtime_conflict('STALE_SOURCE', '{"reason": "model_revision"}');
        end if;
        if target.source_refs ? 'questionnaire_revision'
           and jsonb_typeof(target.source_refs -> 'questionnaire_revision') <> 'null'
           and (target.source_refs ->> 'questionnaire_revision')::bigint
               is distinct from project_row.questionnaire_revision then
            return public.runtime_conflict('STALE_SOURCE', '{"reason": "questionnaire_revision"}');
        end if;
    end if;
    for ref in select * from jsonb_array_elements(coalesce(target.source_refs -> 'upstream', '[]'))
    loop
        select * into upstream_state from public.stage_states
        where project_id = p_project_id and stage = ref ->> 'stage';
        if upstream_state.project_id is null
           or upstream_state.status <> 'approved'
           or upstream_state.approved_plan_id::text is distinct from ref ->> 'plan_id'
           or upstream_state.approved_version is distinct from (ref ->> 'version')::bigint then
            return public.runtime_conflict('STALE_SOURCE', jsonb_build_object(
                'reason', 'upstream', 'stage', ref ->> 'stage'
            ));
        end if;
    end loop;

    update public.design_revisions set
        review_status = 'approved', reviewed_by = p_reviewer, reviewed_at = now()
    where id = target.id
    returning * into saved;
    update public.stage_states set
        status = 'applying', approved_plan_id = p_plan_id, approved_version = p_version,
        stale_reason = null, updated_at = now()
    where project_id = p_project_id and stage = p_stage
    returning * into state_row;
    return jsonb_build_object(
        'status', 'approved', 'row', to_jsonb(saved), 'stage_state', to_jsonb(state_row)
    );
end;
$$;

create function public.stage_mark_applied(
    p_project_id uuid, p_stage text, p_plan_id uuid, p_version bigint, p_files jsonb
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    state_row public.stage_states;
    target public.design_revisions;
    item jsonb;
begin
    if p_files is not null and jsonb_typeof(p_files) <> 'array' then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "files_not_array"}');
    end if;
    perform public.runtime_lock(p_project_id);
    select * into state_row from public.stage_states
    where project_id = p_project_id and stage = p_stage;
    select * into target from public.design_revisions
    where project_id = p_project_id and stage = p_stage
      and plan_id = p_plan_id and version = p_version;
    if target.id is null or target.review_status <> 'approved'
       or state_row.approved_plan_id is distinct from p_plan_id
       or state_row.approved_version is distinct from p_version then
        return public.runtime_conflict('VERSION_CONFLICT', '{"reason": "not_current_approved"}');
    end if;
    if state_row.status not in ('applying', 'approved') then
        return public.runtime_conflict('INVALID_TRANSITION', jsonb_build_object(
            'reason', 'stage_not_applying', 'status', state_row.status
        ));
    end if;

    for item in select * from jsonb_array_elements(coalesce(p_files, '[]'::jsonb)) loop
        insert into public.artifacts (
            project_id, stage, plan_id, version, kind, file_id, status, content_hash
        ) values (
            p_project_id, p_stage, p_plan_id, p_version, item ->> 'kind',
            (item ->> 'file_id')::uuid, 'ready', item ->> 'content_hash'
        )
        on conflict (project_id, stage, plan_id, version, kind, file_id)
            where file_id is not null
        do update set status = 'ready', content_hash = excluded.content_hash, error = null;
    end loop;

    if target.applied_at is null then
        update public.design_revisions set applied_at = now() where id = target.id
        returning * into target;
    end if;
    update public.stage_states set status = 'approved', updated_at = now()
    where project_id = p_project_id and stage = p_stage
    returning * into state_row;
    return jsonb_build_object(
        'status', 'applied', 'row', to_jsonb(target), 'stage_state', to_jsonb(state_row)
    );
end;
$$;

create function public.stage_reopen(
    p_project_id uuid, p_stage text, p_from_version bigint, p_reason text
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    stage_order text[] := array['questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export'];
    state_row public.stage_states;
    src public.design_revisions;
    latest_version bigint;
    saved public.design_revisions;
begin
    perform public.runtime_lock(p_project_id);
    select * into state_row from public.stage_states
    where project_id = p_project_id and stage = p_stage;
    if state_row.project_id is null or state_row.approved_version is null then
        return public.runtime_conflict('INVALID_TRANSITION', '{"reason": "never_approved"}');
    end if;
    if state_row.status in ('running', 'applying') then
        return public.runtime_conflict('INVALID_TRANSITION', jsonb_build_object(
            'reason', 'stage_busy', 'status', state_row.status
        ));
    end if;
    select * into src from public.design_revisions
    where project_id = p_project_id and stage = p_stage
      and version = coalesce(p_from_version, state_row.approved_version);
    if src.id is null then
        return public.runtime_conflict('VERSION_CONFLICT', '{"reason": "from_version_not_found"}');
    end if;
    select max(version) into latest_version from public.design_revisions
    where project_id = p_project_id and stage = p_stage;

    update public.design_revisions set review_status = 'superseded'
    where project_id = p_project_id and stage = p_stage
      and review_status in ('draft', 'pending_review');
    insert into public.design_revisions (
        project_id, stage, plan_id, version, parent_version, restored_from, request_id,
        payload, payload_hash, schema_version, source_refs, validation, diff, design_reasons,
        created_by, review_status
    ) values (
        p_project_id, p_stage, src.plan_id, latest_version + 1, latest_version,
        jsonb_build_object(
            'stage', src.stage, 'plan_id', src.plan_id, 'version', src.version,
            'payload_hash', src.payload_hash
        ),
        'reopen:' || gen_random_uuid()::text, src.payload, src.payload_hash,
        src.schema_version, src.source_refs, src.validation,
        jsonb_build_object('base_version', latest_version, 'changes', '[]'::jsonb),
        src.design_reasons, 'engineer', 'pending_review'
    ) returning * into saved;

    update public.stage_states set
        status = 'in_review', draft_plan_id = saved.plan_id, draft_version = saved.version,
        stale_reason = null, updated_at = now()
    where project_id = p_project_id and stage = p_stage;
    -- Stage phía sau đã từng duyệt -> STALE; chưa từng duyệt giữ nguyên.
    update public.stage_states set
        status = 'stale',
        stale_reason = jsonb_build_object('changed_stage', p_stage, 'reason', p_reason),
        updated_at = now()
    where project_id = p_project_id
      and array_position(stage_order, stage) > array_position(stage_order, p_stage)
      and approved_version is not null;
    return jsonb_build_object(
        'status', 'reopened', 'row', to_jsonb(saved),
        'stage_states', (
            select coalesce(jsonb_agg(to_jsonb(s) order by array_position(stage_order, s.stage)), '[]')
            from public.stage_states s where s.project_id = p_project_id
        )
    );
end;
$$;

create function public.context_register(
    p_project_id uuid, p_stage text, p_context jsonb
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    existing public.design_contexts;
    saved public.design_contexts;
begin
    if coalesce(p_context ->> 'context_id', '') = '' then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "missing_context_id"}');
    end if;
    perform public.runtime_lock(p_project_id);
    select * into existing from public.design_contexts
    where project_id = p_project_id and stage = p_stage
      and context_id = p_context ->> 'context_id';
    if existing.project_id is not null and (
        existing.snapshot is distinct from p_context -> 'snapshot'
        or existing.source_refs is distinct from p_context -> 'source_refs'
    ) then
        return public.runtime_conflict('VERSION_CONFLICT', '{"reason": "context_id_reused"}');
    end if;
    update public.design_contexts set is_current = false
    where project_id = p_project_id and stage = p_stage and is_current
      and context_id <> p_context ->> 'context_id';
    if existing.project_id is null then
        insert into public.design_contexts (project_id, stage, context_id, snapshot, source_refs)
        values (
            p_project_id, p_stage, p_context ->> 'context_id', p_context -> 'snapshot',
            p_context -> 'source_refs'
        ) returning * into saved;
        return jsonb_build_object('status', 'created', 'row', to_jsonb(saved));
    end if;
    update public.design_contexts set is_current = true
    where project_id = p_project_id and stage = p_stage and context_id = existing.context_id
    returning * into saved;
    return jsonb_build_object('status', 'existing', 'row', to_jsonb(saved));
end;
$$;

create function public.artifact_set(p_project_id uuid, p_artifact jsonb) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    saved public.artifacts;
begin
    perform public.runtime_lock(p_project_id);
    if p_artifact ? 'id' and p_artifact ->> 'id' is not null then
        update public.artifacts set
            status = coalesce(p_artifact ->> 'status', status),
            file_id = case when p_artifact ? 'file_id'
                then (p_artifact ->> 'file_id')::uuid else file_id end,
            content_hash = case when p_artifact ? 'content_hash'
                then p_artifact ->> 'content_hash' else content_hash end,
            error = case when p_artifact ? 'error' then
                case when jsonb_typeof(p_artifact -> 'error') = 'null' then null
                     else p_artifact -> 'error' end
                else error end
        where id = (p_artifact ->> 'id')::uuid and project_id = p_project_id
        returning * into saved;
        if saved.id is null then
            return public.runtime_conflict('VERSION_CONFLICT', '{"reason": "artifact_not_found"}');
        end if;
        return jsonb_build_object('status', 'updated', 'row', to_jsonb(saved));
    end if;
    insert into public.artifacts (
        project_id, stage, plan_id, version, kind, file_id, status, content_hash, error
    ) values (
        p_project_id, p_artifact ->> 'stage', (p_artifact ->> 'plan_id')::uuid,
        (p_artifact ->> 'version')::bigint, p_artifact ->> 'kind',
        (p_artifact ->> 'file_id')::uuid, coalesce(p_artifact ->> 'status', 'pending'),
        p_artifact ->> 'content_hash',
        case when jsonb_typeof(p_artifact -> 'error') = 'object' then p_artifact -> 'error' end
    ) returning * into saved;
    return jsonb_build_object('status', 'created', 'row', to_jsonb(saved));
end;
$$;

-- Questionnaire: hàm mới trên bảng đã đổi tên (logic giữ như phase1_save_questionnaire).
create function public.questionnaire_save(
    p_project_id uuid, p_expected_revision bigint, p_submission jsonb, p_context jsonb
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    current_revision bigint := 0;
    latest_snapshot jsonb;
    saved_snapshot jsonb;
begin
    perform pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('questionnaire:' || p_project_id::text, 0)
    );
    select revision, snapshot into current_revision, latest_snapshot
    from public.questionnaire_revisions
    where project_id = p_project_id
    order by revision desc limit 1;
    current_revision := coalesce(current_revision, 0);

    if latest_snapshot -> 'submission' = p_submission and p_expected_revision <= current_revision then
        return latest_snapshot;
    end if;
    if p_expected_revision is distinct from current_revision then
        return jsonb_build_object('conflict_revision', current_revision);
    end if;

    saved_snapshot := jsonb_build_object(
        'questionnaire_revision', current_revision + 1,
        'submission', p_submission,
        'context', p_context
    );
    insert into public.questionnaire_revisions (project_id, revision, snapshot)
    values (p_project_id, current_revision + 1, saved_snapshot);
    return saved_snapshot;
end;
$$;

-- Shim cho code Phase 1 cũ còn gọi tên cũ. TODO(F010): xóa khi mọi lời gọi chuyển sang
-- questionnaire_save.
create or replace function public.phase1_save_questionnaire(
    p_project_id text, p_expected_revision bigint, p_submission jsonb, p_context jsonb
) returns jsonb
language sql
security invoker
set search_path = ''
as $$
    select public.questionnaire_save(p_project_id::uuid, p_expected_revision, p_submission, p_context);
$$;

-- ---------------------------------------------------------------------------
-- 5. Quyền: RLS bật, chỉ service_role.
-- ---------------------------------------------------------------------------

alter table public.project_state enable row level security;
alter table public.stage_states enable row level security;
alter table public.design_contexts enable row level security;
alter table public.design_revisions enable row level security;
alter table public.artifacts enable row level security;
alter table public.change_proposals enable row level security;
alter table public.pipeline_events enable row level security;
alter table public.agent_turns enable row level security;

revoke all on public.project_state, public.stage_states, public.design_contexts,
    public.design_revisions, public.artifacts, public.change_proposals,
    public.pipeline_events, public.agent_turns, public.questionnaire_revisions,
    public.project_custom_devices
from public, anon, authenticated;
revoke all on public.project_state, public.stage_states, public.design_contexts,
    public.design_revisions, public.artifacts, public.change_proposals,
    public.pipeline_events, public.agent_turns
from service_role;

-- Ghi nhiều bảng: chỉ qua RPC. Ghi một bảng trực tiếp: stage_states.status (có điều kiện),
-- change_proposals, pipeline_events, agent_turns. Không cấp DELETE (lịch sử không bị xóa).
grant select on public.project_state, public.design_contexts, public.design_revisions,
    public.artifacts to service_role;
grant select, update (status, stale_reason, updated_at) on public.stage_states to service_role;
grant select, insert, update on public.change_proposals to service_role;
grant select, insert on public.pipeline_events, public.agent_turns to service_role;

revoke all on function public.design_revisions_guard() from public, anon, authenticated, service_role;
revoke all on function public.change_proposals_guard() from public, anon, authenticated, service_role;
revoke all on function public.runtime_lock(uuid) from public, anon, authenticated, service_role;
revoke all on function public.runtime_conflict(text, jsonb) from public, anon, authenticated, service_role;

revoke all on function public.project_state_save(uuid, bigint, jsonb) from public, anon, authenticated;
revoke all on function public.design_save_revision(uuid, text, jsonb, bigint) from public, anon, authenticated;
revoke all on function public.design_approve_revision(uuid, text, uuid, bigint, text) from public, anon, authenticated;
revoke all on function public.stage_mark_applied(uuid, text, uuid, bigint, jsonb) from public, anon, authenticated;
revoke all on function public.stage_reopen(uuid, text, bigint, text) from public, anon, authenticated;
revoke all on function public.context_register(uuid, text, jsonb) from public, anon, authenticated;
revoke all on function public.artifact_set(uuid, jsonb) from public, anon, authenticated;
revoke all on function public.questionnaire_save(uuid, bigint, jsonb, jsonb) from public, anon, authenticated;
revoke all on function public.phase1_save_questionnaire(text, bigint, jsonb, jsonb) from public, anon, authenticated;

grant execute on function public.project_state_save(uuid, bigint, jsonb) to service_role;
grant execute on function public.design_save_revision(uuid, text, jsonb, bigint) to service_role;
grant execute on function public.design_approve_revision(uuid, text, uuid, bigint, text) to service_role;
grant execute on function public.stage_mark_applied(uuid, text, uuid, bigint, jsonb) to service_role;
grant execute on function public.stage_reopen(uuid, text, bigint, text) to service_role;
grant execute on function public.context_register(uuid, text, jsonb) to service_role;
grant execute on function public.artifact_set(uuid, jsonb) to service_role;
grant execute on function public.questionnaire_save(uuid, bigint, jsonb, jsonb) to service_role;
grant execute on function public.phase1_save_questionnaire(text, bigint, jsonb, jsonb) to service_role;

-- ---------------------------------------------------------------------------
-- 6. Storage (§4.4): bucket private.
-- ---------------------------------------------------------------------------

insert into storage.buckets (id, name, public)
values ('artifacts', 'artifacts', false), ('playbook-snapshots', 'playbook-snapshots', false)
on conflict (id) do nothing;
