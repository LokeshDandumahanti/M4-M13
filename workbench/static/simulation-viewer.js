import * as THREE from "./vendor/three/three.module.min.js";

// The same sRGB colour ramp drives vertex colours and the HTML legend.
const PALETTE = [[.04, .13, .78], [0, .78, 1], [.1, .8, .22], [1, .9, 0], [.9, .04, .025]];
const VIEWS = {iso: [1.4, -1.8, 1.1], front: [0, -1, 0], back: [0, 1, 0],
  left: [-1, 0, 0], right: [1, 0, 0], top: [0, -.0001, 1], bottom: [0, -.0001, -1]};

export function colorScale(value) {
  const t = Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : .5;
  const scaled = t * (PALETTE.length - 1), index = Math.min(PALETTE.length - 2, Math.floor(scaled));
  const fraction = scaled - index;
  return PALETTE[index].map((channel, c) => channel + fraction * (PALETTE[index + 1][c] - channel));
}

export function scalarValues(payload, field) {
  const count = (payload?.mesh || payload)?.vertices?.length / 3;
  const item = payload?.fields?.[field];
  if (!item || !Number.isInteger(count) || !count) return null;
  if (field === "displacement") {
    if (item.magnitude?.length === count && item.magnitude.every(Number.isFinite)) return item.magnitude;
    const vectors = item.vectors || item.values;
    if (vectors?.length !== count * 3 || !vectors.every(Number.isFinite)) return null;
    const magnitude = Array.from({length: count}, (_, i) => Math.hypot(...vectors.slice(i * 3, i * 3 + 3)));
    return magnitude.every(Number.isFinite) ? magnitude : null;
  }
  return item.values?.length === count && item.values.every(Number.isFinite) ? item.values : null;
}

export function scalarStatistics(payload, field) {
  const values = scalarValues(payload, field);
  if (!values) return null;
  const ids = (payload.mesh || payload).node_ids || [];
  let minimum = Infinity, maximum = -Infinity, minIndex = 0, maxIndex = 0;
  values.forEach((value, index) => {
    if (value < minimum) { minimum = value; minIndex = index; }
    if (value > maximum) { maximum = value; maxIndex = index; }
  });
  return {min: minimum, max: maximum, minNodeId: ids[minIndex] ?? null, maxNodeId: ids[maxIndex] ?? null,
    minIndex, maxIndex, unit: payload.fields[field].unit || "", count: values.length};
}

export function validateSimulationMesh(payload) {
  const mesh = payload?.mesh || payload;
  if (!mesh?.vertices?.length || mesh.vertices.length % 3 || !mesh.vertices.every(Number.isFinite)) {
    throw new Error("The simulation mesh has no usable finite coordinates.");
  }
  const count = mesh.vertices.length / 3;
  if (!mesh.triangles?.length || mesh.triangles.length % 3 ||
      !mesh.triangles.every(index => Number.isInteger(index) && index >= 0 && index < count)) {
    throw new Error("The simulation surface has missing or invalid triangles.");
  }
  if (mesh.node_ids && mesh.node_ids.length !== count) throw new Error("Simulation node IDs do not match the mesh.");
  return mesh;
}

export function deformedPositions(vertices, vectors, scale = 0) {
  if (!Number.isFinite(scale) || scale < 0) throw new Error("Deformation scale must be a finite nonnegative number.");
  if (vectors && (vectors.length !== vertices.length || !vectors.every(Number.isFinite))) {
    throw new Error("Displacements do not match the simulation mesh.");
  }
  return Float32Array.from(vertices, (value, index) => value + (vectors ? vectors[index] * scale : 0));
}

export function createSimulationViewer(host, {onProbe = () => {}} = {}) {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xf4f7fa);
  const perspective = new THREE.PerspectiveCamera(34, 1, .01, 100000);
  const orthographic = new THREE.OrthographicCamera(-1, 1, 1, -1, .01, 100000);
  const renderer = new THREE.WebGLRenderer({antialias: true, preserveDrawingBuffer: false});
  renderer.setPixelRatio(Math.min(globalThis.devicePixelRatio || 1, 2));
  const canvas = renderer.domElement;
  canvas.tabIndex = 0;
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "Simulation surface. Drag to rotate, scroll to zoom, or use arrow keys and plus or minus. Click a surface node to inspect its saved result.");
  host.append(canvas);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x607080, 2.4));
  const light = new THREE.DirectionalLight(0xffffff, 2.1);
  light.position.set(60, -100, 150); scene.add(light);
  const basic = new THREE.MeshBasicMaterial({vertexColors: true, side: THREE.DoubleSide,
    polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1});
  const neutral = new THREE.MeshStandardMaterial({color: 0xa9bace, roughness: .7, metalness: .08,
    side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1});
  const wireMaterial = new THREE.MeshBasicMaterial({color: 0x08111f, wireframe: true, transparent: true,
    opacity: .38, depthWrite: false});
  const ghostMaterial = new THREE.MeshBasicMaterial({color: 0x64748b, wireframe: true, transparent: true,
    opacity: .15, depthWrite: false});
  const markerMaterial = new THREE.MeshBasicMaterial({color: 0x172b4d, depthTest: false});
  const target = new THREE.Vector3(), ray = new THREE.Raycaster();
  const boundary = new THREE.Group(); scene.add(boundary);
  let camera = perspective, radius = 80, aspect = 1, zoom = 1, angle = -.9, elevation = .5;
  let mesh = null, wire = null, ghost = null, probe = null, payload = null;
  let field = "mesh", displacementScale = 0, meshVisible = true, boundaryVisible = true;
  let animation = false, animationId = null, animationStart = 0, drag = null, disposed = false;
  let baseVertices = null, vectors = null, vectorsValid = false, boundsRadius = 80;
  let selectedIndex = null, lastAnimationFrame = 0;
  const events = [];

  function listen(type, handler, options) {
    canvas.addEventListener(type, handler, options);
    events.push(() => canvas.removeEventListener(type, handler, options));
  }
  function draw() { if (!disposed && host.clientWidth && host.clientHeight) renderer.render(scene, camera); }
  function updateCamera() {
    const fit = Math.max(.08, Math.min(1, aspect));
    const distance = radius * 1.28 / (Math.sin(THREE.MathUtils.degToRad(perspective.fov) / 2) * fit) * zoom;
    const horizontal = Math.cos(elevation);
    camera.position.copy(target).add(new THREE.Vector3(Math.cos(angle) * horizontal,
      Math.sin(angle) * horizontal, Math.sin(elevation)).multiplyScalar(distance));
    camera.up.set(0, 0, 1); camera.lookAt(target);
    const height = radius * 1.35 * zoom / fit;
    orthographic.left = -height * aspect; orthographic.right = height * aspect;
    orthographic.top = height; orthographic.bottom = -height;
    perspective.near = orthographic.near = Math.max(.001, radius / 5000);
    perspective.far = orthographic.far = Math.max(10000, distance + radius * 20);
    perspective.updateProjectionMatrix(); orthographic.updateProjectionMatrix(); draw();
  }
  function resize() {
    if (disposed || !host.clientWidth || !host.clientHeight) return;
    aspect = host.clientWidth / host.clientHeight; perspective.aspect = aspect;
    renderer.setSize(host.clientWidth, host.clientHeight, false); updateCamera();
  }
  function clearProbe() {
    if (probe) { scene.remove(probe); probe.geometry.dispose(); probe = null; }
    selectedIndex = null;
  }
  function disposeObject(object) {
    object.traverse(child => {
      child.geometry?.dispose();
      if (child.material) for (const material of Array.isArray(child.material) ? child.material : [child.material]) material.dispose();
    });
  }
  function clearBoundary() {
    [...boundary.children].forEach(child => { boundary.remove(child); disposeObject(child); });
  }
  function clearGeometry() {
    clearProbe(); clearBoundary();
    if (wire) { scene.remove(wire); wire = null; }
    if (mesh) { scene.remove(mesh); mesh.geometry.dispose(); mesh = null; }
    if (ghost) { scene.remove(ghost); ghost.geometry.dispose(); ghost = null; }
  }
  function addBoundary() {
    clearBoundary();
    const source = payload.boundary || payload.markers || {};
    const fixed = source.fixed || source.constraints || [];
    const positions = fixed.filter(item => item.position?.length === 3 && item.position.every(Number.isFinite));
    if (positions.length) {
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions.flatMap(item => item.position), 3));
      const material = new THREE.PointsMaterial({color: 0x48e2b1, size: Math.max(.3, boundsRadius * .022),
        sizeAttenuation: true, depthTest: false});
      const points = new THREE.Points(geometry, material); points.renderOrder = 4; boundary.add(points);
    }
    const loads = (source.loads || []).filter(item => item.position?.length === 3 && item.position.every(Number.isFinite)
      && item.vector?.length === 3 && item.vector.every(Number.isFinite) && Math.hypot(...item.vector) > 0);
    // Arrow lengths are symbolic; their direction comes from the saved deck.
    for (const item of loads.slice(0, 400)) {
      const direction = new THREE.Vector3(...item.vector).normalize();
      const arrow = new THREE.ArrowHelper(direction, new THREE.Vector3(...item.position),
        boundsRadius * .24, 0xffb34d, boundsRadius * .065, boundsRadius * .035);
      boundary.add(arrow);
    }
    boundary.visible = boundaryVisible;
  }
  function updateProbePosition() {
    if (probe && selectedIndex !== null) {
      const coordinates = mesh.geometry.attributes.position;
      probe.position.set(coordinates.getX(selectedIndex), coordinates.getY(selectedIndex), coordinates.getZ(selectedIndex));
    }
  }
  function applyDeformation(scale) {
    if (!mesh) return;
    const values = mesh.geometry.attributes.position.array;
    for (let i = 0; i < values.length; i++) values[i] = baseVertices[i] + (vectorsValid ? vectors[i] * scale : 0);
    mesh.geometry.attributes.position.needsUpdate = true;
    mesh.geometry.computeVertexNormals();
    mesh.geometry.computeBoundingSphere();
    ghost.visible = vectorsValid && scale !== 0;
    updateProbePosition(); draw();
  }
  function stopAnimation() {
    animation = false;
    if (animationId !== null) cancelAnimationFrame(animationId);
    animationId = null;
  }
  function animate(time) {
    if (!animation || disposed) return;
    if (!animationStart) animationStart = time;
    // Smooth zero-to-positive cycle; this is display interpolation, not a time solution.
    if (time - lastAnimationFrame >= 32) {
      const phase = (time - animationStart) / 1600 * Math.PI * 2;
      applyDeformation(displacementScale * (.5 - .5 * Math.cos(phase)));
      lastAnimationFrame = time;
    }
    animationId = requestAnimationFrame(animate);
  }
  function setAnimation(on) {
    stopAnimation();
    if (on && vectorsValid && displacementScale > 0) {
      animation = true; animationStart = lastAnimationFrame = 0;
      animationId = requestAnimationFrame(animate);
    } else applyDeformation(displacementScale);
    return animation;
  }
  function setField(name) {
    clearProbe(); onProbe(null);
    const values = name === "mesh" ? null : scalarValues(payload, name);
    field = values ? name : "mesh";
    if (!mesh) return field;
    if (values) {
      const stats = scalarStatistics(payload, name), span = stats.max - stats.min;
      const colors = new Float32Array(values.length * 3), color = new THREE.Color();
      values.forEach((value, index) => {
        const t = span > 0 ? (value - stats.min) / span : .5;
        color.setRGB(...colorScale(t), THREE.SRGBColorSpace);
        colors[index * 3] = color.r; colors[index * 3 + 1] = color.g; colors[index * 3 + 2] = color.b;
      });
      mesh.geometry.setAttribute("color", new THREE.BufferAttribute(colors, 3));
      mesh.material = basic;
    } else mesh.material = neutral;
    draw(); return field;
  }
  function setDeformation(scale) {
    if (!Number.isFinite(scale) || scale < 0) throw new Error("Use a nonnegative deformation scale.");
    displacementScale = vectorsValid ? Math.min(scale, 1000000) : 0;
    const wasAnimating = animation;
    stopAnimation(); applyDeformation(displacementScale);
    if (wasAnimating) setAnimation(true);
    return displacementScale;
  }
  function setMesh(visible) { meshVisible = Boolean(visible); if (wire) wire.visible = meshVisible; draw(); }
  function setBoundary(visible) { boundaryVisible = Boolean(visible); boundary.visible = boundaryVisible; draw(); }
  function setView(name = "iso") {
    const [x, y, z] = VIEWS[name] || VIEWS.iso;
    angle = Math.atan2(y, x); elevation = Math.atan2(z, Math.hypot(x, y));
    camera = name === "iso" ? perspective : orthographic; zoom = 1; updateCamera();
  }
  function fit() {
    if (!mesh) return;
    const box = new THREE.Box3().setFromBufferAttribute(mesh.geometry.attributes.position);
    if (ghost?.visible) box.union(new THREE.Box3().setFromBufferAttribute(ghost.geometry.attributes.position));
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    target.copy(sphere.center);
    radius = Math.max(sphere.radius, boundsRadius, .01);
    zoom = 1; updateCamera();
  }
  function load(next) {
    const source = validateSimulationMesh(next);
    stopAnimation(); clearGeometry(); payload = next;
    baseVertices = Float32Array.from(source.vertices);
    const item = next.fields?.displacement;
    vectors = item?.vectors || item?.values || null;
    vectorsValid = Boolean(vectors?.length === baseVertices.length && vectors.every(Number.isFinite));
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.Float32BufferAttribute(baseVertices, 3));
    geometry.setIndex(source.triangles); geometry.computeVertexNormals(); geometry.computeBoundingSphere();
    boundsRadius = Math.max(geometry.boundingSphere.radius, .01);
    radius = boundsRadius; target.copy(geometry.boundingSphere.center);
    mesh = new THREE.Mesh(geometry, neutral); scene.add(mesh);
    wire = new THREE.Mesh(geometry, wireMaterial); wire.visible = meshVisible; wire.renderOrder = 1; scene.add(wire);
    ghost = new THREE.Mesh(geometry.clone(), ghostMaterial); ghost.visible = false; scene.add(ghost);
    addBoundary();
    // Loading another case never reuses a previous case's magnification.
    displacementScale = 0;
    setField(field); setView("iso"); resize();
    return {fields: ["mesh", ...["displacement", "von_mises"].filter(name => scalarValues(next, name))],
      canDeform: vectorsValid, nodes: baseVertices.length / 3, triangles: source.triangles.length / 3};
  }
  function pick(event) {
    if (!mesh) return;
    const bounds = canvas.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    ray.setFromCamera(new THREE.Vector2((event.clientX - bounds.left) / bounds.width * 2 - 1,
      1 - (event.clientY - bounds.top) / bounds.height * 2), camera);
    const hit = ray.intersectObject(mesh)[0];
    clearProbe();
    if (!hit?.face) { onProbe(null); draw(); return; }
    const positions = mesh.geometry.attributes.position;
    const candidates = [hit.face.a, hit.face.b, hit.face.c];
    let index = candidates[0], distance = Infinity;
    for (const candidate of candidates) {
      const point = new THREE.Vector3(positions.getX(candidate), positions.getY(candidate), positions.getZ(candidate));
      const d = point.distanceToSquared(hit.point);
      if (d < distance) { distance = d; index = candidate; }
    }
    selectedIndex = index;
    probe = new THREE.Mesh(new THREE.SphereGeometry(boundsRadius * .013, 12, 8), markerMaterial);
    probe.renderOrder = 8; scene.add(probe); updateProbePosition();
    const scalars = scalarValues(payload, field), stats = scalarStatistics(payload, field);
    onProbe({node_id: (payload.mesh || payload).node_ids?.[index] ?? index,
      position: Array.from(baseVertices.slice(index * 3, index * 3 + 3)),
      displacement: vectorsValid ? Array.from(vectors.slice(index * 3, index * 3 + 3)) : null,
      displacement_magnitude: scalarValues(payload, "displacement")?.[index] ?? null,
      von_mises: scalarValues(payload, "von_mises")?.[index] ?? null,
      field, value: scalars?.[index] ?? null, unit: stats?.unit || ""});
    draw();
  }

  listen("pointerdown", event => {
    if (event.button !== 0) return;
    drag = {x: event.clientX, y: event.clientY, distance: 0}; canvas.setPointerCapture(event.pointerId);
  });
  listen("pointermove", event => {
    if (!drag) return;
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
    drag = {x: event.clientX, y: event.clientY, distance: drag.distance + Math.hypot(dx, dy)};
    if (drag.distance <= 3) return;
    camera = perspective; angle -= dx * .008;
    elevation = THREE.MathUtils.clamp(elevation + dy * .008, -1.53, 1.53); updateCamera();
  });
  listen("pointerup", event => { if (drag?.distance <= 3) pick(event); drag = null; });
  for (const type of ["pointercancel", "lostpointercapture"]) listen(type, () => { drag = null; });
  listen("wheel", event => { event.preventDefault(); zoom = THREE.MathUtils.clamp(zoom * Math.exp(event.deltaY * .001), .08, 15); updateCamera(); }, {passive: false});
  listen("keydown", event => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const turn = {ArrowLeft: [-.12, 0], ArrowRight: [.12, 0], ArrowUp: [0, .12], ArrowDown: [0, -.12]}[event.key];
    const scale = {"+": .9, "=": .9, "-": 1.1}[event.key];
    if (!turn && !scale && !["Home", "Escape"].includes(event.key)) return;
    event.preventDefault();
    if (turn) { camera = perspective; angle += turn[0]; elevation = THREE.MathUtils.clamp(elevation + turn[1], -1.53, 1.53); updateCamera(); }
    else if (scale) { zoom = THREE.MathUtils.clamp(zoom * scale, .08, 15); updateCamera(); }
    else if (event.key === "Home") fit();
    else { clearProbe(); onProbe(null); draw(); }
  });
  const observer = new ResizeObserver(resize); observer.observe(host);
  function dispose() {
    if (disposed) return;
    stopAnimation(); observer.disconnect(); events.forEach(remove => remove());
    clearGeometry(); basic.dispose(); neutral.dispose(); wireMaterial.dispose(); ghostMaterial.dispose(); markerMaterial.dispose();
    renderer.dispose(); renderer.forceContextLoss(); canvas.remove(); disposed = true;
  }
  setView("iso"); resize();
  return {load, setField, setDeformation, setMesh, setBoundary, setView, fit, resize, setAnimation, dispose};
}
