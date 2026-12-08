"""Dòng thiết kế mạch và feeder (docs/architecture.md §11.4 ``panel_calc_currents``, §13.1).

- Mạch: ``Ptt = ΣPb × ks`` (``ks = CircuitRule.demand_factor``, trừ khi trường bị khóa);
  ``cosφ`` trung bình có trọng số Pb; 1 pha ``Ib = Ptt/(U0·cosφ)``, 3 pha ``Ptt/(√3·Un·cosφ)``.
- Feeder (cộng dồn từ dưới lên): ``Ptt = Σ Ptt_con × kđt`` với ``kđt = HE_SO_DONG_THOI_TU_TONG``
  (tủ tổng) hoặc ``HE_SO_DONG_THOI_TU_TANG`` (tủ tầng/dịch vụ); feeder 1 pha ``Ib = Ptt/(U0·cosφ)``,
  feeder 3 pha dùng pha tải nặng nhất ``Ib = P_pha_max/(U0·cosφ)``.

Thiếu số liệu → giá trị ``None`` + ``missing_data``; **không** gán 1,0 mặc định.
``PhaseLoad`` của tủ = tổng tải trực tiếp (mạch + feeder con đã nhân kđt của tủ con), chưa nhân kđt
của chính tủ đó.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from contracts.common import MissingData
from contracts.panels import (
    CalcCurrentsInput,
    CalcCurrentsOutput,
    Circuit,
    Feeder,
    Panel,
    PanelDesignContext,
    PhaseLoad,
)
from engines.circuits.common import (
    SIMULTANEITY_MAIN,
    SIMULTANEITY_STOREY,
    is_locked,
    missing_parameter,
    num_parameter,
)
from engines.load.summary import dedupe_missing, sum_or_none

PHASE_INDEX = {"L1": 0, "L2": 1, "L3": 2}


@dataclass
class PanelLoad:
    """Tải trực tiếp một tủ theo pha; ``known=False`` khi có thành phần thiếu Ptt/cosφ."""

    phases_w: list[float]
    s_va: float
    known: bool

    @property
    def p_w(self) -> float:
        return sum(self.phases_w)


def circuit_currents(
    context: PanelDesignContext, circuit: Circuit
) -> tuple[Circuit, list[MissingData]]:
    devices = {d.device_id: d for d in context.devices}
    rules = {r.circuit_group: r for r in context.circuit_rules}
    rule = rules.get(circuit.circuit_group)
    missing: list[MissingData] = []
    supply = [devices[i] for i in circuit.device_ids if i in devices and devices[i].requires_supply]
    for device_id in circuit.device_ids:
        if device_id not in devices:
            missing.append(
                MissingData(
                    entity_type="device",
                    entity_id=device_id,
                    field="device_id",
                    source="upstream",
                    reason=f"Mạch {circuit.name} chứa thiết bị không có trong ngữ cảnh",
                )
            )
    if circuit.kind == "spare" or not supply:
        updated = circuit.model_copy(
            update={"p_installed_w": 0.0, "p_demand_w": 0.0, "power_factor": None, "ib_a": 0.0}
        )
        return updated, missing

    p_installed = sum_or_none(d.p_w for d in supply)
    for device in supply:
        if device.p_w is None:
            missing.append(
                MissingData(
                    entity_type="device",
                    entity_id=device.device_id,
                    field="p_w",
                    source="upstream",
                    reason="Thiết bị chưa có công suất đặt",
                )
            )
    if is_locked(circuit.meta, "demand_factor"):
        factor = circuit.demand_factor
    else:
        factor = rule.demand_factor if rule is not None else None
    if factor is None:
        missing.append(
            MissingData(
                entity_type="circuit_rule",
                entity_id=circuit.circuit_group,
                field="demand_factor",
                source="playbook",
                reason="quy_tac_phan_mach chưa có hệ số nhu cầu cho nhóm mạch này",
            )
        )

    weighted = 0.0
    weight = 0.0
    pf_known = True
    for device in supply:
        pf = device.power_factor
        if pf is None and rule is not None:
            pf = rule.default_power_factor
        if pf is None:
            pf_known = False
            missing.append(
                MissingData(
                    entity_type="device",
                    entity_id=device.device_id,
                    field="power_factor",
                    source="playbook",
                    reason="Thiếu hệ số công suất (thiết bị và quy_tac_phan_mach)",
                )
            )
        elif device.p_w is not None:
            weighted += pf * device.p_w
            weight += device.p_w
    power_factor = weighted / weight if pf_known and weight > 0 else None

    p_demand = p_installed * factor if p_installed is not None and factor is not None else None
    ib = None
    if p_demand is not None and power_factor:
        if len(circuit.phases) == 3:
            ib = p_demand / (math.sqrt(3) * context.supply.un_v * power_factor)
        else:
            ib = p_demand / (context.supply.u0_v * power_factor)
    updated = circuit.model_copy(
        update={
            "p_installed_w": p_installed,
            "demand_factor": factor,
            "p_demand_w": p_demand,
            "power_factor": power_factor,
            "ib_a": ib,
        }
    )
    return updated, missing


def circuit_phase_vector(circuit: Circuit) -> list[float]:
    p = circuit.p_demand_w or 0.0
    if len(circuit.phases) == 3:
        return [p / 3.0] * 3
    vector = [0.0, 0.0, 0.0]
    vector[PHASE_INDEX[circuit.phases[0]]] = p
    return vector


def circuit_known(circuit: Circuit) -> bool:
    if circuit.p_demand_w is None:
        return False
    return circuit.p_demand_w == 0 or circuit.power_factor is not None


def panel_order(panels: Sequence[Panel], feeders: Sequence[Feeder]) -> list[str]:
    """Thứ tự tủ từ lá lên gốc theo feeder. ``ValueError`` khi có chu trình/tủ lạ."""
    ids = {p.panel_id for p in panels}
    children: dict[str | None, list[str]] = {}
    for feeder in feeders:
        if feeder.downstream_panel_id not in ids or (
            feeder.upstream_panel_id is not None and feeder.upstream_panel_id not in ids
        ):
            raise ValueError(f"Feeder {feeder.name} trỏ tới tủ không tồn tại")
        children.setdefault(feeder.upstream_panel_id, []).append(feeder.downstream_panel_id)
    result: list[str] = []
    state: dict[str, int] = {}

    def visit(panel_id: str) -> None:
        if state.get(panel_id) == 2:
            return
        if state.get(panel_id) == 1:
            raise ValueError("Cây tủ có chu trình")
        state[panel_id] = 1
        for child in sorted(children.get(panel_id, [])):
            visit(child)
        state[panel_id] = 2
        result.append(panel_id)

    for panel in sorted(panels, key=lambda p: p.panel_id):
        visit(panel.panel_id)
    return result


def simultaneity_factor(
    context: PanelDesignContext, panel: Panel
) -> tuple[float | None, MissingData | None]:
    code = SIMULTANEITY_MAIN if panel.role == "main" else SIMULTANEITY_STOREY
    value = num_parameter(context.parameters, code)
    if value is None:
        return None, missing_parameter(code, "Thiếu hệ số đồng thời của tủ (kỹ sư nhập)")
    return value, None


def feeder_loads(
    context: PanelDesignContext,
    panels: Sequence[Panel],
    feeders: Sequence[Feeder],
    circuits: Sequence[Circuit],
) -> tuple[list[Feeder], list[PhaseLoad], list[MissingData]]:
    """Tính feeder từ dưới lên theo pha hiện tại của mạch; trả (feeders, phase_loads, missing)."""
    by_panel = {p.panel_id: p for p in panels}
    feeder_of = {f.downstream_panel_id: f for f in feeders}
    child_feeders: dict[str, list[Feeder]] = {}
    for feeder in feeders:
        if feeder.upstream_panel_id is not None:
            child_feeders.setdefault(feeder.upstream_panel_id, []).append(feeder)
    circuits_of: dict[str, list[Circuit]] = {}
    for circuit in circuits:
        circuits_of.setdefault(circuit.panel_id, []).append(circuit)

    missing: list[MissingData] = []
    loads: dict[str, PanelLoad] = {}
    feeder_vectors: dict[str, tuple[list[float], float, bool]] = {}  # downstream → (W, VA, known)
    updated: dict[str, Feeder] = {}
    for panel_id in panel_order(panels, feeders):
        vector = [0.0, 0.0, 0.0]
        s_va = 0.0
        known = True
        for circuit in circuits_of.get(panel_id, []):
            vector = [a + b for a, b in zip(vector, circuit_phase_vector(circuit), strict=True)]
            if not circuit_known(circuit):
                known = False
            elif circuit.p_demand_w and circuit.power_factor:
                s_va += circuit.p_demand_w / circuit.power_factor
        for child in child_feeders.get(panel_id, []):
            child_vector, child_s, child_known = feeder_vectors[child.downstream_panel_id]
            vector = [a + b for a, b in zip(vector, child_vector, strict=True)]
            s_va += child_s
            known = known and child_known
        if len(by_panel[panel_id].phases) == 1:  # tủ 1 pha: mọi tải trên pha của tủ
            single = [0.0, 0.0, 0.0]
            single[PHASE_INDEX[by_panel[panel_id].phases[0]]] = sum(vector)
            vector = single
        loads[panel_id] = PanelLoad(vector, s_va, known)

        own = feeder_of.get(panel_id)
        if own is None:
            continue
        feeder = own
        if is_locked(feeder.meta, "simultaneity_factor") and feeder.simultaneity_factor is not None:
            factor: float | None = feeder.simultaneity_factor
        else:
            factor, lack = simultaneity_factor(context, by_panel[panel_id])
            if lack is not None:
                missing.append(lack)
        out_vector = list(vector)
        if len(feeder.phases) == 1:
            out_vector = [0.0, 0.0, 0.0]
            out_vector[PHASE_INDEX[feeder.phases[0]]] = sum(vector)
        if factor is not None:
            out_vector = [v * factor for v in out_vector]
            feeder_vectors[panel_id] = (out_vector, s_va * factor, known)
        else:
            feeder_vectors[panel_id] = (out_vector, s_va, False)
        p_demand = sum(out_vector) if factor is not None and known else None
        power_factor = sum(vector) / s_va if known and s_va > 0 else None
        ib = None
        if p_demand is not None and power_factor:
            phase_max = sum(out_vector) if len(feeder.phases) == 1 else max(out_vector)
            ib = phase_max / (context.supply.u0_v * power_factor)
        elif p_demand == 0:
            ib = 0.0
        updated[feeder.feeder_id] = feeder.model_copy(
            update={
                "simultaneity_factor": factor,
                "p_demand_w": p_demand,
                "power_factor": power_factor,
                "ib_a": ib,
            }
        )

    phase_loads = [
        _phase_load(panel.panel_id, loads[panel.panel_id], len(panel.phases)) for panel in panels
    ]
    return [updated[f.feeder_id] for f in feeders], phase_loads, dedupe_missing(missing)


def _phase_load(panel_id: str, load: PanelLoad, phase_count: int) -> PhaseLoad:
    l1, l2, l3 = load.phases_w
    mean = (l1 + l2 + l3) / 3.0
    unbalance = 0.0
    if phase_count == 3 and mean > 0:
        unbalance = (max(l1, l2, l3) - min(l1, l2, l3)) / mean * 100.0
    return PhaseLoad(panel_id=panel_id, l1_w=l1, l2_w=l2, l3_w=l3, unbalance_pct=unbalance)


def calc_currents(
    context: PanelDesignContext, request: CalcCurrentsInput
) -> tuple[CalcCurrentsOutput, list[MissingData]]:
    """Điền Ptt/cosφ/Ib cho mạch và feeder. ``ValueError`` khi cây tủ sai."""
    panel_ids = {p.panel_id for p in request.panels}
    missing: list[MissingData] = []
    circuits: list[Circuit] = []
    for circuit in request.circuits:
        if circuit.panel_id not in panel_ids:
            raise ValueError(f"Mạch {circuit.name} thuộc tủ không tồn tại")
        updated, lack = circuit_currents(context, circuit)
        circuits.append(updated)
        missing += lack
    feeders, _, lack = feeder_loads(context, request.panels, request.feeders, circuits)
    missing += lack
    return CalcCurrentsOutput(circuits=circuits, feeders=feeders), dedupe_missing(missing)
