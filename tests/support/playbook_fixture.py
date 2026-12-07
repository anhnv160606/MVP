"""Playbook giả cho test không mạng (F009–F011).

Dữ liệu là **giá trị thử nghiệm** (không phải số liệu kỹ thuật đã duyệt); cấu trúc dòng giống bảng
Supabase sau migration F006/F010 để ``database.playbook_store.build_snapshot`` đọc được.
"""

from __future__ import annotations

import copy

from database.playbook_store import SNAPSHOT_TABLES
from tests.fakes.fake_supabase import FakeSupabase
from tests.support.survey_seed import SURVEY_TABLES, migration_rows

CXM = "Cần xác minh"
NOTE = "Giả định MVP: dữ liệu test"


def _meta(status: str = CXM) -> dict:
    return {"tinh_trang_kiem_chung": status, "ghi_chu_gia_dinh": NOTE if status == CXM else None}


def playbook_tables() -> dict[str, list[dict]]:
    tables: dict[str, list[dict]] = {name: [] for name in SNAPSHOT_TABLES}
    tables["nguon_cap"] = [
        {
            "ma_nguon": f"N-{phases}P-{earthing}",
            "ten": f"Nguồn {phases} pha {earthing}",
            "so_pha": phases,
            "dien_ap_pha_v": 230,
            "dien_ap_day_v": 230 if phases == 1 else 400,
            "tan_so_hz": 50,
            "he_thong_noi_dat": earthing,
            "ik3_diem_dau_noi_ka": 6,
            **_meta(),
        }
        for phases in (1, 3)
        for earthing in ("TT", "TN-C-S")
    ]
    tables["lop_phu_tai"] = [
        {
            "ma_lop_phu_tai": key,
            "ten_lop_phu_tai": name,
            "nhom_phu_tai": group,
            "cong_suat_min_w": low,
            "cong_suat_max_w": high,
            "he_so_nhu_cau": None,
            "he_so_cong_suat": pf,
            "so_pha": phases,
            "nguon_quy_tac": "test",
            **_meta(),
        }
        for key, name, group, low, high, pf, phases in (
            ("TẢI-001", "Chiếu sáng chung", "Chiếu sáng", 8, 14, 0.9, 1),
            ("TẢI-002", "Ổ cắm phòng khách", "Ổ cắm chung", 100, 300, 0.9, 1),
            ("TẢI-006", "Điều hòa phòng", "Điều hòa không khí", 700, 2500, 0.85, 1),
            ("TẢI-021", "Hệ thống điện mặt trời", "Nguồn phát tại chỗ", None, None, None, None),
        )
    ]
    tables["lop_dau_cuoi"] = [
        {
            "ma_lop_dau_cuoi": key,
            "ten_lop_dau_cuoi": name,
            "lop_phu_tai_ma": load,
            "kieu_cap_dien": "Một pha hai dây",
            "he_so_cong_suat_tam": None,
            "nhom_mach": group,
            "kieu_diem_ket_noi": point,
            "khong_gian_ap_dung": None,
            "gioi_han_sut_ap_pct": None,
            "ghi_chu": "",
            **_meta(),
        }
        for key, name, load, group, point in (
            ("ĐIỂM-001", "Đèn", "TẢI-001", "Chiếu sáng", "Điểm cấp nguồn đèn"),
            ("ĐIỂM-002", "Công tắc", "TẢI-001", "Điều khiển", "Công tắc"),
            ("ĐIỂM-003", "Ổ cắm", "TẢI-002", "Ổ cắm chung", "Ổ cắm"),
            ("ĐIỂM-006", "Điều hòa", "TẢI-006", "Điều hòa", "Đấu cố định"),
        )
    ]
    tables["quy_tac_doi_tuong"] = [
        {
            "ma_quy_tac": "NHẬN-016",
            "ten_quy_tac": "hộp kỹ thuật",
            "truong_ifc_doi_chieu": "IfcSpace",
            "tu_khoa_nhan_dien": ["hộp kỹ thuật", "shaft"],
            "phuong_thuc_khop": "ci",
            "lop_dau_cuoi_ma": None,
            "khong_gian_thuong_gap": "Hộp kỹ thuật",
            "dieu_kien_bo_sung": "",
            "xu_ly_canh_bao": "",
            **_meta(),
        }
    ]
    tables["tham_so_thiet_ke"] = [
        {
            "ma_tham_so": "SUT_AP_MAX_KHAC_PCT",
            "nhom": "sut_ap",
            "gia_tri_so": 5,
            "gia_tri_text": None,
            "don_vi": "%",
            "mo_ta": "test",
            "so_hieu_van_ban": None,
            **_meta(),
        }
    ]
    if "quy_tac_cao_do_lap_dat" in tables:
        tables["quy_tac_cao_do_lap_dat"] = mounting_rules()
    return tables


def mounting_rules() -> list[dict]:
    """Quy tắc cao độ lắp đặt theo loại thiết bị (bảng ``quy_tac_cao_do_lap_dat``, F010)."""
    rows = []
    for key, device, terminal, mount, height, dims in (
        ("CDL-OUTLET", "outlet", None, "tuong", 0.4, (0.086, 0.086, 0.04)),
        ("CDL-SWITCH", "switch", None, "tuong", 1.25, (0.086, 0.086, 0.04)),
        ("CDL-LIGHT", "light", None, "tran", None, (0.3, 0.3, 0.08)),
        ("CDL-JBOX", "junction_box", None, "tran", None, (0.1, 0.1, 0.06)),
        ("CDL-APPLIANCE", "appliance", None, "tuong", 1.5, (0.4, 0.3, 0.2)),
        ("CDL-ISOLATOR", "isolator", None, "tuong", 1.4, (0.1, 0.1, 0.06)),
        ("CDL-AC", "appliance", "ĐIỂM-006", "tuong", 2.2, (0.8, 0.3, 0.2)),
    ):
        rows.append(
            {
                "ma_quy_tac": key,
                "loai_thiet_bi": device,
                "ma_lop_dau_cuoi": terminal,
                "loai_khong_gian": None,
                "vi_tri_lap": mount,
                "cao_do_lap_dat_m": height,
                "dung_sai_m": 0.05,
                "rong_m": dims[0],
                "cao_m": dims[1],
                "sau_m": dims[2],
                **_meta(),
            }
        )
    return rows


# Lớp phụ tải mà lựa chọn phiếu khảo sát tham chiếu (giá trị thử nghiệm, 1 pha).
SURVEY_LOAD_CLASSES = (
    ("TẢI-004", "Ổ cắm bếp nhỏ", "Ổ cắm khu bếp", 300, 1000, 0.9),
    ("TẢI-007", "Bình nước nóng", "Gia nhiệt", 1500, 3500, 1.0),
    ("TẢI-008", "Bếp từ", "Gia nhiệt", 2000, 7400, 0.95),
    ("TẢI-009", "Lò nướng", "Gia nhiệt", 1500, 3500, 1.0),
    ("TẢI-010", "Máy giặt", "Động cơ gia dụng", 400, 2200, 0.8),
    ("TẢI-011", "Máy sấy quần áo", "Gia nhiệt", 1200, 3000, 1.0),
    ("TẢI-012", "Máy bơm nước", "Động cơ", 250, 1500, 0.8),
    ("TẢI-013", "Máy hút mùi", "Động cơ gia dụng", 100, 350, 0.8),
    ("TẢI-014", "Tủ lạnh", "Thiết bị gia dụng", 80, 400, 0.8),
    ("TẢI-016", "Camera và ghi hình", "An ninh", 15, 200, 0.9),
    ("TẢI-017", "Quạt thông gió", "Động cơ gia dụng", 20, 120, 0.8),
    ("TẢI-019", "Thang máy gia đình", "Động cơ", 1500, 7500, 0.8),
    ("TẢI-020", "Bộ sạc xe điện", "Sạc xe điện", 1500, 11000, 0.95),
)


def survey_tables() -> dict[str, list[dict]]:
    """Bảng phiếu khảo sát lấy thẳng từ migration + lớp phụ tải mà lựa chọn tham chiếu."""
    rows = migration_rows()
    tables = {name: [dict(r) for r in rows[name]] for name in SURVEY_TABLES}
    tables["lop_phu_tai"] = [dict(r) for r in rows["lop_phu_tai"]] + [
        {
            "ma_lop_phu_tai": key,
            "ten_lop_phu_tai": name,
            "nhom_phu_tai": group,
            "cong_suat_min_w": low,
            "cong_suat_max_w": high,
            "he_so_nhu_cau": None,
            "he_so_cong_suat": pf,
            "so_pha": 1,
            "nguon_quy_tac": "test",
            **_meta(),
        }
        for key, name, group, low, high, pf in SURVEY_LOAD_CLASSES
    ]
    return tables


def fake_playbook_client(
    client: FakeSupabase | None = None, *, survey: bool = False
) -> FakeSupabase:
    """FakeSupabase đã nạp playbook giả (bảng tính toán); ``survey=True``: thêm phiếu khảo sát."""
    client = client or FakeSupabase()
    tables = playbook_tables()
    if survey:
        extra = survey_tables()
        tables["lop_phu_tai"] = tables["lop_phu_tai"] + extra.pop("lop_phu_tai")
        tables.update(extra)
    for name, rows in tables.items():
        client.tables[name] = copy.deepcopy(rows)
    return client
