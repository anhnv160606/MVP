-- M02: phiên stage do host điều khiển (docs/mcp-architecture.md §4).
-- Một phiên mở cho mỗi (project, stage). Mở/đóng phiên đổi stage_states cùng transaction (AGENTS.md §3).
-- previous_status, baseline_draft_version: chụp trước khi engine chạy để stage_submit biết có draft mới
-- và stage_cancel trả stage về đúng trạng thái cũ (quyết định người dùng 2026-12-21).

create table public.stage_sessions (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.projects(id),
    stage text not null check (stage in ('devices', 'panels', 'routing', 'sizing')),
    run_id uuid not null,
    playbook_revision text,
    reconcile boolean not null default false,
    feedback text not null default '',
    previous_status text not null check (previous_status in (
        'not_started', 'running', 'in_review', 'applying', 'approved', 'stale', 'failed'
    )),
    baseline_draft_version bigint check (baseline_draft_version > 0),
    opened_at timestamptz not null default now(),
    closed_at timestamptz,
    check (closed_at is null or closed_at >= opened_at)
);

create unique index stage_sessions_one_open
    on public.stage_sessions (project_id, stage) where closed_at is null;
create index stage_sessions_project on public.stage_sessions (project_id, opened_at desc);

create function public.stage_session_open(
    p_project_id uuid,
    p_stage text,
    p_run_id uuid,
    p_playbook_revision text,
    p_reconcile boolean,
    p_feedback text,
    p_expected_status text
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    state_row public.stage_states;
    session_row public.stage_sessions;
begin
    perform public.runtime_lock(p_project_id);
    select * into session_row from public.stage_sessions
    where project_id = p_project_id and stage = p_stage and closed_at is null;
    select * into state_row from public.stage_states
    where project_id = p_project_id and stage = p_stage;
    if session_row.id is not null then
        return jsonb_build_object(
            'status', 'existing', 'session', to_jsonb(session_row), 'stage_state', to_jsonb(state_row)
        );
    end if;
    if state_row.project_id is null then
        return public.runtime_conflict('INVALID_TRANSITION', '{"reason": "no_stage_state"}');
    end if;
    if state_row.status is distinct from p_expected_status then
        return public.runtime_conflict('VERSION_CONFLICT', jsonb_build_object(
            'reason', 'stage_status_changed', 'status', state_row.status
        ));
    end if;
    if state_row.status in ('running', 'applying') then
        return public.runtime_conflict('INVALID_TRANSITION', jsonb_build_object(
            'reason', 'stage_busy', 'status', state_row.status
        ));
    end if;

    insert into public.stage_sessions (
        project_id, stage, run_id, playbook_revision, reconcile, feedback,
        previous_status, baseline_draft_version
    ) values (
        p_project_id, p_stage, p_run_id, p_playbook_revision, coalesce(p_reconcile, false),
        coalesce(p_feedback, ''), state_row.status, state_row.draft_version
    )
    returning * into session_row;
    update public.stage_states set status = 'running', updated_at = now()
    where project_id = p_project_id and stage = p_stage
    returning * into state_row;
    return jsonb_build_object(
        'status', 'opened', 'session', to_jsonb(session_row), 'stage_state', to_jsonb(state_row)
    );
end;
$$;

create function public.stage_session_close(p_session_id uuid, p_action text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    state_row public.stage_states;
    session_row public.stage_sessions;
    saved boolean;
    next_status text;
begin
    if p_action not in ('submit', 'cancel') then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "unknown_action"}');
    end if;
    select * into session_row from public.stage_sessions where id = p_session_id;
    if session_row.id is null then
        return public.runtime_conflict('INVALID_TRANSITION', '{"reason": "no_open_session"}');
    end if;
    perform public.runtime_lock(session_row.project_id);
    select * into session_row from public.stage_sessions where id = p_session_id;
    if session_row.closed_at is not null then
        return public.runtime_conflict('INVALID_TRANSITION', '{"reason": "no_open_session"}');
    end if;
    select * into state_row from public.stage_states
    where project_id = session_row.project_id and stage = session_row.stage;
    if state_row.status is distinct from 'running' then
        return public.runtime_conflict('INVALID_TRANSITION', jsonb_build_object(
            'reason', 'stage_not_running', 'status', state_row.status
        ));
    end if;

    saved := coalesce(state_row.draft_version, 0) > coalesce(session_row.baseline_draft_version, 0);
    next_status := case
        when p_action = 'submit' and saved then 'in_review'
        else session_row.previous_status
    end;
    update public.stage_states set status = next_status, updated_at = now()
    where project_id = session_row.project_id and stage = session_row.stage
    returning * into state_row;
    update public.stage_sessions set closed_at = now() where id = p_session_id
    returning * into session_row;
    return jsonb_build_object(
        'status', next_status, 'saved', saved,
        'session', to_jsonb(session_row), 'stage_state', to_jsonb(state_row)
    );
end;
$$;

alter table public.stage_sessions enable row level security;
revoke all on public.stage_sessions from public, anon, authenticated, service_role;
-- Ghi chỉ qua RPC; service_role chỉ đọc.
grant select on public.stage_sessions to service_role;

revoke all on function public.stage_session_open(uuid, text, uuid, text, boolean, text, text)
    from public, anon, authenticated;
revoke all on function public.stage_session_close(uuid, text) from public, anon, authenticated;
grant execute on function public.stage_session_open(uuid, text, uuid, text, boolean, text, text)
    to service_role;
grant execute on function public.stage_session_close(uuid, text) to service_role;
