"""Dựng ``PanelDesignContext`` giả lập cho test engine Phase 2 (giá trị chỉ dùng trong test)."""

from __future__ import annotations

from contracts.common import Dimensions, EntityMeta, Point3, SourceRefs
from contracts.panels import Circuit, Feeder, LoadDevice, Panel, PanelDesignContext
from contracts.playbook import CircuitRule, DesignParameter, PanelEnvelope, SupplyProfile
from contracts.project import Storey

T1, T2, T3 = "1" * 22, "2" * 22, "3" * 22
SPACE = "S" * 22


def gid(n: int) -> str:
    return f"D{n:021d}"


def storeys() -> list[Storey]:
    return [
        Storey(storey_id=T2, name="T2", elevation_m=3.6, height_m=3.6),
        Storey(storey_id=T1, name="T1", elevation_m=0.0, height_m=3.6),
        Storey(storey_id=T3, name="T3", elevation_m=7.2, height_m=None),
    ]


def supply(phases: int = 1, max_kw: float | None = None) -> SupplyProfile:
    return SupplyProfile(
        supply_profile_id="NC-1P" if phases == 1 else "NC-3P",
        name="Nguồn test",
        phases=phases,
        u0_v=230.0,
        un_v=230.0 if phases == 1 else 400.0,
        frequency_hz=50.0,
        earthing_system="TT",
        max_demand_kw=max_kw,
        verification_status="Cần xác minh",
    )


def rule(group: str, df: float | None, pf: float | None = 0.9) -> CircuitRule:
    return CircuitRule(
        circuit_group=group,
        kind="lighting" if group == "Chiếu sáng" else "socket",
        dedicated=False,
        max_points=10,
        max_p_w=2000.0,
        demand_factor=df,
        default_power_factor=pf,
        min_phase_mm2=1.5,
        min_in_a=None,
        default_curve="C",
        allowed_curves=["B", "C"],
        voltage_drop_limit_pct=None,
        mixable_with=[],
        verification_status="Cần xác minh",
    )


def envelope(role: str, phases: int = 1, mounting: str = "recessed", w: float = 0.4):
    return PanelEnvelope(
        panel_role=role,
        phases=phases,
        mounting=mounting,
        dimensions_m=Dimensions(width_m=w, height_m=0.5, depth_m=0.12),
        verification_status="Cần xác minh",
    )


def combine_param(value: str | None) -> list[DesignParameter]:
    if value is None:
        return []
    return [
        DesignParameter(
            code="TU_TONG_KIEM_TU_TANG",
            group="phan_mach",
            value_num=None,
            value_text=value,
            unit=None,
            description="Tủ tổng kiêm tủ tầng",
            standard_ref=None,
            verification_status="Cần xác minh",
        )
    ]


def device(n, storey, x, y, group="Ổ cắm", p_w=1000.0, pf=None, supply_=True):
    return LoadDevice(
        device_id=f"dev-{n:03d}",
        ifc_global_id=gid(n),
        space_id=SPACE,
        space_type="phong_ngu",
        storey_id=storey,
        position_m=Point3(x=x, y=y, z={T1: 0.3, T2: 3.9, T3: 7.5}[storey]),
        requires_supply=supply_,
        load_class_id="LPT-OC" if supply_ else None,
        terminal_class_id=None,
        circuit_group=group if supply_ else None,
        p_w=p_w if supply_ else None,
        power_factor=pf,
    )


def default_devices() -> list[LoadDevice]:
    return [
        device(1, T1, 0.0, 0.0, p_w=1000.0),
        device(2, T1, 4.0, 0.0, group="Chiếu sáng", p_w=200.0),
        device(3, T2, 0.0, 4.0, p_w=1000.0),
        device(4, T2, 2.0, 4.0, group="Bơm nước", p_w=750.0),
        device(5, T1, 1.0, 1.0, supply_=False),  # công tắc
    ]


def context(
    devices=None,
    rules=None,
    params=("true",),
    envelopes=None,
    phases: int = 1,
    max_kw: float | None = None,
) -> PanelDesignContext:
    return PanelDesignContext(
        context_id="ctx-1",
        source_refs=SourceRefs(
            project_id="proj-1",
            architecture_file_id="file-1",
            model_revision="m" * 8,
            playbook_revision="a" * 64,
        ),
        supply=supply(phases, max_kw),
        devices=default_devices() if devices is None else devices,
        storeys=storeys(),
        circuit_rules=(
            [rule("Ổ cắm", 0.5), rule("Chiếu sáng", 1.0), rule("Bơm nước", 0.8, 0.8)]
            if rules is None
            else rules
        ),
        panel_envelopes=(
            [envelope(r, phases) for r in ("main", "storey", "sub")]
            if envelopes is None
            else envelopes
        ),
        parameters=combine_param(params[0] if params else None),
    )


# --- F013: mạch, tủ, feeder dựng tay ----------------------------------------------------------


def param(code: str, value: float) -> DesignParameter:
    return DesignParameter(
        code=code,
        group="phan_mach",
        value_num=value,
        value_text=None,
        unit=None,
        description=code,
        standard_ref=None,
        verification_status="Cần xác minh",
    )


def meta(locked: tuple[str, ...] = ()) -> EntityMeta:
    return EntityMeta(
        origin="engineer" if locked else "rule",
        locked_fields=list(locked),
        inputs_fingerprint="b" * 64,
        updated_in_version=1,
    )


def panel(panel_id: str, role: str = "main", phases: int = 1, storey: str = T1) -> Panel:
    return Panel(
        panel_id=panel_id,
        name=f"TĐ-{panel_id}",
        role=role,
        storey_id=storey,
        served_storey_ids=[storey],
        phases=["L1", "L2", "L3"] if phases == 3 else ["L1"],
        envelope_m=Dimensions(width_m=0.4, height_m=0.5, depth_m=0.12),
        location=None,
        meta=meta(),
    )


def feeder(downstream: str, upstream: str | None = None, phases: int = 1) -> Feeder:
    return Feeder(
        feeder_id=f"f-{downstream}",
        name=f"{upstream or 'Nguồn'} → {downstream}",
        upstream_panel_id=upstream,
        downstream_panel_id=downstream,
        phases=["L1", "L2", "L3"] if phases == 3 else ["L1"],
        p_installed_w=0.0,
        simultaneity_factor=None,
        p_demand_w=None,
        power_factor=None,
        ib_a=None,
        meta=meta(),
    )


def circuit(
    number: int,
    panel_id: str = "P",
    p_demand: float | None = 1000.0,
    phases: tuple[str, ...] = ("L1",),
    locked: tuple[str, ...] = (),
    group: str = "Ổ cắm",
    device_ids: tuple[str, ...] = (),
    kind: str = "socket",
    pf: float | None = 0.9,
) -> Circuit:
    return Circuit(
        circuit_id=f"c-{panel_id}-{number:02d}",
        panel_id=panel_id,
        name=f"C{number}",
        number=number,
        kind=kind,
        circuit_group=group,
        device_ids=list(device_ids),
        phases=list(phases),
        p_installed_w=p_demand,
        demand_factor=1.0,
        p_demand_w=p_demand,
        power_factor=pf,
        ib_a=None,
        rcd_group_id=None,
        dedicated=kind == "dedicated",
        meta=meta(locked),
    )
