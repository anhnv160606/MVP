-- Xóa bảng phương án cũ của Phase 1/2 (docs/architecture.md §17.2: gộp vào design_revisions /
-- design_contexts). Từ F010/F017/F032 không còn code nào đọc hay ghi các bảng và RPC dưới đây;
-- phương án thiết bị/tủ điện lưu ở design_revisions, context ở design_contexts.
-- Dữ liệu trong các bảng này (nếu còn) bị xóa theo; không có bảng mới nào tham chiếu tới chúng.

-- RPC cũ (không có caller trong backend). Xóa trước bảng vì có khai báo %ROWTYPE của bảng.
drop function if exists public.panel_set_render(uuid, uuid, bigint, text, text, jsonb);
drop function if exists public.panel_save_revision(uuid, jsonb, bigint);
drop function if exists public.panel_load_context(uuid, text);
drop function if exists public.panel_register_context(uuid, jsonb);
drop function if exists public.panel_assert_source(uuid, jsonb);

-- Bảng con trước bảng cha (phien_ban_phuong_an_tu_dien → panel_design_contexts qua FK).
-- Trigger guard_placement_revision bị xóa cùng bảng phien_ban_phuong_an_bo_tri.
drop table if exists public.phien_ban_phuong_an_tu_dien;
drop table if exists public.panel_design_contexts;
drop table if exists public.phien_ban_phuong_an_bo_tri;

-- Hàm chỉ dùng cho constraint/trigger của các bảng vừa xóa.
drop function if exists public.panel_sld_has_content(jsonb);
drop function if exists public.guard_placement_revision();
