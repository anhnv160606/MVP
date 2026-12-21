// Trình xem 3D (§16.2): IFC kiến trúc + thiết bị/tủ của bản nháp, mặt cắt ngang kéo được theo cao độ.
// Chỉ xem. Thư viện 3D nằm ở /static/vendor/thatopen/ và chỉ tải khi mở tab lần đầu.
import { SYMBOL_LABELS } from "./ui.js";
import {
  CACHE_NAME,
  badgeSize,
  cableBoxes, cableFlatten,
  cableText,
  cacheKey,
  clampHeight,
  formatHeight,
  heightRange,
  latestOnly,
  metersPerPixel,
  sceneMarkers,
  storeyMarks,
  threePositions,
} from "./viewer3d_logic.js";

const VENDOR = "/static/vendor/thatopen/";
const KIND_COLOR = {
  outlet: "--outlet", light: "--light", switch: "--switch", junction_box: "--junction", appliance: "--appliance",
  isolator: "--isolator", panel: "--panel-c", earth: "--earth", lightning: "--lightning",
};

export function createViewer3d({ api, report, getScene }) {
  const $ = (id) => document.getElementById(id);
  const stage = $("view3d-stage");
  const slider = $("view3d-height");
  const input = $("view3d-height-input");
  const st = {
    project: null, // {id, revision} đang chọn
    loaded: null, // khóa của model đang hiện
    seq: 0, visible: false, worker: null, engine: null, model: null,
    range: null, height: null, lift: 0, marks: [], markers: [], selected: null, topView: false,
    shapes: null, // {project, shapes, items} từ /device-shapes
    shapesFor: null, // bản nháp (st.overlay của mặt bằng) đã gọi /device-shapes
  };

  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  function message(text, isError = false) {
    const box = $("view3d-message");
    box.hidden = !text;
    box.textContent = text || "";
    box.classList.toggle("error-text", isError);
  }
  function setReady(ready) {
    for (const id of ["view3d-height", "view3d-height-input", "view3d-uncut", "view3d-top", "view3d-fit", "view3d-devices"]) {
      $(id).disabled = !ready;
    }
    $("view3d-cut").hidden = !ready;
  }

  // --- Thư viện và cảnh ------------------------------------------------------------------------
  async function startEngine() {
    const lib = await import(`${VENDOR}viewer.js`);
    const { THREE } = lib;
    const components = new lib.Components();
    const world = components.get(lib.Worlds).create();
    world.scene = new lib.SimpleScene(components);
    world.renderer = new lib.SimpleRenderer(components, stage);
    world.camera = new lib.OrthoPerspectiveCamera(components);
    components.init();
    // Mặc định của thư viện là 1 m: không lại gần ổ cắm được.
    world.camera.controls.minDistance = 0.2;
    world.camera.threePersp.near = 0.1;
    world.camera.threePersp.updateProjectionMatrix();
    world.scene.setup();
    world.scene.three.background = new THREE.Color(css("--bg"));

    const fragments = components.get(lib.FragmentsManager);
    // URL tại chỗ: FragmentsManager.getWorker() sẽ tải worker từ unpkg.
    fragments.init(new URL(`${VENDOR}fragments.worker.js`, location.href).href);
    fragments.core.settings.autoCoordinate = false;
    world.camera.controls.addEventListener("update", () => {
      fragments.core.update();
      if (st.engine) st.engine.then(updateBadges);
    });

    const clipper = components.get(lib.Clipper);
    clipper.setup({ color: new THREE.Color(css("--accent")), opacity: 0.08 });
    clipper.autoScalePlanes = false;
    const styler = components.get(lib.ClipStyler);
    styler.world = world;
    styler.styles.set("cut", {
      linesMaterial: new lib.LineMaterial({ color: css("--sel"), linewidth: 2 }),
      fillsMaterial: new THREE.MeshBasicMaterial({ color: 0x64748b, side: THREE.DoubleSide }),
    });
    const markers = new THREE.Group();
    markers.matrixAutoUpdate = false; // ma trận lấy từ model, xem open()
    world.scene.three.add(markers);
    const cables = new THREE.Group(); // M23: tuyến cáp của bản nháp routing/sizing
    cables.matrixAutoUpdate = false;
    world.scene.three.add(cables);
    return {
      lib, THREE, components, world, fragments, clipper, styler, markers, cables, plane: null, edges: null,
      meshes: new Map(), materials: new Map(), badges: new Map(), // hình, màu, chấm dùng chung
      depthReset: depthReset(THREE),
    };
  }

  function engine() {
    st.engine = st.engine || startEngine();
    st.engine.catch(() => (st.engine = null)); // cho thử lại khi mở tab lần sau
    return st.engine;
  }

  // --- IFC → .frag -----------------------------------------------------------------------------
  async function readCache(key) {
    try {
      const hit = await (await caches.open(CACHE_NAME)).match(key);
      return hit ? new Uint8Array(await hit.arrayBuffer()) : null;
    } catch {
      return null; // trình duyệt không cho dùng cache: chuyển lại từ IFC
    }
  }
  async function writeCache(key, frag) {
    try {
      const cache = await caches.open(CACHE_NAME);
      await cache.put(key, new Response(frag));
      const old = (await cache.keys()).slice(0, -5);
      await Promise.all(old.map((request) => cache.delete(request)));
    } catch (error) {
      console.warn("Không lưu được cache 3D", error);
    }
  }
  function convert(ifc, onProgress) {
    return new Promise((resolve, reject) => {
      const worker = new Worker(`${VENDOR}convert.worker.js`, { type: "module" });
      const finish = (done, value) => {
        worker.terminate();
        if (st.worker && st.worker.worker === worker) st.worker = null;
        done(value);
      };
      st.worker = { worker, cancel: () => finish(resolve, null) };
      worker.onerror = (event) => finish(reject, new Error(event.message || "Không chạy được bộ chuyển IFC"));
      worker.onmessage = ({ data }) => {
        if (data.type === "progress") onProgress(data.progress);
        else if (data.type === "done") finish(resolve, new Uint8Array(data.frag));
        else finish(reject, new Error(data.message));
      };
      worker.postMessage({ ifc, wasmPath: new URL(VENDOR, location.href).href }, [ifc]);
    });
  }
  async function fragments(project, current) {
    const key = cacheKey(project.revision);
    const cached = await readCache(key);
    if (cached) return cached;
    message("Đang tải IFC…");
    const response = await api(`/projects/${project.id}/architecture-ifc`, { raw: true });
    if (!response.ok) throw new Error(`HTTP_${response.status}`);
    const ifc = await response.arrayBuffer();
    if (!current()) return null;
    message("Đang dựng model 3D từ IFC… (chỉ lần đầu)");
    const frag = await convert(ifc, (p) => {
      if (current()) message(`Đang dựng model 3D từ IFC… ${Math.round(p * 100)}% (chỉ lần đầu)`);
    });
    if (frag) await writeCache(key, frag);
    return frag;
  }

  // --- Nạp model -------------------------------------------------------------------------------
  function load(id, revision) {
    const key = id && revision ? `${id}:${revision}` : null;
    if (key === (st.project && st.project.key)) return;
    st.project = key && { id, revision, key };
    st.seq++;
    if (st.worker) st.worker.cancel();
    if (st.visible) open();
  }

  async function clearModel(e) {
    st.loaded = null;
    select(null);
    if (e.edges) e.edges.dispose();
    e.edges = null;
    e.clipper.deleteAll();
    e.plane = null;
    if (st.model) await e.fragments.core.disposeModel(st.model.modelId);
    st.model = null;
  }

  async function open() {
    const project = st.project;
    if (!project) {
      setReady(false);
      message("Chọn hoặc tạo project để xem 3D.");
      return;
    }
    if (st.loaded === project.key) return;
    const seq = ++st.seq;
    const current = () => seq === st.seq;
    st.loaded = project.key;
    setReady(false);
    message("Đang mở trình xem 3D…");
    try {
      const e = await engine();
      if (!current()) return;
      await clearModel(e);
      if (!current()) return;
      st.loaded = project.key;
      const frag = await fragments(project, current);
      if (!current() || !frag) return;
      message("Đang dựng cảnh 3D…");
      const model = await e.fragments.core.load(frag, { modelId: `${project.key}:${seq}`, camera: e.world.camera.three });
      if (!current()) {
        await e.fragments.core.disposeModel(model.modelId);
        return;
      }
      st.model = model;
      model.getClippingPlanesEvent = () => [...(e.world.renderer.three.clippingPlanes || [])];
      e.world.scene.three.add(model.object);
      // IfcImporter dời model về gần gốc tọa độ; thiết bị và cao độ cắt phải dời theo. Không dùng
      // getCoordinationMatrix(): fragments 3.6 trả ma trận chưa điền cho lời gọi thứ hai cùng lúc.
      const [x, y, z, ...axes] = await model.getCoordinates();
      if (!current()) return;
      const xAxis = new e.THREE.Vector3(...axes.slice(0, 3));
      const yAxis = new e.THREE.Vector3(...axes.slice(3, 6));
      const zAxis = new e.THREE.Vector3().crossVectors(xAxis, yAxis);
      e.markers.matrix.makeBasis(xAxis, yAxis, zAxis).setPosition(x, y, z);
      e.markers.matrixWorldNeedsUpdate = true;
      e.cables.matrix.copy(e.markers.matrix);
      e.cables.matrixWorldNeedsUpdate = true;
      st.lift = y;
      st.range = heightRange(model.box, st.lift);
      createCut(e, model.box);
      refresh(e);
      setReady(true);
      message("");
      await home(false);
      await e.fragments.core.update(true);
    } catch (error) {
      if (!current()) return;
      st.loaded = null;
      message(`Không mở được trình xem 3D (${error.message}). Các tab khác vẫn dùng bình thường.`, true);
      report(error);
    }
  }

  // --- Mặt cắt ---------------------------------------------------------------------------------
  const down = (THREE) => new THREE.Vector3(0, -1, 0); // giữ phần nằm dưới mặt cắt
  const updateSection = latestOnly(
    async () => {
      const e = st.engine && (await st.engine);
      if (!e || !e.edges) return;
      await e.edges.update();
      await e.fragments.core.update(true);
    },
    (error) => console.warn("Không cập nhật được mặt cắt", error),
  );

  function createCut(e, box) {
    const { THREE } = e;
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());
    center.y = st.range.max + st.lift;
    const id = e.clipper.createFromNormalAndCoplanarPoint(e.world, down(THREE), center);
    e.plane = e.clipper.list.get(id);
    e.plane.autoScale = false;
    e.plane.size = Math.max(size.x, size.z) * 1.1;
    e.center = center;
    // Kéo mũi tên trong cảnh: SimplePlane đã tự dời mặt phẳng, ở đây chỉ đồng bộ thanh trượt.
    e.plane.controls.addEventListener("objectChange", () => setHeight(e.plane.helper.position.y - st.lift));
    e.edges = e.styler.create(e.plane.three, { id, world: e.world, items: { all: { style: "cut" } } });
    e.edges.visible = true;
    slider.min = st.range.min;
    slider.max = st.range.max;
    input.min = st.range.min;
    input.max = st.range.max;
    applyHeight(e, st.range.max);
  }

  function applyHeight(e, height) {
    st.height = height;
    e.plane.setFromNormalAndCoplanarPoint(down(e.THREE), new e.THREE.Vector3(e.center.x, height + st.lift, e.center.z));
    slider.value = height;
    if (document.activeElement !== input) input.value = height.toFixed(2);
    $("view3d-height-label").textContent = height >= st.range.max ? "Không cắt" : formatHeight(height);
    for (const button of $("view3d-storeys").children) {
      button.classList.toggle("on", Number(button.dataset.height) === height);
    }
    if (st.selected && st.selected.height > height) select(null);
    if (st.topView && st.cableOverlay !== undefined) drawCables(e, st.cableOverlay);
    updateSection();
  }
  async function setHeight(value) {
    const e = st.engine && (await st.engine);
    const height = st.range && clampHeight(value, st.range);
    if (!e || !e.plane || height === null) return;
    applyHeight(e, height);
  }
  slider.addEventListener("input", () => setHeight(slider.value));
  input.addEventListener("change", () => setHeight(input.value));
  input.addEventListener("blur", () => st.height !== null && (input.value = st.height.toFixed(2)));
  $("view3d-uncut").addEventListener("click", () => setHeight(st.range.max));

  // --- Thiết bị, tủ của bản nháp ---------------------------------------------------------------
  function markerGeometry(THREE, kind) {
    if (kind === "light") return new THREE.CylinderGeometry(0.11, 0.11, 0.05, 20);
    if (kind === "panel") return new THREE.BoxGeometry(0.45, 0.6, 0.16);
    if (kind === "switch") return new THREE.BoxGeometry(0.09, 0.15, 0.09);
    if (kind === "appliance") return new THREE.OctahedronGeometry(0.16);
    return new THREE.BoxGeometry(0.14, 0.14, 0.14);
  }
  const cached = (map, key, make) => {
    if (!map.has(key)) map.set(key, make());
    return map.get(key);
  };
  /** Lưới của một hình, dùng chung cho mọi thiết bị cùng khóa. */
  function shapeMeshes(e, key) {
    const { THREE } = e;
    return cached(e.meshes, key, () =>
      st.shapes.shapes[key].parts.map((part) => {
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute("position", new THREE.BufferAttribute(threePositions(part.positions), 3));
        geometry.setIndex(part.indices);
        geometry.computeBoundingSphere();
        const material = cached(e.materials, [...part.color, part.opacity].join(), () => {
          const color = new THREE.Color().setRGB(...part.color, THREE.SRGBColorSpace);
          const made = new THREE.MeshLambertMaterial({ color, flatShading: true, opacity: part.opacity });
          made.emissive.copy(color).multiplyScalar(0.2);
          made.depthWrite = part.opacity === 1;
          return made;
        });
        return { geometry, material };
      }),
    );
  }
  function badgeMaterial(e, kind) {
    return cached(e.badges, kind, () => {
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 64;
      const pen = canvas.getContext("2d");
      pen.arc(32, 32, 26, 0, 2 * Math.PI);
      pen.fillStyle = css(KIND_COLOR[kind] || "--other");
      pen.fill();
      pen.lineWidth = 8;
      pen.strokeStyle = "#0b1220";
      pen.stroke();
      return new e.THREE.SpriteMaterial({ map: new e.THREE.CanvasTexture(canvas), alphaTest: 0.5 });
    });
  }
  function shapedMarker(e, marker) {
    const group = new e.THREE.Group();
    for (const { shape, at } of [{ shape: marker.shape, at: { x: 0, y: 0, z: 0 } }, ...marker.inner]) {
      for (const { geometry, material } of shapeMeshes(e, shape)) {
        const mesh = new e.THREE.Mesh(geometry, material);
        mesh.position.set(at.x, at.y, at.z);
        group.add(mesh);
      }
    }
    const badge = new e.THREE.Sprite(badgeMaterial(e, marker.kind));
    badge.visible = false;
    group.add(badge);
    group.userData = { badge, size: Math.max(...st.shapes.shapes[marker.shape].size_m), ceiling: marker.ceiling };
    return group;
  }
  /** Chấm màu giữ cỡ cố định trên màn hình cho thiết bị quá nhỏ; nhô ra trước mặt để tường không che. */
  function updateBadges(e) {
    const camera = e.world.camera.three;
    const viewHeight = stage.clientHeight;
    const at = new e.THREE.Vector3();
    for (const group of e.markers.children) {
      const { badge, size, ceiling } = group.userData;
      if (!badge) continue;
      const distance = group.getWorldPosition(at).distanceTo(camera.position);
      const diameter = badgeSize(size, metersPerPixel(camera, distance, viewHeight));
      badge.visible = diameter > 0;
      if (!badge.visible) continue;
      badge.scale.setScalar(diameter);
      const ahead = size / 2 + diameter / 2; // mặt trước của hình là -z, gắn trần thì hướng xuống
      badge.position.set(0, ceiling ? -ahead : 0, ceiling ? 0 : -ahead);
    }
  }
  /**
   * Vật vô hình vẽ ngay trước thiết bị. Khi nhìn từ trên, nó xóa độ sâu để thiết bị hiện đè lên mặt tường bị
   * cắt mà các phần của một hình vẫn che nhau đúng thứ tự.
   */
  function depthReset(THREE) {
    const mesh = new THREE.Mesh(
      new THREE.BoxGeometry(0.001, 0.001, 0.001),
      new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false, depthTest: false, transparent: true }),
    );
    mesh.frustumCulled = false;
    mesh.renderOrder = 9;
    mesh.onBeforeRender = (renderer) => st.topView && renderer.clearDepth();
    return mesh;
  }
  /** Tải hình của bản nháp đang hiện; trong lúc chờ hoặc khi lỗi, thiết bị vẽ bằng ký hiệu. */
  async function loadShapes(e) {
    const project = st.project;
    const { overlay } = getScene();
    if (!st.visible || !project || st.shapesFor === overlay) return;
    st.shapesFor = overlay;
    try {
      const shapes = await api(`/projects/${project.id}/device-shapes`);
      if (st.project !== project || st.shapesFor !== overlay) return;
      st.shapes = { ...shapes, project: project.id };
      if (st.model) refresh(e);
    } catch (error) {
      if (st.shapesFor === overlay) st.shapesFor = null;
      console.warn("Không tải được hình thiết bị, dùng ký hiệu", error);
    }
  }
  function refresh(e) {
    const { THREE } = e;
    const scene = getScene();
    const mine = scene && st.project && scene.projectId === st.project.id;
    st.marks = mine && st.range ? storeyMarks(scene.storeys, st.range) : [];
    $("view3d-storeys").replaceChildren(
      ...st.marks.map((mark) => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = mark.name;
        button.title = `Cắt ở cao độ ${formatHeight(mark.height)}, giống mặt bằng 2D`;
        button.dataset.height = mark.height;
        button.classList.toggle("on", mark.height === st.height);
        button.addEventListener("click", () => setHeight(mark.height));
        return button;
      }),
    );

    select(null);
    for (const mesh of e.markers.children) {
      if (!mesh.userData.simple) continue; // hình và màu của thư viện dùng chung, giữ lại
      mesh.geometry.dispose();
      mesh.material.dispose();
    }
    e.markers.clear();
    e.markers.add(e.depthReset);
    const shapes = st.shapes && mine && st.shapes.project === scene.projectId ? st.shapes : null;
    st.markers = mine ? sceneMarkers(scene.overlay, shapes) : [];
    for (const marker of st.markers) {
      if (marker.shape) {
        const group = shapedMarker(e, marker);
        group.position.set(marker.at.x, marker.at.y, marker.at.z);
        group.rotation.y = (marker.yaw * Math.PI) / 180;
        for (const child of group.children) child.userData.marker = marker;
        e.markers.add(group);
        continue;
      }
      const material = new THREE.MeshLambertMaterial({ color: css(KIND_COLOR[marker.kind] || "--other") });
      material.emissive.copy(material.color).multiplyScalar(0.45);
      const mesh = new THREE.Mesh(markerGeometry(THREE, marker.kind), material);
      mesh.position.set(marker.at.x, marker.at.y, marker.at.z);
      mesh.rotation.y = (marker.yaw * Math.PI) / 180;
      mesh.userData = { marker, simple: true };
      mesh.renderOrder = 10;
      e.markers.add(mesh);
    }
    floatMarkers(e);
    updateBadges(e);
    $("view3d-device-count").textContent = st.markers.length ? ` ${st.markers.length}` : "";
    drawCables(e, mine ? scene.overlay : null);
    loadShapes(e);
  }
  /** Mỗi loại cáp một InstancedMesh: mỗi đoạn tuyến là một hộp mảnh theo trục của đoạn. */
  function drawCables(e, overlay) {
    const { THREE } = e;
    st.cableOverlay = overlay;
    for (const mesh of e.cables.children) {
      mesh.geometry.dispose();
      mesh.material.dispose();
    }
    e.cables.clear();
    const scene = getScene();
    const flatten = cableFlatten(scene && scene.storeys, st.height, st.range, st.topView);
    const boxes = cableBoxes(overlay, flatten);
    const names = new Map([
      ...((overlay && overlay.circuits) || []).map((c) => [c.circuit_id, c.name]),
      ...((overlay && overlay.feeders) || []).map((f) => [f.feeder_id, f.name]),
    ]);
    const matrix = new THREE.Matrix4();
    const turn = new THREE.Quaternion();
    for (const [owner, color] of [["feeder", "--route-f"], ["circuit", "--route-c"]]) {
      const items = boxes.filter((b) => b.owner_type === owner);
      if (!items.length) continue;
      const material = new THREE.MeshLambertMaterial({ color: css(color) });
      material.emissive.copy(material.color).multiplyScalar(0.35);
      // Nhìn từ trên: cáp đã hạ xuống dưới mặt cắt, vẽ đè lên mặt tô như chấm thiết bị (floatMarkers).
      material.depthTest = !st.topView;
      material.transparent = st.topView;
      const mesh = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), material, items.length);
      items.forEach((b, i) => {
        matrix.compose(new THREE.Vector3(b.center.x, b.center.y, b.center.z), turn, new THREE.Vector3(...b.size));
        mesh.setMatrixAt(i, matrix);
      });
      mesh.instanceMatrix.needsUpdate = true;
      mesh.computeBoundingSphere();
      mesh.renderOrder = st.topView ? 10 : 0;
      mesh.userData.cables = items.map((b) => ({ cable: true, height: b.height, text: cableText(b, names.get(b.owner_id)) }));
      e.cables.add(mesh);
    }
    const routes = new Set(boxes.map((b) => b.route_id)).size;
    $("view3d-cable-count").textContent = routes ? ` ${routes}` : "";
  }
  /** Nhìn từ trên: thiết bị áp tường nằm dưới mặt tường bị cắt, nên vẽ đè lên để thấy như mặt bằng 2D. */
  function floatMarkers(e) {
    for (const mesh of e.markers.children) {
      if (!mesh.userData.simple) continue;
      mesh.material.depthTest = !st.topView;
      mesh.material.transparent = st.topView; // vẽ sau mặt tô của mặt cắt
    }
    // Tấm cắt trong suốt ghi độ sâu: ở phối cảnh phải vẽ hình và chấm trước nó, khi nhìn từ trên thì vẽ sau cùng.
    for (const group of e.markers.children) {
      if (group.userData.badge) for (const child of group.children) child.renderOrder = st.topView ? 10 : 0;
    }
    for (const material of [...e.materials.values(), ...e.badges.values()]) {
      const transparent = st.topView || material.opacity < 1;
      if (material.transparent !== transparent) material.needsUpdate = true;
      material.transparent = transparent;
    }
  }
  async function updateOverlay() {
    if (!st.model || !st.engine) return; // lần mở tới sẽ đọc bản nháp mới nhất
    refresh(await st.engine);
  }
  $("view3d-cables").addEventListener("change", async (event) => {
    if (!st.engine) return;
    (await st.engine).cables.visible = event.target.checked;
    select(null);
  });
  $("view3d-devices").addEventListener("change", async (event) => {
    if (!st.engine) return;
    (await st.engine).markers.visible = event.target.checked;
    select(null);
  });

  function select(marker) {
    st.selected = marker;
    const box = $("view3d-info");
    box.hidden = !marker;
    if (marker && marker.cable) box.textContent = marker.text;
    else if (marker) box.textContent = `${marker.name} · ${SYMBOL_LABELS[marker.kind]} · ${formatHeight(marker.height)}`;
  }
  let pressed = null;
  stage.addEventListener("pointerdown", (event) => (pressed = { x: event.clientX, y: event.clientY }));
  stage.addEventListener("pointerup", async (event) => {
    const start = pressed;
    pressed = null;
    if (!start || !st.model || event.target.tagName !== "CANVAS") return;
    if (Math.hypot(event.clientX - start.x, event.clientY - start.y) > 4) return; // đang xoay cảnh
    const e = await st.engine;
    if (!e.markers.visible && !e.cables.visible) return select(null);
    const rect = event.target.getBoundingClientRect();
    const mouse = new e.THREE.Vector2(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      1 - ((event.clientY - rect.top) / rect.height) * 2,
    );
    const ray = new e.THREE.Raycaster();
    ray.setFromCamera(mouse, e.world.camera.three);
    const below = (h) => h.point.y <= st.height + st.lift;
    const hit = e.markers.visible
      ? ray.intersectObjects(e.markers.children, true).find((h) => h.object.visible && h.object.userData.marker && below(h))
      : null;
    if (hit) return select(hit.object.userData.marker);
    const cable = e.cables.visible
      ? ray.intersectObjects(e.cables.children, false).find((h) => h.instanceId !== undefined && below(h))
      : null;
    select(cable ? cable.object.userData.cables[cable.instanceId] : null);
  });

  // --- Góc nhìn --------------------------------------------------------------------------------
  async function home(animate = true) {
    const e = await st.engine;
    if (!st.model) return;
    const { THREE } = e;
    const box = st.model.box;
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());
    const reach = Math.max(size.x, size.y, size.z);
    const { camera } = e.world;
    floatMarkers(e);
    if (st.cableOverlay !== undefined) drawCables(e, st.cableOverlay);
    e.plane.visible = !st.topView; // nhìn từ trên thì mũi tên và tấm cắt chỉ che mặt bằng
    await camera.projection.set(st.topView ? "Orthographic" : "Perspective");
    if (st.topView) {
      await camera.controls.setLookAt(center.x, center.y + reach * 2, center.z + 0.001, center.x, center.y, center.z, false);
      await camera.controls.fitToBox(box, animate, { paddingLeft: 1, paddingRight: 1, paddingTop: 1, paddingBottom: 1 });
    } else {
      await camera.controls.setLookAt(
        center.x + reach * 0.7, center.y + reach * 0.7, center.z + reach, center.x, center.y, center.z, animate,
      );
    }
    st.model.useCamera(camera.three);
    updateBadges(e);
    e.fragments.core.update(true);
  }
  $("view3d-top").addEventListener("click", () => {
    st.topView = !st.topView;
    $("view3d-top").classList.toggle("on", st.topView);
    home().catch(report);
  });
  $("view3d-fit").addEventListener("click", () => home().catch(report));

  // --- Vòng đời --------------------------------------------------------------------------------
  async function show(visible) {
    st.visible = visible;
    if (visible) open();
    if (!st.engine) return;
    const e = await st.engine.catch(() => null);
    if (!e) return;
    e.world.renderer.enabled = st.visible; // tab ẩn thì ngừng vẽ
    if (st.visible) {
      e.world.renderer.resize();
      if (st.model) loadShapes(e);
    }
  }

  setReady(false);
  return { show, load, updateOverlay };
}
