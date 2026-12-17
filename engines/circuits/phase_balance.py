"""Cân pha (docs/architecture.md §11.4 ``panel_balance_phases``).

- Tủ 1 pha (nguồn 1 pha): mọi mạch nhận pha của tủ (``["L1"]``), ``unbalance_pct=0``.
- Tủ 3 pha: mạch 3 pha nhận ``["L1","L2","L3"]``; mạch 1 pha gán tham lam giảm dần (Ptt giảm dần,
  vào pha đang nhẹ nhất của tủ, hòa → L1 < L2 < L3). Mạch có ``phases`` trong ``locked_fields`` giữ
  nguyên. Feeder 1 pha tới tủ con là một tải 1 pha ở tủ cha, cân cùng các mạch.
- Sau khi xếp, thử chuyển một tải sang pha khác hoặc đổi chỗ hai tải (``_improve``, M20); chỉ nhận khi
  độ lệch giảm, dừng khi không giảm được nữa.
- Lệch pha > ``LECH_PHA_MAX_PCT`` → ``PHASE_UNBALANCED`` (cảnh báo).

Tủ được cân từ lá lên gốc để tải tủ con đã biết khi cân tủ cha. Khi thiếu hệ số đồng thời của tủ
con, tải tủ con dùng để xếp pha là tổng Ptt chưa nhân kđt (feeder vẫn ``None``).
"""

from __future__ import annotations

from contracts.common import ErrorCode, Issue, MissingData, PhaseName, Severity
from contracts.panels import (
    BalancePhasesInput,
    BalancePhasesOutput,
    Feeder,
    PanelDesignContext,
)
from engines.circuits.common import (
    MAX_PHASE_UNBALANCE_PCT,
    is_locked,
    missing_parameter,
    num_parameter,
)
from engines.circuits.currents import (
    PHASE_INDEX,
    circuit_phase_vector,
    feeder_loads,
    panel_order,
    simultaneity_factor,
)
from engines.load.summary import dedupe_missing

_PHASES: tuple[PhaseName, PhaseName, PhaseName] = ("L1", "L2", "L3")


def _improve(weights: list[float], placed: list[int], loads: list[float]) -> None:
    """Giảm (max − min) bằng cách chuyển một tải hoặc đổi chỗ hai tải; sửa ``placed``, ``loads`` tại chỗ."""

    def spread(changes: dict[int, float]) -> float:
        values = [loads[i] + changes.get(i, 0.0) for i in range(3)]
        return max(values) - min(values)

    while True:
        current = spread({})
        options: list[
            tuple[float, int, int, int]
        ] = []  # (độ lệch mới, tải, tải đổi chỗ | -1, pha mới)
        for i, weight in enumerate(weights):
            for phase in range(3):
                if phase != placed[i]:
                    options.append((spread({placed[i]: -weight, phase: weight}), i, -1, phase))
            for j in range(i + 1, len(weights)):
                if placed[j] != placed[i]:
                    delta = weights[j] - weight
                    options.append((spread({placed[i]: delta, placed[j]: -delta}), i, j, placed[j]))
        if not options:
            return
        best, i, j, phase = min(options)
        if best >= current - 1e-6:
            return
        source = placed[i]
        loads[source] -= weights[i]
        loads[phase] += weights[i]
        placed[i] = phase
        if j >= 0:
            loads[phase] -= weights[j]
            loads[source] += weights[j]
            placed[j] = source


def balance_phases(
    context: PanelDesignContext, request: BalancePhasesInput
) -> tuple[BalancePhasesOutput, list[MissingData], list[Issue]]:
    """Gán pha cho mạch/feeder 1 pha; trả (output, missing_data, issues)."""
    panels = {p.panel_id: p for p in request.panels}
    for circuit in request.circuits:
        if circuit.panel_id not in panels:
            raise ValueError(f"Mạch {circuit.name} thuộc tủ không tồn tại")
    issues: list[Issue] = []
    missing: list[MissingData] = []
    circuits = {c.circuit_id: c for c in request.circuits}
    feeders = {f.feeder_id: f for f in request.feeders}
    feeder_of = {f.downstream_panel_id: f.feeder_id for f in request.feeders}
    child_feeders: dict[str, list[str]] = {}
    for feeder in request.feeders:
        if feeder.upstream_panel_id is not None:
            child_feeders.setdefault(feeder.upstream_panel_id, []).append(feeder.feeder_id)

    totals: dict[str, list[float]] = {}  # tải theo pha (đã nhân kđt nếu có) đi lên tủ cha
    for panel_id in panel_order(request.panels, request.feeders):
        panel = panels[panel_id]
        own = sorted(
            (c for c in circuits.values() if c.panel_id == panel_id),
            key=lambda c: (c.number, c.circuit_id),
        )
        loads = [0.0, 0.0, 0.0]
        if len(panel.phases) == 1:
            phase = panel.phases[0]
            for circuit in own:
                if circuit.phases != [phase]:
                    if is_locked(circuit.meta, "phases"):
                        issues.append(
                            Issue(
                                code=ErrorCode.LOCK_CONFLICT.value,
                                severity=Severity.WARNING,
                                message=f"Tủ 1 pha: pha khóa của {circuit.name} được đặt về {phase}",
                                entity_type="circuit",
                                entity_id=circuit.circuit_id,
                            )
                        )
                    circuits[circuit.circuit_id] = circuit.model_copy(update={"phases": [phase]})
            for feeder_id in child_feeders.get(panel_id, []):
                child = feeders[feeder_id]
                if child.phases != [phase]:
                    feeders[feeder_id] = child.model_copy(update={"phases": [phase]})
            loads[PHASE_INDEX[phase]] = sum(
                (circuits[c.circuit_id].p_demand_w or 0.0) for c in own
            ) + sum(
                sum(totals[feeders[f].downstream_panel_id]) for f in child_feeders.get(panel_id, [])
            )
        else:
            # (Ptt, khóa sắp xếp, loại, id) của các tải 1 pha cần xếp
            pending: list[tuple[float, tuple[object, ...], str, str]] = []
            for circuit in own:
                if len(circuit.phases) == 3 and not is_locked(circuit.meta, "phases"):
                    circuits[circuit.circuit_id] = circuit.model_copy(
                        update={"phases": list(_PHASES)}
                    )
                if len(circuit.phases) == 3 or is_locked(circuit.meta, "phases"):
                    vector = circuit_phase_vector(circuits[circuit.circuit_id])
                    loads = [a + b for a, b in zip(loads, vector, strict=True)]
                else:
                    p = circuit.p_demand_w or 0.0
                    pending.append(
                        (p, (0, circuit.number, circuit.circuit_id), "c", circuit.circuit_id)
                    )
            for feeder_id in child_feeders.get(panel_id, []):
                child = feeders[feeder_id]
                child_load = totals[child.downstream_panel_id]
                if len(child.phases) == 3:
                    loads = [a + b for a, b in zip(loads, child_load, strict=True)]
                elif is_locked(child.meta, "phases"):
                    loads[PHASE_INDEX[child.phases[0]]] += sum(child_load)
                else:
                    pending.append((sum(child_load), (1, child.name, feeder_id), "f", feeder_id))
            ranked = sorted(pending, key=lambda x: (-x[0], x[1]))
            placed: list[int] = []
            unknown = [0, 0, 0]
            for item in ranked:
                # Mạch chưa biết công suất không có tải để so: rải theo số mạch, không dồn một pha.
                index = min(range(3), key=lambda i: (0 if item[0] > 0 else unknown[i], loads[i], i))
                unknown[index] += item[0] <= 0
                loads[index] += item[0]
                placed.append(index)
            _improve([item[0] for item in ranked], placed, loads)
            for (_, _, kind, item_id), index in zip(ranked, placed, strict=True):
                assigned_phase: PhaseName = _PHASES[index]
                if kind == "c":
                    circuits[item_id] = circuits[item_id].model_copy(
                        update={"phases": [assigned_phase]}
                    )
                else:
                    feeders[item_id] = feeders[item_id].model_copy(
                        update={"phases": [assigned_phase]}
                    )

        own_feeder = feeder_of.get(panel_id)
        factor, _ = simultaneity_factor(context, panel)
        if own_feeder is not None and is_locked(feeders[own_feeder].meta, "simultaneity_factor"):
            factor = feeders[own_feeder].simultaneity_factor
        totals[panel_id] = [v * factor for v in loads] if factor is not None else loads

    ordered_circuits = [circuits[c.circuit_id] for c in request.circuits]
    ordered_feeders: list[Feeder] = [feeders[f.feeder_id] for f in request.feeders]
    new_feeders, phase_loads, lack = feeder_loads(
        context, request.panels, ordered_feeders, ordered_circuits
    )
    missing += lack

    limit = num_parameter(context.parameters, MAX_PHASE_UNBALANCE_PCT)
    if limit is None:
        missing.append(missing_parameter(MAX_PHASE_UNBALANCE_PCT, "Thiếu ngưỡng lệch pha cho phép"))
    else:
        for load in phase_loads:
            if load.unbalance_pct > limit:
                issues.append(
                    Issue(
                        code=ErrorCode.PHASE_UNBALANCED.value,
                        severity=Severity.WARNING,
                        message=(
                            f"Lệch pha {load.unbalance_pct:.1f}% vượt {limit:g}% "
                            f"({MAX_PHASE_UNBALANCE_PCT})"
                        ),
                        entity_type="panel",
                        entity_id=load.panel_id,
                        rule_id=f"tham_so_thiet_ke:{MAX_PHASE_UNBALANCE_PCT}",
                        data={"unbalance_pct": load.unbalance_pct, "limit_pct": limit},
                    )
                )
    output = BalancePhasesOutput(
        circuits=ordered_circuits, feeders=new_feeders, phase_loads=phase_loads
    )
    return output, dedupe_missing(missing), issues
