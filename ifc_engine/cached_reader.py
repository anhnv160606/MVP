"""``BuildingReader`` nhớ kết quả đọc, chỉ mở IFC khi thiếu dữ liệu (docs/agent-flow.md §4.4, §4.5).

Hình học kiến trúc chỉ phụ thuộc ``model_revision`` và quy tắc nhận diện phòng của playbook, nên dùng lại
được khi thiết bị, tủ hay tuyến đổi. File JSON là cache: xóa hay hỏng thì đọc lại IFC và tạo lại.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from collections.abc import Callable, Iterable
from functools import cached_property
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.unit
from pydantic import TypeAdapter, ValidationError

from contracts.playbook import ObjectRule
from contracts.project import ElementRef, Opening, Space, SpaceGeometry, Storey
from ifc_engine.reader import BuildingReader, space_rules_of

log = logging.getLogger(__name__)

CACHE_VERSION = 1  # tăng khi đổi cách đọc hình học hoặc contract để bỏ cache cũ


class CachedReader(BuildingReader):
    """``store``: file cache trên đĩa (None = chỉ nhớ trong RAM). Gọi ``flush()`` để ghi phần mới đọc.

    Phương thức không ghi đè ở đây (``element``, ``bbox``, ``walls``…) đọc thẳng IFC như lớp cha.
    """

    def __init__(
        self,
        path: str | Path,
        model_revision: str,
        space_rules: Iterable[ObjectRule] = (),
        *,
        playbook_revision: str = "",
        store: Path | None = None,
    ):
        self.path = Path(path)
        self.model_revision = model_revision
        self.space_rules = space_rules_of(space_rules)
        self._shapes = {}
        self._walls = None
        self._covers = None
        self._floor_levels = None
        self._store = store
        self._header = {
            "version": CACHE_VERSION,
            "model_revision": model_revision,
            "playbook_revision": playbook_revision,
        }
        self._lock = threading.RLock()  # ifcopenshell không an toàn đa luồng
        self._values: dict[str, Any] = {}  # đã giải mã
        self._raw: dict[str, Any] = self._load()  # dạng JSON, đúng nội dung file
        self._dirty = False
        # Tiến trình khác đang đọc cùng IFC (``ArchitectureCache.warm``): đợi nó rồi lấy file nó ghi.
        self.wait_for: Callable[[], Any] | None = None

    @cached_property
    def model(self) -> Any:  # type: ignore[override]
        log.info("opening architecture ifc", extra={"model_revision": self.model_revision})
        return ifcopenshell.open(str(self.path))

    @cached_property
    def scale(self) -> float:  # type: ignore[override]
        return ifcopenshell.util.unit.calculate_unit_scale(self.model)

    @cached_property
    def _settings(self) -> Any:  # type: ignore[override]
        settings = ifcopenshell.geom.settings()
        settings.set("use-world-coords", True)
        return settings

    # --- cache ------------------------------------------------------------------------------

    def cached(self, name: str, key: Iterable[Any], kind: Any, compute: Callable[[], Any]) -> Any:
        text = json.dumps([name, *key], ensure_ascii=False)
        with self._lock:
            if text not in self._values:
                adapter = TypeAdapter(kind)
                if text not in self._raw and self.wait_for is not None:
                    self.wait_for()
                    self.wait_for = None
                    self._raw = {**self._load(), **self._raw}
                entry = self._raw.get(text)
                if entry is not None:
                    try:
                        self._values[text] = (
                            ValueError(entry["error"])
                            if "error" in entry
                            else adapter.validate_python(entry["value"])
                        )
                    except (ValidationError, KeyError, TypeError):
                        log.warning("geometry cache entry unreadable", extra={"entry": name})
                        entry = None
                if entry is None:
                    try:
                        value = compute()
                        entry = {"value": adapter.dump_python(value, mode="json")}
                    except ValueError as error:  # phòng không có hình học: cũng là kết quả cố định
                        value, entry = error, {"error": str(error)}
                    self._values[text], self._raw[text] = value, entry
                    self._dirty = True
            value = self._values[text]
        if isinstance(value, ValueError):
            raise ValueError(str(value))
        return list(value) if isinstance(value, list) else value

    def _load(self) -> dict[str, Any]:
        if self._store is None:
            return {}
        try:
            data = json.loads(self._store.read_text(encoding="utf-8"))
            if data["header"] == self._header and isinstance(data["entries"], dict):
                return data["entries"]
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("geometry cache unreadable, rebuilding", exc_info=True)
        return {}

    def flush(self) -> None:
        """Ghi phần mới đọc ra file, gộp với phần tiến trình khác đã ghi. Lỗi ghi không làm hỏng lượt."""
        with self._lock:
            if self._store is None or not self._dirty:
                return
            self._raw = {**self._load(), **self._raw}
            temporary = self._store.with_name(f"{self._store.name}.{uuid.uuid4().hex}.tmp")
            try:
                self._store.parent.mkdir(parents=True, exist_ok=True)
                temporary.write_text(
                    json.dumps({"header": self._header, "entries": self._raw}, ensure_ascii=False),
                    encoding="utf-8",
                )
                temporary.replace(self._store)
                self._dirty = False
            except OSError:
                log.warning("geometry cache not written", exc_info=True)
                temporary.unlink(missing_ok=True)

    # --- phần đọc được nhớ ------------------------------------------------------------------

    def storeys(self) -> list[Storey]:
        return self.cached("storeys", (), list[Storey], super().storeys)

    def spaces(self, storey_id: str | None = None) -> list[Space]:
        read = super().spaces
        return self.cached("spaces", (storey_id,), list[Space], lambda: read(storey_id))

    def space_geometry(self, space_id: str, min_void_area_m2: float = 0.0) -> SpaceGeometry:
        read = super().space_geometry
        return self.cached(
            "space_geometry",
            (space_id, float(min_void_area_m2)),
            SpaceGeometry,
            lambda: read(space_id, min_void_area_m2),
        )

    def openings(self, space_id: str) -> list[Opening]:
        read = super().openings
        return self.cached("openings", (space_id,), list[Opening], lambda: read(space_id))

    def wall_openings(
        self, wall_ids: Iterable[str], z_min_m: float, z_max_m: float
    ) -> list[Opening]:
        read, ids = super().wall_openings, list(wall_ids)
        return self.cached(
            "wall_openings",
            (ids, float(z_min_m), float(z_max_m)),
            list[Opening],
            lambda: read(ids, z_min_m, z_max_m),
        )

    def search(
        self,
        ifc_class: str,
        storey_id: str | None = None,
        name_contains: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[ElementRef], int]:
        read = super().search
        return self.cached(
            "search",
            (ifc_class, storey_id, name_contains, offset, limit),
            tuple[list[ElementRef], int],
            lambda: read(ifc_class, storey_id, name_contains, offset, limit),
        )
