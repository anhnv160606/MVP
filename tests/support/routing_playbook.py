"""Dòng playbook Phase 3 (đi tuyến) giả cho test không mạng (F023).

Chỉ là **giá trị thử nghiệm** (không phải số liệu kỹ thuật đã duyệt). Cấu trúc dòng giống bảng
Supabase (``tham_so_thiet_ke``, ``quy_tac_tuyen_day``) để ``build_snapshot`` đọc được.
"""

from __future__ import annotations

from tests.support.playbook_fixture import _meta

TEST_ROUTING_PARAMETERS = {
    "KHOANG_HO_TRAN_M": 0.1,
    "CACH_DAY_SAN_M": 0.15,
    "BUOC_LUOI_TUYEN_M": 0.3,
    "CACH_TUONG_M": 0.1,
    "KHOANG_CACH_VAT_CAN_M": 0.05,
    "DU_PHONG_DAU_TU_M": 0.5,
    "DU_PHONG_DAU_THIET_BI_M": 0.3,
    "DU_PHONG_CHIEU_DAI_PCT": 5.0,
    "SO_MACH_TOI_THIEU_DUNG_MANG": 4,
}
# Ngưỡng đề xuất (M42); trên Supabase nằm cùng bảng ``tham_so_thiet_ke``.
TEST_PROPOSAL_PARAMETERS = {
    "DE_XUAT_TI_SO_VONG_TUYEN": 1.5,
    "DE_XUAT_SUT_AP_CANH_BAO_PCT": 90.0,
    "DE_XUAT_BAN_KINH_DOI_M": 1.5,
    "DE_XUAT_LOI_ICH_DAY_M": 2.0,
    "DE_XUAT_LOI_ICH_SUT_AP_PCT": 0.3,
}
TEST_ZONES = {
    "ceiling": 1.0,
    "wall_chase": 1.5,
    "wall_horizontal": 2.0,
    "floor_screed": 3.0,
    "shaft": 1.2,
    "panel_entry": 1.0,
    "device_entry": 1.0,
}


def add_routing_playbook(client) -> None:  # noqa: ANN001
    """Bổ sung tham số đi tuyến và ``quy_tac_tuyen_day`` vào ``FakeSupabase`` playbook."""
    client.tables["tham_so_thiet_ke"] = [
        *client.tables["tham_so_thiet_ke"],
        *(
            {
                "ma_tham_so": code,
                "nhom": "tuyen_day",
                "gia_tri_so": value,
                "gia_tri_text": None,
                "don_vi": None,
                "mo_ta": f"{code} (giá trị test)",
                "so_hieu_van_ban": None,
                **_meta(),
            }
            for code, value in {**TEST_ROUTING_PARAMETERS, **TEST_PROPOSAL_PARAMETERS}.items()
        ),
    ]
    client.tables["quy_tac_tuyen_day"] = [
        {
            "vung": zone,
            "cho_phep": True,
            "he_so_chi_phi": cost,
            "nhiet_do_moi_truong_c": None,
            "ghi_chu": None,
            **_meta(),
        }
        for zone, cost in TEST_ZONES.items()
    ]
