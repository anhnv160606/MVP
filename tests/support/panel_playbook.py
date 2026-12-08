"""Dòng playbook Phase 2 giả cho test không mạng (F017).

Chỉ là **giá trị thử nghiệm** (không phải số liệu kỹ thuật đã duyệt). Cấu trúc dòng giống bảng
Supabase (``quy_tac_phan_mach``, ``kich_thuoc_tu_du_kien``, ``tham_so_thiet_ke``) để
``database.playbook_store.build_snapshot`` đọc được.
"""

from __future__ import annotations

from tests.support.playbook_fixture import _meta

TEST_PARAMETERS = {
    "HE_SO_DONG_THOI_TU_TONG": 0.8,
    "HE_SO_DONG_THOI_TU_TANG": 0.9,
    "SO_MACH_DU_PHONG_MOI_TU": 1,
    "SO_MACH_TOI_DA_MOI_RCCB": 6,
    "CAO_DO_DAY_TU_M": 1.5,
    "BUOC_QUET_VI_TRI_TU_M": 0.2,
    "LOP_TRAT_TOI_THIEU_M": 0.02,
}


def _rule(group: str, kind: str, mixable: list[str]) -> dict:
    return {
        "nhom_mach": group,
        "loai_mach": kind,
        "mach_rieng": False,
        "so_diem_toi_da": 10,
        "cong_suat_toi_da_w": 2000,
        "he_so_nhu_cau": 1.0,
        "he_so_cong_suat_mac_dinh": 0.9,
        "tiet_dien_pha_toi_thieu_mm2": 1.5,
        "in_toi_thieu_a": None,
        "duong_cong_mac_dinh": "C",
        "duong_cong_cho_phep": ["B", "C"],
        "gioi_han_sut_ap_pct": None,
        "cho_phep_tron_nhom": mixable,
        "so_hieu_van_ban": None,
        **_meta(),
    }


def add_panel_playbook(client) -> None:  # noqa: ANN001
    """Bổ sung bảng Phase 2 vào ``FakeSupabase`` đã nạp ``fake_playbook_client``."""
    client.tables["quy_tac_phan_mach"] = [
        _rule("Chiếu sáng", "lighting", ["Điều khiển"]),
        _rule("Điều khiển", "lighting", ["Chiếu sáng"]),
        _rule("Ổ cắm chung", "socket", []),
    ]
    client.tables["kich_thuoc_tu_du_kien"] = [
        {
            "vai_tro_tu": role,
            "so_pha": phases,
            "kieu_lap_dat": mounting,
            "rong_m": 0.4,
            "cao_m": 0.5,
            "sau_m": 0.1,
            **_meta(),
        }
        for role in ("main", "storey", "sub")
        for phases in (1, 3)
        for mounting in ("recessed", "surface")
    ]
    client.tables["tham_so_thiet_ke"] = [
        *client.tables["tham_so_thiet_ke"],
        *(
            {
                "ma_tham_so": code,
                "nhom": "phan_mach",
                "gia_tri_so": value,
                "gia_tri_text": None,
                "don_vi": None,
                "mo_ta": f"{code} (giá trị test)",
                "so_hieu_van_ban": None,
                **_meta(),
            }
            for code, value in TEST_PARAMETERS.items()
        ),
        {
            "ma_tham_so": "TU_TONG_KIEM_TU_TANG",
            "nhom": "phan_mach",
            "gia_tri_so": None,
            "gia_tri_text": "true",
            "don_vi": None,
            "mo_ta": "Tủ tổng kiêm tủ tầng (giá trị test)",
            "so_hieu_van_ban": None,
            **_meta(),
        },
    ]
