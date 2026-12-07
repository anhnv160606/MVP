-- F037 — Trace Agent và chính sách tool/ngân sách token theo stage (docs/architecture.md §7.5).
--
-- agent_runs / agent_steps: lưu TOÀN BỘ prompt hệ thống, lịch sử, schema tool, phản hồi LLM (text,
-- suy luận, tool call, usage) và tham số/kết quả tool để dev xem lại luồng suy luận (quyết định người
-- dùng 2026-12-08). Secret đã được che ở backend trước khi ghi. Không có quyền DELETE cho service_role
-- (lịch sử); dọn dữ liệu test qua kết nối Postgres của project test.
--
-- agent_stage_policies: cấu hình dev, chỉ THU HẸP TOOLSETS[stage] (backend kiểm
-- tra tên tool); service_role được sửa/xóa (không phải lịch sử).

create table public.agent_runs (
    id uuid primary key,
    run_id uuid,  -- lượt run_stage của orchestrator (pipeline_events.run_id), có thể null
    project_id uuid not null references public.projects(id),
    stage text not null check (
        stage in ('questionnaire', 'devices', 'panels', 'routing', 'sizing', 'export')
    ),
    provider text,
    model text,
    status text not null default 'running' check (
        status in ('running', 'done', 'limit', 'budget', 'error', 'cancelled')
    ),
    system_prompt text not null default '',
    user_message text not null default '',
    history jsonb not null default '[]'::jsonb,
    tools jsonb not null default '[]'::jsonb,
    policy jsonb not null default '{}'::jsonb,
    static_chars jsonb not null default '{}'::jsonb,
    rounds integer not null default 0,
    tool_calls integer not null default 0,
    tool_errors integer not null default 0,
    prompt_tokens bigint,
    completion_tokens bigint,
    cached_tokens bigint,
    reasoning_tokens bigint,
    cost_usd numeric,
    duration_ms integer,
    final_text text,
    error_code text,
    started_at timestamptz not null default now(),
    finished_at timestamptz
);
create index agent_runs_by_project on public.agent_runs(project_id, started_at desc);
create index agent_runs_by_started on public.agent_runs(started_at desc);

create table public.agent_steps (
    id bigint generated always as identity primary key,
    agent_run_id uuid not null references public.agent_runs(id),
    project_id uuid not null references public.projects(id),
    seq integer not null check (seq >= 0),
    round integer not null check (round >= 0),
    kind text not null check (kind in ('llm', 'tool')),
    name text,  -- tên tool (kind = tool)
    status text,  -- ToolResult.status (kind = tool)
    error_codes text[] not null default '{}',
    duration_ms integer,
    prompt_tokens bigint,
    completion_tokens bigint,
    cached_tokens bigint,
    reasoning_tokens bigint,
    cost_usd numeric,
    result_chars integer,
    sent_chars integer,
    content jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    unique (agent_run_id, seq)
);
create index agent_steps_by_run on public.agent_steps(agent_run_id, seq);

-- Một dòng mỗi stage (ghi một bảng, một lệnh upsert → nguyên tử, không cần RPC).
-- tools: [{tool_name, enabled, max_calls}] (contract AgentPolicy.tools).
create table public.agent_stage_policies (
    stage text primary key check (stage in ('devices', 'panels', 'routing', 'sizing')),
    tools jsonb not null default '[]'::jsonb check (jsonb_typeof(tools) = 'array'),
    max_rounds integer check (max_rounds is null or max_rounds between 1 and 100),
    max_total_tokens bigint check (max_total_tokens is null or max_total_tokens >= 1000),
    updated_at timestamptz not null default now()
);

alter table public.agent_runs enable row level security;
alter table public.agent_steps enable row level security;
alter table public.agent_stage_policies enable row level security;

revoke all on public.agent_runs, public.agent_steps, public.agent_stage_policies
from public, anon, authenticated, service_role;

-- Trace: thêm và đọc; agent_runs chỉ được cập nhật các cột kết thúc lượt.
grant select, insert on public.agent_runs, public.agent_steps to service_role;
grant update (status, rounds, tool_calls, tool_errors, prompt_tokens, completion_tokens,
    cached_tokens, reasoning_tokens, cost_usd, duration_ms, final_text, error_code, finished_at)
on public.agent_runs to service_role;
grant select, insert, update, delete on public.agent_stage_policies to service_role;
