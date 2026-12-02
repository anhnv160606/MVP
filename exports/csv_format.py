"""Định dạng CSV chung của §15.3–15.4: UTF-8 có BOM, phân cách ``,``, dấu thập phân ``.``.

Tất định: cùng dữ liệu → cùng byte (thứ tự dòng do caller sắp, số làm tròn cố định, xuống dòng LF).
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Iterable, Mapping, Sequence

from contracts.common import ErrorCode

BOM = chr(0xFEFF)  # Excel nhận UTF-8 và hiển thị đúng tiếng Việt
DECIMALS = 3


class ExportDataError(Exception):
    """Dữ liệu không đủ để xuất (ví dụ playbook thiếu tham số); tầng tool đổi sang ``StoreConflict``."""

    def __init__(self, code: ErrorCode, message: str, details: Mapping[str, object] | None = None):
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})


def fmt(value: object) -> str:
    """Giá trị ô CSV: None → rỗng, bool → ``true``/``false``, số thực làm tròn, bỏ số 0 thừa."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        text = f"{round(value, DECIMALS):.{DECIMALS}f}".rstrip("0").rstrip(".")
        return "0" if text in ("-0", "") else text
    return str(value)


def write_csv(columns: Sequence[str], rows: Iterable[Mapping[str, object]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([fmt(row.get(column)) for column in columns])
    return (BOM + buffer.getvalue()).encode("utf-8")
