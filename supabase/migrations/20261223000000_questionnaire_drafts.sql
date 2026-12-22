-- M04: bản nháp bảng hỏi do host AI điền qua chat (docs/mcp-architecture.md §5).
-- Một nháp cho mỗi project. Host lưu nháp; chỉ Workbench nộp (RPC questionnaire_save → questionnaire_revisions).
-- base_revision: revision bảng hỏi đã nộp khi nháp được lưu. Nộp xong thì revision tăng, nháp cũ không còn
-- khớp và Workbench bỏ qua nó (không cần xóa trong cùng transaction với questionnaire_save).
-- answers: [{question_id, scope_id, value, source, updated_at}], source = 'agent'.

create table public.questionnaire_drafts (
    project_id uuid primary key references public.projects(id),
    version bigint not null check (version > 0),
    base_revision bigint not null default 0 check (base_revision >= 0),
    model_revision text not null,
    answers jsonb not null default '[]'::jsonb check (jsonb_typeof(answers) = 'array'),
    updated_at timestamptz not null default now()
);

create function public.questionnaire_draft_save(
    p_project_id uuid,
    p_expected_version bigint,
    p_base_revision bigint,
    p_model_revision text,
    p_answers jsonb
) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    draft_row public.questionnaire_drafts;
begin
    if p_answers is null or jsonb_typeof(p_answers) <> 'array' then
        return public.runtime_conflict('INVALID_TOOL_CALL', '{"reason": "answers_not_array"}');
    end if;
    perform public.runtime_lock(p_project_id);
    select * into draft_row from public.questionnaire_drafts where project_id = p_project_id;
    if draft_row.project_id is null then
        if coalesce(p_expected_version, 0) <> 0 then
            return public.runtime_conflict('VERSION_CONFLICT', '{"current_version": 0}');
        end if;
        insert into public.questionnaire_drafts (
            project_id, version, base_revision, model_revision, answers
        ) values (
            p_project_id, 1, coalesce(p_base_revision, 0), p_model_revision, p_answers
        )
        returning * into draft_row;
        return jsonb_build_object('status', 'created', 'draft', to_jsonb(draft_row));
    end if;
    if draft_row.version is distinct from p_expected_version then
        return public.runtime_conflict(
            'VERSION_CONFLICT', jsonb_build_object('current_version', draft_row.version)
        );
    end if;
    update public.questionnaire_drafts set
        version = draft_row.version + 1,
        base_revision = coalesce(p_base_revision, 0),
        model_revision = p_model_revision,
        answers = p_answers,
        updated_at = now()
    where project_id = p_project_id
    returning * into draft_row;
    return jsonb_build_object('status', 'updated', 'draft', to_jsonb(draft_row));
end;
$$;

alter table public.questionnaire_drafts enable row level security;
revoke all on public.questionnaire_drafts from public, anon, authenticated, service_role;
-- Ghi chỉ qua RPC; service_role chỉ đọc.
grant select on public.questionnaire_drafts to service_role;

revoke all on function public.questionnaire_draft_save(uuid, bigint, bigint, text, jsonb)
    from public, anon, authenticated;
grant execute on function public.questionnaire_draft_save(uuid, bigint, bigint, text, jsonb)
    to service_role;
