-- =====================================================================
-- F041 — Đèn mang kết quả tính toán chiếu sáng (docs/architecture.md §10.5)
--
-- den_chieu_sang.ma_lop_dau_cuoi: lớp đầu cuối của đèn catalog. Đèn đặt ở Phase 1 lấy lớp đầu cuối
-- này, lớp phụ tải của nó (lop_dau_cuoi.lop_phu_tai_ma) và công suất cong_suat_w của đèn, để Phase 2
-- tính tải và xếp đèn vào nhóm mạch (lop_dau_cuoi.nhom_mach). Null → đèn không có lớp tải
-- (brief báo PLAYBOOK_MISSING_DATA). Chỉ thêm cột, không đổi số liệu đã có.
-- =====================================================================

alter table den_chieu_sang
  add column ma_lop_dau_cuoi text references lop_dau_cuoi(ma_lop_dau_cuoi);
comment on column den_chieu_sang.ma_lop_dau_cuoi is
  'Lớp đầu cuối của đèn (nhóm mạch, lớp phụ tải); null = chưa nối, đèn không có lớp tải';

-- Đèn trần catalog F038 → ĐIỂM-001 "Điểm đèn trần" (nhóm mạch Chiếu sáng, TẢI-001).
update den_chieu_sang
set ma_lop_dau_cuoi = 'ĐIỂM-001'
where ma_den in ('DEN-DL-9W', 'DEN-DL-12W', 'DEN-OP-18W')
  and exists (select 1 from lop_dau_cuoi where ma_lop_dau_cuoi = 'ĐIỂM-001');
