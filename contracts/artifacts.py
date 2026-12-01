"""Contract kết quả IFC: gộp layer và kiểm tra (docs/architecture.md §6.3, §6.4)."""

from __future__ import annotations

from pydantic import Field

from contracts.common import Contract, Issue, Sha256


class MergeReport(Contract):
    element_counts: dict[str, int]  # lớp IFC → số phần tử do layer thêm vào
    warnings: list[str] = Field(default_factory=list)
    output_sha256: Sha256
    first_system_step_id: int  # thực thể có STEP id ≥ giá trị này do hệ thống thêm
    system_global_ids: list[str]


class IfcValidationReport(Contract):
    valid: bool  # không có lỗi ở thực thể do hệ thống sinh
    system_errors: list[Issue]
    base_warnings: list[Issue]  # lỗi có sẵn của file kiến trúc gốc: chỉ cảnh báo
    checked: list[str]
