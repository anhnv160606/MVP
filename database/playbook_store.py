"""``PlaybookRepository``: snapshot playbook có phiên bản (docs/architecture.md §14.2, §14.7).

- ``snapshot(project_id)``: đọc mọi bảng lớp tính toán (phân trang 500, sắp xếp theo khóa chính),
  trộn thiết bị tùy chỉnh của project (``project_custom_devices``, tiền tố ``CUSTOM-``), tính
  ``playbook_revision = canonical_hash(nội dung)`` và lưu ``playbook-snapshots/{revision}.json``
  (``upsert=false``; object đã có → dùng bản đã lưu). Cùng dữ liệu → cùng revision, bất kể thứ tự dòng.
- ``load(revision)``: đọc snapshot đã ghim (LRU trong process), kiểm tra lại hash.

Playbook chỉ ghi qua migration; repository chỉ đọc. Không có giá trị kỹ thuật nào trong file này.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from pydantic import JsonValue

from contracts.common import Dimensions, canonical_hash
from contracts.playbook import (
    ApplianceRule,
    CatalogCategory,
    CatalogItem,
    CeilingLuminaireRule,
    CircuitRule,
    DesignParameter,
    FurnitureRule,
    LightingStandard,
    LoadClass,
    Luminaire,
    MountingHeightRule,
    ObjectRule,
    OutletRoomRule,
    OutletRule,
    PanelEnvelope,
    PanelLocationRule,
    PlaybookSnapshot,
    PrefillRule,
    RcdRule,
    RoomRule,
    SupplyProfile,
    SupplyRule,
    SurveyItem,
    SurveyOption,
    SurveyQuestion,
    SurveyShowIf,
    SwitchRoomRule,
    SwitchType,
    TerminalClass,
    UtilizationFactor,
)
from database.artifact_store import is_duplicate_error

log = logging.getLogger(__name__)

SNAPSHOT_BUCKET = "playbook-snapshots"
PAGE_SIZE = 500
# Số thread đọc bảng playbook cùng lúc khi client an toàn luồng (38 bảng, mỗi lần hỏi ~0,3 s).
PARALLEL_READS = 16
CUSTOM_PREFIX = "CUSTOM-"
STATUS = "tinh_trang_kiem_chung"
NOTE = "ghi_chu_gia_dinh"

# Bảng lớp tính toán đọc vào snapshot → cột khóa (thứ tự sắp xếp tất định).
SNAPSHOT_TABLES: dict[str, tuple[str, ...]] = {
    "nguon_cap": ("ma_nguon",),
    "tham_so_thiet_ke": ("ma_tham_so",),
    "lop_phu_tai": ("ma_lop_phu_tai",),
    "lop_dau_cuoi": ("ma_lop_dau_cuoi",),
    "quy_tac_doi_tuong": ("ma_quy_tac",),
    "quy_tac_phong": ("loai_khong_gian",),
    "quy_tac_phan_mach": ("nhom_mach",),
    "quy_tac_bao_ve_dong_ro": ("ma_quy_tac",),
    "quy_tac_vi_tri_tu": ("ma_quy_tac",),
    "kich_thuoc_tu_du_kien": ("vai_tro_tu", "so_pha", "kieu_lap_dat"),
    "phuong_phap_lap_dat": ("ma_phuong_phap",),
    "kha_nang_mang_dong_cap": (
        "vat_lieu",
        "cach_dien",
        "so_loi_mang_tai",
        "ma_phuong_phap",
        "tiet_dien_mm2",
    ),
    "he_so_hieu_chinh_nhiet_do": ("cach_dien", "moi_truong", "nhiet_do_c"),
    "he_so_nhom_mach": ("kieu_bo_tri", "so_mach"),
    "quy_tac_tuyen_day": ("vung",),
    "danh_muc_day_cap": ("ma_cap",),
    "thiet_bi_dong_cat": ("ma_thiet_bi",),
    "tu_phan_phoi": ("ma_tu",),
    "ong_luon_day": ("ma_ong",),
    "mang_cap": ("ma_mang",),
    "phu_kien_tuyen": ("ma_phu_kien",),
    "dau_noi_dien": ("ten_dau_noi",),
    "quy_tac_cao_do_lap_dat": ("ma_quy_tac",),
    # Phiếu khảo sát (§9.4)
    "muc_khao_sat": ("ma_muc",),
    "cau_hoi_khao_sat": ("ma_cau_hoi",),
    "lua_chon_khao_sat": ("ma_cau_hoi", "gia_tri"),
    "quy_tac_dien_san": ("ma_quy_tac",),
    # Tính toán chiếu sáng (F038)
    "tieu_chuan_chieu_sang": ("ma_tieu_chuan",),
    "den_chieu_sang": ("ma_den",),
    "he_so_su_dung_den": ("kieu_phan_bo", "chi_so_phong"),
    # Ổ cắm theo nội thất (F045)
    "nhan_dien_noi_that": ("ma_quy_tac",),
    "quy_tac_o_cam_phong": ("ma_quy_tac",),
    "quy_tac_o_cam": ("ma_quy_tac",),
    # Điều hòa, bình nóng lạnh, quạt hút (F051)
    "quy_tac_dat_thiet_bi": ("ma_quy_tac",),
    # Bốn engine một lượt chạy (M13–M15)
    "thiet_bi_cap_dien": ("ma_quy_tac",),
    "den_theo_loai_tran": ("loai_tran",),
    "loai_cong_tac": ("ma_loai",),
    "quy_tac_cong_tac_phong": ("ma_quy_tac",),
}
# Trường snapshot thêm sau: rỗng thì không tính vào revision (snapshot cũ đã ghim giữ nguyên hash).
OPTIONAL_SNAPSHOT_FIELDS = (
    "survey_items",
    "survey_questions",
    "survey_options",
    "prefill_rules",
    "lighting_standards",
    "luminaires",
    "utilization_factors",
    "furniture_rules",
    "outlet_room_rules",
    "outlet_rules",
    "appliance_rules",
    "supply_rules",
    "ceiling_luminaires",
    "switch_types",
    "switch_room_rules",
)
# Trường thêm sau trong phần tử của danh sách snapshot: None ở mọi phần tử thì bỏ khỏi hash.
OPTIONAL_ITEM_FIELDS: dict[str, tuple[str, ...]] = {
    "luminaires": ("terminal_class_id", "mounting", "diameter_m", "depth_m"),  # F041, M18
}
CUSTOM_TABLE = "project_custom_devices"

Row = Mapping[str, Any]


class PlaybookSnapshotError(RuntimeError):
    """Snapshot trong Storage không khớp revision (hỏng hoặc bị sửa tay)."""


# --- ánh xạ dòng → contract ------------------------------------------------------


def _meta(row: Row) -> dict[str, Any]:
    return {"verification_status": row[STATUS], "assumption_note": row.get(NOTE)}


def _supply(row: Row) -> SupplyProfile:
    return SupplyProfile(
        supply_profile_id=row["ma_nguon"],
        name=row["ten"],
        phases=row["so_pha"],
        u0_v=row["dien_ap_pha_v"],
        un_v=row["dien_ap_day_v"],
        frequency_hz=row["tan_so_hz"],
        earthing_system=row["he_thong_noi_dat"],
        ik3_ka=row.get("ik3_diem_dau_noi_ka"),
        transformer_kva=row.get("cong_suat_ba_kva"),
        uk_pct=row.get("uk_pct"),
        r_source_mohm=row.get("r_nguon_mohm"),
        x_source_mohm=row.get("x_nguon_mohm"),
        earth_resistance_ohm=row.get("dien_tro_noi_dat_ra_ohm"),
        max_demand_kw=row.get("cong_suat_toi_da_kw"),
        **_meta(row),
    )


def _parameter(row: Row) -> DesignParameter:
    return DesignParameter(
        code=row["ma_tham_so"],
        group=row["nhom"],
        value_num=row.get("gia_tri_so"),
        value_text=row.get("gia_tri_text"),
        unit=row.get("don_vi"),
        description=row["mo_ta"],
        standard_ref=row.get("so_hieu_van_ban"),
        **_meta(row),
    )


def _load_class(row: Row) -> LoadClass:
    return LoadClass(
        load_class_id=row["ma_lop_phu_tai"],
        name=row["ten_lop_phu_tai"],
        load_group=row["nhom_phu_tai"],
        p_min_w=row.get("cong_suat_min_w"),
        p_max_w=row.get("cong_suat_max_w"),
        demand_factor=row.get("he_so_nhu_cau"),
        power_factor=row.get("he_so_cong_suat"),
        phases=row.get("so_pha"),
        source=row.get("nguon_quy_tac"),
        **_meta(row),
    )


def _custom_load_class(row: Row) -> LoadClass:
    """Thiết bị tùy chỉnh của project → ``LoadClass`` có tiền tố ``CUSTOM-`` (§14.2.5)."""
    item = row["item"]
    key = str(row["load_class_id"])
    if not key.startswith(CUSTOM_PREFIX):
        key = CUSTOM_PREFIX + key
    power = item.get("reference_power_W") or {}
    return LoadClass(
        load_class_id=key,
        name=item["label"],
        load_group=item["group"],
        p_min_w=power.get("min"),
        p_max_w=power.get("max"),
        demand_factor=item.get("demand_factor"),
        power_factor=item.get("power_factor"),
        phases=item.get("phases"),
        source="user_declared",
        verification_status=item["verification_status"],
        assumption_note=None,
    )


def _terminal_class(row: Row) -> TerminalClass:
    return TerminalClass(
        terminal_class_id=row["ma_lop_dau_cuoi"],
        name=row["ten_lop_dau_cuoi"],
        load_class_id=row["lop_phu_tai_ma"],
        supply_type=row["kieu_cap_dien"],
        circuit_group=row["nhom_mach"],
        connection_point=row["kieu_diem_ket_noi"],
        applicable_spaces=row.get("khong_gian_ap_dung"),
        voltage_drop_limit_pct=row.get("gioi_han_sut_ap_pct"),
        **_meta(row),
    )


def _object_rule(row: Row) -> ObjectRule:
    return ObjectRule(
        rule_id=row["ma_quy_tac"],
        name=row["ten_quy_tac"],
        ifc_field=row["truong_ifc_doi_chieu"],
        keywords=list(row["tu_khoa_nhan_dien"]),
        match_method=row["phuong_thuc_khop"],
        terminal_class_id=row.get("lop_dau_cuoi_ma"),
        common_spaces=row.get("khong_gian_thuong_gap"),
        extra_condition=row.get("dieu_kien_bo_sung"),
        warning_action=row.get("xu_ly_canh_bao"),
        **_meta(row),
    )


def _room_rule(row: Row) -> RoomRule:
    return RoomRule(
        space_type=row["loai_khong_gian"],
        typical_devices=row["thiet_bi_thuong_xet"],
        placement_principle=row["nguyen_tac_bo_tri"],
        mounting_height_text=row["cao_do_lap_dat"],
        mounting_height_m=row.get("cao_do_lap_dat_m"),
        extra_checks=row["kiem_tra_bo_sung"],
        warning_limits=row["gioi_han_canh_bao"],
        **_meta(row),
    )


def _circuit_rule(row: Row) -> CircuitRule:
    return CircuitRule(
        circuit_group=row["nhom_mach"],
        kind=row["loai_mach"],
        dedicated=row["mach_rieng"],
        max_points=row.get("so_diem_toi_da"),
        max_p_w=row.get("cong_suat_toi_da_w"),
        demand_factor=row.get("he_so_nhu_cau"),
        default_power_factor=row.get("he_so_cong_suat_mac_dinh"),
        min_phase_mm2=row["tiet_dien_pha_toi_thieu_mm2"],
        min_in_a=row.get("in_toi_thieu_a"),
        default_curve=row.get("duong_cong_mac_dinh"),
        allowed_curves=list(row["duong_cong_cho_phep"]),
        voltage_drop_limit_pct=row.get("gioi_han_sut_ap_pct"),
        mixable_with=list(row.get("cho_phep_tron_nhom") or []),
        standard_ref=row.get("so_hieu_van_ban"),
        **_meta(row),
    )


def _rcd_rule(row: Row) -> RcdRule:
    return RcdRule(
        rule_id=row["ma_quy_tac"],
        circuit_group=row.get("nhom_mach"),
        space_type=row.get("loai_khong_gian"),
        requirement=row["muc_yeu_cau"],
        idn_ma=row.get("idn_ma"),
        rcd_type=row.get("loai_rcd"),
        implementation=row["cach_thuc_hien"],
        priority=row["uu_tien"],
        standard_ref=row.get("so_hieu_van_ban"),
        earthing_system=row.get("he_noi_dat"),
        **_meta(row),
    )


def _panel_location_rule(row: Row) -> PanelLocationRule:
    return PanelLocationRule(
        rule_id=row["ma_quy_tac"],
        panel_role=row["vai_tro_tu"],
        space_type=row["loai_khong_gian"],
        allowed=row["cho_phep"],
        penalty=row["diem_phat"],
        min_door_clearance_m=row.get("khoang_cach_toi_thieu_cua_m"),
        notes=row.get("ghi_chu"),
        **_meta(row),
    )


def _panel_envelope(row: Row) -> PanelEnvelope:
    return PanelEnvelope(
        panel_role=row["vai_tro_tu"],
        phases=row["so_pha"],
        mounting=row["kieu_lap_dat"],
        dimensions_m=Dimensions(width_m=row["rong_m"], height_m=row["cao_m"], depth_m=row["sau_m"]),
        **_meta(row),
    )


def _mounting_rule(row: Row) -> MountingHeightRule:
    return MountingHeightRule(
        rule_id=row["ma_quy_tac"],
        device_type=row["loai_thiet_bi"],
        terminal_class_id=row.get("ma_lop_dau_cuoi"),
        space_type=row.get("loai_khong_gian"),
        mounting=row["vi_tri_lap"],
        height_m=row.get("cao_do_lap_dat_m"),
        tolerance_m=row["dung_sai_m"],
        size_m=Dimensions(width_m=row["rong_m"], height_m=row["cao_m"], depth_m=row["sau_m"]),
        **_meta(row),
    )


# Catalog: bảng nguồn → (category, cột khóa, cột tên hiển thị, {spec tiếng Anh: cột nguồn}).
CATALOG_SOURCES: dict[str, tuple[CatalogCategory, str, str, dict[str, str]]] = {
    "danh_muc_day_cap": (
        "cable",
        "ma_cap",
        "ten_hien_thi",
        {
            "material": "vat_lieu",
            "insulation": "cach_dien",
            "cores": "so_loi",
            "phase_mm2": "tiet_dien_pha_mm2",
            "neutral_mm2": "tiet_dien_trung_tinh_mm2",
            "pe_mm2": "tiet_dien_pe_mm2",
            "outer_diameter_mm": "duong_kinh_ngoai_mm",
            "r20_ohm_km": "r20_ohm_km",
            "x_ohm_km": "x_ohm_km",
            "max_operating_temp_c": "nhiet_do_lam_viec_max_c",
            "k_factor": "he_so_k",
            "rated_voltage": "dien_ap_danh_dinh",
            "notes": "ghi_chu",
        },
    ),
    "thiet_bi_dong_cat": (
        "protective_device",
        "ma_thiet_bi",
        "ten_hien_thi",
        {
            "kind": "loai",
            "in_a": "dong_dinh_muc_a",
            "poles": "so_cuc",
            "curve": "duong_cong",
            "breaking_capacity_ka": "kha_nang_cat_ka",
            "i2_a": "i2_a",
            "idn_ma": "dong_ro_ma",
            "rcd_type": "loai_rcd",
            "modules": "so_mo_dun",
            "i2t_a2s": "i2t_cho_qua_a2s",
            "rated_voltage_v": "dien_ap_dinh_muc_v",
            "standard": "tieu_chuan",
            "notes": "ghi_chu",
        },
    ),
    "tu_phan_phoi": (
        "cabinet",
        "ma_tu",
        "ten_hien_thi",
        {
            "roles": "vai_tro",
            "phases": "so_pha",
            "modules": "so_mo_dun",
            "busbar_a": "dong_thanh_cai_a",
            "mounting": "kieu_lap_dat",
            "width_mm": "rong_mm",
            "height_mm": "cao_mm",
            "depth_mm": "sau_mm",
            "ip_rating": "cap_bao_ve_ip",
            "notes": "ghi_chu",
        },
    ),
    "ong_luon_day": (
        "conduit",
        "ma_ong",
        "ma_ong",
        {
            "type": "loai",
            "outer_diameter_mm": "duong_kinh_ngoai_mm",
            "inner_diameter_mm": "duong_kinh_trong_mm",
            "install_kinds": "kieu_lap",
            "min_bend_radius_mm": "ban_kinh_uon_min_mm",
        },
    ),
    "mang_cap": (
        "tray",
        "ma_mang",
        "ma_mang",
        {
            "kind": "loai",
            "width_mm": "rong_mm",
            "height_mm": "cao_mm",
            "usable_area_mm2": "dien_tich_huu_ich_mm2",
            "material": "vat_lieu",
            "install_kinds": "kieu_lap",
        },
    ),
    "phu_kien_tuyen": (
        "fitting",
        "ma_phu_kien",
        "ma_phu_kien",
        {
            "applies_to": "ap_dung_cho",
            "kind": "loai",
            "size_ref": "kich_thuoc_tham_chieu",
            "unit": "don_vi",
            "quantity_rule": "quy_tac_dinh_muc",
            "quantity_per_unit": "dinh_muc_so",
        },
    ),
    "dau_noi_dien": (
        "fitting",
        "ten_dau_noi",
        "ten_dau_noi",
        {
            "kind": "loai_dau_noi",
            "rated_mm2": "tiet_dien_danh_dinh_mm2",
            "allowed_current_a": "dong_dien_cho_phep_a",
            "clamp_type": "kieu_kep",
            "location": "vi_tri_du_kien",
            "notes": "luu_y",
        },
    ),
}


def _catalog_item(table: str, row: Row) -> CatalogItem:
    category, key, name, columns = CATALOG_SOURCES[table]
    specs: dict[str, JsonValue] = {"source_table": table}
    specs.update({spec: row.get(column) for spec, column in columns.items()})
    return CatalogItem(
        catalog_id=str(row[key]),
        category=category,
        display_name=str(row[name]),
        specs=specs,
        manufacturer=row.get("nha_san_xuat"),
        product_code=row.get("ma_san_pham"),
        **_meta(row),
    )


def _sort_key(keys: tuple[str, ...]) -> Callable[[Row], tuple[str, ...]]:
    return lambda row: tuple(str(row[k]) for k in keys)


def _sorted(rows: Iterable[Row], keys: tuple[str, ...]) -> list[Row]:
    return sorted(rows, key=_sort_key(keys))


def _raw(rows: Iterable[Row]) -> list[dict[str, JsonValue]]:
    return [dict(row) for row in rows]


_SURVEY_SCOPES = {"thong_tin_chung": "header", "cong_trinh": "building", "phong": "room"}
_SURVEY_TYPES = {
    "chon_mot": "choice",
    "chon_nhieu": "multi_choice",
    "so_nguyen": "integer",
    "so_luong_theo_lua_chon": "count_by_option",
    "van_ban": "text",
    "ngay": "date",
    "phong": "space",
}
_PREFILL_TARGETS = {"phan_tu": "element", "phong": "space", "ca_hai": "both", "mo_hinh": "model"}
_PREFILL_MODES = {
    "chon": "set",
    "them": "add",
    "dem": "count",
    "theo_phong": "by_room",
    "theo_dien_tich": "by_area",
    "phong_chua": "containing_space",
    "so_tang": "storey_count",
    "tong_dien_tich": "floor_area",
    "ten_du_an": "project_name",
}
_PREFILL_CONFIDENCE = {"ifc": "ifc", "goi_y": "inferred"}


def _survey_item(row: Row) -> SurveyItem:
    return SurveyItem(
        item_no=row["ma_muc"],
        section=row["phan"],
        section_order=row["thu_tu_phan"],
        title=row["hang_muc"],
        question=row["cau_hoi_chi_tiet"],
        purpose=row["muc_dich"],
        order=row["thu_tu"],
        **_meta(row),
    )


def _show_if(value: Any) -> SurveyShowIf | None:
    if not value:
        return None
    return SurveyShowIf(
        question_id=value["cau_hoi"],
        any_of=list(value.get("co_mot_trong") or []),
        greater_than=value.get("lon_hon"),
    )


def _survey_question(row: Row) -> SurveyQuestion:
    return SurveyQuestion(
        question_id=row["ma_cau_hoi"],
        item_no=row.get("ma_muc"),
        scope=_SURVEY_SCOPES[row["pham_vi"]],  # type: ignore[arg-type]
        label=row["noi_dung"],
        column=row.get("cot_bang_ke"),
        answer_type=_SURVEY_TYPES[row["kieu_tra_loi"]],  # type: ignore[arg-type]
        min_value=row.get("gia_tri_min"),
        max_value=row.get("gia_tri_max"),
        unit=row.get("don_vi"),
        required=bool(row.get("bat_buoc")),
        order=row["thu_tu"],
        load_class_id=row.get("lop_phu_tai_ma"),
        power_from=row.get("cong_suat_tu_cau_hoi"),
        overrides=row.get("ghi_de_cho"),
        show_if=_show_if(row.get("hien_khi")),
        **_meta(row),
    )


def _survey_option(row: Row) -> SurveyOption:
    return SurveyOption(
        question_id=row["ma_cau_hoi"],
        value=row["gia_tri"],
        label=row["nhan"],
        order=row["thu_tu"],
        item_no=row.get("ma_muc"),
        load_class_id=row.get("lop_phu_tai_ma"),
        p_w=row.get("cong_suat_w"),
        phases=row.get("so_pha"),
        max_area_m2=row.get("dien_tich_toi_da_m2"),
        room_keywords=list(row.get("tu_khoa_phong") or []),
        **_meta(row),
    )


def _prefill_rule(row: Row) -> PrefillRule:
    return PrefillRule(
        rule_id=row["ma_quy_tac"],
        name=row["ten_quy_tac"],
        target=_PREFILL_TARGETS[row["doi_tuong"]],  # type: ignore[arg-type]
        ifc_classes=list(row.get("lop_ifc") or []),
        keyword_groups=[list(group) for group in row.get("nhom_tu_khoa") or []],
        exclude_keywords=list(row.get("tu_khoa_loai_tru") or []),
        question_id=row["ma_cau_hoi"],
        mode=_PREFILL_MODES[row["cach_dien"]],  # type: ignore[arg-type]
        value=row.get("gia_tri"),
        confidence=_PREFILL_CONFIDENCE[row["muc_do"]],  # type: ignore[arg-type]
        order=row["thu_tu"],
        note=row["ghi_chu"],
        **_meta(row),
    )


def _lighting_standard(row: Row) -> LightingStandard:
    return LightingStandard(
        standard_id=row["ma_tieu_chuan"],
        space_label=row["loai_khong_gian"],
        keywords=list(row.get("tu_khoa_nhan_dien") or []),
        priority=row["uu_tien"],
        is_default=bool(row.get("mac_dinh")),
        required_lux=row["do_roi_lux"],
        work_plane_height_m=row["do_cao_mat_lam_viec_m"],
        maintenance_factor=row["he_so_suy_giam"],
        lpd_max_w_m2=row.get("mat_do_cong_suat_max_w_m2"),
        luminaire_id=row["ma_den"],
        standard_ref=row.get("so_hieu_van_ban"),
        **_meta(row),
    )


def _luminaire(row: Row) -> Luminaire:
    return Luminaire(
        luminaire_id=row["ma_den"],
        name=row["ten"],
        distribution=row["kieu_phan_bo"],
        power_w=row["cong_suat_w"],
        flux_lm=row["quang_thong_lm"],
        max_spacing_ratio=row["ty_le_khoang_cach_max"],
        standard_ref=row.get("so_hieu_van_ban"),
        terminal_class_id=row.get("ma_lop_dau_cuoi"),
        mounting=row.get("kieu_lap"),
        diameter_m=row.get("duong_kinh_m"),
        depth_m=row.get("chieu_cao_m"),
        **_meta(row),
    )


def _utilization(row: Row) -> UtilizationFactor:
    return UtilizationFactor(
        distribution=row["kieu_phan_bo"],
        room_index=row["chi_so_phong"],
        factor=row["he_so_su_dung"],
        **_meta(row),
    )


def _furniture_rule(row: Row) -> FurnitureRule:
    return FurnitureRule(
        rule_id=row["ma_quy_tac"],
        furniture_kind=row["loai_noi_that"],
        name=row["ten"],
        keywords=list(row.get("tu_khoa_nhan_dien") or []),
        priority=row["uu_tien"],
        clearance_parameter=row.get("tham_so_khoang_cach"),
        wet_zone=row.get("vung_tam"),
        tall=bool(row.get("cao_chan_tuong")),
        standard_ref=row.get("so_hieu_van_ban"),
        **_meta(row),
    )


def _outlet_room_rule(row: Row) -> OutletRoomRule:
    return OutletRoomRule(
        rule_id=row["ma_quy_tac"],
        space_label=row["loai_khong_gian"],
        keywords=list(row.get("tu_khoa_nhan_dien") or []),
        priority=row["uu_tien"],
        is_default=bool(row.get("mac_dinh")),
        min_count=row["so_o_toi_thieu"],
        target_count=row["so_o_muc_tieu"],
        terminal_class_id=row.get("ma_lop_dau_cuoi"),
        waterproof=bool(row.get("chong_nuoc")),
        fill_height_m=row.get("cao_do_o_chung_m"),
        standard_ref=row.get("so_hieu_van_ban"),
        **_meta(row),
    )


def _outlet_rule(row: Row) -> OutletRule:
    return OutletRule(
        rule_id=row["ma_quy_tac"],
        furniture_kind=row["loai_noi_that"],
        room_rule_id=row.get("quy_tac_phong_ma"),
        purpose=row["muc_dich"],
        arrangement=row["bo_tri"],
        wall_side=row["canh_tua"],
        offset_m=row["lech_m"],
        height_m=row["cao_do_m"],
        socket=row["loai_o"],
        waterproof=bool(row.get("chong_nuoc")),
        dedicated_circuit=bool(row.get("mach_rieng")),
        skip_clearance=bool(row.get("bo_qua_khoang_cach")),
        terminal_class_id=row.get("ma_lop_dau_cuoi"),
        standard_ref=row.get("so_hieu_van_ban"),
        **_meta(row),
    )


def _appliance_rule(row: Row) -> ApplianceRule:
    return ApplianceRule(
        rule_id=row["ma_quy_tac"],
        kind=row["nhom_thiet_bi"],
        device_name=row["ten_thiet_bi"],
        terminal_class_id=row["ma_lop_dau_cuoi"],
        priority=row["uu_tien"],
        mounting=row["cach_lap"],
        height_m=row.get("cao_do_m"),
        side_clearance_m=row["cach_ben_m"],
        ceiling_clearance_m=row["cach_tran_m"],
        front_clearance_m=row["trong_phia_truoc_m"],
        spacing_m=row["cach_cung_loai_m"],
        terminal_gap_m=row["cach_diem_cho_m"],
        avoid_above_door=bool(row["tranh_tren_cua"]),
        avoid_wet_zone=bool(row["tranh_vung_am"]),
        exterior_only=bool(row["chi_tuong_ngoai"]),
        near_kinds=list(row.get("noi_that_moc") or []),
        avoid_kinds=list(row.get("noi_that_tranh") or []),
        question_id=row.get("ma_cau_hoi"),
        allowed_answers=list(row.get("gia_tri_cho_phep") or []),
        when_unanswered=bool(row["ap_dung_khi_chua_tra_loi"]),
        standard_ref=row.get("so_hieu_van_ban"),
        **_meta(row),
    )


def _supply_rule(row: Row) -> SupplyRule:
    return SupplyRule(
        rule_id=row["ma_quy_tac"],
        device_code=row["ma_thiet_bi"],
        device_name=row["ten_thiet_bi"],
        purpose=row["muc_dich"],
        connection=row["kieu_dau_noi"],
        method=row["cach_tim"],
        terminal_class_id=row.get("ma_lop_dau_cuoi"),
        anchor_kinds=list(row.get("noi_that_moc") or []),
        arrangement=row["bo_tri"],
        wall_side=row["canh_tua"],
        opening_kind=row.get("loai_cua"),
        offset_m=row["lech_m"],
        height_m=row.get("cao_do_m"),
        socket=row["loai_o"],
        waterproof=bool(row["chong_nuoc"]),
        dedicated_circuit=bool(row["mach_rieng"]),
        skip_clearance=bool(row["bo_qua_khoang_cach"]),
        ifc_keywords=list(row.get("tu_khoa_ifc") or []),
        ifc_kinds=list(row.get("noi_that_ifc") or []),
        requirement_refs=list(row.get("nguon_yeu_cau") or []),
        standard_ref=row.get("so_hieu_van_ban"),
        **_meta(row),
    )


def _ceiling_luminaire(row: Row) -> CeilingLuminaireRule:
    return CeilingLuminaireRule(
        ceiling_type=row["loai_tran"],
        luminaire_id=row["ma_den"],
        accepted_ids=list(row.get("den_giu_nguyen") or []),
        **_meta(row),
    )


def _switch_type(row: Row) -> SwitchType:
    return SwitchType(
        type_id=row["ma_loai"],
        name=row["ten"],
        kind=row["nhom"],
        terminal_class_id=row.get("ma_lop_dau_cuoi"),
        poles=row["so_cuc"],
        indicator=bool(row["den_bao"]),
        rated_current_a=row["dong_dinh_muc_a"],
        max_gangs=row["so_nut_toi_da"],
        height_m=row["cao_do_m"],
        standard_ref=row.get("so_hieu_van_ban"),
        **_meta(row),
    )


def _switch_room_rule(row: Row) -> SwitchRoomRule:
    return SwitchRoomRule(
        rule_id=row["ma_quy_tac"],
        space_label=row["loai_khong_gian"],
        keywords=list(row.get("tu_khoa_nhan_dien") or []),
        priority=row["uu_tien"],
        is_default=bool(row["mac_dinh"]),
        role=row["vai_tro"],
        outside_door=bool(row["dat_ngoai_cua"]),
        **_meta(row),
    )


def build_snapshot(
    tables: Mapping[str, Iterable[Row]], custom_devices: Iterable[Row] = (), *, created_at: str = ""
) -> PlaybookSnapshot:
    """Dựng snapshot từ dòng đã đọc (hàm thuần, không I/O).

    Dòng được sắp xếp theo khóa chính trước khi ánh xạ nên thứ tự đọc không ảnh hưởng revision.
    Thiếu bảng → ``KeyError`` (không đoán dữ liệu).
    """
    rows = {name: _sorted(tables[name], keys) for name, keys in SNAPSHOT_TABLES.items()}
    custom = sorted(custom_devices, key=lambda row: str(row["load_class_id"]))
    catalog = sorted(
        (_catalog_item(table, row) for table in CATALOG_SOURCES for row in rows[table]),
        key=lambda item: (item.category, item.catalog_id),
    )
    snapshot = PlaybookSnapshot(
        playbook_revision="0" * 64,
        created_at="",
        supply_profiles=[_supply(r) for r in rows["nguon_cap"]],
        parameters={r["ma_tham_so"]: _parameter(r) for r in rows["tham_so_thiet_ke"]},
        load_classes=[_load_class(r) for r in rows["lop_phu_tai"]]
        + [_custom_load_class(r) for r in custom],
        terminal_classes=[_terminal_class(r) for r in rows["lop_dau_cuoi"]],
        object_rules=[_object_rule(r) for r in rows["quy_tac_doi_tuong"]],
        room_rules=[_room_rule(r) for r in rows["quy_tac_phong"]],
        circuit_rules=[_circuit_rule(r) for r in rows["quy_tac_phan_mach"]],
        rcd_rules=[_rcd_rule(r) for r in rows["quy_tac_bao_ve_dong_ro"]],
        panel_location_rules=[_panel_location_rule(r) for r in rows["quy_tac_vi_tri_tu"]],
        panel_envelopes=[_panel_envelope(r) for r in rows["kich_thuoc_tu_du_kien"]],
        install_methods=_raw(rows["phuong_phap_lap_dat"]),
        ampacity=_raw(rows["kha_nang_mang_dong_cap"]),
        temperature_factors=_raw(rows["he_so_hieu_chinh_nhiet_do"]),
        grouping_factors=_raw(rows["he_so_nhom_mach"]),
        routing_rules=_raw(rows["quy_tac_tuyen_day"]),
        catalog=catalog,
        mounting_rules=[_mounting_rule(r) for r in rows["quy_tac_cao_do_lap_dat"]],
        survey_items=[_survey_item(r) for r in rows["muc_khao_sat"]],
        survey_questions=[_survey_question(r) for r in rows["cau_hoi_khao_sat"]],
        survey_options=[_survey_option(r) for r in rows["lua_chon_khao_sat"]],
        prefill_rules=[_prefill_rule(r) for r in rows["quy_tac_dien_san"]],
        lighting_standards=[_lighting_standard(r) for r in rows["tieu_chuan_chieu_sang"]],
        luminaires=[_luminaire(r) for r in rows["den_chieu_sang"]],
        utilization_factors=[_utilization(r) for r in rows["he_so_su_dung_den"]],
        furniture_rules=[_furniture_rule(r) for r in rows["nhan_dien_noi_that"]],
        outlet_room_rules=[_outlet_room_rule(r) for r in rows["quy_tac_o_cam_phong"]],
        outlet_rules=[_outlet_rule(r) for r in rows["quy_tac_o_cam"]],
        appliance_rules=[_appliance_rule(r) for r in rows["quy_tac_dat_thiet_bi"]],
        supply_rules=[_supply_rule(r) for r in rows["thiet_bi_cap_dien"]],
        ceiling_luminaires=[_ceiling_luminaire(r) for r in rows["den_theo_loai_tran"]],
        switch_types=[_switch_type(r) for r in rows["loai_cong_tac"]],
        switch_room_rules=[_switch_room_rule(r) for r in rows["quy_tac_cong_tac_phong"]],
    )
    return snapshot.model_copy(
        update={"playbook_revision": snapshot_revision(snapshot), "created_at": created_at}
    )


def snapshot_revision(snapshot: PlaybookSnapshot) -> str:
    """``canonical_hash`` của nội dung (bỏ ``playbook_revision``, ``created_at`` và trường
    ``OPTIONAL_SNAPSHOT_FIELDS`` rỗng để snapshot đã ghim trước khi có trường vẫn khớp hash)."""
    names = {"playbook_revision", "created_at"}
    names |= {name for name in OPTIONAL_SNAPSHOT_FIELDS if not getattr(snapshot, name)}
    exclude: dict[str, Any] = dict.fromkeys(names, True)
    for field, item_fields in OPTIONAL_ITEM_FIELDS.items():
        items = getattr(snapshot, field)
        if field in exclude or not items:
            continue
        unused = {f for f in item_fields if all(getattr(i, f) is None for i in items)}
        if unused:
            exclude[field] = {"__all__": unused}
    return canonical_hash(snapshot.model_dump(mode="json", exclude=exclude))


class PlaybookRepository:
    """Đọc playbook từ Supabase và quản lý snapshot đã ghim (§14.7)."""

    def __init__(self, client: Any, *, cache_size: int = 16, max_workers: int | None = None):
        self.client = client
        self.cache_size = cache_size
        # Mặc định: đọc song song khi client an toàn luồng (``ThreadLocalClient``), ngược lại tuần tự.
        if max_workers is None:
            max_workers = PARALLEL_READS if getattr(client, "thread_safe", False) else 1
        self.max_workers = max_workers
        self._pool: ThreadPoolExecutor | None = None
        self._pool_lock = threading.Lock()
        self._cache: OrderedDict[str, PlaybookSnapshot] = OrderedDict()

    # --- đọc bảng -----------------------------------------------------------------

    def _read_table(self, table: str, keys: tuple[str, ...]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            query = self.client.table(table).select("*")
            for key in keys:
                query = query.order(key)
            page = query.range(offset, offset + PAGE_SIZE - 1).execute().data or []
            rows.extend(page)
            if len(page) < PAGE_SIZE:
                return rows
            offset += PAGE_SIZE

    def _read_custom(self, project_id: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = (
                self.client.table(CUSTOM_TABLE)
                .select("load_class_id,item")
                .eq("project_id", project_id)
                .order("load_class_id")
                .range(offset, offset + PAGE_SIZE - 1)
                .execute()
                .data
                or []
            )
            rows.extend(page)
            if len(page) < PAGE_SIZE:
                return rows
            offset += PAGE_SIZE

    def read_tables(self) -> dict[str, list[dict[str, Any]]]:
        """Đọc mọi bảng lớp tính toán (luôn đọc mới, không cache theo thời gian).

        Client supabase (httpx HTTP/2) dùng chung giữa nhiều thread gây ``LocalProtocolError``, nên
        chỉ đọc song song khi ``max_workers > 1`` (client an toàn luồng). Pool giữ lâu dài để mỗi
        thread dùng lại client và kết nối của nó thay vì bắt tay TLS ở mỗi lần đọc.
        """
        if self.max_workers <= 1:
            return {name: self._read_table(name, keys) for name, keys in SNAPSHOT_TABLES.items()}
        pool = self._executor()
        futures = {
            name: pool.submit(self._read_table, name, keys)
            for name, keys in SNAPSHOT_TABLES.items()
        }
        return {name: future.result() for name, future in futures.items()}

    def _executor(self) -> ThreadPoolExecutor:
        with self._pool_lock:
            if self._pool is None:
                self._pool = ThreadPoolExecutor(
                    max_workers=self.max_workers, thread_name_prefix="playbook-read"
                )
            return self._pool

    def object_rules(self) -> list[ObjectRule]:
        """Quy tắc nhận diện đối tượng IFC hiện hành (bảng ``quy_tac_doi_tuong``), chỉ đọc.

        Dùng cho tool đọc IFC của MCP (M01): khác ``snapshot()``, không ghim và không ghi Storage.
        """
        table = "quy_tac_doi_tuong"
        return [_object_rule(row) for row in self._read_table(table, SNAPSHOT_TABLES[table])]

    # --- snapshot -----------------------------------------------------------------

    def snapshot(self, project_id: str) -> PlaybookSnapshot:
        """Đọc playbook + thiết bị tùy chỉnh, ghim revision, lưu Storage nếu chưa có."""
        started = time.perf_counter()
        built = build_snapshot(
            self.read_tables(),
            self._read_custom(project_id),
            created_at=datetime.now(UTC).isoformat(),
        )
        revision = built.playbook_revision
        cached = self._cache.get(revision)
        if cached is not None:
            self._remember(cached)
            return cached
        storage = self.client.storage.from_(SNAPSHOT_BUCKET)
        path = f"{revision}.json"
        try:
            storage.upload(
                path,
                built.model_dump_json().encode("utf-8"),
                {"content-type": "application/json", "upsert": "false"},
            )
            status = "uploaded"
            result = built
        except Exception as error:
            if not is_duplicate_error(error):
                raise
            # Đã có snapshot cùng nội dung (lần chạy trước): dùng bản đã lưu (giữ created_at gốc).
            result = self._download(revision)
            status = "already_exists"
        self._remember(result)
        log.info(
            "playbook snapshot",
            extra={
                "project_id": project_id,
                "playbook_revision": revision,
                "status": status,
                "load_classes": len(result.load_classes),
                "catalog_items": len(result.catalog),
                "duration_ms": round((time.perf_counter() - started) * 1000),
            },
        )
        return result

    def load(self, playbook_revision: str) -> PlaybookSnapshot:
        """Đọc snapshot đã ghim (cache LRU trong process)."""
        cached = self._cache.get(playbook_revision)
        if cached is not None:
            self._remember(cached)
            return cached
        snapshot = self._download(playbook_revision)
        self._remember(snapshot)
        return snapshot

    def _download(self, revision: str) -> PlaybookSnapshot:
        data = self.client.storage.from_(SNAPSHOT_BUCKET).download(f"{revision}.json")
        snapshot = PlaybookSnapshot.model_validate_json(data)
        if snapshot.playbook_revision != revision or snapshot_revision(snapshot) != revision:
            raise PlaybookSnapshotError(f"Snapshot playbook {revision} không khớp nội dung")
        return snapshot

    def _remember(self, snapshot: PlaybookSnapshot) -> None:
        self._cache[snapshot.playbook_revision] = snapshot
        self._cache.move_to_end(snapshot.playbook_revision)
        while len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)
