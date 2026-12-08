"""F003 — contract dùng chung và canonical_hash (docs/architecture.md §8.2–§8.4)."""

import inspect
import math

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from contracts import common
from contracts.common import (
    Contract,
    ErrorCode,
    GlobalId,
    Issue,
    Point3,
    Severity,
    Sha256,
    ToolResult,
    ValidationReport,
    canonical_hash,
)

HASH = "a" * 64


def contract_classes() -> list[type[Contract]]:
    return [
        obj
        for _, obj in inspect.getmembers(common, inspect.isclass)
        if issubclass(obj, Contract) and obj is not Contract
    ]


def test_canonical_hash_ignores_key_order():
    a = {"b": 1, "a": {"y": [1, 2], "x": "đèn"}}
    b = {"a": {"x": "đèn", "y": [1, 2]}, "b": 1}
    assert canonical_hash(a) == canonical_hash(b)
    assert len(canonical_hash(a)) == 64


def test_canonical_hash_rounds_floats_to_6_decimals():
    assert canonical_hash({"x": 1.2345671}) == canonical_hash({"x": 1.2345674})
    assert canonical_hash({"x": 0.1 + 0.2}) == canonical_hash({"x": 0.3})
    assert canonical_hash({"x": -0.0}) == canonical_hash({"x": 0.0})
    assert canonical_hash({"x": -0.0000001}) == canonical_hash({"x": 0.0})


def test_canonical_hash_detects_difference_at_6th_decimal():
    assert canonical_hash({"x": 1.000001}) != canonical_hash({"x": 1.000002})


def test_canonical_hash_list_order_matters():
    assert canonical_hash([1, 2]) != canonical_hash([2, 1])


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_canonical_hash_rejects_nan(bad):
    with pytest.raises(ValueError):
        canonical_hash({"x": [1.0, bad]})


def test_canonical_hash_rejects_unsupported_types():
    with pytest.raises(TypeError):
        canonical_hash({"x": {1, 2}})
    with pytest.raises(TypeError):
        canonical_hash({1: "non-string key"})


def test_canonical_hash_accepts_models_like_their_json_dump():
    point = Point3(x=1.0, y=2.0, z=3.0000001)
    assert canonical_hash(point) == canonical_hash({"z": 3.0, "y": 2.0, "x": 1.0})


@pytest.mark.parametrize("cls", contract_classes(), ids=lambda c: c.__name__)
def test_models_forbid_extra_fields(cls: type[BaseModel]):
    assert cls.model_config.get("extra") == "forbid"
    with pytest.raises(ValidationError) as info:
        cls.model_validate({"__unexpected_field__": 1})
    assert any(error["type"] == "extra_forbidden" for error in info.value.errors())


def test_globalid_pattern():
    adapter = TypeAdapter(GlobalId)
    assert adapter.validate_python("2O2Fr$t4X7Zf8NOew3FLOH") == "2O2Fr$t4X7Zf8NOew3FLOH"
    for bad in ["short", "2O2Fr$t4X7Zf8NOew3FLOH1", "2O2Fr$t4X7Zf8NOew3FLO!"]:
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)


def test_sha256_pattern():
    adapter = TypeAdapter(Sha256)
    assert adapter.validate_python(HASH) == HASH
    for bad in ["A" * 64, "a" * 63, "g" * 64]:
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)


def test_toolresult_generic_roundtrip():
    result = ToolResult[Point3](
        status="partial",
        data=Point3(x=1, y=2, z=3),
        issues=[
            Issue(code=ErrorCode.GEOMETRY_MISSING, severity=Severity.WARNING, message="Thiếu trần")
        ],
    )
    dumped = result.model_dump(mode="json")
    assert dumped["issues"][0]["code"] == "GEOMETRY_MISSING"
    again = ToolResult[Point3].model_validate(dumped)
    assert again == result
    with pytest.raises(ValidationError):
        ToolResult[Point3].model_validate({"status": "ok", "data": {"x": 1, "y": 2}})
    with pytest.raises(ValidationError):
        ToolResult[Point3].model_validate({"status": "done"})


def test_validation_report_requires_sha256():
    with pytest.raises(ValidationError):
        ValidationReport(valid=True, validated_payload_hash="not-a-hash")


def test_error_codes_cover_architecture_8_5():
    expected = {
        "INVALID_TOOL_CALL",
        "TOOL_FAILED",
        "VERSION_CONFLICT",
        "STALE_SOURCE",
        "LOCK_CONFLICT",
        "IFC_SCHEMA_UNSUPPORTED",
        "GEOMETRY_MISSING",
        "PLAYBOOK_MISSING_DATA",
        "PLAYBOOK_UNVERIFIED",
        "DEVICE_UNASSIGNED",
        "CIRCUIT_OVERLOADED",
        "PHASE_UNBALANCED",
        "PANEL_LOCATION_INVALID",
        "NO_ROUTE",
        "ROUTE_THROUGH_FORBIDDEN_ZONE",
        "VOLTAGE_DROP_EXCEEDED",
        "VOLTAGE_DROP_UNRESOLVABLE",
        "OVERLOAD_COORDINATION_FAILED",
        "BREAKING_CAPACITY_INSUFFICIENT",
        "DISCONNECTION_NOT_ASSURED",
        "THERMAL_WITHSTAND_FAILED",
        "SELECTIVITY_NOT_MET",
        "CABINET_NOT_FOUND",
        "CONTAINMENT_OVERFILL",
        "IFC_WRITE_FAILED",
        "IFC_VALIDATION_FAILED",
    }
    assert expected <= {code.value for code in ErrorCode}
