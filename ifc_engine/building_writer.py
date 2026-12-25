"""Dựng IFC4 kiến trúc từ ``BuildingDraft`` (docs/dxf-import-plan.md §2, §4).

Tọa độ mét, gốc là giao trục gốc của bản vẽ, mọi vị trí đặt tuyệt đối. GlobalId và header tất định
theo nội dung bản nhận dạng → cùng đầu vào cho cùng SHA-256 (``file_id`` tính theo SHA-256).
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import ifcopenshell

from contracts.building_draft import (
    XY,
    BuildingDraft,
    DraftOpening,
    DraftStair,
    DraftStorey,
    DraftWall,
)
from ifc_engine.writers.common import (
    LayerFile,
    body_shape,
    direction,
    point,
    property_set,
    set_header,
)

_LEAF_M = 0.05  # bề dày cánh cửa, khung cửa sổ trong khối đại diện
_CEILING_M = 0.01  # bề dày tấm trần đại diện
_CUT_MARGIN_M = 0.02  # lỗ khoét dày hơn tường một chút để cắt sạch
_OPERATION = {
    "left": "SINGLE_SWING_LEFT",
    "right": "SINGLE_SWING_RIGHT",
    "double": "DOUBLE_DOOR_SINGLE_SWING",
}


def write_building(draft: BuildingDraft, path: Path, name: str) -> Path:
    """Ghi IFC4. Bản nhận dạng còn lỗi nặng → ``ValueError``."""
    if draft.blocked:
        raise ValueError("Bản nhận dạng còn lỗi nặng, chưa dựng được IFC")
    if not any(r.name for s in draft.storeys for r in s.rooms):
        raise ValueError("Bản nhận dạng chưa có phòng nào có tên")
    key = hashlib.sha256(f"{name}\x1f{draft.model_dump_json()}".encode()).hexdigest()
    _Writer(draft, name, key).build().write(str(path))
    return path


class _Writer:
    def __init__(self, draft: BuildingDraft, name: str, key: str) -> None:
        self.draft = draft
        self.name = name
        self.file = ifcopenshell.file(schema="IFC4")
        set_header(self.file, name)
        world = self._frame((0.0, 0.0, 0.0))
        context = self.file.create_entity(
            "IfcGeometricRepresentationContext",
            ContextType="Model",
            CoordinateSpaceDimension=3,
            Precision=1.0e-5,
            WorldCoordinateSystem=world,
        )
        body, self.axis_context = (
            self.file.create_entity(
                "IfcGeometricRepresentationSubContext",
                ContextIdentifier=identifier,
                ContextType="Model",
                ParentContext=context,
                TargetView=view,
            )
            for identifier, view in (("Body", "MODEL_VIEW"), ("Axis", "GRAPH_VIEW"))
        )
        self.layer = LayerFile(self.file, 1.0, body, {}, key)
        self.context = context

    # --- khung không gian ---------------------------------------------------------------------

    def build(self) -> Any:
        units = [
            self.file.create_entity("IfcSIUnit", UnitType=kind, Name=unit)
            for kind, unit in (
                ("LENGTHUNIT", "METRE"),
                ("AREAUNIT", "SQUARE_METRE"),
                ("VOLUMEUNIT", "CUBIC_METRE"),
                ("PLANEANGLEUNIT", "RADIAN"),
            )
        ]
        project = self.file.create_entity(
            "IfcProject",
            GlobalId=self.layer.gid("project"),
            Name=self.name,
            RepresentationContexts=[self.context],
            UnitsInContext=self.file.create_entity("IfcUnitAssignment", Units=units),
        )
        site = self._spatial("IfcSite", "site", "Khu đất", 0.0)
        building = self._spatial("IfcBuilding", "building", self.name, 0.0)
        self._aggregate("project", project, [site])
        self._aggregate("site", site, [building])
        storeys = []
        for storey in self.draft.storeys:
            level = self._spatial(
                "IfcBuildingStorey", storey.storey_key, storey.name, storey.elevation.value_m
            )
            level.Elevation = storey.elevation.value_m
            storeys.append(level)
            self._storey(storey, level)
        self._aggregate("building", building, storeys)
        return self.file

    def _spatial(self, ifc_class: str, key: str, name: str, z: float) -> Any:
        return self.file.create_entity(
            ifc_class,
            GlobalId=self.layer.gid(key),
            Name=name,
            ObjectPlacement=self._place((0.0, 0.0, z)),
            CompositionType="ELEMENT",
        )

    def _aggregate(self, key: str, parent: Any, children: list[Any]) -> None:
        if children:
            self.file.create_entity(
                "IfcRelAggregates",
                GlobalId=self.layer.gid(key, "aggregates"),
                RelatingObject=parent,
                RelatedObjects=children,
            )

    def _storey(self, s: DraftStorey, level: Any) -> None:
        base, height = s.elevation.value_m, s.height.value_m
        elements: list[Any] = []
        for wall in s.walls:
            mine = [o for o in s.openings if o.wall_key == wall.wall_key]
            elements += self._wall(wall, mine, base)
        for column in s.columns:
            elements.append(
                self._prism("IfcColumn", column.column_key, "Cột", column.outline, [], base, height)
            )
        thickness = s.slab_thickness.value_m
        for slab in s.slabs:
            item = self._prism(
                "IfcSlab", slab.slab_key, f"Sàn {s.name}", slab.outline, slab.holes,
                base - thickness, thickness,
            )  # fmt: skip
            item.PredefinedType = "ROOF" if s.roof else "FLOOR"
            elements.append(item)
        elements += self._details(s, base)
        self.file.create_entity(
            "IfcRelContainedInSpatialStructure",
            GlobalId=self.layer.gid(s.storey_key, "contains"),
            RelatedElements=elements,
            RelatingStructure=level,
        )
        spaces = []
        for n, room in enumerate(r for r in s.rooms if r.name):
            space = self._prism(
                "IfcSpace", room.room_key, f"{s.storey_key[1:]}{n + 1:02d}", room.outline, room.holes,
                base, height - thickness,
            )  # fmt: skip
            space.LongName = room.name
            space.CompositionType = "ELEMENT"
            space.PredefinedType = "INTERNAL"
            spaces.append(space)
        self._aggregate(s.storey_key, level, spaces)

    # --- phần tử ------------------------------------------------------------------------------

    def _details(self, s: DraftStorey, base: float) -> list[Any]:
        """Thang, dầm, trần, nội thất, thiết bị vệ sinh."""
        out = [self._stair(stair, base) for stair in s.stairs]
        for beam in s.beams:
            depth = beam.depth.value_m
            top = base + s.height.value_m
            item = self._prism(
                "IfcBeam",
                beam.beam_key,
                f"Dầm {depth * 1000:.0f}",
                beam.outline,
                [],
                top - depth,
                depth,
            )
            item.PredefinedType = "BEAM"
            out.append(item)
        for room in s.rooms:
            if room.name and room.ceiling:
                item = self._prism(
                    "IfcCovering", f"{room.room_key}-tran", f"Trần {room.name}", room.outline,
                    room.holes, base + room.ceiling.value_m, _CEILING_M,
                )  # fmt: skip
                item.PredefinedType = "CEILING"
                out.append(item)
        for f in s.furniture:
            ifc_class = "IfcFurniture" if f.kind == "furniture" else "IfcSanitaryTerminal"
            out.append(
                self._prism(
                    ifc_class, f.furniture_key, f.name, f.outline, [], base, f.height.value_m
                )
            )
        return out

    def _stair(self, stair: DraftStair, base: float) -> Any:
        """Mỗi bậc một khối dày bằng chiều cao bậc."""
        solids = [
            self._solid(t.outline, [], stair.rise_m, t.top_m - stair.rise_m) for t in stair.treads
        ]
        return self.file.create_entity(
            "IfcStair",
            GlobalId=self.layer.gid(stair.stair_key),
            Name=f"Thang {len(stair.treads)} bậc",
            ObjectPlacement=self._place((0.0, 0.0, base)),
            Representation=body_shape(self.layer, solids, "SweptSolid"),
            PredefinedType="STRAIGHT_RUN_STAIR",
        )

    def _wall(self, wall: DraftWall, openings: list[DraftOpening], base: float) -> list[Any]:
        length = math.dist(wall.start, wall.end)
        axis = self._unit(wall.start, wall.end)
        origin = (*wall.start, base)
        half = wall.thickness_m / 2
        shape = body_shape(
            self.layer,
            [self._solid([(0, -half), (length, -half), (length, half), (0, half)], [], wall.height.value_m)],
            "SweptSolid",
        )  # fmt: skip
        line = self.file.create_entity(
            "IfcPolyline", Points=[point(self.file, (0, 0)), point(self.file, (length, 0))]
        )
        shape.Representations = [
            self.file.create_entity(
                "IfcShapeRepresentation",
                ContextOfItems=self.axis_context,
                RepresentationIdentifier="Axis",
                RepresentationType="Curve2D",
                Items=[line],
            ),
            *shape.Representations,
        ]
        kind = "Tường lửng" if wall.low else "Tường"
        item = self.file.create_entity(
            "IfcWall",
            GlobalId=self.layer.gid(wall.wall_key),
            Name=f"{kind} {wall.thickness_m * 1000:.0f}",
            ObjectPlacement=self._place(origin, axis),
            Representation=shape,
            Tag=wall.wall_key,
        )
        property_set(self.layer, item, "Pset_WallCommon", {"IsExternal": wall.external})
        out = [item]
        for o in openings:
            out.append(self._opening(o, item, wall.thickness_m, base))
        return out

    def _opening(self, o: DraftOpening, wall: Any, thickness: float, base: float) -> Any:
        """Lỗ khoét và cửa lấp lỗ; trục +Y của cửa là phía mở cánh (chuẩn IFC4)."""
        width, height = math.dist(o.start, o.end), o.height.value_m
        origin, axis = (*o.start, base + o.sill.value_m), self._unit(o.start, o.end)
        void = self.file.create_entity(
            "IfcOpeningElement",
            GlobalId=self.layer.gid(o.opening_key, "void"),
            Name=f"Lỗ {o.tag}".strip(),
            ObjectPlacement=self._place(origin, axis),
            Representation=self._box(width, thickness + 2 * _CUT_MARGIN_M, height),
            PredefinedType="OPENING",
        )
        door = o.kind == "door"
        item = self.file.create_entity(
            "IfcDoor" if door else "IfcWindow",
            GlobalId=self.layer.gid(o.opening_key),
            Name=f"{'Cửa đi' if door else 'Cửa sổ'} {o.tag}".strip(),
            ObjectPlacement=self._place(origin, axis),
            Representation=self._box(width, min(_LEAF_M, thickness), height),
            Tag=o.tag or None,
            OverallHeight=height,
            OverallWidth=width,
            PredefinedType="DOOR" if door else "WINDOW",
        )
        if door:
            item.OperationType = _OPERATION.get(o.hinge or "", "NOTDEFINED")
        self.file.create_entity(
            "IfcRelVoidsElement",
            GlobalId=self.layer.gid(o.opening_key, "voids"),
            RelatingBuildingElement=wall,
            RelatedOpeningElement=void,
        )
        self.file.create_entity(
            "IfcRelFillsElement",
            GlobalId=self.layer.gid(o.opening_key, "fills"),
            RelatingOpeningElement=void,
            RelatedBuildingElement=item,
        )
        return item

    def _prism(
        self, ifc_class: str, key: str, name: str, outline: Sequence[XY],
        holes: Sequence[Sequence[XY]], base: float, height: float,
    ) -> Any:  # fmt: skip
        return self.file.create_entity(
            ifc_class,
            GlobalId=self.layer.gid(key),
            Name=name,
            ObjectPlacement=self._place((0.0, 0.0, base)),
            Representation=body_shape(
                self.layer, [self._solid(outline, holes, height)], "SweptSolid"
            ),
        )

    # --- hình học -----------------------------------------------------------------------------

    def _box(self, width: float, depth: float, height: float) -> Any:
        h = depth / 2
        ring = [(0.0, -h), (width, -h), (width, h), (0.0, h)]
        return body_shape(self.layer, [self._solid(ring, [], height)], "SweptSolid")

    def _solid(
        self, outline: Sequence[XY], holes: Sequence[Sequence[XY]], height: float, z: float = 0.0
    ) -> Any:
        outer = self._ring(outline)
        if holes:
            profile = self.file.create_entity(
                "IfcArbitraryProfileDefWithVoids",
                ProfileType="AREA",
                OuterCurve=outer,
                InnerCurves=[self._ring(h) for h in holes],
            )
        else:
            profile = self.file.create_entity(
                "IfcArbitraryClosedProfileDef", ProfileType="AREA", OuterCurve=outer
            )
        return self.file.create_entity(
            "IfcExtrudedAreaSolid",
            SweptArea=profile,
            Position=self._frame((0.0, 0.0, z)),
            ExtrudedDirection=direction(self.file, (0, 0, 1)),
            Depth=height,
        )

    def _ring(self, points: Sequence[XY]) -> Any:
        vertices = [point(self.file, p) for p in points]
        return self.file.create_entity("IfcPolyline", Points=[*vertices, vertices[0]])

    def _frame(self, origin: Sequence[float], axis: XY = (1.0, 0.0)) -> Any:
        return self.file.create_entity(
            "IfcAxis2Placement3D",
            Location=point(self.file, origin),
            Axis=direction(self.file, (0, 0, 1)),
            RefDirection=direction(self.file, (*axis, 0)),
        )

    def _place(self, origin: Sequence[float], axis: XY = (1.0, 0.0)) -> Any:
        return self.file.create_entity(
            "IfcLocalPlacement", RelativePlacement=self._frame(origin, axis)
        )

    @staticmethod
    def _unit(a: XY, b: XY) -> XY:
        n = math.dist(a, b)
        return ((b[0] - a[0]) / n, (b[1] - a[1]) / n)
