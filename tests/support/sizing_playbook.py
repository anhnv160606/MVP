"""Dòng playbook Phase 3 (sizing) giả cho test không mạng (F027).

Chỉ là **giá trị thử nghiệm** (không phải số liệu kỹ thuật đã duyệt). Cấu trúc dòng giống bảng
Supabase (``tham_so_thiet_ke``, ``phuong_phap_lap_dat``, ``kha_nang_mang_dong_cap``, các bảng hệ số và
catalog) để ``database.playbook_store.build_snapshot`` đọc được. Gọi sau ``add_routing_playbook``.
"""

from __future__ import annotations

from tests.support.playbook_fixture import _meta
from tests.unit.engines.sizing_fixture import PARAMETERS

ZONES = [
    "ceiling",
    "wall_chase",
    "wall_horizontal",
    "floor_screed",
    "shaft",
    "panel_entry",
    "device_entry",
]
INSTALLS = [
    "embedded_wall",
    "embedded_ceiling",
    "embedded_floor",
    "surface",
    "in_shaft",
    "above_ceiling",
]
SECTIONS = {1.5: 17.5, 2.5: 24, 4: 32, 6: 41, 10: 57, 16: 76, 25: 101}
EXTRA_PARAMETERS = {"DIEN_TRO_NOI_DAT_RA_OHM": 30.0}


def _parameter(code: str, value: float) -> dict:
    return {
        "ma_tham_so": code,
        "nhom": "sizing",
        "gia_tri_so": value,
        "gia_tri_text": None,
        "don_vi": None,
        "mo_ta": f"{code} (giá trị test)",
        "so_hieu_van_ban": None,
        **_meta(),
    }


def _device(kind: str, poles: int, in_a: float, **extra) -> dict:  # noqa: ANN003
    return {
        "ma_thiet_bi": f"{kind.upper()}-{poles}P-{in_a:g}A",
        "ten_hien_thi": f"{kind.upper()} {poles}P {in_a:g}A",
        "loai": kind,
        "dong_dinh_muc_a": in_a,
        "so_cuc": poles,
        "duong_cong": extra.get("curve"),
        "kha_nang_cat_ka": 10,
        "i2_a": None,
        "dong_ro_ma": extra.get("idn"),
        "loai_rcd": extra.get("rcd_type"),
        "so_mo_dun": poles,
        "i2t_cho_qua_a2s": None,
        **_meta(),
    }


def add_sizing_playbook(client) -> None:  # noqa: ANN001
    """Bổ sung tham số + bảng hệ số + catalog sizing vào ``FakeSupabase`` playbook."""
    existing = {r["ma_tham_so"] for r in client.tables["tham_so_thiet_ke"]}
    values = {**PARAMETERS, **EXTRA_PARAMETERS}
    client.tables["tham_so_thiet_ke"] = [
        *client.tables["tham_so_thiet_ke"],
        *(_parameter(code, v) for code, v in values.items() if code not in existing),
    ]
    for row in client.tables["quy_tac_tuyen_day"]:
        row["nhiet_do_moi_truong_c"] = 30
    client.tables["phuong_phap_lap_dat"] = [
        {
            "ma_phuong_phap": "B1",
            "vung_ap_dung": ZONES,
            "kieu_ong_mang": ["conduit", "tray", "trunking", "none"],
            "kieu_lap": INSTALLS,
            **_meta(),
        }
    ]
    client.tables["kha_nang_mang_dong_cap"] = [
        {
            "vat_lieu": "Cu",
            "cach_dien": "PVC",
            "so_loi_mang_tai": cores,
            "ma_phuong_phap": "B1",
            "tiet_dien_mm2": s,
            "iz_a": iz if cores == 2 else round(iz * 0.88, 1),
            **_meta(),
        }
        for cores in (2, 3)
        for s, iz in SECTIONS.items()
    ]
    client.tables["he_so_hieu_chinh_nhiet_do"] = [
        {"cach_dien": "PVC", "moi_truong": "khong_khi", "nhiet_do_c": t, "he_so": k, **_meta()}
        for t, k in ((30, 1.0), (35, 0.94), (40, 0.87))
    ]
    client.tables["he_so_nhom_mach"] = [
        {
            "kieu_bo_tri": "bo_chung_ong",
            "so_mach": n,
            "he_so": k,
            "ma_phuong_phap": ["B1"],
            **_meta(),
        }
        for n, k in ((1, 1.0), (2, 0.8), (3, 0.7), (4, 0.65), (6, 0.57), (9, 0.5), (12, 0.45))
    ]
    client.tables["danh_muc_day_cap"] = [
        {
            "ma_cap": f"CU-PVC-1C-{s:g}".replace(".", "_"),
            "ten_hien_thi": f"Cu/PVC 1×{s:g} mm²",
            "vat_lieu": "Cu",
            "cach_dien": "PVC",
            "so_loi": 1,
            "tiet_dien_pha_mm2": s,
            "tiet_dien_trung_tinh_mm2": None,
            "tiet_dien_pe_mm2": None,
            "duong_kinh_ngoai_mm": 3.0 + s / 4,
            "r20_ohm_km": round(18.1 / s, 4),
            "x_ohm_km": None,
            "nhiet_do_lam_viec_max_c": 70,
            "he_so_k": 115,
            "dien_ap_danh_dinh": "450/750 V",
            "ghi_chu": None,
            **_meta(),
        }
        for s in SECTIONS
    ]
    client.tables["thiet_bi_dong_cat"] = [
        *(_device("mcb", p, i, curve="C") for p in (1, 2) for i in (6, 10, 16, 20, 25, 32, 40, 63)),
        *(_device("rccb", 2, i, idn=30, rcd_type="A") for i in (25, 40, 63)),
        *(_device("rcbo", 2, i, curve="C", idn=30, rcd_type="A") for i in (16, 20)),
    ]
    client.tables["tu_phan_phoi"] = [
        {
            "ma_tu": f"TU-{ph}P-{m}M-{mount[:3].upper()}",
            "ten_hien_thi": f"Tủ {m} mô đun {mount}",
            "vai_tro": ["main", "storey", "sub"],
            "so_pha": ph,
            "so_mo_dun": m,
            "dong_thanh_cai_a": 100,
            "kieu_lap_dat": mount,
            "rong_mm": 18 * m + 60,
            "cao_mm": 300,
            "sau_mm": 90,
            "cap_bao_ve_ip": "IP40",
            "ghi_chu": None,
            **_meta(),
        }
        for ph in (1, 3)
        for m in (6, 8, 12, 18, 24)
        for mount in ("surface", "recessed")
    ]
    client.tables["ong_luon_day"] = [
        {
            "ma_ong": f"ONG-D{d}",
            "loai": "PVC cứng",
            "duong_kinh_ngoai_mm": d,
            "duong_kinh_trong_mm": inner,
            "kieu_lap": INSTALLS,
            "ban_kinh_uon_min_mm": None,
            **_meta(),
        }
        for d, inner in ((16, 12), (20, 16), (25, 21), (32, 27), (40, 34))
    ]
    client.tables["mang_cap"] = [
        {
            "ma_mang": f"MANG-{kind}-{w}x{h}",
            "loai": kind,
            "rong_mm": w,
            "cao_mm": h,
            "dien_tich_huu_ich_mm2": w * h * 0.8,
            "vat_lieu": "thép",
            "kieu_lap": INSTALLS,
            **_meta(),
        }
        for kind in ("tray", "trunking")
        for w, h in ((50, 50), (100, 50), (200, 50))
    ]
