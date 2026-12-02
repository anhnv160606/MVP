-- F019 (§3.4 accept_proposal, §5.5): proposal accepted gắn suggested_actions làm feedback cho
-- lượt chạy kế tiếp của stage đích. Đánh dấu lượt chạy đã dùng feedback (đặt một lần, không xóa).

alter table public.change_proposals
    add column consumed_run_id uuid,
    add column consumed_at timestamptz,
    add constraint change_proposals_consumed_accepted
        check (consumed_at is null or status = 'accepted'),
    add constraint change_proposals_consumed_pair
        check ((consumed_at is null) = (consumed_run_id is null));

create index change_proposals_feedback
    on public.change_proposals(project_id, target_stage)
    where status = 'accepted' and consumed_at is null;

create or replace function public.change_proposals_guard() returns trigger
language plpgsql
set search_path = ''
as $$
begin
    if old.status <> 'pending' and new.status is distinct from old.status then
        raise exception 'proposal đã % không thể đổi trạng thái', old.status using errcode = 'P0001';
    end if;
    if old.consumed_at is not null and (
        new.consumed_at is distinct from old.consumed_at
        or new.consumed_run_id is distinct from old.consumed_run_id
    ) then
        raise exception 'feedback của proposal đã được dùng' using errcode = 'P0001';
    end if;
    return new;
end;
$$;
revoke all on function public.change_proposals_guard() from public, anon, authenticated, service_role;
