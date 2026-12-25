"""Dựng IFC4 từ mặt bằng DXF bằng dòng lệnh (không cần Workbench, không chạm database).

    uv run python scripts/dxf_to_ifc.py <tầng1.dxf> [<tầng2.dxf> …] -o nha.ifc

Giá trị bản vẽ thiếu được thay bằng giá trị giả định và in ra; trên Workbench kỹ sư phải xác nhận.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dxf_engine.reading import DxfError  # noqa: E402
from dxf_engine.recognize import recognize  # noqa: E402
from ifc_engine.building_writer import write_building  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dxf", type=Path, nargs="+")
    parser.add_argument("-o", "--out", type=Path, required=True)
    parser.add_argument("--layer", action="append", default=[], metavar="TÊN=VAI_TRÒ")
    args = parser.parse_args()
    roles = dict(i.rsplit("=", 1) for i in args.layer)
    try:
        draft, _ = recognize([(p.name, p.read_bytes()) for p in args.dxf], roles)
    except DxfError as error:
        print(f"LỖI {error.code}: {error.message}")
        return 1
    for issue in draft.issues:
        print(f"{'LỖI' if issue.severity == 'error' else 'cảnh báo'} {issue.code}: {issue.message}")
    if draft.blocked:
        return 1
    for s in draft.storeys:
        rooms = sum(bool(r.name) for r in s.rooms)
        print(f"{s.name}: {len(s.walls)} tường, {len(s.openings)} cửa, {rooms} phòng")
    write_building(draft, args.out, args.out.stem)
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
