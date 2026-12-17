"""M20 — cây tủ từ số mạch (engines/topology/tree.py)."""

from __future__ import annotations

import pytest

from engines.circuits.common import PlaybookBlocked
from engines.topology.tree import plan_panel_tree
from tests.unit.engines.panel_context import T1, T2, T3
from tests.unit.engines.plan_fixture import THRESHOLDS, house


def tree(counts, mode="auto", main=T1, **kwargs):
    return plan_panel_tree(house({}), mode, main, counts, **kwargs)


def test_two_storeys_18_circuits_use_one_panel_19_split():
    one = tree({T1: 10, T2: 8})
    assert one.host == {T1: T1, T2: T1}
    assert "18 mạch" in one.rationale[0] and one.rationale[0].startswith("Dùng một tủ")
    two = tree({T1: 10, T2: 9})
    assert two.host == {T1: T1, T2: T2}
    assert "19 mạch" in two.rationale[0]


def test_storey_needs_four_circuits_for_its_own_panel():
    assert tree({T1: 4, T2: 4, T3: 4}).host == {T1: T1, T2: T2, T3: T3}
    assert tree({T1: 4, T2: 3, T3: 4}).host == {T1: T1, T2: T1, T3: T3}


def test_roof_merges_towards_the_main_panel_with_numbers_in_the_reason():
    result = tree({T1: 6, T2: 5, T3: 2})
    assert result.host == {T1: T1, T2: T2, T3: T2}
    assert "T3 có 2 mạch, dưới ngưỡng 4, gộp vào tủ T2." in result.rationale
    assert "T2 có 5 mạch, cộng 2 mạch gộp tới là 7, đạt ngưỡng 4: có tủ riêng." in (
        result.rationale
    )
    # 2 + 2 mạch gộp lại mới đạt ngưỡng; tủ tổng ở giữa thì mỗi phía gộp riêng.
    assert tree({T1: 6, T2: 2, T3: 2}).host == {T1: T1, T2: T2, T3: T2}
    assert tree({T1: 2, T2: 6, T3: 2}, main=T2).host == {T1: T2, T2: T2, T3: T2}
    assert tree({T1: 6, T2: 1, T3: 2}).host == {T1: T1, T2: T1, T3: T1}


def test_modes_and_kept_panel():
    counts = {T1: 1, T2: 1, T3: 30}
    assert set(tree(counts, "single").host.values()) == {T1}
    assert tree(counts, "per_storey").host == {T1: T1, T2: T2, T3: T3}
    kept = tree({T1: 6, T2: 1, T3: 1}, kept_storeys={T2: "TĐ-T2"})
    assert kept.host == {T1: T1, T2: T2, T3: T2}  # tủ giữ lại nhận cả tầng gộp tới
    assert any("Giữ tủ TĐ-T2" in text for text in kept.rationale)


@pytest.mark.parametrize("code", THRESHOLDS)
def test_missing_threshold_blocks_auto_only(code):
    ctx = house({}, drop=(code,))
    with pytest.raises(PlaybookBlocked) as error:
        plan_panel_tree(ctx, "auto", T1, {T1: 1})
    assert [m.entity_id for m in error.value.missing] == [code]
    assert plan_panel_tree(ctx, "single", T1, {T1: 1}).host == {T1: T1}
