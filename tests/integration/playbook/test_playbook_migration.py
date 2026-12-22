"""F006 — migration playbook đích (docs/architecture.md §14.3–§14.6) trên Supabase project test.

Đọc catalog Postgres (`information_schema`, `pg_*`) bằng DB URL của project test (qua guard
`cloud_config`); PostgREST không truy vấn được catalog. Mọi thao tác ghi thử nằm trong transaction
và luôn rollback, không để lại dữ liệu.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

pytestmark = pytest.mark.cloud

ROOT = Path(__file__).resolve().parents[3]
ASSUMPTIONS_DOC = ROOT / "docs" / "playbook-assumptions.md"

# Bảng lớp tính toán (§14.3) → cột trạng thái kiểm chứng.
CALC_TABLES: dict[str, str] = {
    "cau_hinh_cong_trinh": "trang_thai_du_lieu",
    "lop_phu_tai": "tinh_trang_kiem_chung",
    "lop_dau_cuoi": "tinh_trang_kiem_chung",
    "quy_tac_doi_tuong": "tinh_trang_kiem_chung",
    "quy_tac_phong": "tinh_trang_kiem_chung",
    "tu_phan_phoi": "tinh_trang_kiem_chung",
    "thiet_bi_dong_cat": "tinh_trang_kiem_chung",
    "danh_muc_day_cap": "tinh_trang_kiem_chung",
    "dau_noi_dien": "tinh_trang_kiem_chung",
    "nguon_cap": "tinh_trang_kiem_chung",
    "tham_so_thiet_ke": "tinh_trang_kiem_chung",
    "quy_tac_phan_mach": "tinh_trang_kiem_chung",
    "quy_tac_bao_ve_dong_ro": "tinh_trang_kiem_chung",
    "quy_tac_vi_tri_tu": "tinh_trang_kiem_chung",
    "kich_thuoc_tu_du_kien": "tinh_trang_kiem_chung",
    "phuong_phap_lap_dat": "tinh_trang_kiem_chung",
    "kha_nang_mang_dong_cap": "tinh_trang_kiem_chung",
    "he_so_hieu_chinh_nhiet_do": "tinh_trang_kiem_chung",
    "he_so_nhom_mach": "tinh_trang_kiem_chung",
    "quy_tac_tuyen_day": "tinh_trang_kiem_chung",
    "ong_luon_day": "tinh_trang_kiem_chung",
    "mang_cap": "tinh_trang_kiem_chung",
    "phu_kien_tuyen": "tinh_trang_kiem_chung",
    "quy_tac_cao_do_lap_dat": "tinh_trang_kiem_chung",  # F010
    "den_chieu_sang": "tinh_trang_kiem_chung",  # F038
    "he_so_su_dung_den": "tinh_trang_kiem_chung",  # F038
    "tieu_chuan_chieu_sang": "tinh_trang_kiem_chung",  # F038
    # F036 phiếu khảo sát (20261208000000)
    "muc_khao_sat": "tinh_trang_kiem_chung",
    "cau_hoi_khao_sat": "tinh_trang_kiem_chung",
    "lua_chon_khao_sat": "tinh_trang_kiem_chung",
    "quy_tac_dien_san": "tinh_trang_kiem_chung",
    # F045, F046, F051, M12–M15 (20261213000000..20261217000000)
    "nhan_dien_noi_that": "tinh_trang_kiem_chung",
    "quy_tac_o_cam": "tinh_trang_kiem_chung",
    "quy_tac_o_cam_phong": "tinh_trang_kiem_chung",
    "quy_tac_dat_thiet_bi": "tinh_trang_kiem_chung",
    "thiet_bi_cap_dien": "tinh_trang_kiem_chung",
    "den_theo_loai_tran": "tinh_trang_kiem_chung",
    "loai_cong_tac": "tinh_trang_kiem_chung",
    "quy_tac_cong_tac_phong": "tinh_trang_kiem_chung",
}

# Hậu tố đơn vị (§0.2). `_ma` = mA; cột khóa ngoại kiểu "..._ma" (mã) bị loại riêng.
UNIT_SUFFIX = re.compile(
    r"_(m|mm|mm2|m2|a|ka|v|w|kw|kva|pct|hz|ma|mohm|ohm|ohm_km|ohm_m|ohm_mm2_m|a2s|c)$"
)
NUMERIC_TYPES = {"numeric", "integer", "bigint", "smallint", "double precision", "real"}

# Khóa dùng để đối chiếu dòng giả định với docs/playbook-assumptions.md.
ASSUMPTION_KEYS: dict[str, str] = {
    "nguon_cap": "ma_nguon",
    "tham_so_thiet_ke": "ma_tham_so",
    "quy_tac_phong": "loai_khong_gian",
    "lop_phu_tai": "ma_lop_phu_tai",
    "quy_tac_doi_tuong": "ma_quy_tac",
    "lop_dau_cuoi": "ma_lop_dau_cuoi",
    "cau_hinh_cong_trinh": "ma_cau_hinh",
    "thiet_bi_dong_cat": "ma_thiet_bi",
    "tu_phan_phoi": "ma_tu",
    "danh_muc_day_cap": "ma_cap",
    "quy_tac_cao_do_lap_dat": "ma_quy_tac",
    "den_chieu_sang": "ma_den",  # F038
    "he_so_su_dung_den": "kieu_phan_bo || '@' || chi_so_phong",  # F038
    "tieu_chuan_chieu_sang": "ma_tieu_chuan",  # F038
    # Bảng Phase 2/3 seed giả định ở 20261203000001 (khóa ghép nối bằng '/').
    "quy_tac_phan_mach": "nhom_mach",
    "quy_tac_bao_ve_dong_ro": "ma_quy_tac",
    "quy_tac_vi_tri_tu": "ma_quy_tac",
    "kich_thuoc_tu_du_kien": "vai_tro_tu || '/' || so_pha || '/' || kieu_lap_dat",
    "quy_tac_tuyen_day": "vung",
    "phuong_phap_lap_dat": "ma_phuong_phap",
    "kha_nang_mang_dong_cap": (
        "vat_lieu || '/' || cach_dien || '/' || so_loi_mang_tai || '/' || ma_phuong_phap "
        "|| '/' || tiet_dien_mm2"
    ),
    "he_so_hieu_chinh_nhiet_do": "cach_dien || '/' || moi_truong || '/' || nhiet_do_c",
    "he_so_nhom_mach": "kieu_bo_tri || '/' || so_mach",
    "ong_luon_day": "ma_ong",
    "mang_cap": "ma_mang",
    "phu_kien_tuyen": "ma_phu_kien",
    # Khóa = khóa chính của bảng (muc_khao_sat không có dòng giả định).
    "cau_hoi_khao_sat": "ma_cau_hoi",
    "lua_chon_khao_sat": "ma_cau_hoi || '/' || gia_tri",
    "quy_tac_dien_san": "ma_quy_tac",
    "nhan_dien_noi_that": "ma_quy_tac",
    "quy_tac_o_cam": "ma_quy_tac",
    "quy_tac_o_cam_phong": "ma_quy_tac",
    "quy_tac_dat_thiet_bi": "ma_quy_tac",
    "thiet_bi_cap_dien": "ma_quy_tac",
    "den_theo_loai_tran": "loai_tran",
    "loai_cong_tac": "ma_loai",
    "quy_tac_cong_tac_phong": "ma_quy_tac",
}

# Số dòng sinh từ dữ liệu cũ (migration 20261111000001): thiết bị 79 + mô đun 55 − 48 cặp gộp.
# tu_phan_phoi: 42 dòng cũ + 54 dòng thêm ở 20261203000001 (bản lắp nổi, tủ phụ, tủ tổng 48 ô).
EXPECTED_ROWS = {
    "thiet_bi_dong_cat": 86,
    "tu_phan_phoi": 96,
    "danh_muc_day_cap": 40,
    "dau_noi_dien": 24,
}


@pytest.fixture
def db(cloud_config) -> Iterator[psycopg.Connection]:
    with psycopg.connect(cloud_config.db_url, autocommit=False, connect_timeout=30) as conn:
        try:
            yield conn
        finally:
            conn.rollback()


def _rows(conn: psycopg.Connection, sql: str, params: tuple | None = None) -> list[tuple]:
    return conn.execute(sql, params).fetchall()


def test_calc_tables_numeric_columns(db):
    tables = list(CALC_TABLES)
    existing = {
        r[0]
        for r in _rows(
            db,
            "select table_name from information_schema.tables "
            "where table_schema = 'public' and table_name = any(%s)",
            (tables,),
        )
    }
    assert existing == set(tables), f"thiếu bảng: {set(tables) - existing}"

    fk_columns = {
        (r[0], r[1])
        for r in _rows(
            db,
            """select tc.table_name, kcu.column_name
               from information_schema.table_constraints tc
               join information_schema.key_column_usage kcu
                 on kcu.constraint_name = tc.constraint_name and kcu.table_schema = tc.table_schema
               where tc.table_schema = 'public' and tc.constraint_type = 'FOREIGN KEY'""",
        )
    }
    columns = _rows(
        db,
        "select table_name, column_name, data_type from information_schema.columns "
        "where table_schema = 'public' and table_name = any(%s)",
        (tables,),
    )
    unit_columns = [
        (t, c, dt) for t, c, dt in columns if UNIT_SUFFIX.search(c) and (t, c) not in fk_columns
    ]
    wrong = [(t, c, dt) for t, c, dt in unit_columns if dt not in NUMERIC_TYPES]
    assert wrong == [], f"cột có hậu tố đơn vị nhưng không phải số: {wrong}"
    # Không pass rỗng: các cột trước đây là text (hoặc mới thêm) phải được quét và là số.
    scanned = {(t, c) for t, c, _ in unit_columns}
    assert {
        ("dau_noi_dien", "dong_dien_cho_phep_a"),
        ("thiet_bi_dong_cat", "kha_nang_cat_ka"),
        ("thiet_bi_dong_cat", "dien_ap_dinh_muc_v"),
        ("thiet_bi_dong_cat", "dong_ro_ma"),
        ("quy_tac_phong", "cao_do_lap_dat_m"),
        ("nguon_cap", "dien_ap_pha_v"),
        ("kha_nang_mang_dong_cap", "iz_a"),
    } <= scanned
    assert not any(
        c == "dien_ap_goi_y_v" for _, c, _ in columns
    )  # đổi tên: cột mô tả, không phải số

    by_table: dict[str, set[str]] = {}
    for t, c, _ in columns:
        by_table.setdefault(t, set()).add(c)
    for table, status_col in CALC_TABLES.items():
        assert status_col in by_table[table], f"{table} thiếu cột trạng thái"
        assert "ghi_chu_gia_dinh" in by_table[table], f"{table} thiếu ghi_chu_gia_dinh"


def test_calc_tables_rls_read_only(db):
    rows = _rows(
        db,
        """select c.relname, c.relrowsecurity,
                  coalesce(array_agg(p.polcmd::text) filter (where p.polname is not null), '{}')
           from pg_class c
           join pg_namespace n on n.oid = c.relnamespace and n.nspname = 'public'
           left join pg_policy p on p.polrelid = c.oid
           where c.relname = any(%s)
           group by c.relname, c.relrowsecurity""",
        (list(CALC_TABLES),),
    )
    assert len(rows) == len(CALC_TABLES)
    for name, rls, cmds in rows:
        assert rls, f"{name} chưa bật RLS"
        assert cmds == ["r"], f"{name} phải chỉ có policy select, có {cmds}"


def test_legacy_rows_migrated_with_status(db):
    for table, expected in EXPECTED_ROWS.items():
        assert _rows(db, f"select count(*) from {table}")[0][0] == expected, table

    # Dòng thiếu số bắt buộc (§14.6) phải 'Cần xác minh' — dữ liệu cũ không có số nên toàn bộ là CXM.
    missing_checks = {
        "thiet_bi_dong_cat": "so_mo_dun is null or dien_ap_dinh_muc_v is null or tieu_chuan is null "
        "or (loai in ('mcb','mccb','rcbo') and kha_nang_cat_ka is null)",
        "tu_phan_phoi": "so_mo_dun is null or dong_thanh_cai_a is null or kieu_lap_dat is null "
        "or rong_mm is null or cao_mm is null or sau_mm is null",
        "danh_muc_day_cap": "so_loi is null or duong_kinh_ngoai_mm is null or r20_ohm_km is null "
        "or he_so_k is null or nhiet_do_lam_viec_max_c is null or dien_ap_danh_dinh is null",
        "dau_noi_dien": "dong_dien_cho_phep_a is null",
    }
    for table, where in missing_checks.items():
        missing, bad = _rows(
            db,
            f"select count(*), count(*) filter (where tinh_trang_kiem_chung <> 'Cần xác minh') "
            f"from {table} where {where}",
        )[0]
        # 20261203000001 điền đủ số giả định cho thiết bị/tủ/cáp; chỉ dau_noi_dien còn thiếu.
        if table == "dau_noi_dien":
            assert missing > 0, table
        assert bad == 0, f"{table}: {bad} dòng thiếu số nhưng không 'Cần xác minh'"

    # Giá trị số chuyển được vẫn giữ; text gốc lưu trong ghi_chu.
    assert _rows(
        db,
        "select vai_tro, so_pha, so_mo_dun, dong_thanh_cai_a from tu_phan_phoi "
        "where ma_tu = 'TỦ-CHÍNH-1P-40A-18Ô'",
    ) == [(["main"], 1, 18, 40)]
    assert _rows(
        db,
        "select vat_lieu, cach_dien, so_loi, tiet_dien_pha_mm2::float from danh_muc_day_cap "
        "where ma_cap = 'DÂY-CU-2_5-NHỰA-ĐƠN'",
    ) == [("Cu", "PVC", 1, 2.5)]
    no_note = _rows(
        db,
        "select count(*) from thiet_bi_dong_cat where ghi_chu not like '%dữ liệu cũ%' "
        "and ghi_chu not like '%Gộp từ mo_dun_thiet_bi%'",
    )[0][0]
    assert no_note == 0


def test_module_table_removed_and_merged(db):
    assert _rows(db, "select to_regclass('public.mo_dun_thiet_bi')")[0][0] is None
    merged = _rows(
        db, "select count(*) from thiet_bi_dong_cat where ghi_chu like '%Gộp từ mo_dun_thiet_bi%'"
    )[0][0]
    assert merged == 55  # mọi dòng mo_dun_thiet_bi cũ có chỗ trong bảng mới
    got = dict(
        _rows(
            db,
            "select ma_thiet_bi, so_mo_dun::float from thiet_bi_dong_cat "
            "where ma_thiet_bi in ('MCB-1P-16A', 'MCB-4P-63A', 'RCCB-4P-80A', 'SPD-2P', 'MCB-4P-6A')",
        )
    )
    # MCB 1 cực 18 mm → 1 mô đun; RCCB 80 A chỉ có trong bảng mô đun; MCB 4P 6 A chỉ có ở bảng thiết bị.
    # SPD-2P, MCB-4P-6A không có số mô đun từ dữ liệu cũ; 20261203000001 giả định = số cực.
    assert got == {
        "MCB-1P-16A": 1.0,
        "MCB-4P-63A": 4.0,
        "RCCB-4P-80A": 4.0,
        "SPD-2P": 2.0,
        "MCB-4P-6A": 4.0,
    }
    assert (
        _rows(
            db,
            "select count(*) from thiet_bi_dong_cat where ma_thiet_bi in ('SPD-2P', 'MCB-4P-6A') "
            "and ghi_chu_gia_dinh like 'Giả định MVP:%'",
        )[0][0]
        == 2
    )


def test_status_domain_rejects_unknown_value(db):
    insert = (
        "insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, mo_ta, tinh_trang_kiem_chung) "
        "values (%s, 'vong_lap', 1, 'pytest', %s)"
    )
    with db.transaction(force_rollback=True):
        db.execute(insert, ("PYTEST_DA_PHE_DUYET", "Đã phê duyệt"))  # giá trị mới của domain
        with pytest.raises(psycopg.errors.CheckViolation):
            with db.transaction():
                db.execute(insert, ("PYTEST_SAI", "Đã duyệt"))


def test_row_missing_numbers_cannot_be_approved(db):
    with db.transaction(force_rollback=True):
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute(
                "update thiet_bi_dong_cat set tinh_trang_kiem_chung = 'Đã phê duyệt' "
                "where ma_thiet_bi = 'MCB-1P-16A'"
            )


def _doc_assumptions() -> set[tuple[str, str]]:
    text = ASSUMPTIONS_DOC.read_text(encoding="utf-8")
    section = text.split("## Danh sách giá trị giả định", 1)[1]
    found: set[tuple[str, str]] = set()
    for line in section.splitlines():
        match = re.match(r"^\| `([a-z_]+)` \| `([^`]+)` \|", line)
        if match:
            found.add((match.group(1), match.group(2)))
    return found


def test_assumed_values_are_flagged(db):
    tables = [
        r[0]
        for r in _rows(
            db,
            "select table_name from information_schema.columns "
            "where table_schema = 'public' and column_name = 'ghi_chu_gia_dinh'",
        )
    ]
    in_db: set[tuple[str, str]] = set()
    for table in tables:
        status_col = CALC_TABLES[table]
        rows = (
            _rows(
                db,
                f"select {ASSUMPTION_KEYS[table]}, {status_col}, ghi_chu_gia_dinh from {table} "
                "where ghi_chu_gia_dinh is not null",
            )
            if table in ASSUMPTION_KEYS
            else _rows(
                db,
                f"select null, null, ghi_chu_gia_dinh from {table} where ghi_chu_gia_dinh is not null",
            )
        )
        assert table in ASSUMPTION_KEYS or rows == [], (
            f"{table} có giả định nhưng chưa khai báo khóa"
        )
        for key, status, note in rows:
            assert status == "Cần xác minh", (table, key)
            assert note.startswith("Giả định MVP:"), (table, key)
            in_db.add((table, key))

    documented = _doc_assumptions()
    # 73 (F006) + 10 cao độ theo thiết bị (F010) + 456 dữ liệu test pipeline (20261203000001)
    # + 418 từ migration sau đó: phiếu khảo sát F036 (lua_chon 132, quy_tac_dien_san 66,
    # cau_hoi 47, TẢI-022..029), F038–F051, M12–M15 (bảng ổ cắm, công tắc, đèn, thiết bị)
    # + 11 sửa sau chạy thử 2026-12-23 (RCD-HE-TT, 10 quy tắc CDL-TP-* điểm chờ).
    assert len(in_db) == 968
    assert in_db == documented, {
        "thiếu trong docs": sorted(in_db - documented),
        "thừa trong docs": sorted(documented - in_db),
    }


def test_assumption_requires_unverified_status(db):
    with db.transaction(force_rollback=True):
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute(
                "update nguon_cap set tinh_trang_kiem_chung = 'Đã phê duyệt' where ma_nguon = 'LUOI-1P-TT'"
            )


def test_phase01_seed_available(db):
    """Seed tối thiểu Phase 0–1 (U1): nguồn cấp, hệ số công suất, cao độ, nhận diện hộp kỹ thuật."""
    assert {r[0] for r in _rows(db, "select ma_nguon from nguon_cap")} == {
        "LUOI-1P-TT",
        "LUOI-1P-TNCS",
        "LUOI-3P-TT",
        "LUOI-3P-TNCS",
    }
    assert (
        _rows(
            db,
            "select count(*) from lop_phu_tai where he_so_cong_suat is null and ma_lop_phu_tai <> 'TẢI-021'",
        )[0][0]
        == 0
    )
    assert (
        _rows(db, "select count(*) from quy_tac_phong where cao_do_lap_dat_m is null")[0][0] == 1
    )  # Giếng trời, cố ý không giả định
    shaft = _rows(
        db,
        "select lop_dau_cuoi_ma, khong_gian_thuong_gap from quy_tac_doi_tuong "
        "where ma_quy_tac in ('NHẬN-016', 'NHẬN-017') order by ma_quy_tac",
    )
    assert shaft == [(None, "Hộp kỹ thuật"), (None, "Cầu thang")]
    # Hệ số đồng thời "kỹ sư nhập": người dùng cho giả định (2026-12-03, 20261203000001) — phải
    # mang cờ giả định để engine phát PLAYBOOK_UNVERIFIED.
    assert (
        _rows(
            db,
            "select count(*) from tham_so_thiet_ke where ma_tham_so like 'HE_SO_DONG_THOI_%' "
            "and tinh_trang_kiem_chung = 'Cần xác minh' and ghi_chu_gia_dinh like 'Giả định MVP:%'",
        )[0][0]
        == 3
    )
