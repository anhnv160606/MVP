"""Cây phân phối cho kiểm tra sụt áp/ngắn mạch (§13.3, §13.4): nguồn → feeder → tủ → mạch.

Hàm thuần: tra nguồn cấp, chuỗi feeder từ điểm đấu nối tới tủ, tổng trở dây dẫn của ``LineSizing``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from contracts.common import MissingData
from contracts.panels import Circuit, Feeder
from contracts.playbook import SupplyProfile
from contracts.sizing import LineSizing, SizingWorkspace
from engines.circuits.common import PlaybookBlocked


def supply_profile(ws: SizingWorkspace) -> SupplyProfile:
    """Nguồn cấp của phương án tủ (``panels.supply_profile_id``) trong snapshot đã ghim."""
    for profile in ws.playbook.supply_profiles:
        if profile.supply_profile_id == ws.panels.supply_profile_id:
            return profile
    raise PlaybookBlocked(
        [
            MissingData(
                entity_type="supply_profile",
                entity_id=ws.panels.supply_profile_id,
                field="nguon_cap",
                source="playbook",
                reason=f"không có nguồn cấp {ws.panels.supply_profile_id} trong snapshot playbook",
            )
        ]
    )


@dataclass(frozen=True)
class Network:
    circuits: dict[str, Circuit]
    feeders: dict[str, Feeder]
    feeder_into: dict[str, Feeder]  # panel_id → feeder cấp vào tủ

    @classmethod
    def of(cls, ws: SizingWorkspace) -> Network:
        feeders = {f.feeder_id: f for f in ws.panels.feeders}
        into: dict[str, Feeder] = {}
        for f in sorted(ws.panels.feeders, key=lambda f: f.feeder_id):
            into.setdefault(f.downstream_panel_id, f)
        return cls({c.circuit_id: c for c in ws.panels.circuits}, feeders, into)

    def chain_to_panel(self, panel_id: str | None) -> list[Feeder]:
        """Feeder từ điểm đấu nối nguồn tới tủ ``panel_id`` (gốc trước); None → rỗng."""
        chain: list[Feeder] = []
        seen: set[str] = set()
        current = panel_id
        while current is not None and current in self.feeder_into and current not in seen:
            seen.add(current)
            feeder = self.feeder_into[current]
            chain.append(feeder)
            current = feeder.upstream_panel_id
        chain.reverse()
        return chain

    def origin_panel(self, line: LineSizing) -> str | None:
        """Tủ đặt thiết bị bảo vệ đầu tuyến; None = điểm đấu nối nguồn."""
        if line.owner_type == "feeder":
            return self.feeders[line.owner_id].upstream_panel_id
        return self.circuits[line.owner_id].panel_id

    def upstream(self, line: LineSizing) -> list[Feeder]:
        return self.chain_to_panel(self.origin_panel(line))

    def downstream_circuits(self, feeder_id: str) -> list[Circuit]:
        """Mạch nhánh (không dự phòng) có feeder trong chuỗi cấp nguồn."""
        out = []
        for circuit in self.circuits.values():
            if circuit.kind == "spare":
                continue
            if any(f.feeder_id == feeder_id for f in self.chain_to_panel(circuit.panel_id)):
                out.append(circuit)
        return sorted(out, key=lambda c: c.circuit_id)


def phase_impedance(line: LineSizing, r_factor: float = 1.0) -> complex:
    """Tổng trở một dây pha (Ω): R20 catalog × hệ số nhiệt độ, X theo ``x_ohm_per_km``."""
    length = line.length_m
    return complex(
        line.cable.r20_ohm_per_km / 1000 * length * r_factor,
        line.cable.x_ohm_per_km / 1000 * length,
    )


def pe_impedance(line: LineSizing, r_factor: float = 1.0) -> complex:
    """Dây PE: điện trở quy đổi theo tỉ lệ tiết diện pha/PE, cùng điện kháng."""
    pe = line.cable.pe_mm2 or line.cable.phase_mm2
    length = line.length_m
    return complex(
        line.cable.r20_ohm_per_km / 1000 * length * r_factor * line.cable.phase_mm2 / pe,
        line.cable.x_ohm_per_km / 1000 * length,
    )


def by_owner(lines: Sequence[LineSizing]) -> dict[str, LineSizing]:
    return {line.owner_id: line for line in lines}
