"""Kiểm tra cấu trúc feature_list.json và quy tắc tối thiểu của evidence.

Chạy: uv run python scripts/validate_feature_list.py
Được gọi từ scripts/check.sh. Mã thoát 0 = hợp lệ, 1 = sai.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATUSES = {"not_started", "in_progress", "pass", "fail", "blocked"}
REQUIRED = {
    "id",
    "title",
    "phase",
    "arch_refs",
    "depends_on",
    "description",
    "acceptance_criteria",
    "verification",
    "status",
    "evidence",
    "notes",
}
BANNED_EVIDENCE = [
    r"^\s*(đã\s+)?implement(ed)?\b",
    r"\bhoạt động tốt\b",
    r"\bworking\b",
    r"^\s*(đã\s+)?test(ed)?\s+(và|and)\s+",
    r"\bcode (đã được )?thêm\b",
    r"\bcode added\b",
]
FILE_PATTERN = re.compile(r"[\w/.-]+\.(py|sql|ts|js|html|sh|json|md)\b")
CALL_PATTERN = re.compile(r"\w+(\.\w+)*\(\)")


def main() -> int:
    data = json.loads((ROOT / "feature_list.json").read_text(encoding="utf-8"))
    features = data.get("features", [])
    errors: list[str] = []
    ids = [f.get("id") for f in features]
    if len(ids) != len(set(ids)):
        errors.append("id bị trùng")
    known = set(ids)

    for feature in features:
        fid = feature.get("id", "?")
        missing = REQUIRED - feature.keys()
        if missing:
            errors.append(f"{fid}: thiếu trường {sorted(missing)}")
            continue
        if feature["status"] not in STATUSES:
            errors.append(f"{fid}: status không hợp lệ '{feature['status']}'")
        for dep in feature["depends_on"]:
            if dep not in known:
                errors.append(f"{fid}: depends_on trỏ tới id không tồn tại '{dep}'")
        verification = feature["verification"]
        if (
            not isinstance(verification, dict)
            or not {"unit", "integration", "e2e"} <= verification.keys()
        ):
            errors.append(f"{fid}: verification phải có unit/integration/e2e")
        if feature["status"] == "pass":
            evidence = feature["evidence"]
            text = evidence if isinstance(evidence, str) else " ".join(map(str, evidence))
            if len(text) < 120:
                errors.append(f"{fid}: evidence quá ngắn cho status pass")
            if not FILE_PATTERN.search(text):
                errors.append(f"{fid}: evidence không nêu file nguồn")
            if not CALL_PATTERN.search(text):
                errors.append(f"{fid}: evidence không nêu hàm/lớp dạng Name.method()")
            for pattern in BANNED_EVIDENCE:
                if re.search(pattern, text, re.IGNORECASE):
                    errors.append(f"{fid}: evidence chứa câu khẳng định chung chung ({pattern})")
            for dep in feature["depends_on"]:
                dep_status = next((f["status"] for f in features if f["id"] == dep), None)
                if dep_status != "pass":
                    errors.append(f"{fid}: pass nhưng phụ thuộc {dep} chưa pass")

    if errors:
        print("feature_list.json: KHÔNG HỢP LỆ")
        for error in errors:
            print(f"  ! {error}")
        return 1
    passed = sum(f["status"] == "pass" for f in features)
    print(f"feature_list.json: hợp lệ ({len(features)} feature, {passed} pass).")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
