"""Dựng cây tủ từ số mạch từng tầng (docs/architecture.md §11.1 bước 6, M20). Engine thuần, tất định."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from contracts.panels import PanelDesignContext, PanelTreeMode
from engines.circuits.common import PlaybookBlocked, missing_parameter, num_parameter

SINGLE_MAX_STOREYS = "TU_DON_SO_TANG_TOI_DA"
SINGLE_MAX_CIRCUITS = "TU_DON_SO_MACH_TOI_DA"
STOREY_MIN_CIRCUITS = "TU_TANG_SO_MACH_TOI_THIEU"


@dataclass
class PanelTree:
    """``host``: tầng có tải → tầng có tủ cấp cho nó (tầng tủ tổng = tủ tổng)."""

    host: dict[str, str]
    rationale: list[str] = field(default_factory=list)


def plan_panel_tree(
    context: PanelDesignContext,
    mode: PanelTreeMode,
    main_storey_id: str,
    counts: Mapping[str, int],
    *,
    kept_storeys: Mapping[str, str] | None = None,
    kept_circuits: int = 0,
    kept_loaded_storeys: Sequence[str] = (),
) -> PanelTree:
    """``counts``: số mạch (không tính dự phòng) engine chia cho từng tầng. ``kept_storeys``: tầng → tên tủ
    phải giữ vì kỹ sư đã thêm hoặc khóa. ``PlaybookBlocked`` khi ``auto`` mà thiếu tham số ngưỡng."""
    kept = kept_storeys or {}
    names = {s.storey_id: s.name for s in context.storeys}
    ordered = [
        s.storey_id for s in sorted(context.storeys, key=lambda s: (s.elevation_m, s.storey_id))
    ]
    loaded = [s for s in ordered if counts.get(s)]
    tree = PanelTree(host={s: main_storey_id for s in loaded})
    say = tree.rationale.append
    for storey_id in ordered:
        if storey_id in kept and storey_id != main_storey_id:
            if storey_id in tree.host:
                tree.host[storey_id] = storey_id
            say(f"Giữ tủ {kept[storey_id]} vì kỹ sư đã thêm hoặc khóa.")

    total = sum(counts.values()) + kept_circuits
    storey_count = len({*loaded, *kept_loaded_storeys})
    if mode == "single":
        say(f"Kỹ sư chọn một tủ: tủ tổng cấp {total} mạch của {storey_count} tầng.")
        return tree
    if mode == "per_storey":
        for storey_id in loaded:
            tree.host[storey_id] = storey_id
        say(f"Kỹ sư chọn mỗi tầng một tủ: {storey_count} tầng có tải, {total} mạch.")
        _say_main(tree, names, main_storey_id)
        return tree

    values = {
        code: num_parameter(context.parameters, code)
        for code in (SINGLE_MAX_STOREYS, SINGLE_MAX_CIRCUITS, STOREY_MIN_CIRCUITS)
    }
    lacking = [code for code, value in values.items() if value is None]
    if lacking:
        raise PlaybookBlocked(
            [missing_parameter(code, f"Thiếu ngưỡng chia tủ {code}") for code in lacking]
        )
    max_storeys = values[SINGLE_MAX_STOREYS] or 0.0
    max_circuits = values[SINGLE_MAX_CIRCUITS] or 0.0
    minimum = values[STOREY_MIN_CIRCUITS] or 0.0
    facts = f"{storey_count} tầng có tải (mức một tủ: {max_storeys:g}), {total} mạch (mức một tủ: {max_circuits:g})"
    if storey_count <= max_storeys and total <= max_circuits:
        say(f"Dùng một tủ: {facts}.")
        return tree
    say(f"Chia tủ theo tầng: {facts}.")

    main_index = ordered.index(main_storey_id)
    active = {*loaded, *kept}
    above = [s for s in reversed(ordered[main_index + 1 :]) if s in active]
    below = [s for s in ordered[:main_index] if s in active]
    for side in (above, below):  # mỗi phía đi từ tầng xa nhất về phía tủ tổng
        carried: list[tuple[str, int]] = []  # tầng đang gộp xuống, số mạch của nó
        pending: list[str] = []  # câu lý do chờ biết tủ đích
        for storey_id in side:
            own = counts.get(storey_id, 0)
            moved = sum(n for _, n in carried)
            added = f", cộng {moved} mạch gộp tới là {own + moved}" if moved else ""
            if storey_id in kept or own + moved >= minimum:
                for other, _ in carried:
                    tree.host[other] = storey_id
                for text in pending:
                    say(f"{text} tủ {names[storey_id]}.")
                tree.host[storey_id] = storey_id
                if storey_id not in kept:
                    say(
                        f"{names[storey_id]} có {own} mạch{added}, đạt ngưỡng {minimum:g}: có tủ riêng."
                    )
                carried, pending = [], []
            else:
                carried.append((storey_id, own))
                pending.append(
                    f"{names[storey_id]} có {own} mạch{added}, dưới ngưỡng {minimum:g}, gộp vào"
                )
        for text in pending:
            say(f"{text} tủ tổng.")
    _say_main(tree, names, main_storey_id)
    return tree


def _say_main(tree: PanelTree, names: Mapping[str, str], main_storey_id: str) -> None:
    tree.rationale.append(f"Tủ tổng kiêm tủ của {names.get(main_storey_id, main_storey_id)}.")
