-- M45: hội thoại của agent thiết kế trong Workbench (docs/agent-flow.md §6.4).
-- Mọi thay đổi đi qua RPC; bảng chỉ đọc trực tiếp. Một project tối đa một lượt đang chạy, giữ chỗ có hạn
-- (lease): tiến trình chết thì hết hạn là coi như lượt bị ngắt.

create table public.agent_conversations (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.projects(id),
    status text not null default 'idle' check (status in ('idle', 'running', 'interrupted')),
    run_id uuid,
    lease_until timestamptz,
    cancel_requested boolean not null default false,
    used_tokens bigint not null default 0 check (used_tokens >= 0),
    token_limit bigint not null check (token_limit >= 1000),
    next_seq integer not null default 1,
    last_outcome jsonb,
    last_finished_at timestamptz,
    created_at timestamptz not null default now(),
    check ((status = 'running') = (lease_until is not null and run_id is not null))
);
create index agent_conversations_by_project
    on public.agent_conversations(project_id, created_at desc);
create unique index agent_conversations_one_running
    on public.agent_conversations(project_id) where status = 'running';

-- Chỉ thêm. content là contracts.agent.ChatMessage.
create table public.agent_messages (
    conversation_id uuid not null references public.agent_conversations(id),
    project_id uuid not null references public.projects(id),
    seq integer not null check (seq >= 1),
    run_id uuid not null,
    content jsonb not null check (jsonb_typeof(content) = 'object'),
    created_at timestamptz not null default now(),
    primary key (conversation_id, seq)
);

alter table public.agent_runs
    drop constraint agent_runs_status_check,
    add constraint agent_runs_status_check check (status in (
        'running', 'done', 'limit', 'budget', 'error', 'cancelled', 'needs_engineer', 'interrupted'
    )),
    add column conversation_id uuid references public.agent_conversations(id);

alter table public.agent_conversations enable row level security;
alter table public.agent_messages enable row level security;
revoke all on public.agent_conversations, public.agent_messages
from public, anon, authenticated, service_role;
grant select on public.agent_conversations, public.agent_messages to service_role;

-- Lượt quá hạn giữ chỗ: tiến trình cũ đã chết. Gọi khi đã khóa project.
create function public.agent_expire(p_project_id uuid) returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
    update public.agent_runs r set status = 'interrupted', finished_at = now()
    from public.agent_conversations c
    where c.project_id = p_project_id and c.status = 'running' and c.lease_until <= now()
        and r.id = c.run_id and r.status = 'running';
    update public.agent_conversations
    set status = 'interrupted', lease_until = null, cancel_requested = false,
        last_finished_at = now()
    where project_id = p_project_id and status = 'running' and lease_until <= now();
end;
$$;

-- p_conversation_id null: mở hội thoại mới. p_message: tin nhắn mở lượt.
create function public.agent_turn_begin(
    p_project_id uuid, p_conversation_id uuid, p_run_id uuid, p_message jsonb,
    p_lease_s integer, p_token_limit bigint, p_stage text, p_model text
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    conversation public.agent_conversations;
begin
    perform public.runtime_lock(p_project_id);
    perform public.agent_expire(p_project_id);
    if exists (
        select 1 from public.agent_conversations
        where project_id = p_project_id and status = 'running'
    ) then
        return public.runtime_conflict('AGENT_BUSY', '{"reason": "turn_running"}');
    end if;
    if p_conversation_id is null then
        insert into public.agent_conversations(project_id, token_limit)
        values (p_project_id, p_token_limit) returning * into conversation;
    else
        select * into conversation from public.agent_conversations
        where id = p_conversation_id and project_id = p_project_id for update;
        if conversation.id is null then
            return public.runtime_conflict(
                'INVALID_TOOL_CALL', '{"reason": "unknown_conversation"}'
            );
        end if;
    end if;
    insert into public.agent_messages(conversation_id, project_id, seq, run_id, content)
    values (conversation.id, p_project_id, conversation.next_seq, p_run_id, p_message);
    insert into public.agent_runs(id, project_id, conversation_id, stage, model, user_message)
    values (
        p_run_id, p_project_id, conversation.id, p_stage, p_model,
        coalesce(p_message ->> 'content', '')
    );
    update public.agent_conversations
    set status = 'running', run_id = p_run_id, cancel_requested = false,
        lease_until = now() + make_interval(secs => p_lease_s), next_seq = next_seq + 1
    where id = conversation.id returning * into conversation;
    return jsonb_build_object('conversation', to_jsonb(conversation));
end;
$$;

-- Gia hạn giữ chỗ; trả cancel_requested. Lượt không còn giữ chỗ thì từ chối.
create function public.agent_turn_touch(p_run_id uuid, p_lease_s integer) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    conversation public.agent_conversations;
begin
    update public.agent_conversations
    set lease_until = now() + make_interval(secs => p_lease_s)
    where run_id = p_run_id and status = 'running' returning * into conversation;
    if conversation.id is null then
        return public.runtime_conflict('AGENT_TURN_LOST', '{"reason": "lease_lost"}');
    end if;
    return jsonb_build_object('conversation', to_jsonb(conversation));
end;
$$;

-- Thêm một tin nhắn và/hoặc cộng token. Chỉ lượt đang giữ chỗ mới ghi được.
create function public.agent_turn_append(
    p_run_id uuid, p_message jsonb, p_tokens bigint
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    conversation public.agent_conversations;
begin
    select * into conversation from public.agent_conversations
    where run_id = p_run_id and status = 'running' for update;
    if conversation.id is null then
        return public.runtime_conflict('AGENT_TURN_LOST', '{"reason": "lease_lost"}');
    end if;
    if p_message is not null then
        insert into public.agent_messages(conversation_id, project_id, seq, run_id, content)
        values (
            conversation.id, conversation.project_id, conversation.next_seq, p_run_id, p_message
        );
    end if;
    update public.agent_conversations
    set used_tokens = used_tokens + coalesce(p_tokens, 0),
        next_seq = next_seq + case when p_message is null then 0 else 1 end
    where id = conversation.id returning * into conversation;
    return jsonb_build_object(
        'conversation', to_jsonb(conversation), 'seq', conversation.next_seq - 1
    );
end;
$$;

create function public.agent_turn_end(p_run_id uuid, p_outcome jsonb) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    conversation public.agent_conversations;
    outcome_status text := p_outcome ->> 'status';
begin
    update public.agent_conversations
    set status = case when outcome_status = 'interrupted' then 'interrupted' else 'idle' end,
        lease_until = null, cancel_requested = false, last_outcome = p_outcome,
        last_finished_at = now()
    where run_id = p_run_id and status = 'running' returning * into conversation;
    if conversation.id is null then
        return public.runtime_conflict('AGENT_TURN_LOST', '{"reason": "lease_lost"}');
    end if;
    update public.agent_runs
    set status = outcome_status, finished_at = now(),
        rounds = coalesce((p_outcome ->> 'rounds')::integer, 0),
        tool_calls = coalesce((p_outcome ->> 'tool_calls')::integer, 0),
        final_text = p_outcome ->> 'text', error_code = p_outcome ->> 'code'
    where id = p_run_id;
    return jsonb_build_object('conversation', to_jsonb(conversation));
end;
$$;

create function public.agent_turn_cancel(p_project_id uuid) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
begin
    perform public.runtime_lock(p_project_id);
    perform public.agent_expire(p_project_id);
    update public.agent_conversations set cancel_requested = true
    where project_id = p_project_id and status = 'running';
    return jsonb_build_object('running', found);
end;
$$;

-- Kỹ sư nâng trần; không hạ xuống dưới số đã dùng.
create function public.agent_set_limit(p_conversation_id uuid, p_token_limit bigint) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    conversation public.agent_conversations;
begin
    update public.agent_conversations set token_limit = p_token_limit
    where id = p_conversation_id and p_token_limit >= used_tokens returning * into conversation;
    if conversation.id is null then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "bad_limit"}');
    end if;
    return jsonb_build_object('conversation', to_jsonb(conversation));
end;
$$;

revoke all on function
    public.agent_expire(uuid),
    public.agent_turn_begin(uuid, uuid, uuid, jsonb, integer, bigint, text, text),
    public.agent_turn_touch(uuid, integer),
    public.agent_turn_append(uuid, jsonb, bigint),
    public.agent_turn_end(uuid, jsonb),
    public.agent_turn_cancel(uuid),
    public.agent_set_limit(uuid, bigint)
from public, anon, authenticated, service_role;
grant execute on function
    public.agent_turn_begin(uuid, uuid, uuid, jsonb, integer, bigint, text, text),
    public.agent_turn_touch(uuid, integer),
    public.agent_turn_append(uuid, jsonb, bigint),
    public.agent_turn_end(uuid, jsonb),
    public.agent_turn_cancel(uuid),
    public.agent_set_limit(uuid, bigint)
to service_role;
