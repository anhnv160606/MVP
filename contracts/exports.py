"""Contract stage ``export`` (docs/architecture.md §12.6 ``export_build``, §15)."""

from __future__ import annotations

from contracts.common import ArtifactRef, Contract, RevisionRef, ValidationReport


class ExportManifest(Contract):
    """Payload của revision stage ``export``: nguồn đã duyệt và các file xuất ra."""

    export_id: str
    sources: list[RevisionRef]  # devices, panels, routing, sizing đã duyệt
    ifc: ArtifactRef  # model.ifc gộp
    sld: list[ArtifactRef]
    cable_schedule: ArtifactRef
    boq: ArtifactRef
    ifc_validation: ValidationReport
    created_at: str
