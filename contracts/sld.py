"""Contract SLD (docs/architecture.md §11.4 ``panel_render_sld``, §15.2)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from contracts.common import ArtifactRef, Contract


class RenderSldInput(Contract):
    stage: Literal["panels", "sizing"]
    plan_id: str
    version: int = Field(ge=1)


class RenderSldOutput(Contract):
    artifacts: list[ArtifactRef]  # một SVG cho mỗi tủ + một SVG tổng (cây tủ)


class SldPage(Contract):
    """Một trang SVG do ``sld/renderer.py`` sinh (A3 ngang, ``viewBox`` theo mm).

    Bổ sung so với §11.4: kết quả thuần của renderer trước khi upload thành artifact.
    """

    page_id: str  # "tree" hoặc "{panel_id}" / "{panel_id}-p{n}" khi chia trang
    panel_id: str | None  # None = trang cây tủ
    page_no: int = Field(ge=1)  # số trang trong tủ (1 với trang cây tủ)
    page_count: int = Field(ge=1)
    svg: str
