"""Đọc IFC: ``IfcReader``/``SpatialIndex`` (Phase 1 cũ) và ``BuildingReader`` trả contract §9.3.

Tầng ``ifc_engine`` chỉ phụ thuộc ``contracts`` và ``ifcopenshell`` (không truy cập Supabase).
"""

import math
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from hashlib import file_digest
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element
import ifcopenshell.util.placement
import ifcopenshell.util.shape
import ifcopenshell.util.unit
import numpy

from contracts.common import BBox3, Point3
from contracts.playbook import ObjectRule
from contracts.project import (
    Adjacency,
    BuildingSummary,
    ElementRef,
    Opening,
    Space,
    SpaceGeometry,
    Storey,
    WallFace,
)
from ifc_engine.geometry import (
    ADJACENT_TOL_M,
    Point2,
    bboxes_overlap_xy,
    contacts_separate,
    footprint_from_mesh,
    point_in_polygon,
    polygon_area,
    wall_contact,
)


class IfcReader:
    def __init__(self, path: Path):
        self.model = ifcopenshell.open(str(path))
        self.length_scale = ifcopenshell.util.unit.calculate_unit_scale(self.model)

    def _get_element(self, global_id: str, ifc_class: str):
        try:
            element = self.model.by_guid(global_id)
        except RuntimeError as error:
            raise ValueError(f"Không tìm thấy GlobalId: {global_id}") from error

        if element is None or not element.is_a(ifc_class):
            raise ValueError(f"GlobalId không thuộc loại {ifc_class}: {global_id}")

        return element

    def get_storeys(self) -> list[dict[str, Any]]:
        storeys = self.model.by_type("IfcBuildingStorey")

        result = [
            {
                "id": storey.GlobalId,
                "name": storey.Name,
                "elevation_m": (
                    float(storey.Elevation) * self.length_scale
                    if storey.Elevation is not None
                    else None
                ),
            }
            for storey in storeys
        ]

        return sorted(
            result,
            key=lambda item: (
                item["elevation_m"] is None,
                item["elevation_m"] or 0,
                item["id"],
            ),
        )

    def get_spaces(
        self,
        storey_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if storey_id is None:
            spaces = self.model.by_type("IfcSpace")
        else:
            storey = self._get_element(storey_id, "IfcBuildingStorey")
            spaces = [
                element
                for element in (ifcopenshell.util.element.get_decomposition(storey))
                if element.is_a("IfcSpace")
            ]

        return sorted(
            [
                {
                    "id": space.GlobalId,
                    "name": space.Name,
                    "long_name": space.LongName,
                    "ifc_class": space.is_a(),
                }
                for space in spaces
            ],
            key=lambda item: item["id"],
        )

    def get_space_geometry(
        self,
        space_id: str,
    ) -> dict[str, Any]:
        space = self._get_element(space_id, "IfcSpace")

        if space.Representation is None:
            return {
                "status": "unavailable",
                "space_id": space_id,
                "reason": "space_has_no_representation",
            }

        settings = ifcopenshell.geom.settings()
        settings.set("use-world-coords", True)

        try:
            shape = ifcopenshell.geom.create_shape(settings, space)
            vertices = ifcopenshell.util.shape.get_vertices(shape.geometry)
        except RuntimeError:
            return {
                "status": "unavailable",
                "space_id": space_id,
                "reason": "geometry_generation_failed",
            }

        if len(vertices) == 0:
            return {
                "status": "unavailable",
                "space_id": space_id,
                "reason": "geometry_has_no_vertices",
            }

        minimum = vertices.min(axis=0)
        maximum = vertices.max(axis=0)

        return {
            "status": "ok",
            "space_id": space_id,
            "unit": "m",
            "coordinate_system": "model_world",
            "bbox": {
                "min": minimum.tolist(),
                "max": maximum.tolist(),
            },
            "bbox_center": ((minimum + maximum) / 2).tolist(),
        }


@dataclass(frozen=True)
class SpatialIndex:
    revision: str
    rooms: dict[str, str | None]
    floors: frozenset[str]
    space_names: dict[str, str] = field(default_factory=dict)
    storey_names: dict[str, str] = field(default_factory=dict)


def read_spaces(path: str | Path) -> SpatialIndex:
    """Build a validated room/storey index and pin it to the IFC file hash."""
    from ifcopenshell.util.element import get_parent

    path = Path(path)
    with path.open("rb") as stream:
        revision = file_digest(stream, "sha256").hexdigest()
    model = ifcopenshell.open(str(path))
    storey_names = {
        storey.GlobalId: storey.Name or storey.GlobalId
        for storey in model.by_type("IfcBuildingStorey")
    }
    rooms: dict[str, str | None] = {}
    space_names: dict[str, str] = {}
    for room in model.by_type("IfcSpace"):
        parent = get_parent(room)
        visited = {room.id()}
        while parent and not parent.is_a("IfcBuildingStorey"):
            if parent.id() in visited:
                raise ValueError(f"Cyclic IFC containment for room {room.GlobalId}")
            visited.add(parent.id())
            parent = get_parent(parent)
        if room.GlobalId in rooms:
            raise ValueError(f"Duplicate IFC room GlobalId {room.GlobalId}")
        rooms[room.GlobalId] = parent.GlobalId if parent else None
        space_names[room.GlobalId] = room.LongName or room.Name or room.GlobalId
    with path.open("rb") as stream:
        if revision != file_digest(stream, "sha256").hexdigest():
            raise ValueError("IFC changed during read")
    return SpatialIndex(revision, rooms, frozenset(storey_names), space_names, storey_names)


# ---------------------------------------------------------------------------------------
# F008 — đọc IFC trả contract §9.3 (contracts/project.py)
# ---------------------------------------------------------------------------------------

SHAFT_SPACE_TYPE = "hop_ky_thuat"  # nhãn chuẩn hóa của quy tắc nhận diện 'Hộp kỹ thuật' (§9.3)
WallEntry = tuple[Any, Point2, Point2, float, float, float, str | None]


def space_type_label(text: str) -> str:
    """Nhãn chuẩn hóa không dấu snake_case: 'Hộp kỹ thuật' → 'hop_ky_thuat'."""
    text = text.replace("đ", "d").replace("Đ", "D")
    plain = "".join(
        c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"[^a-z0-9]+", "_", plain.casefold()).strip("_")


class BuildingReader:
    """Đọc một file IFC (một revision) và trả contract §9.3, tọa độ thế giới đơn vị mét.

    ``space_rules``: quy tắc nhận diện không gian từ snapshot playbook (``ObjectRule`` có
    ``terminal_class_id = None``); không có quy tắc khớp → ``Space.space_type = None``.
    """

    def __init__(
        self, path: str | Path, model_revision: str, space_rules: Iterable[ObjectRule] = ()
    ):
        self.path = Path(path)
        self.model = ifcopenshell.open(str(self.path))
        self.model_revision = model_revision
        self.scale = ifcopenshell.util.unit.calculate_unit_scale(self.model)
        self.space_rules = sorted(
            (r for r in space_rules if r.terminal_class_id is None and r.common_spaces),
            key=lambda r: r.rule_id,
        )
        self._settings = ifcopenshell.geom.settings()
        self._settings.set("use-world-coords", True)
        self._shapes: dict[str, Any] = {}
        self._walls: list[WallEntry] | None = None

    # --- tiện ích ---------------------------------------------------------------------

    def element(self, global_id: str, ifc_class: str) -> Any:
        try:
            item = self.model.by_guid(global_id)
        except RuntimeError as error:
            raise ValueError(f"Không tìm thấy GlobalId: {global_id}") from error
        if item is None or not item.is_a(ifc_class):
            raise ValueError(f"GlobalId không thuộc loại {ifc_class}: {global_id}")
        return item

    def mesh(self, item: Any) -> tuple[Any, Any] | None:
        key = item.GlobalId
        if key not in self._shapes:
            self._shapes[key] = None
            if item.Representation is not None:
                try:
                    shape = ifcopenshell.geom.create_shape(self._settings, item)
                    verts = ifcopenshell.util.shape.get_vertices(shape.geometry)
                    if len(verts):
                        faces = ifcopenshell.util.shape.get_faces(shape.geometry)
                        self._shapes[key] = (verts, faces)
                except (RuntimeError, TypeError):
                    pass
        return self._shapes[key]

    def bbox(self, item: Any) -> BBox3 | None:
        mesh = self.mesh(item)
        if mesh is None:
            return None
        low, high = mesh[0].min(axis=0), mesh[0].max(axis=0)
        return BBox3(
            min=Point3(x=float(low[0]), y=float(low[1]), z=float(low[2])),
            max=Point3(x=float(high[0]), y=float(high[1]), z=float(high[2])),
        )

    @staticmethod
    def _parent(item: Any) -> Any:
        return ifcopenshell.util.element.get_container(
            item
        ) or ifcopenshell.util.element.get_aggregate(item)

    def storey_of(self, item: Any) -> str | None:
        parent = self._parent(item)
        seen: set[int] = set()
        while parent is not None and not parent.is_a("IfcBuildingStorey"):
            if parent.id() in seen:
                return None
            seen.add(parent.id())
            parent = self._parent(parent)
        return parent.GlobalId if parent is not None else None

    # --- tầng, phòng ------------------------------------------------------------------

    def storeys(self) -> list[Storey]:
        rows = sorted(
            (float(s.Elevation or 0.0) * self.scale, s.GlobalId, s.Name or s.GlobalId)
            for s in self.model.by_type("IfcBuildingStorey")
        )
        return [
            Storey(
                storey_id=gid,
                name=name,
                elevation_m=elevation,
                height_m=(rows[i + 1][0] - elevation) if i + 1 < len(rows) else None,
            )
            for i, (elevation, gid, name) in enumerate(rows)
        ]

    def space_type(self, space: Any) -> str | None:
        text = " ".join(
            str(v) for v in (space.Name, space.LongName, getattr(space, "ObjectType", None)) if v
        ).casefold()
        for rule in self.space_rules:
            if any(keyword.casefold() in text for keyword in rule.keywords):
                return space_type_label(rule.common_spaces or "")
        return None

    def footprint(self, space: Any) -> tuple[list[Point2], float] | None:
        mesh = self.mesh(space)
        if mesh is None or len(mesh[1]) == 0:
            return None
        return footprint_from_mesh(mesh[0].tolist(), mesh[1].tolist())

    def _area(self, space: Any) -> float | None:
        quantities = ifcopenshell.util.element.get_psets(space).get("Qto_SpaceBaseQuantities", {})
        net = quantities.get("NetFloorArea")
        if isinstance(net, int | float):
            return float(net) * self.scale**2
        found = self.footprint(space)
        return abs(polygon_area(found[0])) if found else None

    def spaces(self, storey_id: str | None = None) -> list[Space]:
        if storey_id is not None:
            self.element(storey_id, "IfcBuildingStorey")
        result = []
        for space in sorted(self.model.by_type("IfcSpace"), key=lambda s: s.GlobalId):
            parent = self.storey_of(space)
            box = self.bbox(space)
            if parent is None or box is None or (storey_id is not None and parent != storey_id):
                continue
            result.append(
                Space(
                    space_id=space.GlobalId,
                    storey_id=parent,
                    name=space.Name or space.GlobalId,
                    long_name=space.LongName,
                    space_type=self.space_type(space),
                    area_m2=self._area(space),
                    bbox=box,
                )
            )
        return result

    # --- tường, cửa ---------------------------------------------------------------------

    def _wall_axis(self, wall: Any) -> tuple[Point2, Point2] | None:
        """Trục tường (IfcPolyline của biểu diễn 'Axis') trong hệ thế giới, mét."""
        for rep in wall.Representation.Representations if wall.Representation else []:
            if rep.RepresentationIdentifier != "Axis":
                continue
            for item in rep.Items:
                if item.is_a("IfcPolyline") and len(item.Points) >= 2:
                    matrix = ifcopenshell.util.placement.get_local_placement(wall.ObjectPlacement)
                    points = []
                    for point in (item.Points[0], item.Points[-1]):
                        coords = [*point.Coordinates, 0.0, 0.0][:3]
                        world = matrix @ numpy.array([*coords, 1.0])
                        points.append((float(world[0]) * self.scale, float(world[1]) * self.scale))
                    return points[0], points[1]
        return None

    def _wall_thickness(self, wall: Any, axis: tuple[Point2, Point2], verts: Any) -> float:
        material = ifcopenshell.util.element.get_material(wall, should_skip_usage=False)
        layers = None
        if material is not None and material.is_a("IfcMaterialLayerSetUsage"):
            layers = material.ForLayerSet.MaterialLayers
        elif material is not None and material.is_a("IfcMaterialLayerSet"):
            layers = material.MaterialLayers
        if layers:
            return float(sum(layer.LayerThickness for layer in layers)) * self.scale
        (x1, y1), (x2, y2) = axis
        length = math.hypot(x2 - x1, y2 - y1) or 1.0
        nx, ny = -(y2 - y1) / length, (x2 - x1) / length
        offsets = [(v[0] - x1) * nx + (v[1] - y1) * ny for v in verts]
        return float(max(offsets) - min(offsets))

    def walls(self) -> list[WallEntry]:
        """Tường có trục và hình học: ``(wall, start, end, thickness, z_min, z_max, storey)``."""
        if self._walls is None:
            items: list[WallEntry] = []
            for wall in sorted(self.model.by_type("IfcWall"), key=lambda w: w.GlobalId):
                axis = self._wall_axis(wall)
                mesh = self.mesh(wall)
                if axis is None or mesh is None:
                    continue
                thickness = self._wall_thickness(wall, axis, mesh[0])
                if thickness <= 0:
                    continue
                z = mesh[0][:, 2]
                items.append(
                    (
                        wall,
                        axis[0],
                        axis[1],
                        thickness,
                        float(z.min()),
                        float(z.max()),
                        self.storey_of(wall),
                    )
                )
            self._walls = items
        return self._walls

    @staticmethod
    def wall_fillings(wall: Any) -> list[Any]:
        return [
            filling.RelatedBuildingElement
            for rel in wall.HasOpenings
            for filling in rel.RelatedOpeningElement.HasFillings
            if filling.RelatedBuildingElement.is_a("IfcDoor")
            or filling.RelatedBuildingElement.is_a("IfcWindow")
        ]

    def wall_contacts(
        self, space: Any
    ) -> dict[str, tuple[WallEntry, list[tuple[int, float, float]]]]:
        """Tường kề phòng (GlobalId → (tường, các đoạn tiếp xúc ``(phía, đầu, cuối)``))."""
        found = self.footprint(space)
        if found is None:
            return {}
        footprint, floor_z = found
        result = {}
        for entry in self.walls():
            _wall, start, end, thickness, z_min, z_max, _storey = entry
            if not z_min <= floor_z + ADJACENT_TOL_M < z_max:
                continue
            contacts = [
                c
                for i in range(len(footprint))
                if (
                    c := wall_contact(
                        start, end, thickness / 2, footprint[i], footprint[(i + 1) % len(footprint)]
                    )
                )
                is not None
            ]
            if contacts:
                result[entry[0].GlobalId] = (entry, contacts)
        return result

    def space_walls(self, space: Any) -> list[WallEntry]:
        return [entry for entry, _contacts in self.wall_contacts(space).values()]

    def space_geometry(self, space_id: str) -> SpaceGeometry:
        space = self.element(space_id, "IfcSpace")
        found = self.footprint(space)
        if found is None:
            raise ValueError(f"Phòng {space_id} không có hình học đọc được")
        footprint, floor_z = found
        xs, ys = [p[0] for p in footprint], [p[1] for p in footprint]
        low, high = (min(xs), min(ys)), (max(xs), max(ys))

        ceilings = []
        for covering in self.model.by_type("IfcCovering"):
            mesh = self.mesh(covering) if covering.PredefinedType == "CEILING" else None
            if mesh is None:
                continue
            c_lo, c_hi = mesh[0].min(axis=0), mesh[0].max(axis=0)
            centre = (float(c_lo[0] + c_hi[0]) / 2, float(c_lo[1] + c_hi[1]) / 2)
            covers = {rel.RelatingSpace.GlobalId for rel in getattr(covering, "CoversSpaces", ())}
            if (space_id in covers or point_in_polygon(centre, footprint)) and c_lo[2] > floor_z:
                ceilings.append(float(c_lo[2]))

        slabs = []
        for slab in self.model.by_type("IfcSlab"):
            mesh = self.mesh(slab)
            if mesh is None:
                continue
            s_lo, s_hi = mesh[0].min(axis=0), mesh[0].max(axis=0)
            if s_lo[2] > floor_z + ADJACENT_TOL_M and bboxes_overlap_xy(low, high, s_lo, s_hi):
                slabs.append(float(s_lo[2]))

        faces = []
        for wall, start, end, thickness, z_min, z_max, _ in self.space_walls(space):
            external = (
                ifcopenshell.util.element.get_psets(wall)
                .get("Pset_WallCommon", {})
                .get("IsExternal")
            )
            faces.append(
                WallFace(
                    wall_id=wall.GlobalId,
                    start=Point3(x=start[0], y=start[1], z=floor_z),
                    end=Point3(x=end[0], y=end[1], z=floor_z),
                    thickness_m=thickness,
                    height_m=z_max - z_min,
                    is_external=external if isinstance(external, bool) else None,
                    openings=sorted(f.GlobalId for f in self.wall_fillings(wall)),
                )
            )
        return SpaceGeometry(
            space_id=space_id,
            footprint=[Point3(x=x, y=y, z=floor_z) for x, y in footprint],
            floor_z_m=floor_z,
            ceiling_z_m=min(ceilings) if ceilings else None,
            slab_above_bottom_z_m=min(slabs) if slabs else None,
            walls=faces,
        )

    def ceiling_host_ids(self, space_id: str) -> list[str]:
        """GlobalId trần (``IfcCovering CEILING``) và sàn/mái phía trên phòng — host hợp lệ cho
        thiết bị gắn trần (cùng tiêu chí với ``ceiling_z_m``/``slab_above_bottom_z_m``)."""
        space = self.element(space_id, "IfcSpace")
        found = self.footprint(space)
        if found is None:
            return []
        footprint, floor_z = found
        xs, ys = [p[0] for p in footprint], [p[1] for p in footprint]
        low, high = (min(xs), min(ys)), (max(xs), max(ys))
        hosts = []
        for covering in self.model.by_type("IfcCovering"):
            mesh = self.mesh(covering) if covering.PredefinedType == "CEILING" else None
            if mesh is None:
                continue
            c_lo, c_hi = mesh[0].min(axis=0), mesh[0].max(axis=0)
            centre = (float(c_lo[0] + c_hi[0]) / 2, float(c_lo[1] + c_hi[1]) / 2)
            covers = {rel.RelatingSpace.GlobalId for rel in getattr(covering, "CoversSpaces", ())}
            if (space_id in covers or point_in_polygon(centre, footprint)) and c_lo[2] > floor_z:
                hosts.append(covering.GlobalId)
        for slab in [*self.model.by_type("IfcSlab"), *self.model.by_type("IfcRoof")]:
            mesh = self.mesh(slab)
            if mesh is None:
                continue
            s_lo, s_hi = mesh[0].min(axis=0), mesh[0].max(axis=0)
            if s_lo[2] > floor_z + ADJACENT_TOL_M and bboxes_overlap_xy(low, high, s_lo, s_hi):
                hosts.append(slab.GlobalId)
        return sorted(set(hosts))

    def _openings_near(
        self, space: Any, walls: Iterable[WallEntry]
    ) -> list[tuple[Any, Any, BBox3]]:
        """Cửa/cửa sổ thuộc tường của phòng và nằm sát hộp bao của phòng."""
        space_box = self.bbox(space)
        found = self.footprint(space)
        result = []
        for wall, _start, _end, thickness, *_rest in walls:
            for filling in self.wall_fillings(wall):
                box = self.bbox(filling)
                if box is None or space_box is None or found is None:
                    continue
                if box.max.z <= space_box.min.z or box.min.z >= space_box.max.z:
                    continue  # cửa thuộc tầng khác
                if bboxes_overlap_xy(
                    (space_box.min.x, space_box.min.y),
                    (space_box.max.x, space_box.max.y),
                    (box.min.x, box.min.y),
                    (box.max.x, box.max.y),
                    margin=thickness,
                ):
                    result.append((filling, wall, box))
        return result

    def openings(self, space_id: str) -> list[Opening]:
        space = self.element(space_id, "IfcSpace")
        items = {
            filling.GlobalId: Opening(
                element_id=filling.GlobalId,
                kind="door" if filling.is_a("IfcDoor") else "window",
                host_wall_id=wall.GlobalId,
                bbox=box,
            )
            for filling, wall, box in self._openings_near(space, self.space_walls(space))
        }
        return [items[key] for key in sorted(items)]

    def adjacency(self, space_id: str) -> list[Adjacency]:
        """Phòng cùng tầng ở phía bên kia một tường chung; cửa đi nằm trên tường chung đó."""
        space = self.element(space_id, "IfcSpace")
        mine = self.wall_contacts(space)
        storey = self.storey_of(space)
        result = []
        for other in sorted(self.model.by_type("IfcSpace"), key=lambda s: s.GlobalId):
            if other.GlobalId == space_id or self.storey_of(other) != storey:
                continue
            theirs = self.wall_contacts(other)
            shared = sorted(
                wall_id
                for wall_id in set(mine) & set(theirs)
                if contacts_separate(mine[wall_id][1], theirs[wall_id][1])
            )
            if not shared:
                continue
            walls = [mine[w][0] for w in shared]
            my_doors = {f.GlobalId for f, _w, _b in self._openings_near(space, walls)}
            their_doors = {f.GlobalId for f, _w, _b in self._openings_near(other, walls)}
            result.append(
                Adjacency(
                    space_id=other.GlobalId,
                    shared_wall_ids=shared,
                    door_ids=sorted(
                        d for d in my_doors & their_doors if self.model.by_guid(d).is_a("IfcDoor")
                    ),
                )
            )
        return result

    # --- tìm kiếm, tóm tắt -----------------------------------------------------------------

    def search(
        self,
        ifc_class: str,
        storey_id: str | None = None,
        name_contains: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[ElementRef], int]:
        try:
            elements = self.model.by_type(ifc_class)
        except RuntimeError as error:
            raise ValueError(f"Lớp IFC không hợp lệ: {ifc_class}") from error
        needle = name_contains.casefold() if name_contains else None
        matched = sorted(
            (
                e
                for e in elements
                if e.is_a("IfcProduct")
                and (needle is None or needle in (e.Name or "").casefold())
                and (storey_id is None or self.storey_of(e) == storey_id)
            ),
            key=lambda e: e.GlobalId,
        )
        page = [
            ElementRef(
                element_id=e.GlobalId,
                ifc_class=e.is_a(),
                name=e.Name,
                storey_id=self.storey_of(e),
                bbox=self.bbox(e),
            )
            for e in matched[offset : offset + limit]
        ]
        return page, len(matched)

    def has_ceilings(self) -> bool:
        return any(c.PredefinedType == "CEILING" for c in self.model.by_type("IfcCovering"))

    def summary(self) -> BuildingSummary:
        spaces = self.spaces()
        counts: dict[str, int] = {}
        for space in spaces:
            key = space.space_type or "unknown"
            counts[key] = counts.get(key, 0) + 1
        areas = [s.area_m2 for s in spaces]
        known = [a for a in areas if a is not None]
        return BuildingSummary(
            model_revision=self.model_revision,
            storeys=self.storeys(),
            space_count_by_type=dict(sorted(counts.items())),
            has_ceilings=self.has_ceilings(),
            shaft_space_ids=[s.space_id for s in spaces if s.space_type == SHAFT_SPACE_TYPE],
            total_floor_area_m2=sum(known) if areas and len(known) == len(areas) else None,
        )
