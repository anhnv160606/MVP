-- M42: đề xuất có thao tác do engine tìm và tính thử (docs/agent-flow.md §5.4).
-- Dùng lại change_proposals. Dòng cũ chỉ có lời văn: đang chờ thì thành ghi chú chỉ đọc.

alter table public.change_proposals
    drop constraint change_proposals_status_check,
    drop constraint change_proposals_check;

-- Trigger cũ cho phép pending → trạng thái khác.
update public.change_proposals set status = 'note', decided_at = now() where status = 'pending';

alter table public.change_proposals
    add column candidate jsonb check (candidate is null or jsonb_typeof(candidate) = 'object'),
    add column situation_hash text check (situation_hash ~ '^[0-9a-f]{64}$'),
    add column explanation text check (length(explanation) between 1 and 2000),
    add column replaced_by uuid references public.change_proposals(id),
    add constraint change_proposals_status_check check (
        status in ('found', 'pending', 'accepted', 'rejected', 'kept', 'replaced', 'outdated', 'note')
    ),
    add constraint change_proposals_decided_check
        check ((status in ('found', 'pending')) = (decided_at is null)),
    -- Chỉ dữ liệu cũ mới được thiếu phương án.
    add constraint change_proposals_plan_required check (
        (candidate is not null and situation_hash is not null)
        or status in ('accepted', 'rejected', 'note')
    );

-- Cùng một tình hình không hỏi hai thẻ một lúc.
create unique index change_proposals_one_pending
    on public.change_proposals(project_id, situation_hash) where status = 'pending';
create index change_proposals_by_status on public.change_proposals(project_id, status, created_at);

create or replace function public.change_proposals_guard() returns trigger
language plpgsql
set search_path = ''
as $$
begin
    if new.status is distinct from old.status
        and not (old.status = 'pending' and new.status <> 'found')
        and not (old.status = 'found' and new.status in ('pending', 'outdated'))
    then
        raise exception 'proposal đã % không thể đổi trạng thái', old.status using errcode = 'P0001';
    end if;
    if new.candidate is distinct from old.candidate
        or new.situation_hash is distinct from old.situation_hash
    then
        raise exception 'không sửa được phương án của đề xuất' using errcode = 'P0001';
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

alter table public.design_change_sets
    add column proposal_id uuid references public.change_proposals(id);

-- Như bản ở 20261230, thêm proposal_id: đánh dấu đề xuất đã đồng ý trong cùng transaction với bản nháp.
create or replace function public.design_save_batch(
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
    proposal uuid := (p_change_set ->> 'proposal_id')::uuid;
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
    if undone is not null or p_change_set ->> 'basis' in ('recompute', 'proposal') then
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

    if proposal is not null and not exists (
        select 1 from public.change_proposals
        where id = proposal and project_id = p_project_id and status = 'pending'
    ) then
        return public.runtime_conflict('INVALID_TRANSITION', '{"reason": "proposal_not_pending"}');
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
            id, project_id, actor, basis, request_message_id, request_quote, versions, changes, undo_of,
            proposal_id
        ) values (
            change_id, p_project_id, p_change_set ->> 'actor', p_change_set ->> 'basis',
            p_change_set ->> 'request_message_id', p_change_set ->> 'request_quote',
            p_change_set -> 'versions',
            p_change_set -> 'changes', undone, proposal
        ) returning * into change_row;
        update public.change_proposals set status = 'accepted', decided_at = now()
        where id = proposal;
    exception when sqlstate 'P0C01' then
        return sqlerrm::jsonb;
    end;
    return jsonb_build_object('status', 'created', 'change_set', to_jsonb(change_row), 'rows', saved);
end;
$$;

-- Ngưỡng đề xuất: người dùng chọn 2026-12-26, không có nguồn tiêu chuẩn.
alter table tham_so_thiet_ke drop constraint tham_so_thiet_ke_nhom_check;
alter table tham_so_thiet_ke add constraint tham_so_thiet_ke_nhom_check check (nhom in (
  'sut_ap', 'ngan_mach', 'phan_mach', 'tuyen_day', 'du_phong', 'vi_tri_tu', 'lap_day', 'vong_lap', 'bo_tri', 'de_xuat'));
insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, don_vi, mo_ta, so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('DE_XUAT_TI_SO_VONG_TUYEN', 'de_xuat', 1.5, 'lần',
   'Chiều dài tuyến chia đường vuông góc ngắn nhất; trên mức này coi là đi vòng', null, 'Cần xác minh',
   'Giả định MVP: 1,5 lần (người dùng chọn 2026-12-26, không có nguồn tiêu chuẩn)'),
  ('DE_XUAT_SUT_AP_CANH_BAO_PCT', 'de_xuat', 90, '%',
   'Phần trăm của giới hạn sụt áp từ đó coi là gần giới hạn', null, 'Cần xác minh',
   'Giả định MVP: 90 % (người dùng chọn 2026-12-26, không có nguồn tiêu chuẩn)'),
  ('DE_XUAT_BAN_KINH_DOI_M', 'de_xuat', 1.5, 'm',
   'Khoảng dời thiết bị tối đa khi tìm vị trí mới', null, 'Cần xác minh',
   'Giả định MVP: 1,5 m (người dùng chọn 2026-12-26, không có nguồn tiêu chuẩn)'),
  ('DE_XUAT_LOI_ICH_DAY_M', 'de_xuat', 2, 'm',
   'Mức giảm chiều dài dây tối thiểu để đáng đề xuất', null, 'Cần xác minh',
   'Giả định MVP: 2 m (người dùng chọn 2026-12-26, không có nguồn tiêu chuẩn)'),
  ('DE_XUAT_LOI_ICH_SUT_AP_PCT', 'de_xuat', 0.3, '%',
   'Mức giảm sụt áp tối thiểu (điểm phần trăm) để đáng đề xuất', null, 'Cần xác minh',
   'Giả định MVP: 0,3 điểm phần trăm (người dùng chọn 2026-12-26, không có nguồn tiêu chuẩn)')
on conflict (ma_tham_so) do nothing;
