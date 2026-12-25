-- M29: lưu DXF gốc và phần kỹ sư đã xác nhận cùng project dựng từ mặt bằng DXF
-- (docs/dxf-import-plan.md §4). Chỉ mở rộng danh sách file_kind.
alter table public.project_files drop constraint if exists project_files_file_kind_check;
alter table public.project_files add constraint project_files_file_kind_check check (
    file_kind in (
        'architecture', 'electrical',
        'layer_devices', 'layer_panels', 'layer_routing', 'working_model', 'export_ifc',
        'sld_svg', 'cable_schedule_csv', 'boq_csv', 'playbook_snapshot',
        'source_dxf', 'dxf_confirmation'
    )
);
