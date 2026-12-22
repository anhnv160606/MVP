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


# Nhóm mạch dùng chung (gom nhiều điểm); nhóm khác là mạch riêng (máy, điều hòa, bình nóng lạnh…).
SHARED_KINDS = {
    "Chiếu sáng": "lighting",
    "Điều khiển": "lighting",
    "Ổ cắm chung": "socket",
    "Ổ cắm bếp": "socket",
}
# M20/M05: ngưỡng chia tủ và công suất ổ cắm (giá trị test, cùng số với migration
# 20261220000000_panel_tree_params.sql và 20261221000000_outlet_power_params.sql).
TREE_PARAMETERS = {
    "TU_DON_SO_TANG_TOI_DA": 2,
    "TU_DON_SO_MACH_TOI_DA": 18,
    "TU_TANG_SO_MACH_TOI_THIEU": 4,
    "CONG_SUAT_O_CAM_DON_W": 144,
    "CONG_SUAT_O_CAM_DOI_W": 300,
}


def add_full_panel_playbook(client) -> None:  # noqa: ANN001
    """Playbook Phase 2 đủ cho mọi nhóm mạch của ``one_run_tables`` (M05 e2e trên nhà mẫu).

    Quy tắc phân mạch cho mọi ``nhom_mach`` của ``lop_dau_cuoi``: nhóm chung theo ``SHARED_KINDS``,
    còn lại là mạch riêng tối đa 2 điểm (dàn lạnh + dàn nóng chung một mạch).
    """
    add_panel_playbook(client)
    groups = sorted({r["nhom_mach"] for r in client.tables["lop_dau_cuoi"] if r.get("nhom_mach")})
    rules = []
    for group in groups:
        kind = SHARED_KINDS.get(group, "dedicated")
        mix = {"Chiếu sáng": ["Điều khiển"], "Điều khiển": ["Chiếu sáng"]}.get(group, [])
        rule = _rule(group, kind, mix)
        if kind == "dedicated":
            rule.update(mach_rieng=True, so_diem_toi_da=2, cong_suat_toi_da_w=7000)
        rules.append(rule)
    client.tables["quy_tac_phan_mach"] = rules
    known = {r["ma_tham_so"] for r in client.tables["tham_so_thiet_ke"]}
    client.tables["tham_so_thiet_ke"] += [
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
        for code, value in TREE_PARAMETERS.items()
        if code not in known
    ]
