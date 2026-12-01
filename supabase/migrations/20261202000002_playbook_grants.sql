-- =====================================================================
-- F007 — Quyền đọc playbook cho backend (docs/architecture.md §14.2.1)
--
-- Project không bật cấp quyền mặc định cho bảng do migration tạo, nên `service_role` (backend,
-- PlaybookRepository) không đọc được bảng playbook nào. Quy ước: playbook chỉ ghi qua migration →
-- thu hồi mọi quyền, cấp lại đúng `select` cho `service_role` (backend) và `authenticated`
-- (khớp policy RLS "doc_playbook"). `anon` không có quyền.
-- =====================================================================

do $$
declare
  ten_bang text;
begin
  foreach ten_bang in array array[
    -- lớp tham khảo
    'huong_dan', 'tu_dien_du_lieu', 'nguon_tieu_chuan', 'quy_tac_thiet_ke', 'kiem_tra_day_cap',
    'cau_hinh_di_day', 'may_bien_ap',
    -- lớp tính toán
    'cau_hinh_cong_trinh', 'lop_phu_tai', 'lop_dau_cuoi', 'quy_tac_doi_tuong', 'quy_tac_phong',
    'tu_phan_phoi', 'thiet_bi_dong_cat', 'danh_muc_day_cap', 'dau_noi_dien', 'nguon_cap',
    'tham_so_thiet_ke', 'quy_tac_phan_mach', 'quy_tac_bao_ve_dong_ro', 'quy_tac_vi_tri_tu',
    'kich_thuoc_tu_du_kien', 'quy_tac_tuyen_day', 'phuong_phap_lap_dat', 'kha_nang_mang_dong_cap',
    'he_so_hieu_chinh_nhiet_do', 'he_so_nhom_mach', 'ong_luon_day', 'mang_cap', 'phu_kien_tuyen']
  loop
    execute format('revoke all on public.%I from public, anon, authenticated, service_role', ten_bang);
    execute format('grant select on public.%I to service_role, authenticated', ten_bang);
  end loop;
end $$;
