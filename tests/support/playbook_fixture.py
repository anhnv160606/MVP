"""Playbook giả cho test không mạng (F009–F011).

Dữ liệu là **giá trị thử nghiệm** (không phải số liệu kỹ thuật đã duyệt); cấu trúc dòng giống bảng
Supabase sau migration F006/F010 để ``database.playbook_store.build_snapshot`` đọc được.
"""

from __future__ import annotations

import copy

from database.playbook_store import SNAPSHOT_TABLES
from tests.fakes.fake_supabase import FakeSupabase
from tests.support.survey_seed import ONE_RUN_MIGRATION, SURVEY_TABLES, migration_rows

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
    ] + [
        {
            "ma_tham_so": key,
            "nhom": "bo_tri",
            "gia_tri_so": value,
            "gia_tri_text": None,
            "don_vi": "m",
            "mo_ta": "test",
            "so_hieu_van_ban": None,
            **_meta(),
        }
        for key, value in (
            ("BO_TRI_CONG_TAC_CACH_MEP_CUA_M", 0.2),
            ("BO_TRI_O_CAM_BUOC_M", 1.5),
            ("BO_TRI_CACH_GOC_M", 0.3),
            ("BO_TRI_O_CAM_LUOI_M", 0.5),
            ("BO_TRI_O_CAM_CACH_MEP_CUA_M", 0.15),
            ("BO_TRI_O_CAM_CACH_THIET_BI_M", 0.3),
            ("BO_TRI_O_CAM_GAN_M", 1.0),
            ("BO_TRI_O_CAM_TOI_DA_MOI_TUONG", 6),
            # F045
            ("BO_TRI_O_CAM_CACH_CHAU_RUA_M", 0.6),
            ("BO_TRI_O_CAM_CACH_BEP_NAU_M", 0.5),
            ("BO_TRI_O_CAM_VUNG_2_M", 0.6),
            ("BO_TRI_O_CAM_VUNG_1_SEN_M", 1.2),
            ("BO_TRI_O_CAM_MAN_CHE_DUOI_M", 1.5),
            ("BO_TRI_O_CAM_SAT_TUONG_M", 0.4),
            ("BO_TRI_O_CAM_DICH_TOI_DA_M", 1.0),
            ("BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M", 1.2),
        )
    ]
    if "quy_tac_cao_do_lap_dat" in tables:
        tables["quy_tac_cao_do_lap_dat"] = mounting_rules()
    tables.update(lighting_tables())
    tables.update(outlet_tables())
    return tables


def outlet_tables() -> dict[str, list[dict]]:
    """Quy tắc ổ cắm theo nội thất thử nghiệm (F045), cùng giá trị với migration 20261213000000
    (lớp đầu cuối phòng dùng ĐIỂM-003 vì fixture không có ĐIỂM-004/005)."""
    furniture = [
        {
            "ma_quy_tac": key,
            "loai_noi_that": kind,
            "ten": kind,
            "tu_khoa_nhan_dien": words,
            "uu_tien": prio,
            "tham_so_khoang_cach": clearance,
            "vung_tam": zone,
            "cao_chan_tuong": kind in ("tu_lanh", "tu_quan_ao"),
            "so_hieu_van_ban": None,
            **_meta(),
        }
        for key, kind, words, prio, clearance, zone in (
            (
                "NT-TAB-DAU-GIUONG",
                "tab_dau_giuong",
                ["tab dau giuong", "tad dau giuong"],
                10,
                None,
                None,
            ),
            ("NT-GIUONG", "giuong", ["giuong", "bed"], 20, None, None),
            ("NT-KE-TIVI", "ke_tivi", ["ke tivi", "tivi", "tv"], 30, None, None),
            ("NT-SOFA", "sofa", ["sofa", "couch", "ban ghe"], 40, None, None),
            ("NT-BAN-LAM-VIEC", "ban_lam_viec", ["ban lam viec", "desk"], 50, None, None),
            ("NT-BAN-THO", "ban_tho", ["ban tho", "altar"], 60, None, None),
            (
                "NT-BEP-NAU",
                "bep_nau",
                ["bep ga", "bep tu", "hob"],
                70,
                "BO_TRI_O_CAM_CACH_BEP_NAU_M",
                None,
            ),
            ("NT-LAVABO", "lavabo", ["lavabo", "basin"], 80, "BO_TRI_O_CAM_CACH_CHAU_RUA_M", None),
            (
                "NT-CHAU-RUA",
                "chau_rua",
                ["chau rua", "sink"],
                90,
                "BO_TRI_O_CAM_CACH_CHAU_RUA_M",
                None,
            ),
            ("NT-TU-QUAN-AO", "tu_quan_ao", ["tu quan ao", "wardrobe"], 95, None, None),
            ("NT-TU-LANH", "tu_lanh", ["tu lanh", "fridge"], 100, None, None),
            ("NT-BON-TAM", "bon_tam", ["bon tam", "bathtub"], 110, None, "bon_tam"),
            ("NT-SEN-TAM", "sen_tam", ["sen tam", "shower"], 120, None, "sen_khong_khay"),
        )
    ]
    rooms = [
        {
            "ma_quy_tac": key,
            "loai_khong_gian": key,
            "tu_khoa_nhan_dien": words,
            "uu_tien": prio,
            "mac_dinh": default,
            "so_o_toi_thieu": low,
            "so_o_muc_tieu": target,
            "ma_lop_dau_cuoi": "ĐIỂM-003" if target else None,
            "chong_nuoc": wet,
            "cao_do_o_chung_m": 1.2 if wet else None,
            "so_hieu_van_ban": None,
            **_meta(),
        }
        for key, words, prio, default, low, target, wet in (
            ("OCP-KHONG", ["be", "roof", "cau thang"], 10, False, 0, 0, False),
            ("OCP-BAN-CONG", ["ban cong"], 20, False, 0, 1, True),
            ("OCP-WC", ["wc", "ve sinh"], 30, False, 1, 1, True),
            ("OCP-BEP", ["bep", "an"], 40, False, 2, 6, False),
            ("OCP-NGU", ["ngu", "bedroom"], 50, False, 2, 4, False),
            ("OCP-KHACH", ["khach", "living"], 60, False, 2, 6, False),
            ("OCP-THO", ["tho"], 70, False, 1, 3, False),
            ("OCP-GIAO-THONG", ["hanh lang", "hall"], 80, False, 1, 1, False),
            ("OCP-MAC-DINH", [], 1000, True, 1, 2, False),
        )
    ]
    outlets = [
        {
            "ma_quy_tac": key,
            "loai_noi_that": kind,
            "quy_tac_phong_ma": room,
            "muc_dich": purpose,
            "bo_tri": arrangement,
            "canh_tua": side,
            "lech_m": offset,
            "cao_do_m": height,
            "loai_o": socket,
            "chong_nuoc": wet,
            "mach_rieng": False,
            "bo_qua_khoang_cach": skip,
            "ma_lop_dau_cuoi": None,
            "so_hieu_van_ban": None,
            **_meta(),
        }
        for key, kind, room, purpose, arrangement, side, offset, height, socket, wet, skip in (
            (
                "OC-DAU-GIUONG",
                "giuong",
                None,
                "dau_giuong",
                "hai_ben",
                "ngan",
                0.15,
                0.65,
                "doi",
                False,
                False,
            ),
            (
                "OC-SOFA",
                "sofa",
                "OCP-KHACH",
                "sofa",
                "hai_ben",
                "dai",
                0.15,
                0.4,
                "doi",
                False,
                False,
            ),
            ("OC-TIVI", "ke_tivi", None, "tivi", "giua", "dai", 0.3, 0.4, "doi", False, False),
            (
                "OC-TIVI-TREO",
                "ke_tivi",
                None,
                "tivi_treo",
                "giua",
                "dai",
                0.0,
                1.2,
                "doi",
                False,
                False,
            ),
            (
                "OC-BAN-LAM-VIEC",
                "ban_lam_viec",
                None,
                "ban_lam_viec",
                "giua",
                "dai",
                0.0,
                0.9,
                "doi",
                False,
                False,
            ),
            (
                "OC-BAN-THO",
                "ban_tho",
                None,
                "ban_tho",
                "hai_ben",
                "dai",
                0.1,
                1.4,
                "doi",
                False,
                False,
            ),
            (
                "OC-MAT-BEP",
                "bep_nau",
                None,
                "mat_bep",
                "hai_ben",
                "dai",
                0.5,
                1.2,
                "doi",
                False,
                False,
            ),
            ("OC-HUT-MUI", "bep_nau", None, "hut_mui", "giua", "dai", 0.0, 1.7, "don", False, True),
            (
                "OC-TU-LANH",
                "tu_lanh",
                None,
                "tu_lanh",
                "mot_ben",
                "gan_nhat",
                0.15,
                0.4,
                "don",
                False,
                False,
            ),
            (
                "OC-LAVABO",
                "lavabo",
                None,
                "lavabo",
                "mot_ben",
                "gan_nhat",
                0.6,
                1.2,
                "doi",
                True,
                False,
            ),
        )
    ]
    return {
        "nhan_dien_noi_that": furniture,
        "quy_tac_o_cam_phong": rooms,
        "quy_tac_o_cam": outlets,
    }


def appliance_tables() -> dict[str, list[dict]]:
    """``playbook_tables()`` + quy tắc đặt điều hòa, bình nóng lạnh, quạt hút (F051), cùng giá trị với
    migration 20261216000000. Tách riêng: test cũ để Agent đặt điều hòa không có bảng này."""
    tables = playbook_tables()
    tables["lop_phu_tai"] += [
        {**tables["lop_phu_tai"][0], "ma_lop_phu_tai": key, "ten_lop_phu_tai": name}
        for key, name in (("TẢI-007", "Bình nước nóng"), ("TẢI-017", "Quạt thông gió"))
    ]
    ac = next(r for r in tables["lop_dau_cuoi"] if r["ma_lop_dau_cuoi"] == "ĐIỂM-006")
    tables["lop_dau_cuoi"] += [
        {
            **ac,
            "ma_lop_dau_cuoi": key,
            "ten_lop_dau_cuoi": name,
            "lop_phu_tai_ma": load,
            "nhom_mach": group,
        }
        for key, name, load, group in (
            ("ĐIỂM-007", "Cấp điện bình nóng lạnh", "TẢI-007", "Nước nóng"),
            ("ĐIỂM-015", "Cấp điện quạt hút", "TẢI-017", "Chiếu sáng"),
        )
    ]
    tables["quy_tac_doi_tuong"] += [
        {
            **tables["quy_tac_doi_tuong"][0],
            "ma_quy_tac": key,
            "ten_quy_tac": words[0],
            "tu_khoa_nhan_dien": words,
            "lop_dau_cuoi_ma": terminal,
            "khong_gian_thuong_gap": None,
        }
        for key, words, terminal in (
            ("NHẬN-007", ["điều hòa", "máy lạnh"], "ĐIỂM-006"),
            ("NHẬN-018", ["quạt hút"], "ĐIỂM-015"),
        )
    ]
    wall_rule = next(r for r in tables["quy_tac_cao_do_lap_dat"] if r["ma_quy_tac"] == "CDL-AC")
    tables["quy_tac_cao_do_lap_dat"] += [
        {
            **wall_rule,
            "ma_quy_tac": key,
            "loai_thiet_bi": device,
            "ma_lop_dau_cuoi": terminal,
            "vi_tri_lap": mount,
            "cao_do_lap_dat_m": height,
            "rong_m": dims[0],
            "cao_m": dims[1],
            "sau_m": dims[2],
        }
        for key, device, terminal, mount, height, dims in (
            ("CDL-WH", "appliance", "ĐIỂM-007", "tuong", 1.8, (0.4, 0.4, 0.4)),
            ("CDL-TP-WH", "junction_box", "ĐIỂM-007", "tuong", 1.8, (0.1, 0.1, 0.06)),
            ("CDL-FAN", "appliance", "ĐIỂM-015", "tran", None, (0.3, 0.2, 0.3)),
            ("CDL-TP-FAN", "junction_box", "ĐIỂM-015", "tran", None, (0.1, 0.1, 0.06)),
        )
    ]
    zone = next(r for r in tables["tham_so_thiet_ke"] if r["nhom"] == "bo_tri")
    tables["tham_so_thiet_ke"].append(
        {**zone, "ma_tham_so": "BO_TRI_VUNG_AM_CAO_M", "gia_tri_so": 2.25}
    )
    lavabo = next(r for r in tables["nhan_dien_noi_that"] if r["loai_noi_that"] == "lavabo")
    tables["nhan_dien_noi_that"].append(
        {
            **lavabo,
            "ma_quy_tac": "NT-BON-CAU",
            "loai_noi_that": "bon_cau",
            "ten": "Bồn cầu",
            "tu_khoa_nhan_dien": ["bon cau", "toilet"],
            "uu_tien": 85,
            "tham_so_khoang_cach": None,
        }
    )
    wet = ["sen_tam", "bon_tam", "lavabo", "chau_rua"]
    air = ["sen_tam", "bon_tam", "bon_cau", "bep_nau"]
    heater = ["gian_tiep_15", "gian_tiep_20", "gian_tiep_30", "truc_tiep"]
    tables["quy_tac_dat_thiet_bi"] = [
        {
            "ma_quy_tac": key,
            "nhom_thiet_bi": kind,
            "ten_thiet_bi": name,
            "ma_lop_dau_cuoi": terminal,
            "uu_tien": prio,
            "cach_lap": "tran" if height is None else "tuong",
            "cao_do_m": height,
            "cach_ben_m": gaps[0],
            "cach_tran_m": gaps[1],
            "trong_phia_truoc_m": gaps[2],
            "cach_cung_loai_m": gaps[3],
            "cach_diem_cho_m": 0.1,
            "tranh_tren_cua": kind == "binh_nong_lanh",
            "tranh_vung_am": True,
            "chi_tuong_ngoai": key == "DTB-QH-TUONG",
            "noi_that_moc": near,
            "noi_that_tranh": avoid,
            "ma_cau_hoi": question,
            "gia_tri_cho_phep": allowed,
            "ap_dung_khi_chua_tra_loi": key != "DTB-QH-TUONG",
            "so_hieu_van_ban": None,
            **_meta(),
        }
        for key, kind, name, terminal, prio, height, gaps, near, avoid, question, allowed in (
            (
                "DTB-NL-THAP",
                "binh_nong_lanh",
                "Bình nóng lạnh",
                "ĐIỂM-007",
                10,
                1.8,
                (0.1, 0.15, 0.4, 0.6),
                wet,
                ["bon_cau"],
                "P.binh_nong_lanh",
                heater,
            ),
            (
                "DTB-NL-CAO",
                "binh_nong_lanh",
                "Bình nóng lạnh",
                "ĐIỂM-007",
                20,
                2.45,
                (0.1, 0.05, 0.4, 0.6),
                wet,
                ["bon_cau"],
                "P.binh_nong_lanh",
                heater,
            ),
            (
                "DTB-DH-TUONG",
                "dieu_hoa",
                "Điều hòa",
                "ĐIỂM-006",
                30,
                2.2,
                (0.15, 0.1, 1.5, 2.0),
                [],
                ["giuong", "ban_tho", "bep_nau"],
                "KS.2_2.loai_dieu_hoa",
                ["treo_tuong", "multi"],
            ),
            (
                "DTB-QH-TRAN",
                "quat_hut",
                "Quạt hút",
                "ĐIỂM-015",
                40,
                None,
                (0.15, 0, 0, 0.4),
                air,
                [],
                "KS.2_4.kieu_quat_hut",
                ["am_tran"],
            ),
            (
                "DTB-QH-TUONG",
                "quat_hut",
                "Quạt hút",
                "ĐIỂM-015",
                50,
                2.45,
                (0.1, 0.05, 0.3, 1.0),
                air,
                [],
                "KS.2_4.kieu_quat_hut",
                ["gan_tuong"],
            ),
        )
    ]
    return tables


# Lớp đầu cuối có sẵn trên Supabase mà thiet_bi_cap_dien tham chiếu.
SUPPLY_TERMINALS = (
    ("ĐIỂM-005", "Ổ cắm bếp", "TẢI-004", "Ổ cắm bếp", "Ổ cắm"),
    ("ĐIỂM-008", "Cấp điện bếp từ", "TẢI-008", "Bếp điện", "Đấu cố định"),
    ("ĐIỂM-009", "Cấp điện máy bơm", "TẢI-012", "Máy bơm", "Đấu cố định"),
    ("ĐIỂM-010", "Cấp điện máy giặt", "TẢI-010", "Giặt sấy", "Ổ cắm chống nước"),
    ("ĐIỂM-011", "Cấp điện máy sấy", "TẢI-011", "Giặt sấy", "Ổ cắm chống nước"),
    ("ĐIỂM-013", "Cấp điện sạc xe", "TẢI-020", "Sạc xe", "Đấu cố định"),
    ("ĐIỂM-014", "Cấp điện thang máy", "TẢI-019", "Thang máy", "Đấu cố định"),
)


def one_run_tables() -> dict[str, list[dict]]:
    """``appliance_tables()`` + phiếu khảo sát + dữ liệu migration M12–M15 đọc thẳng từ file SQL."""
    tables = appliance_tables()
    survey = survey_tables()
    loads = {r["ma_lop_phu_tai"]: r for r in survey.pop("lop_phu_tai")}
    loads |= {r["ma_lop_phu_tai"]: r for r in tables["lop_phu_tai"]}
    tables["lop_phu_tai"] = [loads[k] for k in sorted(loads)]
    tables.update(survey)
    tables["lop_dau_cuoi"] += [
        {
            **tables["lop_dau_cuoi"][0],
            "ma_lop_dau_cuoi": key,
            "ten_lop_dau_cuoi": name,
            "lop_phu_tai_ma": load,
            "nhom_mach": group,
            "kieu_diem_ket_noi": point,
        }
        for key, name, load, group, point in SUPPLY_TERMINALS
    ]
    lamp = tables["den_chieu_sang"][0]
    tables["den_chieu_sang"].append(
        {**lamp, "ma_den": "DEN-OP-18W", "ten": "Đèn ốp", "cong_suat_w": 18, "quang_thong_lm": 1800}
    )
    for name, rows in migration_rows(ONE_RUN_MIGRATION).items():
        known = tables.setdefault(name, [])
        blank = dict.fromkeys(known[0] if known else ("so_hieu_van_ban",))
        known += [{**blank, **row} for row in rows]
    moved = {"OC-TIVI", "OC-TIVI-TREO", "OC-TU-LANH", "OC-HUT-MUI"}
    tables["quy_tac_o_cam"] = [r for r in tables["quy_tac_o_cam"] if r["ma_quy_tac"] not in moved]
    return tables


def lighting_tables() -> dict[str, list[dict]]:
    """Số liệu chiếu sáng thử nghiệm (F038), cùng giá trị với migration 20261210000000."""
    luminaires = [
        {
            "ma_den": key,
            "ten": key,
            "kieu_phan_bo": "truc_tiep_rong",
            "cong_suat_w": watt,
            "quang_thong_lm": lumen,
            "ty_le_khoang_cach_max": 1.5,
            "so_hieu_van_ban": None,
            "ma_lop_dau_cuoi": "ĐIỂM-001",  # F041
            **_meta(),
        }
        for key, watt, lumen in (("DEN-DL-9W", 9, 900), ("DEN-DL-12W", 12, 1200))
    ]
    factors = [
        {"kieu_phan_bo": "truc_tiep_rong", "chi_so_phong": k, "he_so_su_dung": u, **_meta()}
        for k, u in ((0.6, 0.43), (1.0, 0.58), (1.5, 0.68), (2.0, 0.74), (3.0, 0.81), (5.0, 0.87))
    ]
    standards = [
        {
            "ma_tieu_chuan": key,
            "loai_khong_gian": key,
            "tu_khoa_nhan_dien": words,
            "uu_tien": prio,
            "mac_dinh": default,
            "do_roi_lux": lux,
            "do_cao_mat_lam_viec_m": plane,
            "he_so_suy_giam": 0.8,
            "mat_do_cong_suat_max_w_m2": lpd,
            "ma_den": lum,
            "so_hieu_van_ban": None,
            **_meta(),
        }
        for key, words, prio, default, lux, plane, lpd, lum in (
            ("CS-KHONG", ["be", "roof"], 10, False, 0, 0, None, "DEN-DL-9W"),
            ("CS-BAN-CONG", ["ban cong"], 20, False, 50, 0, 5, "DEN-DL-9W"),
            ("CS-WC", ["wc", "ve sinh"], 30, False, 100, 0, 7, "DEN-DL-9W"),
            ("CS-BEP", ["bep", "an"], 40, False, 200, 0.85, 9, "DEN-DL-12W"),
            ("CS-NGU", ["ngu", "bedroom"], 50, False, 100, 0.75, 7, "DEN-DL-9W"),
            ("CS-KHACH", ["khach", "living"], 60, False, 150, 0.75, 8, "DEN-DL-12W"),
            ("CS-SANH", ["hall", "sanh"], 80, False, 100, 0, 5, "DEN-DL-9W"),
            ("CS-MAC-DINH", [], 1000, True, 100, 0.75, 7, "DEN-DL-9W"),
        )
    ]
    return {
        "den_chieu_sang": luminaires,
        "he_so_su_dung_den": factors,
        "tieu_chuan_chieu_sang": standards,
    }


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
        ("CDL-TP-AC", "junction_box", "ĐIỂM-006", "tuong", 2.2, (0.1, 0.1, 0.06)),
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
