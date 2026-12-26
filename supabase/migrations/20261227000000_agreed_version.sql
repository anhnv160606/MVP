-- M33: mốc "Đồng ý, đi tiếp" và phase đang làm (docs/agent-flow.md §2.1, §2.2).
-- agreed_version chỉ để hiển thị: không điều kiện nào đọc nó để chặn việc gì.

alter table public.stage_states
    add column agreed_version bigint check (agreed_version > 0);
alter table public.project_state
    add column current_stage text
        check (current_stage in ('questionnaire', 'devices', 'panels', 'routing', 'sizing'));

-- p_version null: chỉ đổi phase đang làm. Có p_version: ghi mốc đồng ý cho p_stage, phải đúng bản
-- nháp hiện tại (kỹ sư đồng ý thứ đang nhìn thấy).
create function public.stage_advance(
    p_project_id uuid, p_stage text, p_version bigint, p_current_stage text
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    state_row public.stage_states;
begin
    if p_current_stage is null
       or p_current_stage not in ('questionnaire', 'devices', 'panels', 'routing', 'sizing') then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "unknown_stage"}');
    end if;
    perform public.runtime_lock(p_project_id);
    if p_version is not null then
        select * into state_row from public.stage_states
        where project_id = p_project_id and stage = p_stage;
        if state_row.project_id is null or state_row.draft_version is null then
            return public.runtime_conflict('INVALID_TRANSITION', '{"reason": "no_draft"}');
        end if;
        if state_row.draft_version <> p_version then
            return public.runtime_conflict('VERSION_CONFLICT', jsonb_build_object(
                'reason', 'expected_version', 'current_version', state_row.draft_version
            ));
        end if;
        update public.stage_states set agreed_version = p_version, updated_at = now()
        where project_id = p_project_id and stage = p_stage;
    end if;
    update public.project_state set current_stage = p_current_stage, updated_at = now()
    where project_id = p_project_id and current_stage is distinct from p_current_stage;
    return jsonb_build_object('status', 'ok', 'current_stage', p_current_stage);
end;
$$;

revoke all on function public.stage_advance(uuid, text, bigint, text)
    from public, anon, authenticated;
grant execute on function public.stage_advance(uuid, text, bigint, text) to service_role;
