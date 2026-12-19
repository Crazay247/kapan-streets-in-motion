"use strict";
const $ = id => document.getElementById(id);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

// ---------------------------------------------------------------------------
// Six agent characters. Colours are the Okabe-Ito colour-blind-safe palette so
// every character reads against the white/grey block and against each other.
// ---------------------------------------------------------------------------
let personaByLabel = new Map();
let personas = [];
function profileInfo(label){
  for (const p of personas) if ((label || "").startsWith(p.key.split("_")[0])) return p;
  return personas[0] || {name:"Walker", archetype:"", tone:"#777777", line:""};
}
function mixHex(hex, target, t){
  const a = parseInt(hex.slice(1), 16), b = parseInt(target.slice(1), 16);
  const r = Math.round((a >> 16) * (1 - t) + (b >> 16) * t);
  const g = Math.round(((a >> 8) & 255) * (1 - t) + ((b >> 8) & 255) * t);
  const bl = Math.round((a & 255) * (1 - t) + (b & 255) * t);
  return (r << 16) | (g << 8) | bl;
}
function agentHex(label, status){
  const info = profileInfo(label);
  if (status === 2) return 0x161616;                 // stranded: near-black
  if (status === 1) return mixHex(info.tone, "#ffffff", 0.34); // arrived: faded
  return parseInt(info.tone.slice(1), 16);
}
// Silhouette differences: height / width multipliers per character.
const SILHOUETTES = [
  [/^P0/, 1.00, 1.02], [/^P1/, 1.00, 1.00], [/^P2/, 0.82, 0.78],
  [/^P3/, 0.95, 0.90], [/^P4/, 1.12, 0.78], [/^P5/, 0.95, 1.04],
];
function silhouette(label){
  for (const [re, sx, sy] of SILHOUETTES) if (re.test(label || "")) return {sx, sy};
  return {sx: 1, sy: 1};
}
// Distance-aware pawn scale: life-size-ish up close, ~2x board-game
// figures at the opening view, and larger in plan so walkers stay
// readable from above. Interpolated on log(camera radius) between stops.
const AGENT_SCALE_STOPS = [
  [90, 0.65], [150, 1.1], [235, 2.0], [600, 3.4], [1150, 4.2], [1800, 5.0],
];
function agentBaseScale(radius){
  const stops = AGENT_SCALE_STOPS;
  if (radius <= stops[0][0]) return stops[0][1];
  for (let i = 1; i < stops.length; i++) {
    const [r1, s1] = stops[i];
    if (radius <= r1) {
      const [r0, s0] = stops[i - 1];
      const t = Math.log(radius / r0) / Math.log(r1 / r0);
      return s0 + (s1 - s0) * t;
    }
  }
  return stops[stops.length - 1][1];
}
function agentScale(id, label){
  const jitter = 0.95 + ((Math.abs(id * 37) % 10) * 0.011);
  return agentBaseScale(cam.radius) * jitter;
}
const SKIN_TONES = [0xf6cf9f, 0xe8b07d, 0xc68642, 0x8d5524, 0xffdbac];
function skinHex(id){ return SKIN_TONES[Math.abs(id * 29) % SKIN_TONES.length]; }
// ---------------------------------------------------------------------------
// Backend wiring
// ---------------------------------------------------------------------------
// The FastAPI/Mesa backend may live on another host (Vercel page -> Render
// API). The server injects its origin into the page; "" means same origin.
// Only /api requests move: the page and its static data stay where served.
const API_BASE = (() => {
  const raw = String(window.KAPAN_API_BASE || "").replace(/\/+$/, "");
  return /^https?:\/\//.test(raw) ? raw : "";
})();
// One simulation per visitor: the backend keeps a separate Mesa model per
// session id, so two people never control the same run. Persisted so a
// reload resumes the same run instead of starting a new one.
const SESSION_ID = (() => {
  try {
    let id = localStorage.getItem("kapanSession");
    if (!id) {
      id = (window.crypto && crypto.randomUUID)
        ? crypto.randomUUID()
        : "s" + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
      localStorage.setItem("kapanSession", id);
    }
    return id;
  } catch (e) { return ""; }
})();
async function api(path, body){
  const headers = SESSION_ID ? {"X-Kapan-Session": SESSION_ID} : {};
  if (body) headers["Content-Type"] = "application/json";
  // A hung backend must not freeze the controls: give up after 90 s with a
  // readable error (the boot retry already handles the waking case).
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 90000);
  let res;
  try {
    res = await fetch(API_BASE + path, body ? {
      method: "POST", headers, signal: controller.signal,
      body: JSON.stringify(body),
    } : {headers, signal: controller.signal});
  } catch (e) {
    throw new Error(e && e.name === "AbortError"
      ? `The simulation server did not answer within 90 s (${API_BASE || "same origin"}).`
      : String((e && e.message) || e));
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    // FastAPI puts the readable reason in {"detail": ...}; surface it alone.
    let message = await res.text();
    try { message = JSON.parse(message).detail || message; } catch (e) { /* raw text */ }
    throw new Error(message);
  }
  return res.json();
}
// Failures are reported, never silent: one bad frame, chart or promise must
// not stop the simulation or blank the page. Kept in a small strip of its own
// so a run-summary banner is never overwritten.
let lastFailure = "";
function reportFailure(where, err){
  const message = `${where}: ${(err && err.message) || err}`;
  if (message === lastFailure) return;   // one report per distinct failure
  lastFailure = message;
  console.error(where, err);
  let el = document.getElementById("errorStrip");
  if (!el) {
    el = document.createElement("div");
    el.id = "errorStrip";
    el.className = "failureStrip";
    el.setAttribute("role", "alert");
    document.body.appendChild(el);
  }
  el.textContent = `Something failed (${message}). The simulation keeps running.`;
  clearTimeout(el._hide);
  el._hide = setTimeout(() => el.remove(), 12000);
}
window.addEventListener("error", ev => reportFailure("page error", ev.error || ev.message));
window.addEventListener("unhandledrejection", ev => reportFailure("request failed", ev.reason));
// The server rebuilt this run from the identity the page sends (it had
// restarted or freed the session): the run continues, and the page says why.
function showRestoredNote(){
  let el = document.getElementById("restoredNote");
  if (!el) {
    el = document.createElement("div");
    el.id = "restoredNote";
    el.className = "restoredNote";
    el.setAttribute("role", "status");
    document.body.appendChild(el);
  }
  el.textContent = "Your run was restored after a server reset (restart or idle timeout) - nothing was lost.";
  clearTimeout(el._hide);
  el._hide = setTimeout(() => el.remove(), 10000);
}
// Run one renderer; a failed chart must not abort the rest of the snapshot.
function safe(name, fn){
  try { fn(); } catch (e) { reportFailure(name, e); }
}
// Requests can overlap (an automatic step while the viewer clicks a case).
// The server serialises them; this keeps the display ordered: a snapshot is
// only shown if no newer request has already been applied.
async function applyApi(path, body, opts){
  const seq = ++requestSeq;
  const snap = await api(path, body);
  // Any answered request refreshes the server's idle clock for this session.
  lastServerAt = Date.now(); idleWarned = false;
  document.getElementById("idleToast")?.remove();
  if (seq < appliedSeq) return null;
  appliedSeq = seq;
  applySnapshot(snap, opts);
  return snap;
}

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------
let meta = null, snapshot = null, agentList = [];
let playing = false, playTimer = null;
let stepping = false, resetting = false;
let requestSeq = 0, appliedSeq = 0;
let lastApiError = "";
let lastServerAt = Date.now(), idleWarned = false;
let displayed = new Map(), targets = new Map();
let nodeUtm = [], pathState = new Map();
let pathCache = new Map();
let pathsById = new Map();
let perfRenderCap = Infinity, perfMode = false;
let lastSnapshotAt = 0, forceRenderFrames = 0;
const __kapanPerf = {frames: 0, renders: 0};
window.__kapanPerf = __kapanPerf;
function markDirty(){ forceRenderFrames = Math.max(forceRenderFrames, 5); }
let activeCase = null;
// Closure toggles of the current run, sent with every step so the server can
// reconstruct this exact run on any (serverless) instance: stateless sync.
let runEvents = [];

// ---------------------------------------------------------------------------
// Three.js scene
// ---------------------------------------------------------------------------
const wrap = $("stage"), glHost = $("gl"), tooltip = $("tooltip");
let renderer = null, scene = null, camera = null;
let centerX = 0, centerY = 0;
let buildingsGroup = null, greenGroup = null, treesGroup = null, facilitiesGroup = null, contoursGroup = null;
// Named places drawn as billboard name tags; [{name, x, y}] in world metres.
const placeLabels = [];
let hemiLight = null, sunLight = null, lampsSpine = null, lampsAll = null;
let facilityHeads = null, facilityItems = [];
let routesLines = null, closedGroup = null;
let isolateProfile = null, laneOverlay = null, lastStats = null;
let slopeMode = false, slopeOverlay = null, slopeToggleEl = null;
let bodyMesh = null, headMesh = null, haloMesh = null;
let armLMesh = null, armRMesh = null, legLMesh = null, legRMesh = null;
const gait = new Map(); // id -> {x, y, gaitPhase, amp} walk-cycle state
let propMeshes = {};   // per-character accessory instanced meshes, keyed P0..P5
let childBodyMesh = null, childHeadMesh = null;  // P4 walks with a child
let edgesLocal = [];
// Edge geometry by node-index pair, in UTM: lets an interpolated walker
// follow the drawn street (bends included) instead of a straight chord
// between junctions. Built once when meta loads (buildEdgeGeom).
let edgeGeomUtm = new Map();
const MAX_PEOPLE = 2600;
const cam = {
  theta: 0.72, phi: 1.02, radius: 380,
  target: new THREE.Vector3(),
  gTheta: 0.72, gPhi: 1.02, gRadius: 380,
  gTarget: new THREE.Vector3(),
  vTheta: 0, vPhi: 0,
};
const CAM_LIMITS = {minRadius: 90, maxRadius: 1800, minPhi: 0.12, maxPhi: 1.55};

function localVec3(x, y, h = 0){
  return new THREE.Vector3(x - centerX, h, -(y - centerY));
}
let glLost = false;
function initGL(){
  if (typeof THREE === "undefined") throw new Error("3D library failed to load");
  renderer = new THREE.WebGLRenderer({antialias: true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  glHost.appendChild(renderer.domElement);
  // A lost GPU context (driver reset, tab eviction) must not kill the view:
  // prevent the default so the browser may restore it, and report it once.
  renderer.domElement.addEventListener("webglcontextlost", ev => {
    ev.preventDefault();
    glLost = true;
    reportFailure("3D view", new Error("graphics context lost - waiting for the browser to restore it"));
  });
  renderer.domElement.addEventListener("webglcontextrestored", () => {
    glLost = false;
    forceRenderFrames = 3;
    resizeGL();
    console.info("3D view restored");
  });
  // Keyboard access to the 3D view (see the keydown handler below).
  const cnv = renderer.domElement;
  cnv.tabIndex = 0;
  cnv.setAttribute("role", "application");
  cnv.setAttribute("aria-label",
    "3D view of Kapan. Arrow keys and W A S D fly the camera from anywhere on the page, "
    + "Shift plus arrows or WASD looks around in place, Q and E look up and down, plus and minus zoom, R resets the view, "
    + "keys 1 2 3 choose camera presets, Space plays or pauses.");

  scene = new THREE.Scene();
  // Ground mid-tone: buildings are near-white and roads dark, so the
  // ground has to sit between them for the map to read at a glance.
  scene.background = new THREE.Color(0xe7e5df);
  scene.fog = new THREE.Fog(0xe7e5df, 1600, 3600);
  camera = new THREE.PerspectiveCamera(40, 1, 1, 8000);
  cam.target.set(0, 0, 0); cam.gTarget.set(0, 0, 0);

  hemiLight = new THREE.HemisphereLight(0xffffff, 0xcdc9c0, 0.72);
  scene.add(hemiLight);
  const sun = new THREE.DirectionalLight(0xfffdf7, 1.18);
  sunLight = sun;
  sun.position.set(480, 760, 320);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.camera.left = -700; sun.shadow.camera.right = 700;
  sun.shadow.camera.top = 700; sun.shadow.camera.bottom = -700;
  sun.shadow.camera.near = 100; sun.shadow.camera.far = 2600;
  sun.shadow.bias = -0.0004;
  scene.add(sun);
  scene.add(new THREE.AmbientLight(0xffffff, 0.25));

  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(4200, 4200),
    new THREE.MeshLambertMaterial({color: 0xe7e5df})
  );
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -0.08;
  ground.receiveShadow = true;
  scene.add(ground);

  closedGroup = new THREE.Group();
  scene.add(closedGroup);
  resizeGL();
}
function resizeGL(){
  if (!renderer) return;
  const w = wrap.clientWidth, h = wrap.clientHeight;
  if (!w || !h) return;
  // Update the canvas CSS size too: with updateStyle=false the canvas keeps
  // its drawing-buffer size as layout width, so at DPR 2 (phones) it laid out
  // at twice the stage width and the 3D view was clipped.
  renderer.setSize(w, h);
  forceRenderFrames = Math.max(forceRenderFrames, 5);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
new ResizeObserver(resizeGL).observe(wrap);
// A drag-resize fires hundreds of events; resizing the GL buffer on each is
// wasted work. Draw immediately on the first event, then settle once at the
// end - the settle call is exact, so no size is ever left stale.
let resizeTimer = 0;
window.addEventListener("resize", () => {
  if (!resizeTimer) resizeGL();
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { resizeTimer = 0; resizeGL(); }, 120);
});

function placeCamera(){
  const sp = Math.sin(cam.phi);
  camera.position.set(
    cam.target.x + cam.radius * sp * Math.sin(cam.theta),
    cam.target.y + cam.radius * Math.cos(cam.phi),
    cam.target.z + cam.radius * sp * Math.cos(cam.theta)
  );
  camera.lookAt(cam.target);
}
function coreLocalTarget(){
  if (!meta) return new THREE.Vector3();
  const [cx0, cx1, cy0, cy1] = meta.core_bounds;
  return localVec3((cx0 + cx1) / 2, (cy0 + cy1) / 2, 0);
}
function handballLocalTarget(){
  // The shared reference point (data/geo_reference.json via /api/meta) is
  // the contract origin; the label is only a fallback.
  if (meta && meta.reference) return localVec3(meta.reference.e, meta.reference.n, 0);
  const hb = placeLabels.find(p => /handball/i.test(p.name));
  return hb ? new THREE.Vector3(hb.x, 0, hb.y) : null;
}
function homeTarget(){ return handballLocalTarget() || coreLocalTarget(); }
let activePreset = "orbit";
let followId = null;
function clearFollow(){
  followId = null;
  const b = $("viewFollow");
  if (b) { b.classList.remove("active"); b.setAttribute("aria-pressed", "false"); }
}
function setPreset(name){
  clearFollow();
  activePreset = name;
  for (const [id, key] of [["viewOrbit", "orbit"], ["viewTop", "plan"], ["viewStreet", "block"]]) {
    const on = key === name;
    const b = $(id);
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  }
}
// Any manual camera move (drag, wheel, keys) leaves the preset state.
function manualCamera(){ if (activePreset !== null) setPreset(null); }
function resetView(){
  cam.gTheta = 0.72; cam.gPhi = 0.94; cam.gRadius = 235;
  cam.vTheta = 0; cam.vPhi = 0;
  cam.gTarget.copy(homeTarget());
  setPreset("orbit");
}
$("viewOrbit").addEventListener("click", resetView);
$("viewTop").addEventListener("click", () => {
  cam.gTheta = 0.72; cam.gPhi = 0.12; cam.gRadius = 1150;
  cam.vTheta = 0; cam.vPhi = 0; cam.gTarget.set(0, 0, 0);
  setPreset("plan");
});
$("viewStreet").addEventListener("click", () => {
  cam.gTheta = 0.72; cam.gPhi = 1.22; cam.gRadius = 150;
  cam.vTheta = 0; cam.vPhi = 0;
  cam.gTarget.copy(coreLocalTarget());
  setPreset("block");
});
$("viewFollow").addEventListener("click", () => {
  if (followId !== null) { clearFollow(); return; }
  manualCamera();
  const a = agentList.find(x => x.status === 0) || agentList[0];
  if (!a) return;
  followId = a.id;
  const b = $("viewFollow");
  b.classList.add("active");
  b.setAttribute("aria-pressed", "true");
});

// ---------------------------------------------------------------------------
// Streets: asphalt + footpath bands, footways, kerbs and dashed centrelines
// ---------------------------------------------------------------------------
function edgePointsLocal(e){
  return e.points.map(([x, y]) => localVec3(x, y, 0));
}
function normalsFor(pts){
  return pts.map((p, i) => {
    const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)];
    const dx = b.x - a.x, dz = b.z - a.z;
    const len = Math.hypot(dx, dz) || 1;
    return [-dz / len, dx / len];
  });
}
function strip(geometryArrays, pts, norms, offset, width, y, color){
  const hw = width / 2;
  const pos = geometryArrays.pos, col = geometryArrays.col;
  for (let i = 1; i < pts.length; i++) {
    const p0 = pts[i - 1], p1 = pts[i], n0 = norms[i - 1], n1 = norms[i];
    const aL = [p0.x + n0[0] * (offset + hw), y, p0.z + n0[1] * (offset + hw)];
    const aR = [p0.x + n0[0] * (offset - hw), y, p0.z + n0[1] * (offset - hw)];
    const bL = [p1.x + n1[0] * (offset + hw), y, p1.z + n1[1] * (offset + hw)];
    const bR = [p1.x + n1[0] * (offset - hw), y, p1.z + n1[1] * (offset - hw)];
    // two triangles, same flat tone
    for (const v of [aL, bL, aR, aR, bL, bR]) {
      pos.push(v[0], v[1], v[2]);
      col.push(color.r, color.g, color.b);
    }
  }
}
function meshFrom(pos, col, material){
  const geom = new THREE.BufferGeometry();
  geom.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geom.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
  const mesh = new THREE.Mesh(geom, material);
  mesh.frustumCulled = false;
  return mesh;
}
function buildStreets(){
  const asphalt = {pos: [], col: []}, sidewalk = {pos: [], col: []};
  const paths = {pos: [], col: []}, kerbs = {pos: [], col: []};
  const dashes = [], dashCol = [];
  // Three readable planes: dark asphalt, mid sidewalks/footpaths, white kerbs
  // against the mid ground. The old values were all near-white, which made
  // the block dissolve into the background at overview zoom.
  const inCore = new THREE.Color(0x3f3f3f), outCore = new THREE.Color(0x8f8c85);
  const walkIn = new THREE.Color(0xd3cfc5), walkOut = new THREE.Color(0xdcd8cf);
  const pathIn = new THREE.Color(0xa9a190), pathOut = new THREE.Color(0xc4bdaf);
  const kerbCol = new THREE.Color(0xfbfaf6);

  edgesLocal = meta.edges.map(edgePointsLocal);
  meta.edges.forEach((e, i) => {
    const pts = edgesLocal[i];
    if (!pts.length) return;
    const norms = normalsFor(pts);
    const pedestrian = ["footway", "path", "cycleway", "steps"].includes(e.highway);
    if (pedestrian) {
      const w = Math.max(2.2, Math.min(e.width_m || 1.8, 3.4));
      strip(paths, pts, norms, 0, w, 0.045, e.core ? pathIn : pathOut);
      return;
    }
    const w = Math.max(3.0, Math.min(e.width_m || 3.5, 9.0));
    strip(sidewalk, pts, norms, 0, w + 3.2, 0.025, e.core ? walkIn : walkOut);
    strip(asphalt, pts, norms, 0, w, 0.05, e.core ? inCore : outCore);
    strip(kerbs, pts, norms, (w / 2) + 0.08, 0.22, 0.062, kerbCol);
    strip(kerbs, pts, norms, -((w / 2) + 0.08), 0.22, 0.062, kerbCol);
    for (let k = 1; k < pts.length; k++) {
      const a = pts[k - 1], b = pts[k];
      const len = a.distanceTo(b);
      if (len < 2) continue;
      const dx = (b.x - a.x) / len, dz = (b.z - a.z) / len;
      const total = Math.floor(len / 11);
      for (let d = 0; d < total; d++) {
        const t0 = (d * 11 + 2) / len, t1 = Math.min((d * 11 + 8) / len, 1);
        dashes.push(a.x + (b.x - a.x) * t0, 0.075, a.z + (b.z - a.z) * t0);
        dashes.push(a.x + (b.x - a.x) * t1, 0.075, a.z + (b.z - a.z) * t1);
      }
    }
  });

  const flat = new THREE.MeshBasicMaterial({vertexColors: true, side: THREE.DoubleSide});
  scene.add(meshFrom(sidewalk.pos, sidewalk.col, flat));
  scene.add(meshFrom(asphalt.pos, asphalt.col, flat));
  scene.add(meshFrom(kerbs.pos, kerbs.col, flat));
  scene.add(meshFrom(paths.pos, paths.col, flat));

  const dashGeom = new THREE.BufferGeometry();
  dashGeom.setAttribute("position", new THREE.Float32BufferAttribute(dashes, 3));
  const dashLines = new THREE.LineSegments(dashGeom,
    new THREE.LineBasicMaterial({color: 0xe9e5db, transparent: true, opacity: 0.75}));
  scene.add(dashLines);

  // Study (focus block) boundary: the demand origins start inside it and
  // the opening camera sits on it. A brick-red ground band (world-width,
  // so it stays visible at overview zoom where a 1px line vanishes) with
  // corner posts and a name tag - the wider network beyond is still walked.
  const [cx0, cx1, cy0, cy1] = meta.core_bounds;
  const hw = 2.3; // half band width, metres
  const bandShape = new THREE.Shape();
  bandShape.moveTo(cx0 - centerX - hw, cy0 - centerY - hw);
  bandShape.lineTo(cx1 - centerX + hw, cy0 - centerY - hw);
  bandShape.lineTo(cx1 - centerX + hw, cy1 - centerY + hw);
  bandShape.lineTo(cx0 - centerX - hw, cy1 - centerY + hw);
  bandShape.closePath();
  const bandHole = new THREE.Path();
  bandHole.moveTo(cx0 - centerX + hw, cy0 - centerY + hw);
  bandHole.lineTo(cx1 - centerX - hw, cy0 - centerY + hw);
  bandHole.lineTo(cx1 - centerX - hw, cy1 - centerY + hw);
  bandHole.lineTo(cx0 - centerX + hw, cy1 - centerY + hw);
  bandHole.closePath();
  bandShape.holes.push(bandHole);
  const coreBand = new THREE.Mesh(new THREE.ShapeGeometry(bandShape),
    new THREE.MeshBasicMaterial({color: 0xb3402a, transparent: true, opacity: 0.92,
                                 side: THREE.DoubleSide, depthWrite: false}));
  coreBand.rotation.x = -Math.PI / 2; // shape Y -> -Z, matching localVec3
  coreBand.position.y = 0.22;
  coreBand.renderOrder = 3;
  coreBand.frustumCulled = false;
  scene.add(coreBand);
  const postGeom = new THREE.CylinderGeometry(2.0, 2.0, 9, 10);
  const postMat = new THREE.MeshBasicMaterial({color: 0xb3402a});
  for (const [px, py] of [[cx0, cy0], [cx1, cy0], [cx1, cy1], [cx0, cy1]]) {
    const v = localVec3(px, py, 0);
    const post = new THREE.Mesh(postGeom, postMat);
    post.position.set(v.x, 4.5, v.z);
    scene.add(post);
  }
  addPlaceLabel("Study boundary", (cx0 + cx1) / 2 - centerX, -(cy1 - centerY) + 7,
                {kind: "study-boundary"});

  // Outer world bound: dashed rectangle at the navigation limit.
  const [bx0, bx1, by0, by1] = meta.bounds;
  const worldCorners = [
    localVec3(bx0 - 90, by0 - 90, 0.17), localVec3(bx1 + 90, by0 - 90, 0.17),
    localVec3(bx1 + 90, by1 + 90, 0.17), localVec3(bx0 - 90, by1 + 90, 0.17),
  ];
  const worldGeom = new THREE.BufferGeometry().setFromPoints(worldCorners);
  const worldLine = new THREE.LineLoop(worldGeom,
    new THREE.LineDashedMaterial({color: 0x1c1c1c, dashSize: 16, gapSize: 10,
                                  transparent: true, opacity: 0.35}));
  worldLine.computeLineDistances();
  scene.add(worldLine);
  buildLamps();
}

// ---------------------------------------------------------------------------
// Green space, trees, facilities
// ---------------------------------------------------------------------------
// A map-style name tag for a place: text drawn once into a canvas texture and
// billboarded, so it stays readable from any camera angle without a font file.
// World-scaled like the buildings, so it shrinks as you zoom out.
function addPlaceLabel(text, x, z, props = {}){
  const font = '600 44px "Segoe UI", system-ui, sans-serif';
  const probe = document.createElement("canvas").getContext("2d");
  probe.font = font;
  const padX = 30, h = 76;
  const canvas = document.createElement("canvas");
  canvas.width = Math.ceil(probe.measureText(text).width) + padX * 2;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  ctx.font = font;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  const r = h / 2;
  ctx.beginPath();
  ctx.moveTo(r, 0); ctx.lineTo(canvas.width - r, 0);
  ctx.arc(canvas.width - r, r, r, -Math.PI / 2, Math.PI / 2);
  ctx.lineTo(r, h);
  ctx.arc(r, r, r, Math.PI / 2, Math.PI * 1.5);
  ctx.closePath();
  ctx.fillStyle = "rgba(245,244,239,.92)";
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.strokeStyle = "rgba(23,22,19,.28)";
  ctx.stroke();
  ctx.fillStyle = "#171613";
  ctx.fillText(text, canvas.width / 2, h / 2 + 1);
  const texture = new THREE.CanvasTexture(canvas);
  texture.minFilter = THREE.LinearFilter;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
    map: texture, transparent: true, depthWrite: false,
  }));
  const heightM = 5;
  sprite.scale.set(heightM * canvas.width / h, heightM, 1);
  sprite.position.set(x, 1.8, z);
  sprite.renderOrder = 5;
  scene.add(sprite);
  placeLabels.push({name: text, x, y: z, kind: props.kind || ""});
  return sprite;
}
function buildGreen(geojson){
  const pos = [], col = [], outline = [];
  const areaCol = new THREE.Color(0xb7d89d);
  for (const feature of geojson.features) {
    const ring = feature.geometry.coordinates[0];
    const contour = ring.slice(0, -1).map(([x, y]) => {
      const v = localVec3(x, y, 0);
      return new THREE.Vector2(v.x, v.z);
    });
    if (contour.length < 3) continue;
    flatRings.green.push(contour.map(p => [p.x, p.y]));
    let faces = [];
    try { faces = THREE.ShapeUtils.triangulateShape(contour, []); } catch (e) { continue; }
    for (const f of faces) for (const idx of f) {
      const p = contour[idx];
      pos.push(p.x, 0.012, p.y);
      col.push(areaCol.r, areaCol.g, areaCol.b);
    }
    for (let k = 0; k < contour.length; k++) {
      const a = contour[k], b = contour[(k + 1) % contour.length];
      outline.push(a.x, 0.02, a.y, b.x, 0.02, b.y);
    }
    // A named place (e.g. the handball ground) gets its name on the map.
    const name = ((feature.properties || {}).name || "").trim();
    if (name) {
      const cx = ring.reduce((t, p) => t + p[0], 0) / ring.length;
      const cy = ring.reduce((t, p) => t + p[1], 0) / ring.length;
      const at = localVec3(cx, cy, 0);
      addPlaceLabel(name, at.x, at.z, feature.properties || {});
    }
  }
  if (!pos.length) return;
  greenGroup = meshFrom(pos, col,
    new THREE.MeshBasicMaterial({vertexColors: true, side: THREE.DoubleSide}));
  greenGroup.receiveShadow = true;
  scene.add(greenGroup);
  clearNodeLabels();  // named green places can now name nearby points
  const hb = handballLocalTarget();
  if (hb && activePreset === "orbit" && cam.gTarget.distanceTo(coreLocalTarget()) < 1) cam.gTarget.copy(hb);
  const lineGeom = new THREE.BufferGeometry();
  lineGeom.setAttribute("position", new THREE.Float32BufferAttribute(outline, 3));
  const lines = new THREE.LineSegments(lineGeom,
    new THREE.LineBasicMaterial({color: 0x9cba8b, transparent: true, opacity: 0.8}));
  scene.add(lines);
}
let treeVariants = null, treeVariantsPromise = null;
const windTime = {value: 0};
function buildTrees(geojson){
  const pts = geojson.features;
  if (!pts.length) return;
  const build = variants => {
    if (treesGroup) scene.remove(treesGroup);
    treesGroup = new THREE.Group();
    const perVariant = variants.map(() => []);
    pts.forEach((f, i) => {
      perVariant[((i * 2654435761) >>> 0) % variants.length].push({f, i});
    });
    const swayAmp = reducedMotionMQ.matches ? 0 : 0.14;
    const mat = new THREE.MeshLambertMaterial({vertexColors: true});
    mat.onBeforeCompile = shader => {
      shader.uniforms.uTime = windTime;
      shader.vertexShader = "uniform float uTime;\n" + shader.vertexShader.replace(
        "#include <begin_vertex>",
        "#include <begin_vertex>\n" +
        "float swayH = smoothstep(0.4, 7.0, transformed.y);\n" +
        `transformed.x += sin(uTime * 1.4 + instanceMatrix[3][0] * 0.11 + instanceMatrix[3][2] * 0.07) * swayH * ${swayAmp};`);
    };
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(),
          pos = new THREE.Vector3(), scl = new THREE.Vector3(), col = new THREE.Color(),
          white = new THREE.Color(1, 1, 1);
    variants.forEach((variant, vi) => {
      const items = perVariant[vi];
      if (!items.length) return;
      const geom = new THREE.BufferGeometry();
      geom.setAttribute("position", new THREE.Float32BufferAttribute(variant.positions, 3));
      geom.setAttribute("normal", new THREE.Float32BufferAttribute(variant.normals, 3));
      geom.setAttribute("color", new THREE.Float32BufferAttribute(variant.colors, 3));
      geom.setIndex(variant.indices);
      geom.computeBoundingSphere();
      const mesh = new THREE.InstancedMesh(geom, mat, items.length);
      mesh.frustumCulled = false;
      items.forEach(({f, i}, k) => {
        const [x, y] = f.geometry.coordinates;
        const v = localVec3(x, y, 0);
        const jitter = 0.85 + ((i * 37) % 10) * 0.03;
        e.set(0, ((i * 53) % 628) / 100, 0);
        q.setFromEuler(e);
        pos.set(v.x, 0, v.z);
        scl.set(jitter, jitter, jitter);
        m.compose(pos, q, scl);
        mesh.setMatrixAt(k, m);
        col.setHSL(0.29 + ((i * 17) % 9) * 0.004, 0.28, 0.34 + ((i * 7) % 6) * 0.012)
          .lerp(white, 0.55);
        mesh.setColorAt(k, col);
      });
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
      treesGroup.add(mesh);
    });
    treesGroup.visible = $("showTrees").checked && !perfMode;
    scene.add(treesGroup);
    markDirty();
  };
  if (treeVariants) { build(treeVariants); return; }
  treeVariantsPromise = treeVariantsPromise || fetch("/static/data/tree_variants.json")
    .then(r => { if (!r.ok) throw new Error("tree_variants HTTP " + r.status); return r.json(); });
  treeVariantsPromise
    .then(doc => { treeVariants = doc.variants; build(treeVariants); })
    .catch(err => { console.error(err); buildTreesFallback(geojson); });
}
function buildTreesFallback(geojson){
  const pts = geojson.features;
  if (!pts.length) return;
  const trunkGeo = new THREE.CylinderGeometry(0.16, 0.24, 2.6, 5);
  trunkGeo.translate(0, 1.3, 0);
  const canopyGeo = new THREE.IcosahedronGeometry(1, 0);
  canopyGeo.translate(0, 3.4, 0);
  const trunks = new THREE.InstancedMesh(trunkGeo,
    new THREE.MeshLambertMaterial({color: 0x8a6a4a}), pts.length);
  const canopies = new THREE.InstancedMesh(canopyGeo,
    new THREE.MeshLambertMaterial({color: 0x5f8f5c}), pts.length);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(),
        pos = new THREE.Vector3(), scl = new THREE.Vector3(), col = new THREE.Color();
  pts.forEach((f, i) => {
    const [x, y] = f.geometry.coordinates;
    const r = Number(f.properties.r || 2.2);
    const v = localVec3(x, y, 0);
    const jitter = 0.85 + ((i * 37) % 10) * 0.03;
    pos.set(v.x, 0, v.z); scl.set(jitter, jitter, jitter);
    m.compose(pos, q, scl); trunks.setMatrixAt(i, m);
    pos.set(v.x, 0, v.z); scl.set(r * 0.9, r * 0.8, r * 0.9);
    m.compose(pos, q, scl); canopies.setMatrixAt(i, m);
    col.setHSL(0.29 + ((i * 17) % 9) * 0.004, 0.28, 0.34 + ((i * 7) % 6) * 0.012);
    canopies.setColorAt(i, col);
  });
  trunks.instanceMatrix.needsUpdate = true;
  canopies.instanceMatrix.needsUpdate = true;
  if (canopies.instanceColor) canopies.instanceColor.needsUpdate = true;
  treesGroup = new THREE.Group();
  treesGroup.add(trunks, canopies);
  treesGroup.visible = $("showTrees").checked;
  scene.add(treesGroup);
}
const FACILITY_TONE = {
  education: 0x6d4ac0, health: 0xc0392b, safety: 0x1b2a41,
  worship: 0xb26a1e, civic: 0x17706b, food: 0x8a4b1e,
};
const FACILITY_LABEL = {
  education: "Education", health: "Health", safety: "Safety",
  worship: "Worship", civic: "Civic", food: "Food",
};
function buildFacilities(geojson){
  const feats = geojson.features;
  if (!feats.length) return;
  const stemGeo = new THREE.CylinderGeometry(0.22, 0.22, 7.4, 6);
  stemGeo.translate(0, 3.7, 0);
  const headGeo = new THREE.OctahedronGeometry(1.9);
  headGeo.translate(0, 8.2, 0);
  const stems = new THREE.InstancedMesh(stemGeo,
    new THREE.MeshLambertMaterial({color: 0x2b2b2b}), feats.length);
  const heads = new THREE.InstancedMesh(headGeo,
    new THREE.MeshLambertMaterial({color: 0xffffff}), feats.length);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(),
        pos = new THREE.Vector3(), one = new THREE.Vector3(1, 1, 1), col = new THREE.Color();
  feats.forEach((f, i) => {
    const [x, y] = f.geometry.coordinates;
    const v = localVec3(x, y, 0);
    flatRings.facilities.push([v.x, v.z]);
    pos.set(v.x, 0, v.z); m.compose(pos, q, one);
    stems.setMatrixAt(i, m); heads.setMatrixAt(i, m);
    col.setHex(FACILITY_TONE[f.properties.cat] || 0x333333);
    heads.setColorAt(i, col);
    // Named places inside the study boundary get a map label; the Handball
    // Ground is already named by its green polygon, so it is not repeated.
    const nm = String(f.properties.name || "").trim();
    if (nm && insideCore(x, y) && !/handball|ह्यान्डबल/i.test(nm)) addPlaceLabel(nm, v.x, v.z, {kind: "facility"});
  });
  stems.instanceMatrix.needsUpdate = true;
  heads.instanceMatrix.needsUpdate = true;
  if (heads.instanceColor) heads.instanceColor.needsUpdate = true;
  facilitiesGroup = new THREE.Group();
  facilitiesGroup.add(stems, heads);
  facilitiesGroup.visible = $("showFacilities").checked;
  scene.add(facilitiesGroup);
  facilityHeads = heads;
  facilityItems = feats.map(f => ({
    name: f.properties.name || "", kind: f.properties.kind || "",
    cat: f.properties.cat || "",
    x: f.geometry.coordinates[0], y: f.geometry.coordinates[1],
  }));
  clearNodeLabels();  // facilities can now name nearby points
}

// ---------------------------------------------------------------------------
// River, bridges, contours (OSM waterway lines + SRTM grid contours)
// ---------------------------------------------------------------------------
function buildRiver(geojson){
  const banks = {pos: [], col: []}, water = {pos: [], col: []};
  const bankCol = new THREE.Color(0xd9d6c9);
  const riverCol = new THREE.Color(0x7e97a8), streamCol = new THREE.Color(0x93a9b8);
  for (const f of geojson.features) {
    const pts = f.geometry.coordinates.map(([x, y]) => localVec3(x, y, 0));
    if (pts.length < 2) continue;
    flatRings.river.push({
      pts: pts.map(v => [v.x, v.z]),
      big: f.properties.kind === "river",
    });
    const norms = normalsFor(pts);
    const w = f.properties.kind === "river" ? 7 : 3.5;
    strip(banks, pts, norms, 0, w + 5, 0.04, bankCol);
    strip(water, pts, norms, 0, w, 0.1, f.properties.kind === "river" ? riverCol : streamCol);
  }
  const flat = new THREE.MeshBasicMaterial({vertexColors: true, side: THREE.DoubleSide});
  if (banks.pos.length) scene.add(meshFrom(banks.pos, banks.col, flat));
  if (water.pos.length) scene.add(meshFrom(water.pos, water.col, flat));
}
function buildBridges(geojson){
  const decks = {pos: [], col: []};
  const deckCol = new THREE.Color(0x8a8378);
  for (const f of geojson.features) {
    const pts = f.geometry.coordinates.map(([x, y]) => localVec3(x, y, 0));
    if (pts.length < 2) continue;
    strip(decks, pts, normalsFor(pts), 0, 3.5, 0.5, deckCol);
  }
  if (!decks.pos.length) return;
  scene.add(meshFrom(decks.pos, decks.col,
    new THREE.MeshBasicMaterial({vertexColors: true, side: THREE.DoubleSide})));
}
function buildContours(geojson){
  const minor = [], index = [];
  for (const f of geojson.features) {
    const pts = f.geometry.coordinates.map(([x, y]) => localVec3(x, y, 0.14));
    const arr = (Math.round(f.properties.ele) % 50 === 0) ? index : minor;
    for (let i = 1; i < pts.length; i++) {
      arr.push(pts[i - 1].x, pts[i - 1].y, pts[i - 1].z, pts[i].x, pts[i].y, pts[i].z);
    }
  }
  contoursGroup = new THREE.Group();
  const mk = (pos, color, opacity) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    const lines = new THREE.LineSegments(g,
      new THREE.LineBasicMaterial({color, transparent: true, opacity}));
    lines.frustumCulled = false;
    return lines;
  };
  if (minor.length) contoursGroup.add(mk(minor, 0xb3ab9c, 0.55));
  if (index.length) contoursGroup.add(mk(index, 0x978d76, 0.85));
  contoursGroup.visible = $("showContours").checked;
  scene.add(contoursGroup);
}

function buildLamps(){
  const mk = litFn => {
    const pos = [];
    meta.edges.forEach((e, i) => {
      if (!litFn(e)) return;
      const pts = edgesLocal[i];
      let acc = 9;
      for (let k = 1; k < pts.length; k++) {
        const a = pts[k - 1], b = pts[k];
        const segLen = a.distanceTo(b);
        while (acc < segLen) {
          const t = acc / segLen;
          pos.push(a.x + (b.x - a.x) * t, 4.2, a.z + (b.z - a.z) * t);
          acc += 18;
        }
        acc -= segLen;
      }
    });
    if (!pos.length) return null;
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    const p = new THREE.Points(g, new THREE.PointsMaterial({
      color: 0xffc37a, size: 2.6, sizeAttenuation: true,
      transparent: true, opacity: 0.95, depthWrite: false, blending: THREE.AdditiveBlending}));
    p.frustumCulled = false;
    p.visible = false;
    return p;
  };
  lampsSpine = mk(e => e.lit_spine);
  lampsAll = mk(() => true);
  if (lampsSpine) scene.add(lampsSpine);
  if (lampsAll) scene.add(lampsAll);
}

// ---------------------------------------------------------------------------
// Buildings (QGIS/OSM footprints, extruded)
// ---------------------------------------------------------------------------
// Building use (OSM-mapped non-residential types). buildings.geojson carries
// geometry and appearance, not the building type, so the classification comes
// from a geometry-keyed sidecar (scripts/build_building_use.py). Only 62 of
// 2,557 footprints have a mapped non-residential use; the rest - including
// every residential and untagged one - stay untyped on purpose.
let buildingUse = null;
let buildingUseOn = true;
let buildingUseParts = [];
let buildingUseMesh = null;
const BUILDING_USE_TONES = {
  commercial: {roof: 0xE69F00, wall: 0xE69F00, flat: "#E69F00", label: "Commercial"},
  education: {roof: 0x56B4E9, wall: 0x56B4E9, flat: "#56B4E9", label: "School"},
  health: {roof: 0xCC79A7, wall: 0xCC79A7, flat: "#CC79A7", label: "Health"},
  industrial: {roof: 0xD55E00, wall: 0xD55E00, flat: "#D55E00", label: "Industrial"},
};
let buildingUseInside = 0;
function insideCore(x, y){
  const b = meta && meta.core_bounds;
  return !b || (x >= b[0] && x <= b[1] && y >= b[2] && y <= b[3]);
}
function ringCentroid(ring){
  // Same area-weighted centroid the sidecar generator matched with.
  let area = 0, cx = 0, cy = 0;
  for (let i = 0; i < ring.length; i++) {
    const [x0, y0] = ring[i], [x1, y1] = ring[(i + 1) % ring.length];
    const cross = x0 * y1 - x1 * y0;
    area += cross; cx += (x0 + x1) * cross; cy += (y0 + y1) * cross;
  }
  if (Math.abs(area) < 1e-12) {
    const xs = ring.reduce((s, p) => s + p[0], 0), ys = ring.reduce((s, p) => s + p[1], 0);
    return [xs / ring.length, ys / ring.length];
  }
  return [cx / (3 * area), cy / (3 * area)];
}
function matchBuildingUse(features){
  const byIndex = new Map();
  if (!buildingUse || !buildingUse.items) return byIndex;
  const centroids = features.map(f => ringCentroid(f.geometry.coordinates[0]));
  for (const item of buildingUse.items) {
    let best = -1, bestD = 1;
    centroids.forEach(([x, y], i) => {
      if (byIndex.has(i)) return;
      const d = Math.hypot(x - item.cx, y - item.cy);
      if (d < bestD) { best = i; bestD = d; }
    });
    if (best >= 0) byIndex.set(best, item.use);
  }
  return byIndex;
}
function paintBuildingUse(){
  // The classified buildings are drawn by an unlit overlay (see
  // buildBuildings): a lit Lambert roof renders lighter than its own colour,
  // and the map legend must be the colour you actually see.
  if (buildingUseMesh) buildingUseMesh.visible = buildingUseOn;
}
function applyBuildingUse(on){
  // The base colours are the reference: tint from them (never from a tinted
  // array), then let the home colours win where an arrival marks a house.
  // While the layer is on, the untyped fabric is paled toward the paper so
  // the few classified buildings actually read as a highlight.
  buildingUseOn = on;
  for (const colors of Object.values(buildingColors)) {
    if (!colors.roof) continue;
    for (const [attr, base] of [[colors.roof, colors.roofBase], [colors.wall, colors.wallBase]]) {
      if (on) {
        for (let i = 0; i < attr.array.length; i++) attr.array[i] = base[i] * 0.45 + 0.55;
      } else {
        attr.array.set(base);
      }
    }
  }
  if (on) paintBuildingUse();
  for (const [junction, label] of homeTints) paintHome(junction, label);
  for (const colors of Object.values(buildingColors)) {
    if (!colors.roof) continue;
    colors.roof.needsUpdate = true;
    colors.wall.needsUpdate = true;
  }
  flatDirty = true;
}
function renderBuildingUseLegend(){
  const host = $("buildingUseLegend");
  if (!host || !buildingUse) return;
  const counts = {};
  for (const part of buildingUseParts) counts[part.use] = (counts[part.use] || 0) + 1;
  const typed = Object.values(counts).reduce((s, v) => s + v, 0);
  // Each entry is a locate action: the tinted buildings are few and small at
  // the opening zoom, so the legend also answers "where do I look?".
  const entry = ([use, tone], onMap) =>
    `<button type="button" class="uKey" data-use="${use}"${counts[use] ? "" : " disabled"}` +
    ` title="Show one ${tone.label.toLowerCase()} building"><i style="background:${tone.flat}"></i>` +
    `${tone.label}${onMap ? ` <b>${counts[use] || 0}</b>` : ` ${counts[use] || 0}`}</button>`;
  const entries = Object.entries(BUILDING_USE_TONES);
  host.innerHTML = entries.map(e => entry(e, false)).join("") +
    `<span class="uNote">untyped ${buildingUseInside - typed} of ${buildingUseInside} in the boundary</span>`;
  const mapRows = $("buildingUseMapRows");
  if (mapRows) {
    mapRows.innerHTML = entries.map(e => entry(e, true)).join("") +
      `<div class="mlUntyped">untyped ${buildingUseInside - typed} of ${buildingUseInside}</div>`;
  }
  const mapLegend = $("buildingUseMapLegend");
  if (mapLegend) mapLegend.hidden = !(buildingUseOn && buildingUseParts.length);
}
function focusBuildingUse(use){
  const part = buildingUseParts.find(p => p.use === use);
  if (!part) return;
  if (viewMode === "2d" && flatCtx) {
    flat.cx = part.x; flat.cz = part.z;
    flat.scale = Math.min(flat.fit * 10, Math.max(flat.scale, flat.fit * 4));
    flatDirty = true;
  } else {
    cam.gTheta = 0.72; cam.gPhi = 0.94;
    cam.gRadius = Math.max(120, Math.min(cam.radius, 200));
    cam.vTheta = 0; cam.vPhi = 0;
    cam.gTarget.set(part.x, 0, part.z);
    setPreset(null);
  }
  markDirty();
}
function buildBuildings(geojson){
  // OSM footprints and ML-inferred gap fills render in separate tones: the
  // inferred ones are lighter and their outline fainter, so the fabric
  // never reads as a surveyed house.
  const flatRing = [];
  const buckets = {
    osm: {roofs: [], walls: [], outline: []},
    ml: {roofs: [], walls: [], outline: []},
  };
  const localNodes = nodeUtm.map(n => [n.x - centerX, -(n.y - centerY)]);
  const useByIndex = matchBuildingUse(geojson.features);
  buildingUseInside = 0;
  for (let fi = 0; fi < geojson.features.length; fi++) {
    const feature = geojson.features[fi];
    const bucket = feature.properties.src === "m" ? buckets.ml : buckets.osm;
    const ring = feature.geometry.coordinates[0];
    const h = Math.max(2, feature.properties.h || 6);
    const contour = ring.slice(0, -1).map(([x, y]) => {
      const v = localVec3(x, y, 0);
      return new THREE.Vector2(v.x, v.z);
    });
    if (contour.length < 3) continue;
    (feature.properties.src === "m" ? flatRings.buildings.ml : flatRings.buildings.osm)
      .push(contour.map(p => [p.x, p.y]));
    let faces = [];
    try { faces = THREE.ShapeUtils.triangulateShape(contour, []); } catch (e) { continue; }
    const roofStart = bucket.roofs.length;
    for (const f of faces) for (const idx of f) {
      const p = contour[idx];
      bucket.roofs.push(p.x, h, p.y);
    }
    const roofCount = bucket.roofs.length - roofStart;
    // Attribute this footprint to its nearest junction, so an arriving agent
    // can repaint the whole building standing at its home (roof and walls).
    let nearest = -1;
    if (localNodes.length && roofCount) {
      const cx = contour.reduce((t, p) => t + p.x, 0) / contour.length;
      const cy = contour.reduce((t, p) => t + p.y, 0) / contour.length;
      let bestD = Infinity;
      localNodes.forEach(([nx, nz], i) => {
        const d = (nx - cx) ** 2 + (nz - cy) ** 2;
        if (d < bestD) { bestD = d; nearest = i; }
      });
    }
    const wallStart = bucket.walls.length;
    for (let k = 0; k < contour.length; k++) {
      const a = contour[k], b = contour[(k + 1) % contour.length];
      bucket.walls.push(a.x, 0, a.y, b.x, 0, b.y, b.x, h, b.y);
      bucket.walls.push(a.x, 0, a.y, b.x, h, b.y, a.x, h, a.y);
      bucket.outline.push(a.x, h, a.y, b.x, h, b.y);
      bucket.outline.push(a.x, 0, a.y, a.x, h, a.y);
    }
    const use = useByIndex.get(fi);
    // The layer is in the boundary's focus: a tint outside the block would
    // read as analysis of an area the study does not cover.
    const [ux, uy] = ringCentroid(ring);
    const inBoundary = insideCore(ux, uy);
    if (inBoundary) buildingUseInside++;
    if (use && inBoundary) {
      buildingUseParts.push({
        bucket: feature.properties.src === "m" ? "ml" : "osm",
        roofStart, roofCount,
        wallStart, wallCount: bucket.walls.length - wallStart, use,
        x: ux - centerX, z: -(uy - centerY),
      });
      flatRings.buildingUse.push({ring: contour.map(p => [p.x, p.y]), use});
    }
    if (nearest >= 0) {
      const part = {
        bucket: feature.properties.src === "m" ? "ml" : "osm",
        roofStart, roofCount,
        wallStart, wallCount: bucket.walls.length - wallStart,
      };
      const list = buildingPartsByJunction.get(nearest) || [];
      list.push(part);
      buildingPartsByJunction.set(nearest, list);
    }
  }
  const tone = {
    osm: {roof: 0xefece5, wall: 0xd6d2c9, line: 0x2a2a2a, lineOpacity: 0.28},
    ml: {roof: 0xf4f2ed, wall: 0xe3dfd6, line: 0x8a857c, lineOpacity: 0.18},
  };
  // Base vertex colours: the material is white so a building's tint is
  // exactly its colour attribute, and an unmarked building looks exactly
  // as before (the same tones as the old flat material colours).
  const toneArray = (nVertices, hex) => {
    const c = new THREE.Color(hex);
    const arr = new Float32Array(nVertices * 3);
    for (let i = 0; i < nVertices; i++) {
      arr[i * 3] = c.r; arr[i * 3 + 1] = c.g; arr[i * 3 + 2] = c.b;
    }
    return arr;
  };
  buildingsGroup = new THREE.Group();
  for (const [kind, parts] of Object.entries(buckets)) {
    if (!parts.roofs.length) continue;
    const roofGeom = new THREE.BufferGeometry();
    roofGeom.setAttribute("position", new THREE.Float32BufferAttribute(parts.roofs, 3));
    roofGeom.computeVertexNormals();
    const wallGeom = new THREE.BufferGeometry();
    wallGeom.setAttribute("position", new THREE.Float32BufferAttribute(parts.walls, 3));
    wallGeom.computeVertexNormals();
    const roofArr = toneArray(parts.roofs.length / 3, tone[kind].roof);
    const wallArr = toneArray(parts.walls.length / 3, tone[kind].wall);
    roofGeom.setAttribute("color", new THREE.BufferAttribute(roofArr, 3));
    wallGeom.setAttribute("color", new THREE.BufferAttribute(wallArr, 3));
    const roofMesh = new THREE.Mesh(roofGeom,
      new THREE.MeshLambertMaterial({color: 0xffffff, vertexColors: true, side: THREE.DoubleSide}));
    const wallMesh = new THREE.Mesh(wallGeom,
      new THREE.MeshLambertMaterial({color: 0xffffff, vertexColors: true, side: THREE.DoubleSide}));
    buildingColors[kind] = {
      roof: roofGeom.attributes.color, wall: wallGeom.attributes.color,
      roofBase: roofArr.slice(), wallBase: wallArr.slice(),
    };
    for (const mesh of [roofMesh, wallMesh]) {
      mesh.castShadow = true;
      mesh.receiveShadow = true;
    }
    const lineGeom = new THREE.BufferGeometry();
    lineGeom.setAttribute("position", new THREE.Float32BufferAttribute(parts.outline, 3));
    const lines = new THREE.LineSegments(lineGeom,
      new THREE.LineBasicMaterial({color: tone[kind].line, transparent: true,
                                   opacity: tone[kind].lineOpacity}));
    buildingsGroup.add(roofMesh, wallMesh, lines);
  }
  // Unlit overlay for the classified buildings: MeshBasicMaterial renders the
  // exact legend colour in any light, and polygonOffset keeps it on top of
  // the lit fabric without moving any geometry.
  const overlay = {pos: [], col: []};
  for (const part of buildingUseParts) {
    const tone = BUILDING_USE_TONES[part.use];
    const src = buckets[part.bucket];
    if (!tone || !src) continue;
    const c = new THREE.Color(tone.roof);
    for (const [arr, start, count] of [[src.roofs, part.roofStart, part.roofCount],
                                      [src.walls, part.wallStart, part.wallCount]]) {
      for (let i = start; i < start + count; i++) overlay.pos.push(arr[i]);
      for (let i = 0; i < count; i++) overlay.col.push(c.r, c.g, c.b);
    }
  }
  if (overlay.pos.length) {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(overlay.pos, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(overlay.col, 3));
    buildingUseMesh = new THREE.Mesh(g, new THREE.MeshBasicMaterial({
      vertexColors: true, side: THREE.DoubleSide, depthWrite: false,
      polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
    }));
    buildingUseMesh.renderOrder = 2;
    buildingUseMesh.visible = buildingUseOn;
    buildingsGroup.add(buildingUseMesh);
  }
  scene.add(buildingsGroup);
  // Use tints first, then the arrivals recorded before the buildings
  // finished loading still repaint (applyBuildingUse does both in order).
  const useToggle = $("showBuildingUse");
  applyBuildingUse(useToggle ? useToggle.checked : true);
  renderBuildingUseLegend();
}

// ---------------------------------------------------------------------------
// Home reached (off by default): a junction's buildings take the colour of
// the largest group of walkers that arrived there. Toggle in Layers
// ("Home colours"); also enabled by ?homeColour=1 or localStorage
// kapanHomeColour=1. Turning it off restores every house at once.
// ---------------------------------------------------------------------------
let HOME_COLOUR_ENABLED = (() => {
  try {
    return localStorage.getItem("kapanHomeColour") === "1"
      || /[?&]homeColour=1\b/.test(location.search);
  } catch (e) { return false; }
})();
function paintHome(junction, label){
  const parts = buildingPartsByJunction.get(junction);
  if (!parts) return false;
  const tone = new THREE.Color(profileInfo(label).tone);
  // Walls a shade darker so the building still reads as a volume.
  const wallTone = tone.clone().multiplyScalar(0.8);
  for (const part of parts) {
    const colors = buildingColors[part.bucket];
    if (!colors.roof) continue;
    for (let k = part.roofStart; k < part.roofStart + part.roofCount; k += 3) {
      colors.roof.array[k] = tone.r;
      colors.roof.array[k + 1] = tone.g;
      colors.roof.array[k + 2] = tone.b;
    }
    for (let k = part.wallStart; k < part.wallStart + part.wallCount; k += 3) {
      colors.wall.array[k] = wallTone.r;
      colors.wall.array[k + 1] = wallTone.g;
      colors.wall.array[k + 2] = wallTone.b;
    }
  }
  return true;
}
// The colour of the largest group; a tie keeps whatever is already shown
// rather than flapping between two equal groups.
function majorityLabel(counts, current){
  let best = current, bestN = -1, tie = false;
  for (const [label, n] of counts) {
    if (n > bestN) { best = label; bestN = n; tie = false; }
    else if (n === bestN) tie = true;
  }
  return tie && current ? current : best;
}
function clearHomeTints(){
  homeTints.clear();
  homeCounts.clear();
  countedArrivals.clear();
  // Restores the base colours and re-applies the building-use tints on top:
  // a reset must not erase a static layer that is toggled on.
  applyBuildingUse(buildingUseOn);
  markDirty();
}
function syncHomeTints(){
  if (!HOME_COLOUR_ENABLED) return;   // hidden: houses never change colour
  let changed = false;
  for (const a of agentList) {
    if (a.status !== 1) continue;  // arrived only
    if (countedArrivals.has(a.id)) continue;  // each walker counts once
    const path = pathsById.get(a.id);
    if (!path || !path.length) continue;
    countedArrivals.add(a.id);
    const dest = path[path.length - 1];
    const counts = homeCounts.get(dest) || new Map();
    counts.set(a.profile, (counts.get(a.profile) || 0) + 1);
    homeCounts.set(dest, counts);
    const shown = homeTints.get(dest) || null;
    const majority = majorityLabel(counts, shown);
    if (majority !== shown) {
      homeTints.set(dest, majority);
      paintHome(dest, majority);
      changed = true;
    }
  }
  if (!changed) return;
  for (const colors of Object.values(buildingColors)) {
    if (!colors.roof) continue;
    colors.roof.needsUpdate = true;
    colors.wall.needsUpdate = true;
  }
  flatDirty = true;
  markDirty();
}

// ---------------------------------------------------------------------------
// People: coloured characters with halos, distinct silhouettes, walk bob
// ---------------------------------------------------------------------------
function buildPeople(){
  // Flat MeshBasicMaterial on purpose: Lambert lighting + fog washed the
  // persona colours to pastel streaks on the white city (the reported bug).
  // Flat pawn colour is always the exact palette colour, day or night case.
  const flat = () => new THREE.MeshBasicMaterial({color: 0xffffff});
  const dyn = mesh => {
    mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    mesh.frustumCulled = false;
    mesh.count = 0;
    return mesh;
  };

  const bodyGeo = new THREE.CapsuleGeometry(0.36, 0.75, 4, 10);
  bodyGeo.translate(0, 0.78, 0);
  bodyMesh = dyn(new THREE.InstancedMesh(bodyGeo, flat(), MAX_PEOPLE));

  const headGeo = new THREE.SphereGeometry(0.30, 12, 10);
  headMesh = dyn(new THREE.InstancedMesh(headGeo, flat(), MAX_PEOPLE));

  // Coloured pawn base: this disc is what makes each walker read at block zoom.
  const haloGeo = new THREE.CircleGeometry(0.62, 18);
  haloGeo.rotateX(-Math.PI / 2);
  haloMesh = dyn(new THREE.InstancedMesh(haloGeo,
    new THREE.MeshBasicMaterial({color: 0xffffff, transparent: true, opacity: 0.88, depthWrite: false}),
    MAX_PEOPLE));

  // Procedural limbs for the walk cycle: pivot-at-top boxes swung in
  // updatePeople by a distance-driven gait phase (see gaitPhase there).
  const armGeo = new THREE.BoxGeometry(0.16, 0.78, 0.18);
  armGeo.translate(0, -0.39, 0);
  const legGeo = new THREE.BoxGeometry(0.20, 0.90, 0.22);
  legGeo.translate(0, -0.45, 0);
  armLMesh = dyn(new THREE.InstancedMesh(armGeo, flat(), MAX_PEOPLE));
  armRMesh = dyn(new THREE.InstancedMesh(armGeo, flat(), MAX_PEOPLE));
  legLMesh = dyn(new THREE.InstancedMesh(legGeo, flat(), MAX_PEOPLE));
  legRMesh = dyn(new THREE.InstancedMesh(legGeo, flat(), MAX_PEOPLE));

  // Per-character props (the silhouettes that tell the six apart up close):
  //   P0 backpack · P1 wide hat · P2 schoolbag · P5 briefcase ·
  //   P4 cap (seated profile) · P3 walking cane (repurposed capsule mesh).
  const packGeo = new THREE.BoxGeometry(0.60, 0.66, 0.34);
  const hatGeo = new THREE.ConeGeometry(0.54, 0.30, 12);
  const caseGeo = new THREE.BoxGeometry(0.62, 0.42, 0.18);
  const helmetGeo = new THREE.SphereGeometry(0.37, 12, 8, 0, Math.PI * 2, 0, Math.PI / 2);
  propMeshes = {
    P0: dyn(new THREE.InstancedMesh(packGeo, flat(), 900)),
    P1: dyn(new THREE.InstancedMesh(hatGeo, flat(), 900)),
    P2: dyn(new THREE.InstancedMesh(packGeo.clone(), flat(), 900)),
    P4: dyn(new THREE.InstancedMesh(helmetGeo, flat(), 900)),
    P5: dyn(new THREE.InstancedMesh(caseGeo, flat(), 900)),
  };

  const childBodyGeo = new THREE.CapsuleGeometry(0.24, 0.50, 3, 8);
  childBodyGeo.translate(0, 0.45, 0);
  childBodyMesh = dyn(new THREE.InstancedMesh(childBodyGeo, flat(), 900));
  const childHeadGeo = new THREE.SphereGeometry(0.21, 10, 8);
  childHeadMesh = dyn(new THREE.InstancedMesh(childHeadGeo, flat(), 900));

  scene.add(bodyMesh, headMesh, haloMesh, childBodyMesh, childHeadMesh,
    armLMesh, armRMesh, legLMesh, legRMesh);
  for (const mesh of Object.values(propMeshes)) scene.add(mesh);
}
const _m4 = new THREE.Matrix4(), _q = new THREE.Quaternion(),
      _pos = new THREE.Vector3(), _scl = new THREE.Vector3(),
      _color = new THREE.Color(),
      _colorHalo = new THREE.Color(), _white = new THREE.Color(0xffffff),
      _dimGrey = new THREE.Color(0x9a978f),
      _up = new THREE.Vector3(0, 1, 0), _xAxis = new THREE.Vector3(1, 0, 0),
      _q2 = new THREE.Quaternion(), _qx = new THREE.Quaternion();
function updatePeople(now){
  if (!bodyMesh) return;
  const n = Math.min(agentList.length, MAX_PEOPLE, perfRenderCap);
  const counters = {P0: 0, P1: 0, P2: 0, P3: 0, P4: 0, P5: 0};
  const HEAD_Y = 1.74; // head centre, in pawn units (before scale)
  for (let i = 0; i < n; i++) {
    const a = agentList[i];
    const d = displayed.get(a.id) || a;
    const sil = silhouette(a.profile);
    const sc = agentScale(a.id, a.profile);
    const lp = localVec3(d.x, d.y, 0);
    // Walk-cycle state: phase advances with distance actually displayed
    // (never wall-clock), so stride stays glued to the ground at any
    // playback speed; amp fades the swing out at rest/arrival.
    let gp = gait.get(a.id);
    if (!gp) { gp = {x: d.x, y: d.y, gaitPhase: a.id * 1.7, amp: 0, heading: 0}; gait.set(a.id, gp); }
    const gaitMoved = Math.hypot(d.x - gp.x, d.y - gp.y);
    gp.x = d.x; gp.y = d.y;
    if (a.status === 0 && gaitMoved > 0) gp.gaitPhase += (gaitMoved / (0.75 * sc)) * Math.PI;
    gp.amp += (((a.status === 0 && gaitMoved > 0.0005) ? 1 : 0) - gp.amp) * 0.12;
    const bob = a.status === 0 ? Math.abs(Math.sin(gp.gaitPhase)) * 0.06 * sc * gp.amp : 0;
    const st = pathState.get(a.id);
    if (st && st.heading != null) gp.heading = st.heading;
    const heading = gp.heading || 0;
    const fx = Math.sin(heading), fz = -Math.cos(heading);   // forward
    const rx = Math.cos(heading), rz = Math.sin(heading);    // right
    _q.setFromAxisAngle(_up, heading);

    _pos.set(lp.x, bob, lp.z);
    _scl.set(sc * sil.sx, sc * sil.sy, sc * sil.sx);
    _m4.compose(_pos, _q, _scl);
    bodyMesh.setMatrixAt(i, _m4);

    _pos.y = HEAD_Y * sc * sil.sy + bob;
    _m4.compose(_pos, _q, _scl);
    headMesh.setMatrixAt(i, _m4);

    _pos.set(lp.x, 0.09, lp.z);
    _scl.set(sc * sil.sx, 1, sc * sil.sx);
    _m4.compose(_pos, _q, _scl);
    haloMesh.setMatrixAt(i, _m4);

    // Body = saturated persona colour; head = skin tone; base = persona colour.
    // In isolate view every walker except the selected profile dims toward grey.
    const dimmed = !!isolateProfile && (a.profile || "") !== isolateProfile;
    _color.setHex(agentHex(a.profile, a.status));
    if (dimmed) _color.lerp(_dimGrey, 0.65);
    bodyMesh.setColorAt(i, _color);
    _colorHalo.copy(_color);
    if (a.status === 1) _colorHalo.lerp(_white, 0.45);
    haloMesh.setColorAt(i, _colorHalo);
    if (a.status === 2) _color.setHex(0x555555);
    else _color.setHex(skinHex(a.id));
    if (dimmed) _color.lerp(_dimGrey, 0.5);
    headMesh.setColorAt(i, _color);

    // Procedural walk cycle: opposite arm/leg swing around the local
    // X axis, limbs pivot at shoulder/hip (geometry translated -Y).
    const swingLeg = Math.sin(gp.gaitPhase) * 0.7 * gp.amp;
    const swingArm = Math.sin(gp.gaitPhase) * 0.55 * gp.amp;
    const setLimb = (mesh, sideX, pivotY, pitch) => {
      if (!mesh) return;
      _qx.setFromAxisAngle(_xAxis, pitch);
      _q2.copy(_q).multiply(_qx);
      _pos.set(lp.x + rx * sideX * sc * sil.sx, bob + pivotY * sc * sil.sy,
        lp.z + rz * sideX * sc * sil.sx);
      _scl.set(sc * sil.sx, sc * sil.sy, sc * sil.sx);
      _m4.compose(_pos, _q2, _scl);
      mesh.setMatrixAt(i, _m4);
    };
    setLimb(legLMesh, -0.22, 0.90, swingLeg);
    setLimb(legRMesh, 0.22, 0.90, -swingLeg);
    setLimb(armLMesh, -0.50, 1.34, -swingArm);
    setLimb(armRMesh, 0.50, 1.34, swingArm);
    _color.setHex(agentHex(a.profile, a.status)).multiplyScalar(a.status === 1 ? 1.1 : 0.72);
    if (dimmed) _color.lerp(_dimGrey, 0.65);
    if (armLMesh) armLMesh.setColorAt(i, _color);
    if (armRMesh) armRMesh.setColorAt(i, _color);
    _color.setHex(0x2e2c28).multiplyScalar(a.status === 1 ? 1.3 : 1);
    if (legLMesh) legLMesh.setColorAt(i, _color);
    if (legRMesh) legRMesh.setColorAt(i, _color);

    const key = (a.profile || "").slice(0, 2);
    if (!(key in counters)) continue;
    const idx = counters[key]++;
    const tone = parseInt(profileInfo(a.profile).tone.slice(1), 16);
    const sy = sc * sil.sy;
    const setProp = (mesh, px, py, pz, sx2, sy2, colorHex) => {
      if (!mesh) return;
      _pos.set(px, py, pz);
      _scl.set(sx2, sy2, sx2);
      _m4.compose(_pos, _q, _scl);
      mesh.setMatrixAt(idx, _m4);
      mesh.setColorAt(idx, _color.setHex(colorHex));
    };
    const darkTone = new THREE.Color(tone).multiplyScalar(a.status === 1 ? 1.15 : 0.55).getHex();
    if (key === "P0" && propMeshes.P0) {
      setProp(propMeshes.P0, lp.x - fx * 0.44 * sc, 0.88 * sy + bob, lp.z - fz * 0.44 * sc,
        sc * sil.sx, sy, a.status === 2 ? 0x161616 : darkTone);
    } else if (key === "P1" && propMeshes.P1) {
      setProp(propMeshes.P1, lp.x, (HEAD_Y + 0.30) * sy + bob, lp.z,
        sc * sil.sx, sy, a.status === 2 ? 0x161616 : tone);
    } else if (key === "P2" && propMeshes.P2) {
      // Child schoolbag, worn on the back.
      setProp(propMeshes.P2, lp.x - fx * 0.40 * sc, 0.92 * sy + bob, lp.z - fz * 0.40 * sc,
        sc * sil.sx * 0.82, sy * 0.9, a.status === 2 ? 0x161616 : tone);
    } else if (key === "P5" && propMeshes.P5) {
      // Briefcase carried at the side.
      setProp(propMeshes.P5, lp.x + rx * 0.55 * sc, 0.40 * sy + bob, lp.z + rz * 0.55 * sc,
        sc * sil.sx, sy, a.status === 2 ? 0x161616 : 0x3a2415);
    } else if (key === "P4" && propMeshes.P4) {
      // Cap on the seated (PWD) profile.
      setProp(propMeshes.P4, lp.x, (HEAD_Y + 0.02) * sy + bob, lp.z,
        sc * sil.sx, sy, a.status === 2 ? 0x161616 : 0xffffff);
    } else if (key === "P3" && childBodyMesh) {
      // Walking cane: the repurposed capsule mesh, thinned and grounded.
      const cs = sc * 0.9;
      const cx = lp.x + rx * 0.55 * sc, cz = lp.z + rz * 0.55 * sc;
      _pos.set(cx, 0, cz); _scl.set(cs * 0.30, cs * 1.30, cs * 0.30);
      _m4.compose(_pos, _q, _scl);
      childBodyMesh.setMatrixAt(idx, _m4);
      childBodyMesh.setColorAt(idx, _color.setHex(a.status === 2 ? 0x161616 : 0x5a4230));
    }
  }
  bodyMesh.count = headMesh.count = haloMesh.count = n;
  if (armLMesh) armLMesh.count = armRMesh.count = legLMesh.count = legRMesh.count = n;
  for (const mesh of [bodyMesh, headMesh, haloMesh, armLMesh, armRMesh, legLMesh, legRMesh]) {
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }
  for (const [key, mesh] of Object.entries(propMeshes)) {
    mesh.count = Math.min(counters[key] || 0, mesh.instanceMatrix.count);
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }
  if (childBodyMesh) {
    // Repurposed capsule mesh now renders the elderly walking cane (P3);
    // the child-head companion mesh stays unused at count 0.
    childBodyMesh.count = Math.min(counters.P3 || 0, 900);
    childHeadMesh.count = 0;
    for (const mesh of [childBodyMesh, childHeadMesh]) {
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    }
  }
}

// ---------------------------------------------------------------------------
// Routes + closures
// ---------------------------------------------------------------------------
function rebuildRoutes(){
  if (routesLines) { scene.remove(routesLines); routesLines.geometry.dispose(); routesLines = null; }
  if (!$("showRoutes").checked || !snapshot?.routes?.length) return;
  const positions = [], colors = [];
  const c = new THREE.Color();
  for (const r of snapshot.routes) {
    if (isolateProfile && r.profile !== isolateProfile) continue;
    c.setHex(parseInt(profileInfo(r.profile).tone.slice(1), 16));
    for (let k = 1; k < r.points.length; k++) {
      const a = localVec3(r.points[k - 1][0], r.points[k - 1][1], 0.5);
      const b = localVec3(r.points[k][0], r.points[k][1], 0.5);
      positions.push(a.x, a.y, a.z, b.x, b.y, b.z);
      colors.push(c.r, c.g, c.b, c.r, c.g, c.b);
    }
  }
  const geom = new THREE.BufferGeometry();
  geom.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geom.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
  routesLines = new THREE.LineSegments(geom,
    new THREE.LineBasicMaterial({vertexColors: true, transparent: true, opacity: isolateProfile ? 0.9 : 0.4}));
  routesLines.frustumCulled = false;
  scene.add(routesLines);
}
// Per-edge loads for the isolated profile (server `loadsByProfile`), with
// the older loadsFemale fields kept as Female's fallback.
function selectedLoads(){
  if (!isolateProfile || !snapshot) return [];
  const byProfile = snapshot.loadsByProfile?.[isolateProfile];
  if (Array.isArray(byProfile)) return byProfile;
  if (isolateProfile === "P1_female") return snapshot.loadsFemale || snapshot.loadsP3 || [];
  return [];
}
// Isolate overlay: the selected profile's tone where it walks (width by
// its load), muted tan where a busy lane carries others but none of it.
function rebuildLaneOverlay(){
  if (laneOverlay) {
    scene.remove(laneOverlay);
    laneOverlay.traverse(o => { if (o.geometry) o.geometry.dispose(); });
    laneOverlay = null;
  }
  if (!isolateProfile || !snapshot) return;
  const used = {pos: [], col: []}, avoided = {pos: [], col: []};
  const tone = (profileInfo(isolateProfile).tone || "#D55E00").slice(1);
  const usedCol = new THREE.Color(parseInt(tone, 16)), avoidedCol = new THREE.Color(0xb7ae9c);
  const loads = snapshot.loads || [], sel = selectedLoads();
  meta.edges.forEach((e, i) => {
    const n = sel[i] || 0;
    const pts = edgesLocal[i];
    if (!pts?.length) return;
    if (n > 0) strip(used, pts, normalsFor(pts), 0, Math.min(7, 2 + n * 0.5), 0.09, usedCol);
    else if ((loads[i] || 0) >= 8) strip(avoided, pts, normalsFor(pts), 0, Math.min(4, e.width_m || 3), 0.085, avoidedCol);
  });
  laneOverlay = new THREE.Group();
  const mk = (arr, opacity) => {
    const m = meshFrom(arr.pos, arr.col, new THREE.MeshBasicMaterial({
      vertexColors: true, transparent: true, opacity, depthWrite: false, side: THREE.DoubleSide}));
    m.renderOrder = 2;
    return m;
  };
  if (used.pos.length) laneOverlay.add(mk(used, 0.6));
  if (avoided.pos.length) laneOverlay.add(mk(avoided, 0.45));
  scene.add(laneOverlay);
}
// Slope view: lanes tinted by signed stored-direction gradient (Okabe-Ito
// vermillion uphill / blue downhill, intensity to a 20% grade). Only built
// when the server loaded fine-DEM terrain (meta.terrain.enabled); with the
// SRTM-only network the toggle stays disabled rather than colouring lanes
// by a 90 m grid the model itself refuses.
function slopeColor(gradientPct){
  const g = Number(gradientPct || 0);
  const t = Math.min(1, Math.abs(g) / 20);
  const flat = new THREE.Color(0xd8d2c4);
  const target = g > 0.25 ? new THREE.Color(0xD55E00)
    : g < -0.25 ? new THREE.Color(0x0072B2) : flat;
  return flat.lerp(target, g === 0 ? 0 : t);
}
function rebuildSlopeOverlay(){
  if (slopeOverlay) {
    scene.remove(slopeOverlay);
    slopeOverlay.traverse(o => { if (o.geometry) o.geometry.dispose(); });
    slopeOverlay = null;
  }
  const legend = $("slopeLegend");
  if (legend) legend.style.display = slopeMode ? "block" : "none";
  if (!slopeMode || !meta) return;
  const arr = {pos: [], col: []};
  meta.edges.forEach((e, i) => {
    const pts = edgesLocal[i];
    if (!pts?.length || e.gradient_pct == null) return;
    strip(arr, pts, normalsFor(pts), 0, Math.min(7, (e.width_m || 3) + 0.6), 0.1,
      slopeColor(e.gradient_pct));
  });
  if (!arr.pos.length) return;
  slopeOverlay = meshFrom(arr.pos, arr.col, new THREE.MeshBasicMaterial({
    vertexColors: true, transparent: true, opacity: 0.75, depthWrite: false,
    side: THREE.DoubleSide}));
  slopeOverlay.renderOrder = 3;
  scene.add(slopeOverlay);
}
function setSlopeMode(on){
  slopeMode = !!on;
  if (slopeToggleEl) slopeToggleEl.checked = slopeMode;
  rebuildSlopeOverlay();
  markDirty();
}
function initSlopeToggle(){
  const terrain = meta.terrain || {};
  // No fine-DEM terrain loaded: don't show a dead Slope chip at all. The
  // toggle (and its legend) appear only once a DEM build enables terrain;
  // the relief note above still tells visitors what the contours are.
  if (!terrain.enabled) return;
  const routesLabel = $("showRoutes")?.closest("label");
  if (!routesLabel) return;
  const label = document.createElement("label");
  label.className = "tog";
  label.title = `Slope by lane (${terrain.relief_note})`;
  const input = document.createElement("input");
  input.type = "checkbox";
  input.id = "showSlope";
  input.setAttribute("aria-label", "Slope by lane");
  input.addEventListener("change", ev => setSlopeMode(ev.target.checked));
  slopeToggleEl = input;
  label.append(input, document.createTextNode(" S"));
  routesLabel.parentElement.insertBefore(label, routesLabel);
  const legend = document.createElement("div");
  legend.id = "slopeLegend";
  legend.setAttribute("aria-label", "Slope legend: vermillion uphill, blue downhill, by signed grade to 20 percent");
  legend.style.cssText = "position:absolute;left:12px;top:64px;z-index:6;display:none;" +
    "background:var(--glass);border:1px solid var(--glass-line);border-radius:8px;" +
    "padding:6px 9px;font-size:10px;color:var(--ink)";
  legend.innerHTML = "<b>Slope</b> " +
    '<span style="color:#D55E00">■</span> uphill ' +
    '<span style="color:#0072B2">■</span> downhill · to 20%';
  wrap.appendChild(legend);
}
function rebuildClosed(){
  while (closedGroup.children.length) closedGroup.remove(closedGroup.children[0]);
  const boxGeo = new THREE.BoxGeometry(2.4, 0.5, 2.4);
  const boxMat = new THREE.MeshLambertMaterial({color: 0x141414});
  const closedSet = new Set((snapshot?.closed || []).map(([u, v]) => u + "|" + v));
  meta.edges.forEach((e, i) => {
    if (!closedSet.has(e.u + "|" + e.v) && !closedSet.has(e.v + "|" + e.u)) return;
    const pts = edgesLocal[i];
    for (let k = 1; k < pts.length; k++) {
      const a = pts[k - 1], b = pts[k];
      const len = a.distanceTo(b), steps = Math.max(1, Math.round(len / 16));
      for (let s = 0; s <= steps; s++) {
        const m = new THREE.Mesh(boxGeo, boxMat);
        m.position.lerpVectors(a, b, s / steps);
        m.position.y = 0.3;
        closedGroup.add(m);
      }
    }
  });
}

// ---------------------------------------------------------------------------
// Camera interaction: damped orbit, inertial release, smoothed zoom & pan
// ---------------------------------------------------------------------------
const pointers = new Map();
let downInfo = null, pinchDist = 0, pinchMid = null, lastPick = 0;
let tooltipPinned = false, lastTap = null;
// Lane whose tooltip is pinned (3D tap or 2D tap), so live counts refresh it.
let pinnedEdgeIdx = -1;
function screenPt(v3){
  const p = v3.clone().project(camera);
  return [(p.x * 0.5 + 0.5) * wrap.clientWidth, (-p.y * 0.5 + 0.5) * wrap.clientHeight];
}
function distToSegment(px, py, ax, ay, bx, by){
  const dx = bx - ax, dy = by - ay, len2 = dx * dx + dy * dy;
  let t = len2 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}
function nearestEdge(mx, my){
  let best = -1, bestD = 1e9;
  edgesLocal.forEach((pts, i) => {
    let prev = screenPt(pts[0]);
    for (let k = 1; k < pts.length; k++) {
      const cur = screenPt(pts[k]);
      const d = distToSegment(mx, my, prev[0], prev[1], cur[0], cur[1]);
      if (d < bestD) { bestD = d; best = i; }
      prev = cur;
    }
  });
  return {index: best, dist: bestD};
}
function placeTooltip(mx, my){
  const r = wrap.getBoundingClientRect();
  tooltip.style.left = "0px"; tooltip.style.top = "0px";
  const tw = tooltip.offsetWidth, th = tooltip.offsetHeight;
  tooltip.style.left = clamp(mx + 14, 8, Math.max(8, r.width - tw - 8)) + "px";
  tooltip.style.top = clamp(my + 14, 8, Math.max(8, r.height - th - 8)) + "px";
}
// ---------------------------------------------------------------------------
// Lane labels: "Point (A) to Point (B)" plus how much each character used it.
// Junctions carry no names of their own, so a point is named by the road(s)
// meeting there, else the nearest mapped landmark ("near ..."), else its real
// OSM id - readable where possible, never an invented name.
// ---------------------------------------------------------------------------
const NEAR_PLACE_M = 80;  // a landmark only names a point it is actually near
let nodeIncidentNames = null;
const nodeLabelCache = new Map();
function clearNodeLabels(){ nodeLabelCache.clear(); }
function namedPlacePoints(){
  // Mapped landmarks in UTM: facility POIs plus named green places.
  const out = [];
  for (const f of facilityItems) if (f.name) out.push({name: f.name, x: f.x, y: f.y});
  for (const p of placeLabels) {
    if (!p.name || p.kind === "study-boundary") continue;
    out.push({name: p.name, x: p.x + centerX, y: centerY - p.y});
  }
  return out;
}
function pointLabel(nodeId){
  const hit = nodeLabelCache.get(nodeId);
  if (hit) return hit;
  if (!nodeIncidentNames) {
    nodeIncidentNames = new Map();
    for (const e of (meta?.edges || [])) {
      const nm = (e.name || "").trim();
      if (!nm) continue;
      for (const n of [e.u, e.v]) {
        if (!nodeIncidentNames.has(n)) nodeIncidentNames.set(n, new Set());
        nodeIncidentNames.get(n).add(nm);
      }
    }
  }
  const roads = [...(nodeIncidentNames.get(nodeId) || [])].sort();
  let label;
  if (roads.length) {
    label = roads.join(" × ");
  } else {
    const idx = meta?.node_index?.[nodeId];
    const xy = idx != null ? meta?.nodes?.[idx] : null;
    let best = null, bestD = Infinity;
    if (xy) for (const p of namedPlacePoints()) {
      const d = Math.hypot(xy[0] - p.x, xy[1] - p.y);
      if (d < bestD) { bestD = d; best = p; }
    }
    label = best && bestD <= NEAR_PLACE_M ? `near ${best.name}` : nodeId;
  }
  nodeLabelCache.set(nodeId, label);
  return label;
}
function edgeLabel(i){
  const e = meta?.edges?.[i];
  if (!e) return "";
  return `Point (${pointLabel(e.u)}) to Point (${pointLabel(e.v)})`;
}
// One row per character: dot, name, walks on this lane so far. The arrays are
// aligned with meta.edges and sum exactly to the lane total (see server tests).
function usageRows(i){
  const by = snapshot?.loadsByProfile || {};
  return `<span class="uRows">` + personas.map(p => {
    const n = by[p.label] ? (by[p.label][i] || 0) : 0;
    const sel = isolateProfile && p.label === isolateProfile;
    return `<span class="uRow${sel ? " sel" : ""}">` +
      `<i style="background:${p.tone}"></i>` +
      `<span class="uName">${esc(p.name)}</span><b>${n}</b></span>`;
  }).join("") + `</span>`;
}
function edgeTooltipHTML(i, {action = false} = {}){
  const e = meta.edges[i];
  const closedSet = new Set((snapshot?.closed || []).map(([u, v]) => u + "|" + v));
  const closed = closedSet.has(e.u + "|" + e.v) || closedSet.has(e.v + "|" + e.u);
  const load = snapshot?.loads?.[i] || 0;
  const roadType = ["footway", "path", "cycleway", "steps"].includes(e.highway)
    ? "footpath" : "road";
  return (
    `<b class="eLabel">${esc(edgeLabel(i))}</b><br>` +
    `<span class="dim">${esc(e.name || "Unnamed lane")} · ${roadType} · ${e.highway || e.kind} · ${Math.round(e.length_m)} m · ${e.width_m} m wide${e.core ? " · focus block" : ""}</span><br>` +
    `Walkers so far: <b>${load}</b>` +
    usageRows(i) +
    (e.elev_u != null
      ? `Elevation: ${e.elev_u} m → ${e.elev_v} m · grade ${e.gradient_pct}% (mean ${e.slope_pct}%)<br>`
      : "") +
    `Lighting priors: class ${e.lit_class ? "lit" : "unlit"} · spine ${e.lit_spine ? "lit" : "unlit"}<br>` +
    (action
      ? `<b>${closed ? "CLOSED — click to reopen" : "Open — click to close"}</b>`
      : `<span class="dim">${closed ? "Lane closed" : "Lane open"}</span>`)
  );
}
function showTooltip(i, mx, my){
  tooltip.innerHTML = edgeTooltipHTML(i, {action: true});
  tooltip.style.display = "block";
  placeTooltip(mx, my);
}
const raycaster = new THREE.Raycaster();
const _ndc = new THREE.Vector2();
const esc = s => String(s).replace(/[&<>"]/g,
  c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
function pickFacility(mx, my){
  if (!facilityHeads || !facilityItems.length) return null;
  if (!facilitiesGroup || !facilitiesGroup.visible) return null;
  const r = wrap.getBoundingClientRect();
  _ndc.set((mx / r.width) * 2 - 1, -(my / r.height) * 2 + 1);
  raycaster.setFromCamera(_ndc, camera);
  const hits = raycaster.intersectObject(facilityHeads, false);
  if (!hits.length) return null;
  const idx = hits[0].instanceId;
  if (idx == null || idx >= facilityItems.length) return null;
  return facilityItems[idx];
}
function showFacilityTooltip(item, mx, my){
  const tone = (FACILITY_TONE[item.cat] || 0x333333).toString(16).padStart(6, "0");
  tooltip.innerHTML =
    `<b>${esc(item.name) || FACILITY_LABEL[item.cat] || "Mapped place"}</b><br>` +
    `<span class="dim"><i style="display:inline-block;width:8px;height:8px;border-radius:50%;` +
    `background:#${tone};margin-right:5px"></i>` +
    `${FACILITY_LABEL[item.cat] || esc(item.cat)}${item.kind ? " · " + esc(item.kind) : ""}</span><br>` +
    `<span class="dim">Mapped in OpenStreetMap</span>`;
  tooltip.style.display = "block";
  placeTooltip(mx, my);
}
function pickAgent(mx, my){
  if (!bodyMesh || !agentList.length) return null;
  const r = wrap.getBoundingClientRect();
  _ndc.set((mx / r.width) * 2 - 1, -(my / r.height) * 2 + 1);
  raycaster.setFromCamera(_ndc, camera);
  const hits = raycaster.intersectObject(bodyMesh, false);
  if (!hits.length) return null;
  const idx = hits[0].instanceId;
  if (idx == null || idx >= agentList.length) return null;
  return agentList[idx];
}
function showAgentTooltip(a, mx, my){
  const info = profileInfo(a.profile);
  const state = a.status === 2 ? "Stranded — no route out" : (a.status === 1 ? "Arrived" : "Walking now");
  tooltip.innerHTML =
    `<span style="display:inline-block;width:11px;height:11px;border-radius:50%;background:${info.tone};` +
    `border:1px solid rgba(0,0,0,.25);margin-right:6px;vertical-align:-1px"></span>` +
    `<b>${esc(info.name)}</b> <span class="dim">${esc(info.archetype)}</span><br>` +
    `<span class="dim">${esc(info.line || "")}</span><br>` +
    `${state} · agent #${a.id}`;
  tooltip.style.display = "block";
  placeTooltip(mx, my);
}
function bindPointerControls(){
  const el = renderer.domElement;
  el.addEventListener("contextmenu", ev => ev.preventDefault());
  el.addEventListener("pointerdown", ev => {
    el.focus({preventScroll: true});  // keyboard camera keys follow the pointer
    try { el.setPointerCapture(ev.pointerId); } catch (e) { /* synthetic pointer */ }
    pointers.set(ev.pointerId, {x: ev.clientX, y: ev.clientY});
    cam.vTheta = 0; cam.vPhi = 0;
    if (pointers.size === 1) downInfo = {x: ev.clientX, y: ev.clientY, t: performance.now(), moved: 0};
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinchDist = Math.hypot(a.x - b.x, a.y - b.y);
      pinchMid = {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2};
    }
  });
  // Grab-the-world pan shared by Shift+drag (mouse) and two-finger drag (touch).
  const panTargetBy = (dx, dy) => {
    const f = cam.radius * 0.0015;
    const right = new THREE.Vector3(Math.cos(cam.theta), 0, -Math.sin(cam.theta));
    const fwd = new THREE.Vector3(-Math.sin(cam.theta), 0, -Math.cos(cam.theta));
    cam.gTarget.addScaledVector(right, -dx * f);
    cam.gTarget.addScaledVector(fwd, dy * f);
    clampTarget();
  };
  el.addEventListener("pointermove", ev => {
    const r = el.getBoundingClientRect();
    const mx = ev.clientX - r.left, my = ev.clientY - r.top;
    const prev = pointers.get(ev.pointerId);
    if (prev) {
      const dx = ev.clientX - prev.x, dy = ev.clientY - prev.y;
      pointers.set(ev.pointerId, {x: ev.clientX, y: ev.clientY});
      if (downInfo) downInfo.moved += Math.abs(dx) + Math.abs(dy);
      if (dx || dy) manualCamera();
      if (pointers.size === 2) {
        const [a, b] = [...pointers.values()];
        const nd = Math.hypot(a.x - b.x, a.y - b.y);
        if (pinchDist > 0) cam.gRadius = clamp(cam.gRadius * (pinchDist / nd), CAM_LIMITS.minRadius, CAM_LIMITS.maxRadius);
        pinchDist = nd;
        const mid = {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2};
        if (pinchMid) panTargetBy(mid.x - pinchMid.x, mid.y - pinchMid.y);
        pinchMid = mid;
      } else if (ev.buttons & 2 || ev.shiftKey) {
        panTargetBy(dx, dy);
      } else if (ev.buttons & 1) {
        lookBy(-dx * 0.0062, -dy * 0.0062);
        cam.vTheta = -dx * 0.0011;
        cam.vPhi = -dy * 0.0007;
      }
      tooltipPinned = false;
      pinnedEdgeIdx = -1;
      tooltip.classList.remove("pinned");
      tooltip.style.display = "none";
    } else {
      if (tooltipPinned) return;  // a tapped tooltip stays until dismissed
      const now = performance.now();
      if (now - lastPick < 70) return;
      lastPick = now;
      const place = pickFacility(mx, my);
      if (place) {
        showFacilityTooltip(place, mx, my);
        el.style.cursor = "default";
      } else {
        const walker = pickAgent(mx, my);
        if (walker) {
          showAgentTooltip(walker, mx, my);
          el.style.cursor = "default";
        } else {
          const {index, dist} = nearestEdge(mx, my);
          if (dist <= 12 && index >= 0) { showTooltip(index, mx, my); el.style.cursor = "pointer"; }
          else { tooltip.style.display = "none"; el.style.cursor = "grab"; }
        }
      }
    }
  });
  const endPointer = async ev => {
    const wasDown = downInfo;
    pointers.delete(ev.pointerId);
    if (pointers.size === 0) downInfo = null;
    if (pointers.size < 2) pinchMid = null;
    if (wasDown && wasDown.moved < 6 && performance.now() - wasDown.t < 600) {
      const r = el.getBoundingClientRect();
      const mx = ev.clientX - r.left, my = ev.clientY - r.top;
      const now = performance.now();
      const isDoubleTap = lastTap && now - lastTap.t < 320 &&
        Math.hypot(ev.clientX - lastTap.x, ev.clientY - lastTap.y) < 48;
      lastTap = {t: now, x: ev.clientX, y: ev.clientY};
      const touchLike = ev.pointerType && ev.pointerType !== "mouse";
      let handled = false;
      if (touchLike) {
        // Tap selects: facility / agent info pinned until dismissed
        // (tap empty ground, drag, or Escape). Mouse keeps hover + lane tap.
        const place = pickFacility(mx, my);
        if (place) {
          showFacilityTooltip(place, mx, my);
          tooltipPinned = true; pinnedEdgeIdx = -1;
          tooltip.classList.add("pinned"); handled = true;
        } else {
          const walker = pickAgent(mx, my);
          if (walker) {
            showAgentTooltip(walker, mx, my);
            tooltipPinned = true; pinnedEdgeIdx = -1;
            tooltip.classList.add("pinned"); handled = true;
          }
        }
      }
      if (!handled) {
        const {index, dist} = nearestEdge(mx, my);
        if (dist <= 14 && index >= 0 && snapshot) {
          const e = meta.edges[index];
          const closedSet = new Set((snapshot.closed || []).map(([u, v]) => u + "|" + v));
          const isClosed = closedSet.has(e.u + "|" + e.v) || closedSet.has(e.v + "|" + e.u);
          const event = {u: e.u, v: e.v, closed: !isClosed, minute: Math.round(snapshot.minute)};
          runEvents.push(event);
          try { await applyApi("/api/step", stateParams({ticks: 0, routes: 0})); }
          catch (err) {
            reportFailure("lane toggle", err);
            runEvents = runEvents.filter(ev => ev !== event);
          }
          if (touchLike) {
            showTooltip(index, mx, my);
            tooltipPinned = true;
            pinnedEdgeIdx = index;
            tooltip.classList.add("pinned");
          }
        } else if (touchLike) {
          tooltipPinned = false;
          pinnedEdgeIdx = -1;
          tooltip.classList.remove("pinned");
          tooltip.style.display = "none";
        }
      }
      if (isDoubleTap) resetView();
    }
  };
  el.addEventListener("pointerup", endPointer);
  el.addEventListener("pointercancel", endPointer);
  el.addEventListener("wheel", ev => {
    ev.preventDefault();
    manualCamera();
    cam.gRadius = clamp(cam.gRadius * Math.exp(ev.deltaY * 0.0011), CAM_LIMITS.minRadius, CAM_LIMITS.maxRadius);
  }, {passive: false});
}
// ---------------------------------------------------------------------------
// Keyboard navigation. Arrow keys and WASD move the camera from anywhere
// on the page (Shift + those keys rotates instead); 1/2/3 choose presets,
// R resets the view, Space/P toggles play, +/− zoom. Holding any camera key
// glides continuously through the same damped camera goals the pointer uses.
// ---------------------------------------------------------------------------
// Navigation bound: the modelled network rectangle (+90 m margin),
// derived from meta.bounds at boot. Everything that moves the target
// clamps through clampTarget() so the view can never leave the world.
let WORLD_RECT = {minX: -800, maxX: 800, minZ: -800, maxZ: 800};
function clampTarget(){
  cam.gTarget.x = clamp(cam.gTarget.x, WORLD_RECT.minX, WORLD_RECT.maxX);
  cam.gTarget.z = clamp(cam.gTarget.z, WORLD_RECT.minZ, WORLD_RECT.maxZ);
}
function panBy(rightSteps, fwdSteps){
  const f = cam.gRadius * 0.045;
  const right = new THREE.Vector3(Math.cos(cam.gTheta), 0, -Math.sin(cam.gTheta));
  const fwd = new THREE.Vector3(-Math.sin(cam.gTheta), 0, -Math.cos(cam.gTheta));
  cam.gTarget.addScaledVector(right, rightSteps * f);
  cam.gTarget.addScaledVector(fwd, fwdSteps * f);
  clampTarget();
}
// Enscape-style freelook inside the orbit model: rotate the view in place
// by re-solving the target so the goal camera position does not move.
function goalCamPos(){
  const sp = Math.sin(cam.gPhi);
  return new THREE.Vector3(
    cam.gTarget.x + cam.gRadius * sp * Math.sin(cam.gTheta),
    cam.gTarget.y + cam.gRadius * Math.cos(cam.gPhi),
    cam.gTarget.z + cam.gRadius * sp * Math.cos(cam.gTheta));
}
function lookBy(dTheta, dPhi){
  const p = goalCamPos();
  cam.gTheta += dTheta;
  cam.gPhi = clamp(cam.gPhi + dPhi, CAM_LIMITS.minPhi, CAM_LIMITS.maxPhi);
  const sp = Math.sin(cam.gPhi);
  // Note: gTarget.y may go below 0 when looking down steeply — it is only
  // a look-at point; the camera position (the pivot) is what stays fixed.
  cam.gTarget.set(
    clamp(p.x - cam.gRadius * sp * Math.sin(cam.gTheta), WORLD_RECT.minX, WORLD_RECT.maxX),
    p.y - cam.gRadius * Math.cos(cam.gPhi),
    clamp(p.z - cam.gRadius * sp * Math.cos(cam.gTheta), WORLD_RECT.minZ, WORLD_RECT.maxZ));
}
// Fly along the current view direction (including pitch), Enscape-style.
function flyBy(fwdSteps){
  const dir = cam.gTarget.clone().sub(goalCamPos());
  if (!dir.lengthSq()) return;
  dir.normalize();
  cam.gTarget.addScaledVector(dir, fwdSteps * cam.gRadius * 0.045);
  clampTarget();
  // Keep the camera itself above ground when flying steeply downward.
  const minLift = 2 - (cam.gTarget.y + cam.gRadius * Math.cos(cam.gPhi));
  if (minLift > 0) cam.gTarget.y += minLift;
}
// Movement speed multiplier (fly/strafe only; look rates unchanged).
const SPEED_STEPS = [0.25, 0.5, 1, 2, 4];
let speedIdx = 2;
try {
  const saved = parseInt(localStorage.getItem("kapanSpeedIdx"), 10);
  if (SPEED_STEPS[saved]) speedIdx = saved;
} catch (e) { /* private mode: default speed */ }
let speedMul = SPEED_STEPS[speedIdx];
function setSpeedIdx(i){
  speedIdx = clamp(i, 0, SPEED_STEPS.length - 1);
  speedMul = SPEED_STEPS[speedIdx];
  const v = $("speedVal");
  if (v) v.textContent = `${speedMul}×`;
  try { localStorage.setItem("kapanSpeedIdx", String(speedIdx)); } catch (e) {}
}
const heldCodes = new Set();
// Held keys of the 2D map, integrated per frame in flatIntegrate(): holding a
// key glides, instead of stepping once per OS key repeat.
const flatHeld = new Map();
let shiftHeld = false;
const CAMERA_CODES = new Set([
  "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown",
  "KeyW", "KeyA", "KeyS", "KeyD", "KeyQ", "KeyE",
  "Equal", "Minus", "NumpadAdd", "NumpadSubtract",
]);
function clearHeld(){ heldCodes.clear(); flatHeld.clear(); shiftHeld = false; }
window.addEventListener("blur", clearHeld);
document.addEventListener("visibilitychange", () => { if (document.hidden) clearHeld(); });
// Touch has no reliable :active for most controls (measured in Chromium: a
// held finger never triggers it inside scrollable menus), so the pressed look
// the OS tap flash used to give is applied by hand while a finger is down.
const PRESSABLE = "a,button,[role='button'],.tog,summary";
document.addEventListener("pointerdown", ev => {
  if (ev.pointerType !== "touch") return;
  const el = ev.target.closest?.(PRESSABLE);
  if (el) el.classList.add("pressed");
}, {passive: true});
const clearPressed = () =>
  document.querySelectorAll(".pressed").forEach(el => el.classList.remove("pressed"));
document.addEventListener("pointerup", clearPressed, {passive: true});
document.addEventListener("pointercancel", clearPressed, {passive: true});
// A finger sliding off the control while held ends its press too.
document.addEventListener("pointerleave", clearPressed, {passive: true});
document.addEventListener("keydown", ev => {
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return;  // leave browser shortcuts alone
  const t = ev.target;
  const tag = (t && t.tagName || "").toLowerCase();
  const inputType = tag === "input" ? ((t.type || "text") + "").toLowerCase() : "";
  const isTextField = tag === "textarea" || tag === "select" || (t && t.isContentEditable)
    || (tag === "input" && inputType !== "checkbox");
  if (isTextField) return;
  const k = ev.key, code = ev.code;
  if (k === "l" || k === "L") { labToggle(); return; }
  if (k === "Shift") { shiftHeld = true; return; }
  shiftHeld = ev.shiftKey;
  // The flat 2D view freezes the 3D camera: the camera keys drive the 2D map
  // instead (arrows pan, +/- zoom, R refits) and the 1/2/3 presets don't apply.
  if (viewMode === "2d") {
    if (CAMERA_CODES.has(code)) { ev.preventDefault(); flatKey(ev); return; }
    if (k === "1" || k === "2" || k === "3") return;
    if (k === "r" || k === "R") { flatFit(); return; }
  }
  // Space belongs to the focused button or checkbox; P always toggles play.
  if (k === " " && (tag === "button" || tag === "input")) return;
  if (k === " " || k === "p" || k === "P") {
    ev.preventDefault();
    setPlaying(!playing);
    return;
  }
  if (k === "1") { resetView(); return; }
  if (k === "2") { $("viewTop").click(); return; }
  if (k === "3") { $("viewStreet").click(); return; }
  if (k === "r" || k === "R") { resetView(); return; }
  if (k === "Escape") {
    if ($("agentMenuBackdrop") && !$("agentMenuBackdrop").hidden) { hideAgentMenu(); return; }
    const helpPanel = $("helpPanel");
    if (helpPanel && !helpPanel.hidden) {
      helpPanel.hidden = true;
      $("helpBtn")?.setAttribute("aria-expanded", "false");
      return;
    }
    if (document.body.classList.contains("splitView")) {
      setSplitView(false);
      $("miniExpand")?.focus();
      return;
    }
    if ($("agentPanel") && !$("agentPanel").hidden) { hideAgentPanel(); return; }
    if (lab.open) { labSetOpen(false); return; }
    flatClearSelection();
    clearHeld();
    if (renderer) renderer.domElement.blur();
    return;
  }
  if (code === "BracketLeft") { setSpeedIdx(speedIdx - 1); return; }
  if (code === "BracketRight") { setSpeedIdx(speedIdx + 1); return; }
  if (k === "0") { setSpeedIdx(2); return; }
  if (!CAMERA_CODES.has(code)) return;
  ev.preventDefault();
  manualCamera();
  cam.vTheta = 0; cam.vPhi = 0;
  if (ev.repeat) return;   // holding a key is integrated smoothly in applyHeldKeys()
  heldCodes.add(code);
  // A quick tap still nudges the goal one visible step.
  if (code === "Equal" || code === "NumpadAdd") {
    cam.gRadius = clamp(cam.gRadius * 0.92, CAM_LIMITS.minRadius, CAM_LIMITS.maxRadius);
  } else if (code === "Minus" || code === "NumpadSubtract") {
    cam.gRadius = clamp(cam.gRadius * 1.09, CAM_LIMITS.minRadius, CAM_LIMITS.maxRadius);
  } else if (code === "KeyQ" || code === "KeyE") {
    // Q looks up (toward horizon), E looks down (toward plan) — same tilt
    // sense as W/S. Checked before Shift so Shift+Q/E still tilts.
    const d = code === "KeyQ" ? 0.03 : -0.03;
    lookBy(0, d);
  } else if (shiftHeld) {
    // Shift looks around in place (Enscape-style); plain arrows/WASD fly, below.
    if (code === "ArrowLeft" || code === "KeyA") lookBy(0.035, 0);
    else if (code === "ArrowRight" || code === "KeyD") lookBy(-0.035, 0);
    else if (code === "ArrowUp" || code === "KeyS") lookBy(0, -0.03);
    else if (code === "ArrowDown" || code === "KeyW") lookBy(0, 0.03);
  } else {
    if (code === "ArrowLeft" || code === "KeyA") panBy(-0.78 * speedMul, 0);
    else if (code === "ArrowRight" || code === "KeyD") panBy(0.78 * speedMul, 0);
    else if (code === "ArrowUp" || code === "KeyW") flyBy(0.78 * speedMul);
    else if (code === "ArrowDown" || code === "KeyS") flyBy(-0.78 * speedMul);
  }
});
document.addEventListener("keyup", ev => {
  if (ev.key === "Shift" || !ev.shiftKey) shiftHeld = false;
  heldCodes.delete(ev.code);
  flatRelease(ev.code);
});
// Q/E tilt buttons: pointer press-and-hold glides via the same held-key
// integration; a keyboard-activated click (detail 0) steps once.
for (const [id, code] of [["tiltUpBtn", "KeyQ"], ["tiltDownBtn", "KeyE"]]) {
  const btn = $(id);
  if (!btn) continue;
  const press = (ev, hold = true) => {
    ev.preventDefault();
    manualCamera(); cam.vTheta = 0; cam.vPhi = 0;
    if (hold) heldCodes.add(code);
    lookBy(0, code === "KeyQ" ? 0.03 : -0.03);
  };
  const release = () => heldCodes.delete(code);
  btn.addEventListener("pointerdown", ev => press(ev, true));
  btn.addEventListener("pointerup", release);
  btn.addEventListener("pointercancel", release);
  btn.addEventListener("pointerleave", release);
  // Keyboard activation (Enter/Space) arrives as a click with detail 0:
  // step once without entering hold-glide (no matching keyup would clear it).
  btn.addEventListener("click", ev => { if (ev.detail === 0) press(ev, false); });
}
setSpeedIdx(speedIdx);
$("speedDownBtn").addEventListener("click", () => setSpeedIdx(speedIdx - 1));
$("speedUpBtn").addEventListener("click", () => setSpeedIdx(speedIdx + 1));
$("skipToView").addEventListener("click", () => {
  if (renderer) renderer.domElement.focus();
});
$("skipToView").addEventListener("keydown", ev => {
  if (ev.key === "Enter" && renderer) {
    ev.preventDefault();
    renderer.domElement.focus();
  }
});
// Held camera keys: continuous, frame-rate independent glide into the same
// damped goal state, so holding a key eases instead of stuttering on OS repeat.
const KEY_ORBIT_RATE = 1.35;   // rad/s while held: azimuth
const KEY_TILT_RATE = 0.85;    // rad/s while held: tilt
const KEY_ZOOM_RATE = 0.65;    // log-radius per second while held
const KEY_PAN_RATE = KEY_ORBIT_RATE / 0.045; // pan steps/s matched to orbit rad/s (step = radius*0.045 m)
function applyHeldKeys(dt){
  if (!heldCodes.size) return;
  let orbit = 0, tilt = 0, zoom = 0, panR = 0, panF = 0;
  for (const code of heldCodes) {
    if (code === "Equal" || code === "NumpadAdd") { zoom -= 1; continue; }
    if (code === "Minus" || code === "NumpadSubtract") { zoom += 1; continue; }
    if (code === "KeyQ") { tilt += 1; continue; }
    if (code === "KeyE") { tilt -= 1; continue; }
    if (shiftHeld) {
      if (code === "ArrowLeft" || code === "KeyA") orbit += 1;
      else if (code === "ArrowRight" || code === "KeyD") orbit -= 1;
      else if (code === "ArrowUp" || code === "KeyS") tilt -= 1;
      else if (code === "ArrowDown" || code === "KeyW") tilt += 1;
    } else {
      if (code === "ArrowLeft" || code === "KeyA") panR -= 1;
      else if (code === "ArrowRight" || code === "KeyD") panR += 1;
      else if (code === "ArrowUp" || code === "KeyW") panF += 1;
      else if (code === "ArrowDown" || code === "KeyS") panF -= 1;
    }
  }
  if (orbit || tilt) lookBy(orbit * KEY_ORBIT_RATE * dt, tilt * KEY_TILT_RATE * dt);
  if (zoom) cam.gRadius = clamp(cam.gRadius * Math.exp(zoom * KEY_ZOOM_RATE * dt), CAM_LIMITS.minRadius, CAM_LIMITS.maxRadius);
  if (panR) panBy(panR * KEY_PAN_RATE * speedMul * dt, 0);
  if (panF) flyBy(panF * KEY_PAN_RATE * speedMul * dt);
}
const _northVec = new THREE.Vector3();
let northCache = 0;
function updateNorthArrow(){
  if (!camera) return;
  _northVec.set(0, 0, -1).transformDirection(camera.matrixWorldInverse);
  const ang = Math.atan2(_northVec.x, _northVec.y);
  if (Math.abs(ang - northCache) < 0.01) return;
  northCache = ang;
  const el = $("northArrowSvg");
  if (el) el.style.transform = `rotate(${ang}rad)`;
}
let scaleCache = "";
const SCALE_STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];
function updateScaleBar(wppOverride){
  const labelEl = $("scaleBarLabel"), lineEl = $("scaleBarLine");
  if (!labelEl || !lineEl) return;
  if (!wppOverride && !camera) return;
  const h = Math.max(1, wrap.clientHeight);
  // The 3D view derives metres-per-pixel from the camera frustum; the flat
  // 2D view passes its own metres-per-pixel (1 / pixels-per-metre).
  const wpp = wppOverride || 2 * cam.radius * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) / h;
  // Largest round distance that fits the 110 px slot. Start from the
  // smallest step, not from 100 m: at street zoom even 10 m is too wide,
  // and the old default left a 100 m bar metres long on screen.
  let metres = SCALE_STEPS[0];
  for (const n of SCALE_STEPS) if (n / wpp <= 110) metres = n;
  const px = Math.max(1, Math.round(metres / wpp));
  const label = metres >= 1000 ? `${metres / 1000} km` : `${metres} m`;
  // The width changes continuously with zoom, so it is part of the cache
  // key; caching on the label alone froze the bar between label switches.
  const key = `${label}:${px}`;
  if (key === scaleCache) return;
  scaleCache = key;
  lineEl.style.width = `${px}px`;
  labelEl.textContent = label;
}
// Satellite mini-map (bottom-right): Esri World Imagery tiles centred on the
// camera target, rotated to the view azimuth, with the ground frustum
// outlined. Google's satellite tiles need a billed API key; Esri's service
// is free with attribution (shown under the map). Tiles cache + redraw on
// load; imagery is as-captured (Maxar vintages), not live.
const TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
const miniCanvas = $("miniMap");
const miniCtx = miniCanvas ? miniCanvas.getContext("2d") : null;
const miniTiles = new Map();
const miniMapDebug = {lon: 0, lat: 0, z: 0, tiles: 0, loaded: 0};
window.__miniMapDebug = miniMapDebug;
let miniLastKey = "", miniNeedsDraw = true, miniAriaPos = null;
function utmToLonLat(x, y){
  const a = 6378137, f = 1 / 298.257223563, k0 = 0.9996;
  const lon0 = (45 * 6 - 183) * Math.PI / 180;  // UTM zone 45N (Kapan)
  const e2 = f * (2 - f), ep2 = e2 / (1 - e2);
  const M = y / k0;
  const mu = M / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256));
  const e1 = (1 - Math.sqrt(1 - e2)) / (1 + Math.sqrt(1 - e2));
  const J1 = 3 * e1 / 2 - 27 * e1 ** 3 / 32, J2 = 21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32;
  const J3 = 151 * e1 ** 3 / 96, J4 = 1097 * e1 ** 4 / 512;
  const fp = mu + J1 * Math.sin(2 * mu) + J2 * Math.sin(4 * mu) + J3 * Math.sin(6 * mu) + J4 * Math.sin(8 * mu);
  const sinFp = Math.sin(fp), cosFp = Math.cos(fp), tanFp = Math.tan(fp);
  const C1 = ep2 * cosFp * cosFp, T1 = tanFp * tanFp;
  const N1 = a / Math.sqrt(1 - e2 * sinFp * sinFp);
  const R1 = a * (1 - e2) / Math.pow(1 - e2 * sinFp * sinFp, 1.5);
  const D = (x - 500000) / (N1 * k0);
  const lat = fp - (N1 * tanFp / R1) * (D * D / 2 -
    (5 + 3 * T1 + 10 * C1 - 4 * C1 * C1 - 9 * ep2) * D ** 4 / 24 +
    (61 + 90 * T1 + 298 * C1 + 45 * T1 * T1 - 252 * ep2 - 3 * C1 * C1) * D ** 6 / 720);
  const lon = lon0 + (D - (1 + 2 * T1 + C1) * D ** 3 / 6 +
    (5 - 2 * C1 + 28 * T1 - 8 * C1 * C1 + 8 * ep2 + 24 * T1 * T1) * D ** 5 / 120) / cosFp;
  return {lon: lon * 180 / Math.PI, lat: lat * 180 / Math.PI};
}
function lonLatToWorldPx(lon, lat, z){
  const scale = 256 * Math.pow(2, z);
  const s = Math.sin(lat * Math.PI / 180);
  return {x: (lon + 180) / 360 * scale, y: (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * scale};
}
// Satellite drawing shared by the mini-map (view-rotated Esri tiles) and the
// split comparison pane (Google embed or Esri tiles, frustum overlay).
// Zoom is derived from the 3D view's actual ground width at the target
// plane, so satellite scale mirrors the simulation scale 1:1 there.
function fitCanvas(canvas, cssW, cssH){
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const w = Math.max(1, Math.round(cssW * dpr)), h = Math.max(1, Math.round(cssH * dpr));
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  return dpr;
}
function sat2dView(){
  // In the flat 2D view the 3D camera is frozen, so the satellite imagery is
  // driven by the 2D map instead: same centre, same ground width, north-up,
  // and the study boundary as its outline.
  if (viewMode !== "2d" || !flat.w || !flat.scale) return null;
  return {
    utmX: flat.cx + centerX,
    utmY: centerY - flat.cz,
    targetMeters: flat.w / flat.scale,
    outline: flat.core.map(([x, z]) => ({x, z})),
  };
}
function drawSatellite(ctx, canvas, cssW, cssH, rotRad, tiles = true){
  if (!camera) return null;
  if (!cssW || !cssH) return null;
  const dpr = canvas.width / cssW || 1;
  const ov = sat2dView();
  const utmX = ov ? ov.utmX : centerX + cam.target.x;
  const utmY = ov ? ov.utmY : centerY - cam.target.z;
  const {lon, lat} = utmToLonLat(utmX, utmY);
  let targetMeters, outlinePts;
  if (ov) {
    targetMeters = Math.max(60, ov.targetMeters);
    rotRad = 0;                       // the 2D map is north-up
    outlinePts = ov.outline;
  } else {
    // Frustum footprint first: satellite zoom derives from its real ground
    // size (width and depth), so the map always contains the view outline.
    camera.updateMatrixWorld();
    const cornerPts = [];
    for (const [nx, ny] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
      const v = new THREE.Vector3(nx, ny, 0.5).unproject(camera);
      const dir = v.sub(camera.position).normalize();
      let t = dir.y < -1e-6 ? -camera.position.y / dir.y : 4000;
      t = Math.min(t, 4000);
      cornerPts.push(camera.position.clone().addScaledVector(dir, t));
    }
    const widthM = cornerPts[0].distanceTo(cornerPts[1]);
    const midNear = cornerPts[0].clone().add(cornerPts[1]).multiplyScalar(0.5);
    const midFar = cornerPts[3].clone().add(cornerPts[2]).multiplyScalar(0.5);
    const depthM = midNear.distanceTo(midFar);
    targetMeters = Math.max(60, Math.max(widthM, depthM * (cssW / Math.max(cssH, 1))) * 1.25);
    outlinePts = cornerPts;
  }
  const zFrac = Math.log2(156543.03392 * Math.cos(lat * Math.PI / 180) * cssW / targetMeters);
  const z = Math.min(19, Math.max(11, Math.round(zFrac)));
  const scaleF = Math.pow(2, zFrac - z);
  const cPx = lonLatToWorldPx(lon, lat, z);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cssW, cssH);
  let loaded = 0;
  ctx.save();
  ctx.translate(cssW / 2, cssH / 2);
  ctx.rotate(rotRad);
  ctx.scale(scaleF, scaleF);
  if (tiles) {
    ctx.fillStyle = "#18222c";
    ctx.fillRect(-cssW, -cssH, cssW * 2, cssH * 2);
    const half = (Math.max(cssW, cssH) / 2) * 1.42 / scaleF + 256;
    const x0 = Math.floor((cPx.x - half) / 256), x1 = Math.floor((cPx.x + half) / 256);
    const y0 = Math.floor((cPx.y - half) / 256), y1 = Math.floor((cPx.y + half) / 256);
    for (let tx = x0; tx <= x1; tx++) for (let ty = y0; ty <= y1; ty++) {
      if (ty < 0 || ty >= (1 << z)) continue;
      const wrappedX = ((tx % (1 << z)) + (1 << z)) % (1 << z);
      const key = z + "/" + wrappedX + "/" + ty;
      let img = miniTiles.get(key);
      if (!img) {
        img = new Image();
        img.crossOrigin = "anonymous";
        img.onload = () => { miniNeedsDraw = true; };
        img.onerror = () => { miniNeedsDraw = true; };
        img.src = TILE_URL.replace("{z}", z).replace("{y}", ty).replace("{x}", wrappedX);
        miniTiles.set(key, img);
        if (miniTiles.size > 220) miniTiles.delete(miniTiles.keys().next().value);
      }
      const dx = tx * 256 - cPx.x, dy = ty * 256 - cPx.y;
      if (img.complete && img.naturalWidth) { ctx.drawImage(img, dx, dy); loaded++; }
      else { ctx.fillStyle = "#22303d"; ctx.fillRect(dx, dy, 256, 256); }
    }
  }
  const corners = (outlinePts || []).map(p => {
    const ll = utmToLonLat(centerX + p.x, centerY - p.z);
    const w = lonLatToWorldPx(ll.lon, ll.lat, z);
    return [w.x - cPx.x, w.y - cPx.y];
  });
  if (corners.length >= 3) {
    ctx.beginPath();
    corners.forEach(([px, py], i) => i ? ctx.lineTo(px, py) : ctx.moveTo(px, py));
    ctx.closePath();
    ctx.fillStyle = "rgba(255,255,255,0.10)";
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.9)";
    ctx.lineWidth = 1.5 / scaleF;
    ctx.stroke();
  }
  ctx.restore();
  // Centre crosshair: the exact 3D target point on the imagery.
  ctx.strokeStyle = "rgba(255,255,255,0.95)";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(cssW / 2 - 7, cssH / 2); ctx.lineTo(cssW / 2 - 2, cssH / 2);
  ctx.moveTo(cssW / 2 + 2, cssH / 2); ctx.lineTo(cssW / 2 + 7, cssH / 2);
  ctx.moveTo(cssW / 2, cssH / 2 - 7); ctx.lineTo(cssW / 2, cssH / 2 - 2);
  ctx.moveTo(cssW / 2, cssH / 2 + 2); ctx.lineTo(cssW / 2, cssH / 2 + 7);
  ctx.stroke();
  return {lon, lat, z, loaded, utmX, utmY, extentM: targetMeters};
}
function drawMiniMap(){
  if (!miniCtx || !camera) return;
  // The 3D Earth can replace the tile canvas in the inset (desktop): the one
  // Cesium viewer is moved here from the split pane, so there is never a
  // second WebGL context. syncCesium() mirrors the camera every frame.
  const use3d = miniWantsCesium() && !cesiumFailed;
  $("miniMapWrap")?.classList.toggle("is3d", use3d && !!cesiumViewer);
  if (use3d) {
    if (!cesiumViewer && !cesiumLoading && !miniCesiumKick) {
      // Deferred so first paint and the simulation boot are not competing
      // with a 1.1 MB CDN download.
      miniCesiumKick = true;
      setTimeout(() => {
        ensureCesium()
          .then(() => { mountCesiumHost(); syncCesium(); })
          .catch(() => { cesiumFailed = true; markDirty(); });
      }, 600);
    }
    if (cesiumViewer) return;  // Cesium draws the inset itself
  }
  const cssW = miniCanvas.clientWidth || 168, cssH = miniCanvas.clientHeight || cssW;
  fitCanvas(miniCanvas, cssW, cssH);
  const r = drawSatellite(miniCtx, miniCanvas, cssW, cssH, cam.theta, true);
  if (!r) return;
  miniMapDebug.lon = r.lon; miniMapDebug.lat = r.lat; miniMapDebug.z = r.z;
  miniMapDebug.tiles = miniTiles.size; miniMapDebug.loaded = r.loaded;
  miniMapDebug.extentM = r.extentM;
  if (!miniAriaPos || Math.hypot(r.utmX - miniAriaPos.x, r.utmY - miniAriaPos.y) > 300) {
    miniAriaPos = {x: r.utmX, y: r.utmY};
    miniCanvas.setAttribute("aria-label",
      `Satellite mini-map centred near ${r.lat.toFixed(4)}, ${r.lon.toFixed(4)}. Imagery: Esri, Maxar, Earthstar Geographics.`);
  }
}
const satCanvas = $("satPaneCanvas");
const satCtx = satCanvas ? satCanvas.getContext("2d") : null;
// Split-pane imagery source: "3d" Cesium Earth (Esri imagery now, Google
// Photorealistic 3D Tiles when a Maps Platform key is added in-pane),
// "google" keyless Google satellite embed, or "esri" synced canvas tiles.
// The 3D Earth is the primary mode: the pane always opens in it, and the
// source button cycles the alternatives for the rest of the session. The
// frustum/crosshair canvas overlays only the flat modes -- the 3D globe
// tracks the camera itself, so drawing a white rectangle over it is noise.
let satSource = "3d";
function getGoogleKey(){
  try { return localStorage.getItem("kapanGoogleKey") || ""; } catch (e) { return ""; }
}
let satGoogleTimer = null, satGoogleKey = "";
function syncSatGoogle(r){
  const frame = $("satGoogle");
  if (!frame || satSource !== "google" || !r) return;
  const z = Math.min(20, Math.max(12, r.z));
  const key = r.lat.toFixed(4) + "," + r.lon.toFixed(4) + "@" + z;
  if (key === satGoogleKey) return;
  satGoogleKey = key;
  const url = "https://maps.google.com/maps?q=" + r.lat.toFixed(5) + "," + r.lon.toFixed(5) +
    "&z=" + z + "&t=k&hl=en&output=embed";
  if (!frame.src) { frame.hidden = false; frame.src = url; return; }
  clearTimeout(satGoogleTimer);
  satGoogleTimer = setTimeout(() => {
    frame.hidden = false;
    frame.src = url;
  }, 450);
}
let cesiumViewer = null, cesiumLoading = null, cesiumTileset = null, cesiumSizeKey = "";
const satPaneBody = document.querySelector(".satPaneBody");
//: Whether the inset wants the 3D Earth: the 3D source, while the inset is
//: showing and the split pane is not (one viewer, wherever it is displayed).
//: Every screen gets the 3D Earth in the inset - a phone's inset is the same
//: picture as its full satellite pane, never a flat tile substitute.
const miniCesiumMQ = window.matchMedia("(min-width: 601px)");
let cesiumFailed = false, miniCesiumKick = false;
function miniWantsCesium(){
  return satSource === "3d" &&
    document.body.classList.contains("sat-open") &&
    !document.body.classList.contains("splitView");
}
// Move the single Cesium viewer to wherever it is being shown (split pane or
// the inset). Two viewers would mean two WebGL contexts for one picture.
function mountCesiumHost(){
  const wrap = $("cesiumWrap");
  if (!wrap || !satPaneBody) return;
  const host = miniWantsCesium() ? $("miniCesiumHost") : satPaneBody;
  if (host && wrap.parentElement !== host) {
    host.appendChild(wrap);
    cesiumSizeKey = "";
    if (cesiumViewer) { try { cesiumViewer.resize(); } catch (e) {} }
  }
  miniNeedsDraw = true;
}
miniCesiumMQ.addEventListener?.("change", () => { mountCesiumHost(); markDirty(); });
const cesiumDebug = {heading: 0, pitch: 0, lon: 0, lat: 0, h: 0};
window.__cesiumDebug = cesiumDebug;
function setSatAttrForSource(){
  const attr = $("satPaneAttrText");
  if (attr) {
    if (satSource === "google") attr.textContent = "Google satellite · as captured, not live — © Google";
    else if (satSource === "esri") attr.textContent = "Satellite · follows your view · © Esri, Maxar, Earthstar Geographics — as captured, not live";
    else attr.textContent = getGoogleKey()
      ? "Google 3D Earth · live sync · © Google"
      : getIonToken()
        ? "3D Earth · terrain + OSM buildings · live sync · © Cesium ion / OpenStreetMap contributors"
        : "3D Earth · Esri imagery · live sync · © Esri, Maxar, Earthstar Geographics";
  }
  // The inset can show the same viewer, so it carries the same attribution;
  // the flat tile canvas keeps the Esri line.
  const miniAttr = document.querySelector(".miniMapWrap .miniMapAttr");
  if (miniAttr) {
    miniAttr.textContent = satSource === "3d" && attr
      ? attr.textContent
      : "Satellite imagery © Esri, Maxar, Earthstar Geographics — as captured, not live";
  }
}
function setSatSource(src){
  satSource = ["3d", "google", "esri"].includes(src) ? src : "3d";
  // Primary-mode overlay: the frustum/crosshair canvas belongs to the flat
  // imagery modes only; the 3D globe already mirrors the camera.
  if (satCanvas) satCanvas.style.display = satSource === "3d" ? "none" : "block";
  const frame = $("satGoogle");
  if (frame) frame.hidden = satSource !== "google";
  const wrap = $("cesiumWrap");
  if (wrap) wrap.hidden = satSource !== "3d";
  const btn = $("satSourceBtn");
  if (btn) {
    // The label names the CURRENT source; the attribution line below spells
    // it out and clicking cycles 3D Earth -> Google 2D -> Esri tiles.
    const label = satSource === "3d" ? "3D Earth" : satSource === "google" ? "Google 2D" : "Esri";
    btn.textContent = label;
    btn.title = "Satellite source - click to switch";
    btn.setAttribute("aria-label", `Switch satellite source (currently ${label})`);
  }
  const keyBtn = $("satKeyBtn");
  if (keyBtn) {
    keyBtn.hidden = satSource !== "3d";
    const hasKey = Boolean(getIonToken() || getGoogleKey());
    keyBtn.textContent = hasKey ? "Key ✓" : "Key";
    keyBtn.title = hasKey
      ? "Cesium ion / Google key saved in this browser - click to replace or remove"
      : "Add a Cesium ion or Google Maps key for terrain, buildings and photorealistic tiles";
    keyBtn.setAttribute("aria-label", hasKey
      ? "Replace or remove the saved map API key"
      : "Add your Google Maps API key for photorealistic 3D tiles");
  }
  setSatAttrForSource();
  mountCesiumHost();
  satGoogleKey = "";
  miniNeedsDraw = true;
  markDirty();
}
$("satSourceBtn")?.addEventListener("click", () =>
  setSatSource(satSource === "3d" ? "google" : satSource === "google" ? "esri" : "3d"));
$("satKeyBtn")?.addEventListener("click", () => {
  const entered = window.prompt(
    "Paste an API key: a Cesium ion token (free account at cesium.com/ion — unlocks terrain + OSM buildings) or a Google Maps Platform key (unlocks Google photorealistic 3D; restrict it to ai-ioe.vercel.app and localhost). Empty removes saved keys:",
    getIonToken() || getGoogleKey());
  if (entered === null) return;
  const key = entered.trim();
  try {
    if (key.startsWith("eyJ")) localStorage.setItem("kapanIonToken", key);
    else if (key) localStorage.setItem("kapanGoogleKey", key);
    if (!key) { localStorage.removeItem("kapanIonToken"); localStorage.removeItem("kapanGoogleKey"); }
  } catch (e) {}
  if (cesiumTileset && cesiumViewer) {
    cesiumViewer.scene.primitives.remove(cesiumTileset);
    cesiumTileset = null;
  }
  if (!getIonToken()) removeIonAssets();
  setSatAttrForSource();
  if (cesiumViewer) {
    if (getGoogleKey()) loadGoogleTiles(getGoogleKey());
    if (getIonToken()) loadIonAssets(getIonToken());
  } else if (key) ensureCesium().catch(err => console.error(err));
  miniNeedsDraw = true;
});
async function loadGoogleTiles(key){
  try {
    cesiumTileset = await Cesium.createGooglePhotorealistic3DTileset({key});
    cesiumViewer.scene.primitives.add(cesiumTileset);
    setSatAttrForSource();
    setSatPaneStatus("Google 3D tiles loaded");
  } catch (e) {
    console.error(e);
    setSatPaneStatus("Google 3D tiles failed — check the API key");
  }
}
function getIonToken(){
  try { return localStorage.getItem("kapanIonToken") || ""; } catch (e) { return ""; }
}
let ionTileset = null;
async function loadIonAssets(token){
  try {
    Cesium.Ion.defaultAccessToken = token;
    cesiumViewer.terrainProvider = await Cesium.createWorldTerrainAsync();
    if (ionTileset) { cesiumViewer.scene.primitives.remove(ionTileset); ionTileset = null; }
    ionTileset = await Cesium.Cesium3DTileset.fromIonAssetId(96188);
    cesiumViewer.scene.primitives.add(ionTileset);
    setSatPaneStatus("3D Earth · terrain + OSM buildings · live sync · © Cesium ion / OpenStreetMap contributors");
    cesiumViewer.scene.requestRender();
  } catch (e) {
    console.error(e);
    setSatPaneStatus("3D Earth · Esri imagery fallback (ion terrain/buildings failed — check token asset restrictions)");
  }
}
function removeIonAssets(){
  if (!window.Cesium) return;
  Cesium.Ion.defaultAccessToken = "";
  if (ionTileset && cesiumViewer) { cesiumViewer.scene.primitives.remove(ionTileset); ionTileset = null; }
  if (cesiumViewer) cesiumViewer.terrainProvider = new Cesium.EllipsoidTerrainProvider();
}
function setSatPaneStatus(text){
  const attr = $("satPaneAttrText");
  if (attr) attr.textContent = text;
}
function initCesium(){
  const wrap = $("cesiumWrap");
  const viewer = new Cesium.Viewer(wrap, {
    animation: false, timeline: false, baseLayerPicker: false, geocoder: false,
    homeButton: false, sceneModePicker: false, navigationHelpButton: false,
    fullscreenButton: false, infoBox: false, selectionIndicator: false,
    imageryProvider: false,
  });
  // Cesium >=1.107 ignores the legacy imageryProvider Viewer option (the
  // default layer needs an Ion token), so set the satellite layer explicitly.
  // maximumLevel caps the tile zoom at 19, the deepest level Esri serves real
  // imagery at here: above it the service returns a grey "Map data not yet
  // available" placeholder tile, which is exactly what filled the pane at
  // street zoom. The canvas mini-map already caps itself at z19 the same way.
  viewer.imageryLayers.removeAll();
  viewer.imageryLayers.addImageryProvider(new Cesium.UrlTemplateImageryProvider({
    url: TILE_URL, credit: "Esri, Maxar, Earthstar Geographics", maximumLevel: 19,
  }));
  viewer.scene.screenSpaceCameraController.enableInputs = false;
  viewer.scene.globe.enableLighting = false;
  // Render only when something changes. Cesium renders continuously by
  // default; a second always-on WebGL loop in a 168 px inset is what makes
  // the map feel janky. Camera syncs, resizes and tile loads request frames.
  viewer.scene.requestRenderMode = true;
  viewer.scene.maximumRenderTimeChange = Infinity;
  if (camera) viewer.camera.fov = THREE.MathUtils.degToRad(camera.fov);
  cesiumViewer = viewer;
  window.__cesiumViewer = viewer;
  const key = getGoogleKey();
  if (key) loadGoogleTiles(key);
  const ionToken = getIonToken();
  if (ionToken) loadIonAssets(ionToken);
  return viewer;
}
function ensureCesium(){
  if (cesiumViewer) return Promise.resolve(cesiumViewer);
  if (cesiumLoading) return cesiumLoading;
  cesiumLoading = new Promise((resolve, reject) => {
    const done = () => { try { resolve(initCesium()); } catch (e) { reject(e); } };
    if (window.Cesium) { done(); return; }
    window.CESIUM_BASE_URL = "https://cdn.jsdelivr.net/npm/cesium@1.128.0/Build/Cesium/";
    const s = document.createElement("script");
    s.src = "https://cdn.jsdelivr.net/npm/cesium@1.128.0/Build/Cesium/Cesium.js";
    s.onload = done;
    s.onerror = () => reject(new Error("Cesium load failed"));
    document.head.appendChild(s);
  });
  return cesiumLoading;
}
function destroyCesium(){
  if (!cesiumViewer) return;
  try { cesiumViewer.destroy(); } catch (e) {}
  cesiumViewer = null;
  cesiumLoading = null;
  cesiumTileset = null;
  ionTileset = null;
  window.__cesiumViewer = null;
}
function syncCesium(){
  if (!cesiumViewer || satSource !== "3d" || !window.Cesium) return;
  const wrap = $("cesiumWrap");
  const sizeKey = (wrap ? wrap.clientWidth : 0) + "x" + (wrap ? wrap.clientHeight : 0);
  if (sizeKey !== cesiumSizeKey) {
    cesiumSizeKey = sizeKey;
    cesiumViewer.resize();
    cesiumViewer.scene.requestRender();
  }
  const ov = sat2dView();
  if (ov) {
    // 2D: look straight down from the height that shows the same ground
    // width as the flat map, north-up - the same picture the tiles show.
    const cl = utmToLonLat(ov.utmX, ov.utmY);
    const aspect = Math.max(0.2,
      (wrap ? wrap.clientWidth : 1) / Math.max(1, wrap ? wrap.clientHeight : 1));
    const fovy = (cesiumViewer.camera.frustum && cesiumViewer.camera.frustum.fovy)
      || THREE.MathUtils.degToRad(60);
    const height = Math.max(30, ov.targetMeters / (2 * Math.tan(fovy / 2) * aspect));
    cesiumViewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(cl.lon, cl.lat, height),
      orientation: {heading: 0, pitch: -Math.PI / 2, roll: 0},
    });
    cesiumDebug.heading = 0; cesiumDebug.pitch = -Math.PI / 2;
    cesiumDebug.lon = cl.lon; cesiumDebug.lat = cl.lat; cesiumDebug.h = height;
    cesiumViewer.scene.requestRender();
    return;
  }
  const cl = utmToLonLat(centerX + camera.position.x, centerY - camera.position.z);
  const heading = -cam.theta;
  const pitch = cam.phi - Math.PI / 2;
  cesiumViewer.camera.setView({
    destination: Cesium.Cartesian3.fromDegrees(cl.lon, cl.lat, Math.max(1, camera.position.y)),
    orientation: {heading, pitch, roll: 0},
  });
  cesiumDebug.heading = heading; cesiumDebug.pitch = pitch;
  cesiumDebug.lon = cl.lon; cesiumDebug.lat = cl.lat; cesiumDebug.h = camera.position.y;
  cesiumViewer.scene.requestRender();
}
setSatSource(satSource);
function drawSatPane(){
  if (!document.body.classList.contains("splitView")) return;
  if (satSource === "3d") {
    // The 3D globe mirrors the camera itself; the overlay canvas is hidden
    // in this mode, so it must not gate the Cesium lazy-load below.
    if (satCtx) satCtx.clearRect(0, 0, satCanvas.width, satCanvas.height);
    ensureCesium().then(() => syncCesium()).catch(err => { console.error(err); setSatSource("esri"); });
    return;
  }
  if (!satCtx) return;
  const cssW = satCanvas.clientWidth, cssH = satCanvas.clientHeight;
  if (!cssW || !cssH) return;
  fitCanvas(satCanvas, cssW, cssH);
  if (satSource === "google") {
    const r = drawSatellite(satCtx, satCanvas, cssW, cssH, 0, false);
    if (r) syncSatGoogle(r);
  } else {
    drawSatellite(satCtx, satCanvas, cssW, cssH, cam.theta, true);
  }
}
function syncSatToggle(){
  const st = $("satToggle");
  if (!st) return;
  // On phones the tile covers both satellite surfaces (mini inset or the
  // half-screen pane); elsewhere it only toggles the inset.
  const on = isPhoneLayout()
    ? document.body.classList.contains("splitView") || document.body.classList.contains("sat-open")
    : document.body.classList.contains("sat-open");
  st.setAttribute("aria-pressed", String(on));
}
// Show or hide the satellite mini map. The choice is remembered across
// reloads; the Layers entry (More on phones) restores it at any time.
function setMiniMap(open, {persist = true} = {}){
  document.body.classList.toggle("sat-open", open);
  if (persist) { try { localStorage.setItem("kapanMiniMap", open ? "1" : "0"); } catch (e) {} }
  // Nothing will show the viewer once the inset is hidden outside the split
  // pane, so free its WebGL context rather than leave it parked off-screen.
  if (!open && !document.body.classList.contains("splitView")) destroyCesium();
  syncSatToggle();
  mountCesiumHost();
  markDirty();
}
function setSplitView(on){
  document.body.classList.toggle("splitView", on);
  const pane = $("satPane");
  if (pane) pane.hidden = !on;
  const b = $("miniExpand");
  if (b) {
    b.setAttribute("aria-expanded", String(on));
    b.setAttribute("aria-label", on ? "Close side-by-side satellite view" : "Open side-by-side satellite view");
  }
  syncSatToggle();
  miniNeedsDraw = true;
  markDirty();
  if (on) {
    // One window at a time: the satellite pane takes the screen, so the
    // phone sheet drops back to peek.
    if (isPhoneLayout() && sheetSnap !== "peek") setSheetSnap("peek");
    mountCesiumHost();
    drawSatPane();
  } else {
    // Keep the viewer when the inset is going to show it; free it otherwise.
    if (!miniWantsCesium()) destroyCesium();
    mountCesiumHost();
  }
}
// Collapse the half screen into the small inset instead of closing it.
$("satMiniBtn")?.addEventListener("click", () => {
  setSplitView(false);
  document.body.classList.add("sat-open");
  mountCesiumHost();
  syncSatToggle();
  markDirty();
  $("miniExpand")?.focus();
});
miniCanvas?.addEventListener("click", () => setSplitView(!document.body.classList.contains("splitView")));
$("miniCesiumHost")?.addEventListener("click", () => setSplitView(true));
$("miniExpand")?.addEventListener("click", () => setSplitView(!document.body.classList.contains("splitView")));
$("miniClose")?.addEventListener("click", ev => { ev.stopPropagation(); setMiniMap(false); });
$("satPaneClose")?.addEventListener("click", () => setSplitView(false));
function updateMiniMap(){
  if (!miniCtx && !satCtx) return;
  const split = document.body.classList.contains("splitView");
  const pw = split && satCanvas ? satCanvas.clientWidth : 0;
  const ph = split && satCanvas ? satCanvas.clientHeight : 0;
  // In 2D the 3D camera is frozen, so the inset keys off the flat map's
  // centre and zoom instead - otherwise it would never redraw.
  const key = viewMode === "2d"
    ? ["2d", flat.cx.toFixed(1), flat.cz.toFixed(1), flat.scale.toFixed(3), split ? 1 : 0, pw >> 4, ph >> 4].join("|")
    : [cam.target.x >> 1, cam.target.z >> 1, cam.theta.toFixed(2), Math.round(cam.radius / 4), split ? 1 : 0, pw >> 4, ph >> 4].join("|");
  if (key === miniLastKey && !miniNeedsDraw) return;
  miniLastKey = key;
  miniNeedsDraw = false;
  drawMiniMap();
  if (split) drawSatPane();
}
const reducedMotionMQ = window.matchMedia("(prefers-reduced-motion: reduce)");
function updateCamera(dt){
  const f60 = dt * 60;  // velocities below are authored per 60 fps frame
  applyHeldKeys(dt);
  if (reducedMotionMQ.matches) {
    // No animated fly-throughs: snap straight to the goal.
    cam.theta = cam.gTheta; cam.phi = cam.gPhi; cam.radius = cam.gRadius;
    cam.target.copy(cam.gTarget);
    placeCamera();
    updateNorthArrow();
    updateScaleBar();
    return;
  }
  if (pointers.size === 0) {
    // inertial release: last drag velocity decays into the goal angles
    if (cam.vTheta || cam.vPhi) lookBy(cam.vTheta * f60, cam.vPhi * f60);
    const decay = Math.exp(-0.105 * f60);
    cam.vTheta *= decay;
    cam.vPhi *= decay;
    if (Math.abs(cam.vTheta) < 1e-5) cam.vTheta = 0;
    if (Math.abs(cam.vPhi) < 1e-5) cam.vPhi = 0;
  }
  // Frame-rate independent damping so the feel is the same at 30 or 144 fps
  const aAng = 1 - Math.exp(-dt * 8);
  const aRad = 1 - Math.exp(-dt * 6.5);
  cam.theta += (cam.gTheta - cam.theta) * aAng;
  cam.phi += (cam.gPhi - cam.phi) * aAng;
  cam.radius += (cam.gRadius - cam.radius) * aRad;
  cam.target.lerp(cam.gTarget, aAng);
  placeCamera();
  updateNorthArrow();
  updateScaleBar();
}

// ---------------------------------------------------------------------------
// Snapshots, cases, stats
// ---------------------------------------------------------------------------
function edgeIndex(u, v){
  return meta.edges.findIndex(e => (e.u === u && e.v === v) || (e.u === v && e.v === u));
}
function fmtMinute(m){
  // A run that starts at a time of day reads as a wall clock; otherwise the
  // bare elapsed clock is all the model knows.
  const start = snapshot?.start || 0;
  if (start > 0) {
    const t = ((Math.round(m) % 1440) + 1440) % 1440;
    return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
  }
  return `t + ${Math.round(m)} min`;
}
// Per-profile history is accumulated here: every snapshot carries the
// current profile stats, so the sparklines are built client-side without
// touching the API.
let profileSeries = {};
function sparkD(values, w, h){
  const max = Math.max(1, ...values);
  return values.map((v, i) => {
    const x = values.length <= 1 ? 0 : (i / (values.length - 1)) * w;
    const y = h - 1 - (v / max) * (h - 2);
    return `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
  }).join("");
}
function renderProfileCharts(){
  const host = $("profileCharts");
  if (!host) return;
  const ps = (lastStats && lastStats.profiles) || {};
  host.innerHTML = personas.map(p => {
    const s = ps[p.label] || {};
    const mean = s.mean_travel_min;
    return `<div class="pRow" data-profile="${esc(p.label)}">
      <span class="pDot" style="background:${p.tone}"></span>
      <span class="pName">${esc(p.name)}</span>
      <svg class="spark" viewBox="0 0 120 28" preserveAspectRatio="none" aria-hidden="true"><path style="stroke:${p.tone}" d="${sparkD(profileSeries[p.label] || [], 120, 28)}"/></svg>
      <span class="pNum"><b>${s.active || 0}</b> now</span>
      <span class="pNum"><b>${s.arrived || 0}</b> arrived</span>
      <span class="pNum"><b>${mean == null ? "–" : Number(mean).toFixed(1)}</b> min</span>
    </div>`;
  }).join("");
}
// ---------------------------------------------------------------------------
// Route choices: which agents take which route, and why. Everything is read
// from the paths the page already receives (pathsById: node-index sequences)
// and the edge attributes in /api/meta. The page has length, lighting priors
// and (with a DEM) gradient per lane - not steps or crowding - so the
// explanation covers the distance-vs-lighting trade-off and says so.
// ---------------------------------------------------------------------------
const routeState = { edgeByPair: null, pairToFlat: null, adj: null, adjCore: null,
  spCache: new Map(), gapCache: new Map(), lastRender: 0 };

function routeInit(){
  if (routeState.edgeByPair || !meta) return;
  const idx = meta.node_index || {};
  const m = new Map(), pairToPts = new Map();
  meta.edges.forEach((e, i) => {
    const a = idx[e.u], b = idx[e.v];
    if (a == null || b == null) return;
    const k = Math.min(a, b) + "|" + Math.max(a, b);
    m.set(k, e);
    const pts = (edgesLocal[i] || []).map(pt => [pt.x, pt.z]);
    if (pts.length) pairToPts.set(k, pts);
  });
  routeState.edgeByPair = m;
  routeState.pairToPts = pairToPts;
  // Two graphs: the whole network, and the study block alone. Walkers under
  // contained demand can only use the block, so their alternative route must
  // be searched there too - otherwise the panel compares against lanes the
  // walker was never allowed to take.
  const adj = new Map(), adjCore = new Map();
  const link = (M, u, v, w, k) => {
    if (!M.has(u)) M.set(u, []);
    M.get(u).push({v, w, k});
  };
  for (const [k, e] of m) {
    const [a, b] = k.split("|").map(Number);
    const w = e.length_m || 0;
    link(adj, a, b, w, k);
    link(adj, b, a, w, k);
    if (e.core) {
      link(adjCore, a, b, w, k);
      link(adjCore, b, a, w, k);
    }
  }
  routeState.adj = adj;
  routeState.adjCore = adjCore;
}

// Lighting the run actually uses: the scenario's prior mode.
function lightingMode(sc){
  if (sc.includes("lighted")) return "all";
  if (sc === "night_spine") return "spine";
  return "class";
}
function edgeUnlit(e, mode){
  if (mode === "all") return false;
  if (mode === "spine") return !(e.lit_class && e.lit_spine);
  return !e.lit_class;
}
function routeMetrics(nodes, mode){
  routeInit();
  const m = routeState.edgeByPair;
  if (!m) return null;
  let len = 0, unlit = 0, climb = 0, edges = 0;
  for (let i = 1; i < nodes.length; i++) {
    const a = nodes[i - 1], b = nodes[i];
    const e = m.get(Math.min(a, b) + "|" + Math.max(a, b));
    if (!e) continue;
    edges++;
    len += e.length_m || 0;
    if (edgeUnlit(e, mode)) unlit += e.length_m || 0;
    if (e.gradient_pct != null) climb += Math.abs(e.gradient_pct) * (e.length_m || 0) / 100;
  }
  return {len, unlit, climb, edges};
}
// Plain Dijkstra over one adjacency (optionally skipping a single lane).
function dijkstraRoute(adj, origin, dest, skip){
  const dist = new Map([[origin, 0]]), prev = new Map(), done = new Set();
  const pq = [[0, origin]];
  while (pq.length) {
    pq.sort((x, y) => x[0] - y[0]);
    const [d, u] = pq.shift();
    if (done.has(u)) continue;
    done.add(u);
    if (u === dest) break;
    for (const {v, w, k} of adj.get(u) || []) {
      if (k === skip) continue;
      const nd = d + w;
      if (nd < (dist.has(v) ? dist.get(v) : Infinity) - 1e-9) {
        dist.set(v, nd);
        prev.set(v, u);
        pq.push([nd, v]);
      }
    }
  }
  if (!dist.has(dest)) return null;
  const out = [dest];
  let u = dest;
  while (u !== origin) {
    u = prev.get(u);
    if (u == null) return null;
    out.push(u);
  }
  return out.reverse();
}
// Shortest path by walked length between two junctions, on the whole
// network or (`core`) on the study block only; cached per O-D.
function shortestByLength(origin, dest, core = false){
  routeInit();
  const key = (core ? "c" : "f") + origin + "|" + dest;
  if (routeState.spCache.has(key)) return routeState.spCache.get(key);
  const out = dijkstraRoute(core ? routeState.adjCore : routeState.adj, origin, dest, null);
  routeState.spCache.set(key, out);
  return out;
}
// How much longer the next-best path is, in metres: the shortest path
// length after removing one lane of the best path, taken over its lanes.
// Infinity means the best path is the ONLY path between these junctions.
function secondBestGap(origin, dest, core, path){
  const key = (core ? "c" : "f") + origin + "|" + dest;
  if (routeState.gapCache.has(key)) return routeState.gapCache.get(key);
  const adj = core ? routeState.adjCore : routeState.adj;
  const pairLen = (a, b) => (routeState.edgeByPair.get(
    Math.min(a, b) + "|" + Math.max(a, b)) || {}).length_m || 0;
  let bestLen = 0;
  const used = new Set();
  for (let i = 1; i < path.length; i++) {
    used.add(Math.min(path[i - 1], path[i]) + "|" + Math.max(path[i - 1], path[i]));
    bestLen += pairLen(path[i - 1], path[i]);
  }
  let gap = Infinity;
  for (const k of used) {
    const alt = dijkstraRoute(adj, origin, dest, k);
    if (!alt) continue;
    let len = 0;
    for (let i = 1; i < alt.length; i++) len += pairLen(alt[i - 1], alt[i]);
    gap = Math.min(gap, len - bestLen);
  }
  routeState.gapCache.set(key, gap);
  return gap;
}

function routeAnalysis(){
  routeInit();
  const mode = lightingMode(snapshot?.scenario || "");
  const rows = personas.map(p => ({p, usage: new Map(), count: 0, sampled: 0, traded: 0, best: null}));
  const byLabel = new Map(rows.map(r => [r.p.label, r]));
  for (const a of agentList) {
    const nodes = pathsById.get(a.id);
    if (!Array.isArray(nodes) || nodes.length < 2) continue;
    const r = byLabel.get(a.profile);
    if (!r) continue;
    r.count++;
    for (let i = 1; i < nodes.length; i++) {
      const k = Math.min(nodes[i - 1], nodes[i]) + "|" + Math.max(nodes[i - 1], nodes[i]);
      r.usage.set(k, (r.usage.get(k) || 0) + 1);
    }
    const chosen = routeMetrics(nodes, mode);
    if (!chosen) continue;
    // The shortest-path alternative needs a Dijkstra per origin-destination
    // pair; the O-D cache makes every walker affordable after the first
    // render (pairs repeat), so all walks are checked, not a sample.
    r.sampled++;
    // Compare against the shortest path on the same lanes the walker may
    // use: the study block for contained demand, the whole network otherwise.
    let coreOnly = true;
    for (let i = 1; i < nodes.length && coreOnly; i++) {
      const e = routeState.edgeByPair.get(
        Math.min(nodes[i - 1], nodes[i]) + "|" + Math.max(nodes[i - 1], nodes[i]));
      coreOnly = !!(e && e.core);
    }
    const altNodes = shortestByLength(nodes[0], nodes[nodes.length - 1], coreOnly);
    const alt = altNodes ? routeMetrics(altNodes, mode) : null;
    const dLen = alt ? chosen.len - alt.len : 0;
    const saved = alt ? alt.unlit - chosen.unlit : 0;
    if (saved > 15 || dLen > 5) r.traded++;
    // Rank walks by how much they have to explain (lighting saved plus
    // distance taken): a profile with no trade-off then shows its most
    // revealing walk instead of an arbitrary first one. The uniqueness
    // check is a handful of extra Dijkstras, so it only runs on a new best.
    const score = Math.abs(saved) + Math.abs(dLen);
    if (!r.best || score > r.best.score) {
      const unique = alt ? !isFinite(secondBestGap(nodes[0], nodes[nodes.length - 1], coreOnly, altNodes)) : true;
      r.best = {chosen, alt, dLen, saved, score, unique};
    }
  }
  return {mode, rows};
}

// Mini-maps crop to the study boundary (+12% margin): walkers only route
// on core lanes, so framing the whole network shrank every profile's
// routes into a small central box. The boundary is the comparison frame.
function routeMiniBounds(){
  if (flat.core && flat.core.length) {
    let minX = Infinity, maxX = -Infinity, minZ = Infinity, maxZ = -Infinity;
    for (const [x, z] of flat.core) {
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (z < minZ) minZ = z;
      if (z > maxZ) maxZ = z;
    }
    const mx = (maxX - minX) * 0.12, mz = (maxZ - minZ) * 0.12;
    return [minX - mx, maxX + mx, minZ - mz, maxZ + mz];
  }
  return flatBounds();
}
function routeMiniSVG(usage){
  const [minX, maxX, minZ, maxZ] = routeMiniBounds();
  if (!isFinite(minX)) return "";
  const W = 260, pad = 6;
  const H = Math.max(140, Math.min(300,
    Math.round(W * (maxZ - minZ) / Math.max(1, maxX - minX))));
  const sc = Math.min((W - 2 * pad) / Math.max(1, maxX - minX), (H - 2 * pad) / Math.max(1, maxZ - minZ));
  const ox = (W - (maxX - minX) * sc) / 2 - minX * sc;
  const oz = (H - (maxZ - minZ) * sc) / 2 - minZ * sc;
  const X = x => (x * sc + ox).toFixed(1), Y = z => (z * sc + oz).toFixed(1);
  const poly = pts => pts.map(([x, z], k) => `${k ? "L" : "M"}${X(x)},${Y(z)}`).join("");
  let base = "";
  for (const [pair, pts] of routeState.pairToPts) {
    const e = routeState.edgeByPair.get(pair);
    if (e && !laneMatches(e)) continue;
    base += poly(pts);
  }
  let used = "";
  for (const [pair] of usage) {
    const pts = routeState.pairToPts.get(pair);
    if (pts) used += poly(pts);
  }
  let core = "";
  if (flat.core.length) core = `<polygon points="${flat.core.map(([x, z]) => `${X(x)},${Y(z)}`).join(" ")}" class="rCore"/>`;
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-hidden="true">` +
    `<path class="rBase" d="${base}"/>${core}<path class="rUsed" d="${used}"/></svg>`;
}

function whySentence(name, w, chosen, alt, info = {}){
  if (!alt) return "No alternative route exists between this walk's junctions.";
  const dLen = chosen.len - alt.len;
  const saved = alt.unlit - chosen.unlit;
  const pct = alt.len > 0 ? Math.round(100 * dLen / alt.len) : 0;
  if (saved > 15 && dLen > 5) {
    return `${name} walked ${Math.round(dLen)} m further (${pct > 0 ? "+" : ""}${pct}%) to spend ` +
      `${Math.round(saved)} m less in unlit lanes. At a lighting weight of ${w.toFixed(2)} that ` +
      `trade is worth it: ${Math.round(w * saved)} perceived metres saved for ${Math.round(dLen)} extra.`;
  }
  if (saved > 15) {
    return `${name} took the shorter route and the better-lit one: ${Math.round(saved)} m less in the dark at no extra distance.`;
  }
  if (dLen > 5) {
    return `${name} walked ${Math.round(dLen)} m further (${pct}%) with no lighting gain - the lighting term ` +
      `does not explain it; crowding or gradient (not in the page data) would.`;
  }
  if (info.unique) {
    return `Only one path connects this walk's junctions, so there was nothing for ${name} to choose between.`;
  }
  const checked = info.traded === 0 && info.sampled > 1
    ? ` None of the ${info.sampled} walks found a cheaper detour.` : "";
  return `${name} walked the shortest path: at their weights no detour was cheaper.${checked}`;
}

// ---------------------------------------------------------------------------
// Charts / Analysis UI: one card anatomy and one data-status vocabulary.
// Every label is earned: SIMULATED is what the page shows today, and the
// other three have no data behind them yet (docs/evidence_register.md tracks
// when that could change).
// ---------------------------------------------------------------------------
const DATA_STATUS = {
  simulated: {label: "SIMULATED", hint: "Simulated output from the Mesa model under documented priors - not observed behaviour."},
  empirical: {label: "EMPIRICAL", hint: "Observed field measurement from Kapan."},
  calibrated: {label: "CALIBRATED", hint: "Model parameters fitted against observations."},
  validated: {label: "VALIDATED", hint: "Independently checked against observations."},
};
function statusChip(kind = "simulated"){
  const s = DATA_STATUS[kind] || DATA_STATUS.simulated;
  return `<span class="statusChip" data-status="${esc(kind)}" title="${esc(s.hint)}">${s.label}</span>`;
}
function cardHead({no, title, note, status = "simulated", source = "", unit = ""}){
  // A div, not <header>: the page's global header rule (the floating pill)
  // would otherwise absolutely position every card on phones.
  return `<div class="cardHead">
    <div class="cardTop"><span class="cardCat">${esc(no)}</span>${statusChip(status)}</div>
    <h3 class="cardTitle">${esc(title)}</h3>
    ${note ? `<p class="cardNote">${esc(note)}</p>` : ""}
    ${(source || unit) ? `<p class="cardFoot">${source ? `Source: ${esc(source)}` : ""}` +
      `${source && unit ? " · " : ""}${unit ? `Unit: ${esc(unit)}` : ""}</p>` : ""}
  </div>`;
}
// Lane-typology filter (Charts pane only): "all" is the identity, so the
// default page is unchanged. It narrows the heat map's lane set and the base
// lanes of the route mini-maps; used lanes stay visible because a walker
// really did use them.
let laneTypology = "all";
const LANE_TYPES = ["all", "spine", "lane", "passage"];
function laneMatches(e){
  return laneTypology === "all" || ((e && e.kind) || "lane") === laneTypology;
}
function setLaneTypology(value){
  laneTypology = LANE_TYPES.includes(value) ? value : "all";
  const sel = $("ctrlTypology");
  if (sel && sel.value !== laneTypology) sel.value = laneTypology;
  renderHeat();
  renderRouteChoices(true);
  renderSpatialFlow(true);
  flatDirty = true;
}
function initAnalysisControls(){
  const scenario = $("ctrlScenario"), typology = $("ctrlTypology");
  if (!scenario || !typology) return;
  scenario.innerHTML = (meta?.cases || []).map(c =>
    `<option value="${esc(c.key)}">${esc(c.no)} · ${esc(c.name)}</option>`).join("");
  if (activeCase) scenario.value = activeCase.key;
  typology.value = laneTypology;
  scenario.addEventListener("change", () => {
    const c = (meta?.cases || []).find(x => x.key === scenario.value);
    if (c) runCase(c);
  });
  typology.addEventListener("change", () => setLaneTypology(typology.value));
}
function renderProfileBehaviour(rows){
  // Behaviour view aggregate: one row per profile over EVERY walk the route
  // cards explain - how many walks were checked against the length-shortest
  // path between the same junctions, and how many traded distance or unlit
  // exposure for their choice.
  const host = $("bhProfiles");
  if (!host) return;
  const total = rows.reduce((s, r) => s + r.count, 0);
  host.innerHTML = cardHead({
    no: "BEHAVIOUR / 01", title: "Route choice by profile",
    note: "Every walk is checked against the length-shortest path between the same junctions. Traded = took a path at least 5 m longer or 15 m less unlit.",
    source: "Mesa simulation output", unit: "walkers",
  }) + (total
    ? `<table class="anTable"><thead><tr><th>Profile</th><th>walkers</th>` +
      `<th>checked</th><th>traded</th><th>share</th></tr></thead><tbody>` +
      rows.map(r => {
        const share = r.sampled ? Math.round(100 * r.traded / r.sampled) : null;
        const dim = isolateProfile && isolateProfile !== r.p.label ? ' style="opacity:.4"' : "";
        return `<tr${dim}><td><span class="pDot" style="display:inline-block;background:${r.p.tone}"></span> ${esc(r.p.name)}</td>` +
          `<td>${r.count}</td><td>${r.sampled}</td><td>${r.traded}</td>` +
          `<td>${share == null ? "–" : share + " %"}</td></tr>`;
      }).join("") + `</tbody></table>`
    : `<p class="cardNote" data-empty>No walker has a route yet.</p>`);
}
function routeCardHTML(r, params){
  const w = params[r.p.label] || {};
  const chosen = r.best && r.best.chosen, alt = r.best && r.best.alt;
  const weights = `lighting ${Number(w.w_unlit ?? 0).toFixed(2)} · crowd ` +
    `${Number(w.w_crowding ?? 0) >= 0 ? "avoids +" : "seeks "}${Number(w.w_crowding ?? 0).toFixed(2)} · ` +
    `steps ${Math.round(Number(w.step_penalty_m ?? 0))} m`;
  const rowsHtml = chosen
    ? `<span><b>Chosen</b> ${Math.round(chosen.len)} m · ${Math.round(chosen.unlit)} m unlit</span>` +
      (alt ? `<span><b>Shortest</b> ${Math.round(alt.len)} m · ${Math.round(alt.unlit)} m unlit</span>` : "")
    : "<span>No route recorded yet.</span>";
  // Chart on the left, its reading on the right: one card per profile
  // (the legend used to be a separate block under all six maps).
  const dim = isolateProfile && isolateProfile !== r.p.label ? " dim" : "";
  return `<figure class="routeMini${dim}" style="color:${r.p.tone}">
    ${routeMiniSVG(r.usage)}
    <figcaption class="rLegend">
      <div class="whyHead"><span class="pDot" style="background:${r.p.tone}"></span>
        <b>${esc(r.p.name)}</b><span class="rCount">${r.count}</span></div>
      <div class="rWeights">${weights}</div>
      <div class="whyRows">${rowsHtml}</div>
      <p class="whyText">${esc(whySentence(r.p.name, Number(w.w_unlit ?? 0), chosen || {len: 0, unlit: 0}, alt,
        {unique: !!(r.best && r.best.unique), sampled: r.sampled, traded: r.traded}))}</p>
    </figcaption>
  </figure>`;
}
function renderRouteChoices(force = false){
  const host = $("routeMinis");
  if (!host || !meta || !snapshot) return;
  const now = performance.now();
  if (!force && now - routeState.lastRender < 3000) return;
  routeState.lastRender = now;
  const {rows} = routeAnalysis();
  const params = (snapshot.params && snapshot.params.profiles) || {};
  host.innerHTML = rows.map(r => routeCardHTML(r, params)).join("");
  renderProfileBehaviour(rows);
}
// ---------------------------------------------------------------------------
// Analysis view: the live run's own numbers from /api/analysis, computed with
// the same definitions as the R pipeline (analysis/). R stays the
// authoritative statistics engine; this is the deployed site's live reading.
// ---------------------------------------------------------------------------
const anState = { last: 0, data: null, busy: false };
// Charts are drawn near their rendered size (a card is ~600 px wide): a small
// viewBox scaled up to the card made every label balloon, and the scaling was
// different per chart. One design width, one type scale.
const AN_W = 560;
function anAxisLabels(w, h, x0, x1, y0, y1){
  const f = v => Number(v).toFixed(1).replace(/\.0$/, "");
  return `<text x="0" y="${h - 3}" class="anAxis">${f(x0)}</text>` +
    `<text x="${w}" y="${h - 3}" text-anchor="end" class="anAxis">${f(x1)}</text>` +
    `<text x="2" y="11" class="anAxis">${f(y1)}</text>` +
    `<text x="2" y="${h - 15}" class="anAxis">${f(y0)}</text>`;
}
function anSvgHistogram(bins, counts, tone = "#0072B2") {
  if (!counts || !counts.length) return "";
  const w = AN_W, h = 150, floor = h - 16, max = Math.max(1, ...counts), bw = w / counts.length;
  return `<svg viewBox="0 0 ${w} ${h}" class="anChart" role="img" aria-label="Distribution histogram">` +
    counts.map((c, i) => {
      const bh = (c / max) * (floor - 12);
      return `<rect x="${(i * bw).toFixed(1)}" y="${(floor - bh).toFixed(1)}" width="${Math.max(1, bw - 1).toFixed(1)}" height="${bh.toFixed(1)}" fill="${tone}"><title>${bins[i]}–${bins[i + 1]}: ${c}</title></rect>`;
    }).join("") +
    `<line x1="0" y1="${floor}" x2="${w}" y2="${floor}" style="stroke:var(--line);stroke-width:1"/>` +
    anAxisLabels(w, h, bins[0], bins[bins.length - 1], 0, max) +
    `</svg>`;
}
function anSvgScatter(rows, xKey, yKey, tone = "#009E73") {
  if (!rows || !rows.length) return "";
  const w = AN_W, h = 200, pad = 12;
  const xs = rows.map(r => r[xKey]), ys = rows.map(r => r[yKey]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const sx = v => pad + ((v - x0) / Math.max(1e-9, x1 - x0)) * (w - 2 * pad);
  const sy = v => h - pad - ((v - y0) / Math.max(1e-9, y1 - y0)) * (h - 2 * pad);
  return `<svg viewBox="0 0 ${w} ${h}" class="anChart" role="img" aria-label="Scatter plot">` +
    rows.map(r => `<circle cx="${sx(r[xKey]).toFixed(1)}" cy="${sy(r[yKey]).toFixed(1)}" r="3.2" fill="${tone}" opacity=".65"><title>${r[xKey]} · ${r[yKey]}</title></circle>`).join("") +
    anAxisLabels(w, h, x0, x1, y0, y1) + `</svg>`;
}
function renderAnalysis(force = false) {
  if (!$("rlCI") || !snapshot) return;
  const now = performance.now();
  if (!force && now - anState.last < 3000) return;
  if (anState.busy) return;
  anState.last = now;
  anState.busy = true;
  api("/api/analysis").then(a => {
    anState.data = a;
    for (const view of ["movement", "morphology", "behaviour", "spatial", "comparison", "reliability"]) anPaintView(view, a);
    if (profileView) renderAgentPanel(profileView, true);
  })
    .catch(e => {
      reportFailure("analysis", e);
      // A failed analysis call never stops the run: every card drops the
      // previous payload instead of keeping old numbers under a new run.
      for (const view of ["movement", "morphology", "behaviour", "spatial", "comparison", "reliability"]) anPaintView(view, {});
      for (const id of ["mvTravel", "mvSpeed", "mvProfiles"]) {
        const host = $(id);
        if (!host) continue;
        host.innerHTML = cardHead({
          no: "MOVEMENT", title: "Analysis unavailable",
          note: "The analysis endpoint did not answer - the simulation keeps running.",
        });
      }
    })
    .finally(() => { anState.busy = false; });
}
// Exports: one Blob path shared by the CSV and SVG downloads, one data URL
// for the heat canvas. A source with no data is refused with a short status
// message, never exported as a blank file.
function chartToast(msg){
  const el = $("chartToast");
  if (!el) return;
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(chartToast._t);
  chartToast._t = setTimeout(() => { el.hidden = true; }, 2200);
}
function downloadBlob(url, name){
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
}
function downloadCsv(rows, name){
  const csv = rows.map(r => r.map(c => `"${String(c ?? "").replace(/"/g, '""')}"`).join(",")).join("\n");
  const url = URL.createObjectURL(new Blob([csv], {type: "text/csv"}));
  downloadBlob(url, name);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function inlineSvgStyles(svg){
  // A standalone SVG carries no page stylesheet: copy the computed paint of
  // every element into the clone, or the file opens as a black blob.
  const props = ["fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin",
    "stroke-dasharray", "opacity", "font-size", "font-weight", "font-family", "text-anchor"];
  const clone = svg.cloneNode(true);
  const src = [svg, ...svg.querySelectorAll("*")];
  const dst = [clone, ...clone.querySelectorAll("*")];
  src.forEach((el, i) => {
    const cs = getComputedStyle(el);
    dst[i].setAttribute("style", props.map(p => `${p}:${cs.getPropertyValue(p)}`).join(";"));
  });
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  return clone;
}
function downloadSvg(svg, name){
  if (!svg || !svg.childElementCount) { chartToast("Nothing to export yet - run the simulation first."); return; }
  const xml = new XMLSerializer().serializeToString(inlineSvgStyles(svg));
  const url = URL.createObjectURL(new Blob([xml], {type: "image/svg+xml"}));
  downloadBlob(url, name.endsWith(".svg") ? name : name + ".svg");
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function downloadCanvas(canvas, name){
  if (!canvas || !canvas.width || !canvas.height) { chartToast("Nothing to export yet - run the simulation first."); return; }
  downloadBlob(canvas.toDataURL("image/png"), name.endsWith(".png") ? name : name + ".png");
}
function analysisCsvRows(a){
  const rows = [["section", "key", "value"]];
  const push = (s, k, v) => rows.push([s, k, v]);
  push("run", "scenario", a.scenario);
  push("run", "seed", a.seed);
  push("run", "minute", a.minute);
  for (const key of ["mean_travel_min", "median_travel_min", "p90_travel_min"]) push("movement", key, a.movement[key]);
  push("behaviour", "kruskal_H", a.behaviour.kruskal.H);
  push("behaviour", "kruskal_df", a.behaviour.kruskal.df);
  for (const p of a.behaviour.profiles) {
    push("profile", `${p.label}.n`, p.n);
    push("profile", `${p.label}.mean_travel_min`, p.mean_travel_min);
    push("profile", `${p.label}.ci95_half`, p.ci95_half);
    push("profile", `${p.label}.mean_speed`, p.mean_speed);
    push("profile", `${p.label}.unlit_share`, p.unlit_share);
  }
  push("morphology", "width_vs_density_rho", a.morphology.width_vs_density.rho);
  push("morphology", "betweenness_vs_count_rho", a.morphology.betweenness_vs_count.rho);
  for (const lane of a.morphology.lanes) {
    push("lane", `${lane.u}-${lane.v}`,
      `width=${lane.width};count=${lane.count};density=${lane.density};betweenness=${lane.betweenness}`);
  }
  for (const lane of a.spatial.top_density) push("top_density", `${lane.u}-${lane.v}`, lane.density);
  if (a.compare) {
    push("compare", "previous_scenario", a.compare.previous.scenario);
    push("compare", "delta_mean_travel_min", a.compare.delta.mean_travel_min);
  }
  push("labels", "data", a.labels.data);
  push("labels", "note", a.labels.note);
  return rows;
}
function exportChartsCsv() {
  const a = anState.data;
  if (!a) { chartToast("Nothing to export yet - run the simulation first."); return; }
  const rows = analysisCsvRows(a);
  const push = (s, k, v) => rows.push([s, k, v]);
  // Overview: the live headline numbers, the same ones the Overview cards show.
  const st = (snapshot && snapshot.stats) || {};
  push("overview", "minute", snapshot ? snapshot.minute : "");
  push("overview", "walking", st.active);
  push("overview", "arrived", st.arrived);
  push("overview", "stranded", st.stranded);
  push("overview", "mean_walk_min", st.mean_travel_min);
  // Movement: the histogram bins the view draws.
  for (const key of ["travel", "speed"]) {
    const h = a.movement[key] || {};
    (h.bins || []).forEach((b, i) => push(`movement_${key}`, `${b}-${h.bins[i + 1] ?? ""}`, h.counts[i]));
  }
  // Spatial: how much of the network the flow map covers.
  push("spatial", "lanes_used", a.spatial.lanes_used);
  push("spatial", "lanes", a.spatial.lanes);
  downloadCsv(rows, `kapan-charts-${a.scenario}-t${Math.round(a.minute)}.csv`);
}
$("anExport")?.addEventListener("click", exportChartsCsv);
$("exportHeatBtn")?.addEventListener("click", () => {
  if (heatMax() <= 0) { chartToast("No walks to export yet - let the walkers move first."); return; }
  downloadCanvas($("heatChart"), "kapan-heat");
});
$("exportFlowBtn")?.addEventListener("click", () => {
  if (!spState.used) { chartToast("No walks to export yet - let the walkers move first."); return; }
  downloadSvg(document.querySelector("#spFlow svg"), "kapan-lane-flow");
});

// ---------------------------------------------------------------------------
// Path heat: where walkers actually went, as a warm ramp on the 2D map and a
// grid chart of the boundary area. Reads the same cumulative per-lane loads
// the isolate view uses; the clumping readout makes "how concentrated" a
// number (top-10% share and Gini) instead of only a picture.
// ---------------------------------------------------------------------------
const HEAT_RAMP = ["#f8ead2", "#f2c883", "#e39a4a", "#c25b28", "#7d2412"];
function heatRampFor(label){
  // An agent tab's heat map is that agent's walks, so it carries their colour
  // (light to full); the All page keeps the warm aggregate ramp.
  const tone = (personas.find(p => p.label === label) || {}).tone;
  if (!tone) return HEAT_RAMP;
  return [0.2, 0.45, 0.65, 0.85, 1].map(k =>
    "#" + mixHex("#f3efe6", tone, k).toString(16).padStart(6, "0"));
}
function heatColor(t, ramp = HEAT_RAMP){
  t = Math.max(0, Math.min(1, t));
  const seg = t * (ramp.length - 1);
  const i = Math.min(ramp.length - 2, Math.floor(seg));
  const c = mixHex(ramp[i], ramp[i + 1], seg - i);
  return "#" + c.toString(16).padStart(6, "0");
}
function clumpStats(values){
  const v = values.map(Number).filter(x => Number.isFinite(x) && x >= 0)
    .sort((a, b) => a - b);
  const n = v.length;
  const total = v.reduce((s, x) => s + x, 0);
  if (!n || total <= 0) return {top10: 0, gini: 0, total: 0};
  const k = Math.max(1, Math.ceil(n * 0.1));
  const top = v.slice(n - k).reduce((s, x) => s + x, 0);
  let weighted = 0;
  v.forEach((x, i) => { weighted += (i + 1) * x; });
  const gini = (2 * weighted) / (n * total) - (n + 1) / n;
  return {top10: top / total, gini: Math.max(0, gini), total};
}
function coreEdgeLoads(){
  const loads = (snapshot && snapshot.loads) || [];
  return flat.edges.filter(o => o.e.core && laneMatches(o.e)).map(o => loads[o.i] || 0);
}
function heatMax(){
  return coreEdgeLoads().reduce((m, v) => Math.max(m, v), 0);
}
function renderHeat(){
  const canvas = $("heatChart");
  if (!canvas || !meta || !flat.edges.length) return;
  const values = coreEdgeLoads();
  const {top10, gini, total} = clumpStats(values);
  const max = values.reduce((m, v) => Math.max(m, v), 0);
  if ($("heatNow")) $("heatNow").textContent = total ? `${total} lane-walks` : "–";
  if ($("heatStats")) {
    $("heatStats").textContent =
      `top 10% of lanes carry ${Math.round(top10 * 100)}% of all walking · Gini ${gini.toFixed(2)}`;
  }
  const heatBtn = $("exportHeatBtn");
  if (heatBtn) heatBtn.setAttribute("aria-disabled", String(!total));
  window.__heatDebug = {max, total, top10: +top10.toFixed(4), gini: +gini.toFixed(4)};
  drawHeatGrid(canvas, (snapshot && snapshot.loads) || []);
}
// One canvas grid of the boundary area for any per-lane load array (the whole
// run's or one profile's): the caller decides which loads, this draws them.
function drawHeatGrid(canvas, loads, ramp = HEAT_RAMP){
  if (!canvas || !meta || !flat.edges.length) return 0;
  // A hidden canvas measures 0: do not resize its backing store to the
  // fallback, or it comes back stretched. The charts-open repaint redraws it.
  if (!canvas.clientWidth) return 0;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const cw = canvas.clientWidth || 320, ch = canvas.clientHeight || 150;
  if (canvas.width !== Math.round(cw * dpr) || canvas.height !== Math.round(ch * dpr)) {
    canvas.width = Math.round(cw * dpr);
    canvas.height = Math.round(ch * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cw, ch);
  const [bx0, bx1, by0, by1] = meta.core_bounds || [0, 1, 0, 1];
  const span = Math.max(bx1 - bx0, by1 - by0) || 1;
  const side = Math.max(20, Math.min(cw, ch) - 12);
  const ox = (cw - side) / 2, oy = (ch - side) / 2;
  const cells = 26, cell = side / cells;
  const grid = new Float32Array(cells * cells);
  const cellOf = (utmX, utmY) => {
    const gx = Math.floor((utmX - bx0) / span * cells);
    const gy = Math.floor((by1 - utmY) / span * cells);
    return gx < 0 || gy < 0 || gx >= cells || gy >= cells ? -1 : gy * cells + gx;
  };
  for (const o of flat.edges) {
    if (!laneMatches(o.e)) continue;
    const v = loads[o.i] || 0;
    if (!v) continue;
    const hits = new Set();
    o.pts.forEach(([lx, lz], k) => {
      const idx = cellOf(centerX + lx, centerY - lz);
      if (idx >= 0) hits.add(idx);
      if (k) {
        const [px, pz] = o.pts[k - 1];
        const mid = cellOf(centerX + (lx + px) / 2, centerY - (lz + pz) / 2);
        if (mid >= 0) hits.add(mid);
      }
    });
    for (const idx of hits) grid[idx] += v;
  }
  let gmax = 0;
  for (const v of grid) gmax = Math.max(gmax, v);
  if (!gmax) {
    ctx.fillStyle = "rgba(90,84,72,.28)";
    ctx.font = "600 11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("no walks yet", cw / 2, ch / 2);
    return 0;
  }
  for (let gy = 0; gy < cells; gy++) for (let gx = 0; gx < cells; gx++) {
    const v = grid[gy * cells + gx];
    if (!v) continue;
    ctx.fillStyle = heatColor(Math.sqrt(v / gmax), ramp);
    ctx.fillRect(ox + gx * cell, oy + gy * cell, cell + 0.6, cell + 0.6);
  }
  ctx.strokeStyle = "#b3402a";
  ctx.lineWidth = 1.5;
  ctx.strokeRect(ox, oy, side, side);
  return gmax;
}
// ---------------------------------------------------------------------------
// Spatial view: the network as a map. The graduated flow map reads the same
// cumulative per-lane loads as the heat chart, but keeps every lane as its
// own line so the load classes can be read off the drawing; centrality and
// bottleneck rankings come from /api/analysis (one computation, one owner).
// ---------------------------------------------------------------------------
const spState = {last: 0};
function spNiceBar(pxPerM){
  let pick = SCALE_STEPS[0];
  for (const s of SCALE_STEPS) if (s * pxPerM <= 90) pick = s;
  return pick;
}
function graduatedLegend(max, ramp = null){
  if (!max) return "";
  // Ranges come from the same integer boundaries the classes use, so every
  // swatch is a range a lane can actually have (empty classes are omitted).
  const t1 = Math.floor(max / 3), t2 = Math.floor(2 * max / 3);
  const cls = v => v > t2 ? 3 : v > t1 ? 2 : 1;
  const ranges = {1: [null, null], 2: [null, null], 3: [null, null]};
  for (let v = 1; v <= max; v++) {
    const r = ranges[cls(v)];
    if (r[0] == null) r[0] = v;
    r[1] = v;
  }
  return `<div class="graduatedLegend" aria-hidden="true">` +
    [1, 2, 3].filter(c => ranges[c][0] != null).map(c =>
      `<span class="g${c}"><i${ramp ? ` style="background:${ramp[c + 1]}"` : ""}></i>${ranges[c][0]}-${c === 3 ? "" : ranges[c][1]}${c === 3 ? "+" : ""}</span>`).join("") +
    `</div>`;
}
function flowMapSVG(loads, scaleId = "", ramp = null){
  const [minX, maxX, minZ, maxZ] = routeMiniBounds();
  if (!isFinite(minX)) return {svg: "", maxLoad: 0, used: 0};
  const W = AN_W, pad = 14;
  const H = Math.max(180, Math.min(320,
    Math.round(W * (maxZ - minZ) / Math.max(1, maxX - minX))));
  const sc = Math.min((W - 2 * pad) / Math.max(1, maxX - minX),
                      (H - 2 * pad) / Math.max(1, maxZ - minZ));
  const ox = (W - (maxX - minX) * sc) / 2 - minX * sc;
  const oz = (H - (maxZ - minZ) * sc) / 2 - minZ * sc;
  const X = x => (x * sc + ox).toFixed(1), Y = z => (z * sc + oz).toFixed(1);
  const poly = pts => pts.map(([x, z], k) => `${k ? "L" : "M"}${X(x)},${Y(z)}`).join("");
  let base = "", maxLoad = 0;
  const used = [];
  for (const o of flat.edges) {
    if (!laneMatches(o.e)) continue;  // the lane filter means the same here as in the heat
    base += poly(o.pts);
    const v = loads[o.i] || 0;
    if (v > 0) {
      used.push([o, v]);
      maxLoad = Math.max(maxLoad, v);
    }
  }
  const lanes = used.map(([o, v]) => {
    const cls = v > 2 * maxLoad / 3 ? 3 : v > maxLoad / 3 ? 2 : 1;
    // An agent tab shades the density in that agent's colour; the base paths
    // keep their yellow, so the two never read as one.
    const stroke = ramp ? ` style="stroke:${ramp[cls + 1]}"` : "";
    return `<path class="spLane g${cls}" data-load="${v}" data-kind="${esc((o.e && o.e.kind) || "lane")}"${stroke} d="${poly(o.pts)}">` +
      `<title>${esc(edgeLabel(o.i))}: ${v} walkers</title></path>`;
  }).join("");
  const barM = spNiceBar(sc), barW = barM * sc, barY = H - 8;
  const svg = `<svg viewBox="0 0 ${W} ${H}" role="img" ` +
    `aria-label="Graduated lane-flow map of the study boundary: ${used.length} lanes used, peak load ${maxLoad} walkers">` +
    `<path class="spBase" d="${base}"/>${lanes}` +
    `<text class="spNorthTxt" x="${W - 16}" y="14" text-anchor="end">N ↑</text>` +
    `<g${scaleId ? ` id="${scaleId}"` : ""} class="spScale"><line x1="${pad}" y1="${barY}" ` +
      `x2="${(pad + barW).toFixed(1)}" y2="${barY}"/>` +
      `<text x="${pad}" y="${barY - 4}">${barM} m</text></g>` +
    `</svg>`;
  return {svg, maxLoad, used: used.length};
}
function renderSpatialFlow(force = false){
  const host = $("spFlow");
  if (!host || !meta || !flat.edges.length || !snapshot) return;
  const now = performance.now();
  if (!force && now - spState.last < 3000) return;
  spState.last = now;
  const f = flowMapSVG(snapshot.loads || [], "spScaleBar");
  spState.used = f.used;
  const flowBtn = $("exportFlowBtn");
  if (flowBtn) flowBtn.setAttribute("aria-disabled", String(!f.maxLoad));
  host.innerHTML = cardHead({
    no: "SPATIAL / 01", title: "Lane flow",
    note: "Every lane the walkers used, stroked by cumulative load; thicker means more walkers.",
    source: "Mesa simulation output", unit: "walkers per lane",
  }) +
    `<div class="spMapWrap">${f.svg}</div>` +
    graduatedLegend(f.maxLoad) +
    (!f.maxLoad ? `<p class="cardNote" data-empty>No walks yet - the flow map fills as walkers move.</p>` : "") +
    `<p class="spFoot"><span>OpenStreetMap contributors, ODbL · EPSG:32645</span>` +
    `<span>${f.used} lanes used${f.maxLoad ? ` · peak ${f.maxLoad}` : ""}</span></p>`;
}
function decodeSnapshot(snap){
  // Wire format v2: agents are [id, x, y, profileIndex, status] rows and
  // `profiles` lists the labels once. Rebuild the objects the renderer uses.
  if (!snap || !Array.isArray(snap.agents) || !snap.agents.length) return snap;
  if (!Array.isArray(snap.agents[0])) return snap;
  const labels = snap.profiles || [];
  snap.agents = snap.agents.map(r => ({
    id: r[0], x: r[1], y: r[2], profile: labels[r[3]], status: r[4], nextIdx: r[5] ?? -1,
  }));
  return snap;
}
function updateLegendFoot(){
  const foot = $("legendFoot");
  if (!foot || !lastStats) return;
  const s = lastStats;
  if (isolateProfile) {
    const sel = (s.profiles || {})[isolateProfile] || {};
    const nm = personaByLabel.get(isolateProfile)?.name || isolateProfile;
    foot.innerHTML = `${esc(nm)} · on unlit <b>${(Number(sel.share_unlit || 0) * 100).toFixed(1)}%</b> · ` +
      `arrived <b>${sel.arrived || 0}</b>`;
  } else {
    foot.innerHTML = `on unlit <b>${(Number(s.share_unlit || 0) * 100).toFixed(1)}%</b> · ` +
      `reroutes <b>${s.reroutes || 0}</b>`;
  }
}
// Character traits panel: clicking a legend row (or a walker in the scene
// via its tooltip identity) opens the abilities/traits of that agent group,
// computed from the same weights the server declares as priors.
function traitLines(w){
  if (!w) return [];
  const crowd = w.w_crowding > 0.03
    ? `prefers emptier lanes (+${w.w_crowding})`
    : w.w_crowding < -0.03
      ? `seeks company (-${Math.abs(w.w_crowding)})`
      : "neutral";
  return [
    ["Night lighting", w.w_unlit >= 0.05
      ? `walks ~${Math.round(w.w_unlit * 100)}% further to stay lit`
      : "largely indifferent to light"],
    ["Crowds", crowd],
    ["Stairs", `+${Math.round(w.step_penalty_m || 0)} perceived m per stepped segment`],
    ["Climbs", `10% climb costs ×${(1 + (w.w_uphill || 0)).toFixed(1)} length` +
      (w.w_downhill ? `, descents ×${(1 + w.w_downhill).toFixed(1)}` : "")],
    ["Speed", `${Math.round(w.speed_m_per_min || 72)} m/min`],
  ];
}
function showAgentPanel(label){
  const panel = $("agentPanel"), body = $("agentPanelBody");
  const persona = personaByLabel.get(label);
  if (!panel || !body || !persona) return;
  closeMenus();
  closeCamPresets();
  $("agentPanelTitle").textContent = persona.name;
  const traits = traitLines(persona.weights)
    .map(([k, v]) => `<div class="trait"><span>${k}</span><b>${v}</b></div>`).join("");
  body.innerHTML =
    `<p class="agentArch">${esc(persona.archetype)}</p>` +
    `<p>${esc(persona.line || "")}</p>` + traits +
    `<p class="agentWatch">Watch: ${esc(persona.watch || "")}</p>`;
  panel.hidden = false;
  document.querySelectorAll("#legend .agent")
    .forEach(row => row.setAttribute("aria-expanded", String(row.dataset.profile === label)));
  const close = $("agentPanelClose");
  if (close && !close.dataset.bound) {
    close.dataset.bound = "1";
    close.addEventListener("click", hideAgentPanel);
  }
}
function hideAgentPanel(){
  const panel = $("agentPanel");
  if (panel) panel.hidden = true;
  document.querySelectorAll("#legend .agent")
    .forEach(row => row.setAttribute("aria-expanded", "false"));
  // Closing the traits panel exits the showcase entirely.
  if (isolateProfile) setIsolateProfile(null);
}
function refreshModeButtons(){
  const sc = snapshot?.scenario || "";
  // The server's night flag follows the clock (the dusk case switches at
  // 18:00), so the Day/Night pills do too.
  const isNight = snapshot?.night ?? sc.startsWith("night");
  for (const [id, on] of [["dayBtn", !isNight], ["nightBtn", isNight]]) {
    const b = $(id);
    if (!b) continue;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  }
}
// Isolate view (formerly the Female-only ♀ toggle, now per agent from the
// left panel): only `label`'s walkers keep full colour, only its routes
// draw, and the lane overlay paints where it walks. null = everyone.
function setIsolateProfile(label){
  isolateProfile = label;
  const profileSel = $("ctrlProfile");
  if (profileSel) profileSel.value = label || "";
  flatDirty = true;
  document.querySelectorAll("#legend .agent").forEach(row => {
    const on = !!label && row.dataset.profile === label;
    row.classList.toggle("active", on);
    row.setAttribute("aria-pressed", String(on));
  });
  rebuildRoutes();
  rebuildLaneOverlay();
  renderRouteChoices(true);  // the Charts cards dim the other profiles
  updateLegendFoot();
  markDirty();
}
// Left-panel agent click: open traits and toggle that agent's isolate
// view (clicking the same agent again clears isolation, panel stays).
function activateAgentRow(label){
  showAgentPanel(label);
  setIsolateProfile(isolateProfile === label ? null : label);
}
let lastScenario = "";
function refreshNightVisual(){
  const sc = snapshot?.scenario || "";
  const night = snapshot?.night ?? sc.startsWith("night");
  const signature = sc + (night ? "|night" : "|day");
  if (signature === lastScenario) return;
  lastScenario = signature;
  const litAll = sc === "night_lighted" || sc === "night_spine_lighted";
  if (scene && scene.background) {
    scene.background.setHex(night ? 0x1e2735 : 0xe7e5df);
    if (scene.fog) scene.fog.color.setHex(night ? 0x1e2735 : 0xe7e5df);
  }
  if (hemiLight) {
    hemiLight.intensity = night ? 0.38 : 0.72;
    hemiLight.color.setHex(night ? 0x8fa3c7 : 0xffffff);
    hemiLight.groundColor.setHex(night ? 0x2a3342 : 0xcdc9c0);
  }
  if (sunLight) {
    sunLight.intensity = night ? 0.3 : 1.18;
    sunLight.color.setHex(night ? 0xa8bedd : 0xfffdf7);
  }
  if (lampsSpine) lampsSpine.visible = night && !litAll;
  if (lampsAll) lampsAll.visible = night && litAll;
  // The grade can now change mid-run (the dusk case), and render-on-demand
  // only redraws when something says the scene changed.
  markDirty();
}
function applySnapshot(snap, {freshRun = false} = {}){
  lastRawSnapshot = snap;
  saveOfflineState();
  snap = decodeSnapshot(snap);
  if (snap.restored) showRestoredNote();
  const prevMinute = snapshot ? snapshot.minute : -1;
  snapshot = snap;
  agentList = snap.agents;
  lastSnapshotAt = performance.now();
  flatDirty = true;
  targets = new Map(snap.agents.map(a => [a.id, a]));
  reanchorPaths();
  if (freshRun || snap.minute < prevMinute) {
    displayed = new Map(snap.agents.map(a => [a.id, {x: a.x, y: a.y}]));
    pathState.clear();
    pathCache.clear();
    gait.clear();
    profileSeries = {};
    anState.data = null;  // a new run must not export the previous run's tables
    anState.last = 0;
    clearHomeTints();  // a new run starts with no houses marked
    clearAnalysisViews();  // nor with the previous run's analysis cards
  }
  syncHomeTints();
  const activeCaseNow = meta.cases.find(c => c.scenario === snap.scenario && c.trips === snap.trips);
  if (activeCaseNow && (!activeCase || activeCase.key !== activeCaseNow.key)) setCaseUI(activeCaseNow, false);

  const s = snap.stats;
  lastStats = s;
  $("clock").textContent = fmtMinute(snap.minute);
  $("stWalk").textContent = s.active;
  $("stArrived").textContent = s.arrived;
  $("stStranded").textContent = s.stranded;
  $("stMean").innerHTML = s.mean_travel_min == null ? "–" : `${Number(s.mean_travel_min).toFixed(1)}<small> min</small>`;
  // Results block in the panel mirrors the chip; stranded only when it exists.
  const meanHtml = s.mean_travel_min == null ? "–" : `${Number(s.mean_travel_min).toFixed(1)}<small> min</small>`;
  if ($("resWalk")) $("resWalk").textContent = s.active;
  if ($("resArrived")) $("resArrived").textContent = s.arrived;
  if ($("resMean")) $("resMean").innerHTML = meanHtml;
  if ($("resStranded")) $("resStranded").textContent = s.stranded;
  const stranded = (s.stranded || 0) > 0;
  if ($("resStrandedBox")) $("resStrandedBox").hidden = !stranded;
  if ($("statStranded")) $("statStranded").hidden = !stranded;
  // Charts view headline row (same numbers, the full-size reading).
  if ($("chMinute")) $("chMinute").textContent = fmtMinute(snap.minute);
  if ($("chWalking")) $("chWalking").textContent = s.active;
  if ($("chArrived")) $("chArrived").textContent = s.arrived;
  if ($("chMean")) $("chMean").innerHTML = meanHtml;
  if ($("chStranded")) $("chStranded").textContent = s.stranded;
  if ($("chStrandedBox")) $("chStrandedBox").hidden = !stranded;

  const ps = snap.stats.profiles || {};
  for (const label of Object.keys(ps)) {
    const arr = (profileSeries[label] ||= []);
    arr.push(ps[label].active || 0);
    if (arr.length > 600) arr.shift();
  }
  document.querySelectorAll("#legend .agent").forEach(li => {
    const p = ps[li.dataset.profile] || {};
    const now = p.active || 0, arrived = p.arrived || 0;
    const mean = p.mean_travel_min;
    li.querySelector(".n").textContent = now;
    li.querySelector(".ar").textContent = arrived;
    li.querySelector(".av").textContent = mean == null ? "–" : Number(mean).toFixed(1);
    li.setAttribute("aria-label",
      `${li.dataset.name}: ${now} walking now, ${arrived} arrived` +
      (mean == null ? "" : `, average ${Number(mean).toFixed(1)} minutes`));
  });
  safe("legend", updateLegendFoot);
  safe("controls", refreshModeButtons);
  safe("analysis header", updateAnalysisHeader);
  safe("lighting", refreshNightVisual);
  safe("heat chart", renderHeat);
  safe("profile charts", renderProfileCharts);
  // A pinned lane tooltip tracks the run: its per-character counts grow
  // live (a hovered lane refreshes too, so the numbers never go stale).
  if (pinnedEdgeIdx >= 0 && tooltipPinned) {
    tooltip.innerHTML = edgeTooltipHTML(pinnedEdgeIdx, {action: viewMode === "3d"});
  } else if (flat.hover >= 0 && flat.sel < 0 && tooltip.style.display !== "none") {
    tooltip.innerHTML = edgeTooltipHTML(flat.hover);
  }
  if (document.body.classList.contains("chartsView")) {
    safe("route choices", renderRouteChoices);
    safe("spatial flow", renderSpatialFlow);
    safe("analysis", renderAnalysis);
    safe("agent panel", () => { if (profileView) renderAgentPanel(profileView); });
  }
  const badge = $("labBadge");
  if (badge) badge.hidden = !(snap.params && snap.params.overridden);
  if (lab.open && snap.params) {
    // Re-render the share fields only when the server's distribution really
    // changed (a case switch), so values being typed are never clobbered by
    // the next snapshot of the same run.
    const key = JSON.stringify(snap.params.shares || {});
    if (key !== lab.shareKeys) {
      lab.shareKeys = key;
      labRenderShares(snap.params.shares || {});
    }
  }

  // End of a run: stop once and show the results card. The case used to
  // auto-restart after 3 s ("Restarting…"), which made the run feel
  // endless; replay is now an explicit choice.
  const banner = $("banner");
  if (s.active === 0 && s.total > 0 && !offlineMode) {
    if (!runComplete) {
      runComplete = true;
      setPlaying(false);
      setRunState("Done");
      showRunSummary();
    }
  } else {
    if (runComplete) { runComplete = false; paintPlayBtn(); }
    const done = $("runDone");
    if (done && !done.hidden) done.hidden = true;
    if (banner.dataset.cue !== "start") {
      banner.style.display = "none";
      banner.classList.remove("runSummary");
      banner.setAttribute("aria-hidden", "true");
    }
  }

  rebuildClosed();
  rebuildRoutes();
  rebuildLaneOverlay();
}
function setCaseUI(c){
  activeCase = c;
  const brief = $("caseBrief");
  if (brief) brief.textContent = c.brief || "";
  document.querySelectorAll("#caseList .case").forEach(b => {
    const on = b.dataset.key === c.key;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
  const scenarioSel = $("ctrlScenario");
  if (scenarioSel && scenarioSel.value !== c.key) scenarioSel.value = c.key;
  updateAnalysisHeader();
}
async function runCase(c){
  if (offlineMode || resetting) return null;
  resetting = true;
  $("resetBtn").disabled = true; $("stepBtn").disabled = true;
  setPlaying(false);
  flatClearSelection();
  // A case can carry timed events (the earthquake's aftershock closures):
  // they travel with every step and the server applies them at their minute.
  runEvents = (c.events || []).map(e => ({...e}));
  quakeSeen = new Set();
  quakeUntil = 0;
  runComplete = false;
  const startBanner = $("banner");
  if (startBanner) {
    startBanner.style.display = "none";
    startBanner.classList.remove("runSummary");
    startBanner.setAttribute("aria-hidden", "true");
  }
  // Shares belong to one case's population; a weight is per character and
  // travels with you between cases.
  if (lab.active && lab.caseKey && lab.caseKey !== c.key) {
    lab.active = {profiles: lab.active.profiles, shares: null};
  }
  lab.caseKey = c.key;
  setCaseUI(c);
  let snap = null;
  try {
    snap = await applyApi("/api/reset", Object.assign({
      scenario: c.scenario, seed: c.seed, trips: c.trips,
      w_unlit: null,
    }, labIdentity()), {freshRun: true});
    lastApiError = "";
  } catch (e) { reportFailure("case run", e); lastApiError = String((e && e.message) || e); }
  resetting = false;
  $("resetBtn").disabled = false; $("stepBtn").disabled = false;
  setPlaying(true);
  if (snap && startBanner) {
    // Explicit start cue: a short banner naming the case at t+0.
    startBanner.textContent = `Run started · ${c.name || c.key} · t+0`;
    startBanner.dataset.cue = "start";
    startBanner.style.display = "block";
    startBanner.setAttribute("aria-hidden", "false");
    setTimeout(() => {
      delete startBanner.dataset.cue;
      if (!runComplete) {
        startBanner.style.display = "none";
        startBanner.setAttribute("aria-hidden", "true");
      }
    }, 2200);
  }
  return snap;
}
const ICON_PLAY = `<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 1.5v9l8-4.5z"/></svg>`;
const ICON_PAUSE = `<svg viewBox="0 0 12 12" aria-hidden="true"><rect x="2" y="1.5" width="3" height="9" rx=".7"/><rect x="7" y="1.5" width="3" height="9" rx=".7"/></svg>`;
let simSpeed = 1;
//: One playback step = one simulated tick on screen. This interval is also
//: how long a walker's glide between two snapshots lasts, so on-screen motion
//: is paced by the snapshot clock instead of a wall-clock guess.
function stepIntervalMs(){ return Math.max(120, Math.round(800 / simSpeed)); }
try {
  const savedSpeed = parseFloat(localStorage.getItem("kapanSimSpeed"));
  if ([0.25, 0.5, 1, 2, 4].includes(savedSpeed)) simSpeed = savedSpeed;
} catch (e) { /* private mode: default speed */ }
function setSimSpeed(v){
  simSpeed = [0.25, 0.5, 1, 2, 4].includes(v) ? v : 1;
  const sel = $("simSpeedSel");
  if (sel) sel.value = String(simSpeed);
  try { localStorage.setItem("kapanSimSpeed", String(simSpeed)); } catch (e) {}
  if (playing) {
    clearInterval(playTimer);
    playTimer = setInterval(() => { if (!document.hidden) stepOnce(false); }, stepIntervalMs());
  }
}
$("simSpeedSel")?.addEventListener("change", ev => setSimSpeed(parseFloat(ev.target.value)));
setSimSpeed(simSpeed);
// Run lifecycle: Ready -> Running <-> Paused -> Done. One flag drives the
// header pill, the LED and the results card so the start and end of a run
// are always visible.
let runComplete = false;
function setRunState(label){
  const el = $("runState");
  if (el) { el.textContent = label; el.dataset.state = label.toLowerCase(); }
  const led = $("runLed");
  if (led) {
    led.style.background = label === "Running" ? "" :
      label === "Done" ? "var(--ui-accent)" : "var(--line-2)";
  }
}
function showRunSummary(){
  const s = (snapshot && snapshot.stats) || {};
  const total = s.total || 0, arrived = s.arrived || 0, stranded = s.stranded || 0;
  const mean = s.mean_travel_min;
  const minute = snapshot ? snapshot.minute : 0;
  const short = (v) => v == null ? "–" : Number(v).toFixed(1);
  // Desktops keep the map clear: the summary is a bold strip in the dock's
  // middle, between the controls and the Simulation | Analysis switch.
  const strip = $("runDone");
  if (strip && !isPhoneLayout()) {
    strip.innerHTML =
      `<span class="rdTag">Run complete</span>` +
      `<span class="rdStat"><b>${short(mean)}</b> min mean walk</span>` +
      `<span class="rdStat"><b>${arrived}/${total}</b> arrived</span>` +
      (stranded ? `<span class="rdStat"><b>${stranded}</b> stranded</span>` : "") +
      `<span class="rdStat"><b>t+${minute}</b></span>` +
      `<button type="button" id="rdReplay">Replay</button>` +
      `<button type="button" id="rdDownload">Download data</button>`;
    strip.hidden = false;
    $("rdReplay")?.addEventListener("click", () => { if (activeCase) runCase(activeCase); });
    $("rdDownload")?.addEventListener("click", () => exportRun());
    return;
  }
  const banner = $("banner");
  if (!banner) return;
  banner.textContent = "";
  delete banner.dataset.cue;
  banner.classList.add("runSummary");
  banner.setAttribute("aria-hidden", "false");
  const item = (className, content) => {
    const el = document.createElement("span");
    el.className = className;
    el.textContent = content;
    return el;
  };
  banner.append(item("summaryState", "Done"));
  banner.append(item("summaryMinute", `t+${minute}`));
  if (mean != null) {
    const meanItem = item("summaryMean", "");
    const value = document.createElement("b");
    value.textContent = Number(mean).toFixed(1);
    meanItem.append(value, document.createTextNode(" min mean"));
    banner.append(meanItem);
  }
  banner.append(item("summaryArrived", `${arrived}/${total} arrived`));
  if (stranded) banner.append(item("summaryStranded", `${stranded} stranded`));
  const replay = document.createElement("button");
  replay.type = "button";
  replay.className = "summaryReplay";
  replay.textContent = "Replay";
  replay.addEventListener("click", () => { if (activeCase) runCase(activeCase); });
  const dismiss = document.createElement("button");
  dismiss.type = "button";
  dismiss.className = "summaryDismiss";
  dismiss.setAttribute("aria-label", "Dismiss run summary");
  dismiss.textContent = "×";
  dismiss.addEventListener("click", dismissRunSummary);
  banner.append(replay, dismiss);
  banner.style.display = "flex";
}
function dismissRunSummary(){
  const banner = $("banner");
  if (!banner || !banner.classList.contains("runSummary")) return;
  banner.style.display = "none";
  banner.setAttribute("aria-hidden", "true");
}
let summarySwipeStart = null;
const summaryBanner = $("banner");
summaryBanner?.addEventListener("pointerdown", ev => {
  if (!summaryBanner.classList.contains("runSummary") || ev.pointerType !== "touch" ||
      ev.target.closest("button")) return;
  summarySwipeStart = {id: ev.pointerId, x: ev.clientX, y: ev.clientY};
});
window.addEventListener("pointerup", ev => {
  const start = summarySwipeStart;
  summarySwipeStart = null;
  if (!start || ev.pointerId !== start.id) return;
  const dx = ev.clientX - start.x, dy = ev.clientY - start.y;
  if (Math.abs(dx) >= 56 && Math.abs(dx) > Math.abs(dy) * 1.25) dismissRunSummary();
});
window.addEventListener("pointercancel", () => { summarySwipeStart = null; });
const ICON_REPLAY = '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M6 2.1a3.9 3.9 0 1 1-3.7 2.7" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path d="M2 1.1v3.6h3.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
// A finished run turns Play into Replay: one tap restarts the case, which is
// the reset people actually reach for at the end.
function paintPlayBtn(){
  const btn = $("playBtn");
  if (!btn) return;
  const replay = runComplete && !offlineMode;
  btn.innerHTML = replay ? ICON_REPLAY : (playing ? ICON_PAUSE : ICON_PLAY);
  btn.setAttribute("aria-label", replay ? "Replay this case" : (playing ? "Pause" : "Play"));
  btn.classList.toggle("replay", replay);
}
function setPlaying(on){
  if (offlineMode) on = false;  // the model runs on the server; offline is read-only
  playing = on;
  paintPlayBtn();
  clearInterval(playTimer);
  if (on) {
    setRunState("Running");
    playTimer = setInterval(() => { if (!document.hidden) stepOnce(false); }, stepIntervalMs());
  } else {
    setRunState(runComplete ? "Done"
      : (snapshot && snapshot.minute > 0 ? "Paused" : "Ready"));
  }
  updateAnalysisHeader();
}
function stateParams(extra = {}){
  if (!snapshot) return extra;
  return Object.assign({
    scenario: snapshot.scenario, seed: snapshot.seed, trips: snapshot.trips,
    w_unlit: null, minute: snapshot.minute, events: runEvents,
  }, labIdentity(), extra);
}
async function stepOnce(fromButton){
  if (offlineMode || stepping || resetting) return;
  stepping = true; $("stepBtn").disabled = true;
  try {
    await applyApi("/api/step", stateParams({
      ticks: 1,
      routes: $("showRoutes").checked ? 120 : 0,
    }));
  } catch (e) { reportFailure("step", e); }
  stepping = false; $("stepBtn").disabled = false;
}
$("playBtn").addEventListener("click", () => {
  if (runComplete && activeCase) { runCase(activeCase); return; }
  setPlaying(!playing);
});
$("stepBtn").addEventListener("click", () => stepOnce(true));
$("resetBtn").addEventListener("click", () => activeCase && runCase(activeCase));
let exporting = false;
async function exportRun(){
  if (!snapshot || exporting) return;
  exporting = true;
  const btn = $("exportBtn");
  btn.disabled = true;
  try {
    const res = await fetch(API_BASE + "/api/export", {
      method: "POST",
      headers: Object.assign({"Content-Type": "application/json"},
        SESSION_ID ? {"X-Kapan-Session": SESSION_ID} : {}),
      body: JSON.stringify(stateParams({})),
    });
    if (!res.ok) throw new Error(await res.text());
    const blob = await res.blob();
    // Same name the server gives the download (Content-Disposition).
    const labSuffix = snapshot.params && snapshot.params.overridden ? "-lab" : "";
    const name = `kapan-${snapshot.scenario}-seed${snapshot.seed}-t${Math.round(snapshot.minute)}${labSuffix}.zip`;
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (e) { reportFailure("export", e); }
  exporting = false;
  btn.disabled = false;
}
$("exportBtn").addEventListener("click", exportRun);

// Figure export for the thesis: the current 3D view composited onto an
// A4 landscape canvas (3508x2480 px at 300 dpi) with scale bar, north
// arrow, scenario/seed/minute, terrain source note and the demonstration
// disclaimer baked into a caption strip. The CSV/ZIP export above is
// unchanged.
function exportFigure(){
  if (!renderer || !snapshot || !meta) return;
  renderer.render(scene, camera);
  const src = renderer.domElement;
  const W = 3508, H = 2480, barH = 320;
  const canvas = document.createElement("canvas");
  canvas.width = W; canvas.height = H;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#f5f4ef";
  ctx.fillRect(0, 0, W, H);
  const targetW = W, targetH = H - barH;
  const scaleCover = Math.max(targetW / src.width, targetH / src.height);
  const drawW = src.width * scaleCover, drawH = src.height * scaleCover;
  ctx.drawImage(src, (targetW - drawW) / 2, (targetH - drawH) / 2, drawW, drawH);
  // North arrow (angle tracks the camera, as on screen).
  ctx.save();
  ctx.translate(W - 150, 150);
  ctx.rotate(northCache);
  ctx.fillStyle = "#171613";
  ctx.beginPath();
  ctx.moveTo(0, -52); ctx.lineTo(26, 34); ctx.lineTo(0, 12); ctx.lineTo(-26, 34);
  ctx.closePath(); ctx.fill();
  ctx.restore();
  ctx.fillStyle = "#171613";
  ctx.font = "600 44px sans-serif";
  ctx.textAlign = "center";
  ctx.fillText("N", W - 150, 250);
  // Scale bar, recomputed for the exported magnification.
  const labelEl = $("scaleBarLabel"), lineEl = $("scaleBarLine");
  if (labelEl && lineEl) {
    const screenPx = Math.max(1, parseFloat(lineEl.style.width) || 0);
    const figPx = Math.round(screenPx * (drawW / src.width));
    const x0 = W - 140 - figPx, y0 = H - barH - 70;
    ctx.strokeStyle = "#171613";
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(x0, y0); ctx.lineTo(x0 + figPx, y0);
    ctx.moveTo(x0, y0 - 16); ctx.lineTo(x0, y0 + 16);
    ctx.moveTo(x0 + figPx, y0 - 16); ctx.lineTo(x0 + figPx, y0 + 16);
    ctx.stroke();
    ctx.font = "600 40px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(labelEl.textContent, x0 + figPx / 2, y0 - 28);
  }
  // Caption strip.
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, H - barH, W, barH);
  ctx.strokeStyle = "#e9e6df";
  ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(0, H - barH); ctx.lineTo(W, H - barH); ctx.stroke();
  ctx.fillStyle = "#171613";
  ctx.textAlign = "left";
  ctx.font = "700 52px sans-serif";
  const labSuffix = snapshot.params && snapshot.params.overridden ? " (modified priors — parameter lab)" : "";
  ctx.fillText(
    `Kapan Agents Based Modelling Simulation · ${snapshot.scenario} · seed ${snapshot.seed} · t + ${Math.round(snapshot.minute)} min${labSuffix}`,
    70, H - barH + 95);
  ctx.font = "44px sans-serif";
  const terrain = meta.terrain || {};
  ctx.fillText(
    `Relief: ${terrain.relief_note || "no elevation data"} · ${new Date().toISOString().slice(0, 10)}`,
    70, H - barH + 180);
  ctx.font = "600 44px sans-serif";
  ctx.fillText(
    "Demonstration model: expert priors, not measured behaviour.",
    70, H - barH + 260);
  canvas.toBlob(blob => {
    if (!blob) return;
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `kapan-${snapshot.scenario}-seed${snapshot.seed}-t${Math.round(snapshot.minute)}-figure.png`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }, "image/png");
}
function initFigureHelpButtons(){
  const exportBtn = $("exportBtn");
  if (!exportBtn) return;
  const figBtn = document.createElement("button");
  figBtn.type = "button";
  figBtn.id = "figureBtn";
  figBtn.title = "Save figure (PNG, A4 300 dpi with caption)";
  figBtn.setAttribute("aria-label", "Save figure as PNG");
  figBtn.textContent = "Figure";
  figBtn.addEventListener("click", exportFigure);
  exportBtn.after(figBtn);

  const helpBtn = document.createElement("button");
  helpBtn.type = "button";
  helpBtn.id = "helpBtn";
  helpBtn.title = "Keyboard shortcuts";
  helpBtn.setAttribute("aria-label", "Show keyboard shortcuts");
  helpBtn.setAttribute("aria-expanded", "false");
  helpBtn.textContent = "?";
  exportBtn.after(helpBtn);

  const agentsBtn = document.createElement("button");
  agentsBtn.type = "button";
  agentsBtn.id = "agentsBtn";
  agentsBtn.title = "Character behaviours — tweak each agent";
  agentsBtn.setAttribute("aria-label", "Open character behaviour tweaks");
  agentsBtn.setAttribute("aria-haspopup", "dialog");
  agentsBtn.setAttribute("aria-expanded", "false");
  agentsBtn.textContent = "Agents";
  agentsBtn.addEventListener("click", openAgentMenu);
  helpBtn.after(agentsBtn);
  const backdrop = $("agentMenuBackdrop");
  if (backdrop) {
    backdrop.addEventListener("click", ev => { if (ev.target === backdrop) hideAgentMenu(); });
  }
  $("agentMenuClose")?.addEventListener("click", hideAgentMenu);
  $("agentMenuApply")?.addEventListener("click", applyAgentMenu);
  $("agentMenuReset")?.addEventListener("click", resetAgentMenu);

  const panel = document.createElement("div");
  panel.id = "helpPanel";
  panel.hidden = true;
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-label", "Keyboard shortcuts");
  panel.style.cssText = "position:absolute;right:12px;top:64px;z-index:20;width:min(320px,86%);" +
    "background:var(--glass);border:1px solid var(--glass-line);border-radius:10px;" +
    "padding:12px 14px;font-size:12px;line-height:1.55;color:var(--ink);box-shadow:var(--shadow-md)";
  panel.innerHTML = "<b>Keyboard</b><br>" +
    "Arrows / WASD — orbit (Shift: look) · Q/E — tilt · +/− — zoom<br>" +
    "1/2/3 — camera presets · R — reset view<br>" +
    "Space/P — play or pause · [ ] — speed · 0 — 1× speed<br>" +
    "L — parameter lab · Esc — close panel/tooltip<br>" +
    "<b>Touch</b><br>" +
    "Drag to orbit · pinch to zoom · two fingers to pan · tap a person or lane · double-tap resets<br>" +
    "<b>Map</b><br>" +
    "Bottom-left: camera views and tilt. Right: compass, scale, satellite inset (click it for the side-by-side view). Click a lane to close/reopen it. The full guide is under Documentation → Simulation guide.";
  wrap.appendChild(panel);
  helpBtn.addEventListener("click", () => {
    closePopovers("help");
    panel.hidden = !panel.hidden;
    helpBtn.setAttribute("aria-expanded", String(!panel.hidden));
  });
  helpBtn._panel = panel;
  // The button set changed (Agents/? were just created): re-run the phone
  // layout so they land in their phone places too.
  layoutPhoneBar();
}
// ---------------------------------------------------------------------------
// Character behaviour menu (large pop-up): character list on the left,
// sliders for the selected agent on the right. Edits feed the same lab
// override machinery as the hidden panel (Apply restarts the case and
// badges the run as modified priors); nothing is sent until Apply.
// ---------------------------------------------------------------------------
const AGENT_SLIDERS = [
  // [field, title, hint, min, max, step, format, group]
  ["w_unlit", "Night lighting", "detour to stay lit", 0, 3, 0.05,
    v => `~${Math.round(v * 100)}% further`, "day"],
  ["w_crowding", "Crowd preference", "positive = avoids, negative = seeks company", -1, 1, 0.05,
    v => v > 0.03 ? `avoids (+${v})` : v < -0.03 ? `seeks (${v})` : "neutral", "day"],
  ["w_surveillance", "Surveillance", "eyes on the street they seek", 0, 2, 0.05,
    v => v ? `discounts busy lanes ${v.toFixed(2)}` : "none", "day"],
  ["w_width", "Width", "extra cost on narrow lanes", 0, 3, 0.05,
    v => v ? `+${Math.round(v * 50)}% on a 1.5 m lane` : "none", "day"],
  ["w_visibility", "Visibility concern", "avoids being conspicuous", 0, 2, 0.05,
    v => v.toFixed(2), "day"],
  ["route_knowledge", "Route knowledge", "visitor 0 - resident 1", 0, 1, 0.05,
    v => v.toFixed(2), "day"],
  ["route_error_sigma", "Route variability", "habit vs optimisation", 0, 1, 0.05,
    v => v.toFixed(2), "day"],
  ["w_fatigue", "Fatigue", "slows with distance walked", 0, 3, 0.05,
    v => v.toFixed(2), "day"],
  ["accompanied", "Accompanied", "routes with an escort", 0, 1, 1,
    v => v ? "with adult" : "alone", "day"],
  ["w_uphill", "Climbs", "10% climb costs ×(1+value)", 0, 3, 0.05,
    v => `×${(1 + v).toFixed(2)} length`, "day"],
  ["w_downhill", "Descents", "10% descent costs ×(1+value)", 0, 3, 0.05,
    v => `×${(1 + v).toFixed(1)} length`, "day"],
  ["step_penalty_m", "Stairs", "perceived metres per stepped segment", 0, 400, 5,
    v => `+${Math.round(v)} m`, "day"],
  ["speed_m_per_min", "Speed", "walking pace", 30, 100, 1,
    v => `${Math.round(v)} m/min`, "day"],
  ["blockage_tolerance", "Blockage tolerance", "will enter a closed lane", 0, 1, 0.05,
    v => `${Math.round(v * 100)}%`, "quake"],
  ["reroute_speed", "Re-planning speed", "reaction at a blocked junction", 0, 1, 0.05,
    v => `${Math.round(v * 100)}%`, "quake"],
  ["panic_crowd", "Panic crowding", "positive = avoids, negative = seeks", -1, 1, 0.05,
    v => v > 0.03 ? `avoids (+${v})` : v < -0.03 ? `seeks (${v})` : "neutral", "quake"],
];
let agentMenuGroup = "day";
function setAgentMenuGroup(group){
  agentMenuGroup = group === "quake" ? "quake" : "day";
  for (const [id, key] of [["agentTabDay", "day"], ["agentTabQuake", "quake"]]) {
    const b = $(id);
    if (!b) continue;
    b.setAttribute("aria-selected", String(key === agentMenuGroup));
    b.classList.toggle("active", key === agentMenuGroup);
  }
  renderAgentSliders();
}
$("agentTabDay")?.addEventListener("click", () => setAgentMenuGroup("day"));
$("agentTabQuake")?.addEventListener("click", () => setAgentMenuGroup("quake"));
let agentMenuSelected = null;
let agentMenuPending = {};
let agentMenuReturnFocus = null;
function agentCurrentValue(label, field){
  const pending = agentMenuPending[label];
  if (pending && pending[field] != null) return pending[field];
  const eff = snapshot?.params?.profiles?.[label];
  if (eff && eff[field] != null) return Number(eff[field]);
  const prior = lab.priors?.[label];
  if (prior && prior[field] != null) return Number(prior[field]);
  const w = personaByLabel.get(label)?.weights?.[field];
  if (w != null) return Number(w);
  return field === "speed_m_per_min" ? 72 : 0;
}
function renderAgentMenuList(){
  const host = $("agentMenuList");
  if (!host) return;
  host.innerHTML = "";
  for (const p of (lab.personas.length ? lab.personas : personas)) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "agentMenuItem";
    b.dataset.profile = p.label;
    b.setAttribute("role", "option");
    b.setAttribute("aria-selected", String(p.label === agentMenuSelected));
    b.innerHTML = `<span class="dot" style="background:${p.tone}"></span>` +
      `<span class="amiText"><b>${esc(p.name)}</b><span>${esc(p.archetype || "")}</span></span>`;
    b.addEventListener("click", () => selectAgent(p.label));
    host.appendChild(b);
  }
}
function renderAgentSliders(){
  const host = $("agentMenuSliders");
  const label = agentMenuSelected;
  if (!host || !label) return;
  const persona = personaByLabel.get(label);
  $("agentMenuName").textContent = persona ? persona.name : label;
  // The sexual-minority archetype rests on one author prior with no
  // published estimate: the badge keeps it from reading as equally
  // confident as the other five (the thesis flags the same limitation).
  $("agentMenuArch").innerHTML = (persona ? esc(persona.archetype) : "") +
    (label === "P5_sexual_minority"
      ? ` <span class="uncertainBadge" title="No published estimate exists for this group: one author prior, not a measured value.">wide uncertainty</span>`
      : "");
  host.innerHTML = "";
  for (const [field, title, hint, min, max, step, fmt, group] of AGENT_SLIDERS) {
    if ((group || "day") !== agentMenuGroup) continue;
    const row = document.createElement("div");
    row.className = "sliderRow";
    const head = document.createElement("div");
    head.className = "sliderHead";
    const value = agentCurrentValue(label, field);
    head.innerHTML = `<label for="ag-${field}">${title} <span class="sliderHint">${hint}</span></label><b>${fmt(value)}</b>`;
    const input = document.createElement("input");
    input.type = "range";
    input.id = `ag-${field}`;
    input.min = String(min); input.max = String(max); input.step = String(step);
    input.value = String(value);
    input.disabled = !lab.enabled;
    input.setAttribute("aria-label", `${persona ? persona.name : label}, ${title}`);
    input.addEventListener("input", () => {
      const v = Number(input.value);
      (agentMenuPending[label] ||= {})[field] = v;
      head.querySelector("b").textContent = fmt(v);
    });
    row.append(head, input);
    host.appendChild(row);
  }
}
function selectAgent(label){
  agentMenuSelected = label;
  document.querySelectorAll("#agentMenuList .agentMenuItem")
    .forEach(b => b.setAttribute("aria-selected", String(b.dataset.profile === label)));
  renderAgentSliders();
}
function openAgentMenu(){
  const backdrop = $("agentMenuBackdrop");
  if (!backdrop) return;
  closePopovers();  // a dialog owns the screen: nothing floats behind it
  agentMenuReturnFocus = document.activeElement;
  agentMenuPending = {};
  if (!agentMenuSelected) {
    const first = lab.personas[0] || personas[0];
    agentMenuSelected = first ? first.label : null;
  }
  renderAgentMenuList();
  if (agentMenuSelected) selectAgent(agentMenuSelected);
  $("agentMenuErr").textContent = lab.enabled
    ? ""
    : "The behaviour lab is disabled on this host — sliders show the priors read-only.";
  backdrop.hidden = false;
  $("agentsBtn")?.setAttribute("aria-expanded", "true");
  $("agentMenuClose")?.focus({preventScroll: true});
}
function hideAgentMenu(){
  const backdrop = $("agentMenuBackdrop");
  if (backdrop) backdrop.hidden = true;
  $("agentsBtn")?.setAttribute("aria-expanded", "false");
  if (agentMenuReturnFocus) agentMenuReturnFocus.focus?.({preventScroll: true});
}
async function applyAgentMenu(){
  const err = $("agentMenuErr");
  if (!lab.enabled || !activeCase) {
    if (err) err.textContent = "The behaviour lab is disabled on this host.";
    return;
  }
  const profiles = {};
  for (const [label, fields] of Object.entries(agentMenuPending)) {
    const prior = lab.priors[label] || {};
    const diff = {};
    for (const [field, v] of Object.entries(fields)) {
      if (prior[field] == null || Math.abs(v - prior[field]) > 1e-9) diff[field] = v;
    }
    if (Object.keys(diff).length) profiles[label] = diff;
  }
  const shares = lab.active?.shares || null;
  const next = {profiles, shares};
  const problem = labProblem(next);
  if (problem) { if (err) err.textContent = problem; return; }
  const previous = lab.active;
  lab.active = (Object.keys(profiles).length || shares) ? next : null;
  if (err) err.textContent = "";
  const snap = await runCase(activeCase);
  if (snap) {
    agentMenuPending = {};
    labSyncFromServer();
    renderAgentMenuList();
    if (agentMenuSelected) renderAgentSliders();
  } else {
    lab.active = previous;
    if (err) err.textContent = lastApiError || "The server rejected those values.";
  }
}
async function resetAgentMenu(){
  agentMenuPending = {};
  lab.active = null;
  const err = $("agentMenuErr");
  if (err) err.textContent = "";
  await labRevert();
  renderAgentMenuList();
  if (agentMenuSelected) renderAgentSliders();
}
initFigureHelpButtons();

// ---------------------------------------------------------------------------
// Hidden parameter lab. Available only when the server enables it; revealed by
// #lab in the URL or the L key. Overrides are session-only and are sent with
// every reset/step/export so a stateless host rebuilds the same run. The
// server echoes the effective values in snapshot.params, and labels the run.
// ---------------------------------------------------------------------------
const lab = {
  enabled: false, open: false, active: null, caseKey: null,
  personas: [], shareKeys: "", limits: {}, priors: {},
};
const LAB_FIELDS = [
  ["w_unlit", "unlit", "0.05"],
  ["w_crowding", "crowd", "0.05"],
  ["w_uphill", "uphill", "0.05"],
  ["w_downhill", "downhill", "0.05"],
  ["step_penalty_m", "steps", "1"],
  ["speed_m_per_min", "speed", "1"],
];
function labIdentity(){
  return lab.active
    ? {profiles: lab.active.profiles, shares: lab.active.shares}
    : {profiles: null, shares: null};
}
function labToggle(){ if (lab.enabled) labSetOpen(!lab.open); }
function labSetOpen(on){
  lab.open = !!on && lab.enabled;
  $("labPanel").hidden = !lab.open;
  // Keep the URL honest: #lab shows the panel, so hiding it clears the hash
  // without adding a history entry (Back should not reopen it).
  if (!lab.open && location.hash === "#lab") {
    history.replaceState(null, "", location.pathname + location.search);
  }
  if (lab.open) labSyncFromServer();
}
function labSyncFromServer(){
  if (!snapshot || !snapshot.params) return;
  const rows = snapshot.params.profiles || {};
  document.querySelectorAll("#labRows input").forEach(input => {
    const row = rows[input.dataset.profile];
    if (row && row[input.dataset.field] != null) {
      input.value = String(Number(row[input.dataset.field]));
    }
  });
  lab.shareKeys = JSON.stringify(snapshot.params.shares || {});
  labRenderShares(snapshot.params.shares || {});
}
function labRenderRows(){
  const host = $("labRows");
  host.innerHTML = "";
  for (const persona of lab.personas) {
    const row = document.createElement("div");
    row.className = "labRow";
    const name = document.createElement("div");
    name.className = "labName";
    name.title = `${persona.name} — ${persona.archetype}`;
    name.innerHTML = `<i style="background:${persona.tone}"></i><span>${esc(persona.name)}</span>`;
    const fields = document.createElement("div");
    fields.className = "labFields";
    for (const [field, short, step] of LAB_FIELDS) {
      const cell = document.createElement("label");
      cell.className = "labField";
      const input = document.createElement("input");
      input.type = "number";
      input.setAttribute("inputmode", "decimal");
      input.step = step;
      const bounds = lab.limits[field] || [0, null];
      input.min = String(bounds[0]);
      if (bounds[1] != null) input.max = String(bounds[1]);
      input.dataset.profile = persona.label;
      input.dataset.field = field;
      input.setAttribute("aria-label", `${persona.name}, ${field}`);
      const caption = document.createElement("em");
      caption.textContent = short;
      cell.append(input, caption);
      fields.append(cell);
    }
    row.append(name, fields);
    host.append(row);
  }
}
function labRenderShares(shares){
  const host = $("labShares");
  host.innerHTML = "";
  for (const [label, weight] of Object.entries(shares)) {
    const persona = lab.personas.find(p => p.label === label);
    if (!persona) continue;
    const cell = document.createElement("label");
    cell.className = "labShare";
    const name = document.createElement("span");
    name.textContent = persona.name;
    name.title = persona.name;
    const input = document.createElement("input");
    input.type = "number";
    input.setAttribute("inputmode", "decimal");
    input.min = "0";
    input.step = "1";
    input.value = String(Math.round(Number(weight) * 1000) / 10);
    input.dataset.share = label;
    input.setAttribute("aria-label", `${persona.name}, share of walkers in percent`);
    const pct = document.createElement("span");
    pct.textContent = "%";
    cell.append(name, input, pct);
    host.append(cell);
  }
}
function labRead(){
  // Fields are diffed against the published priors (from /api/lab), not the
  // run on screen: an override survives other edits, and typing a prior value
  // back in removes it. Shares are all-or-nothing and sticky until Priors,
  // because the scenario's own distribution is not shown anywhere.
  const prior = lab.priors || {};
  const effective = (snapshot && snapshot.params) || {profiles: {}, shares: {}};
  const profiles = {};
  document.querySelectorAll("#labRows input").forEach(input => {
    if (input.value.trim() === "") return;
    const value = Number(input.value);
    if (!Number.isFinite(value)) return;
    const key = input.dataset.profile, field = input.dataset.field;
    const base = prior[key] && prior[key][field];
    if (base == null || Math.abs(value - base) > 1e-9) (profiles[key] ||= {})[field] = value;
  });
  const shares = {};
  let changed = false;
  document.querySelectorAll("#labShares input").forEach(input => {
    if (input.value.trim() === "") return;
    const value = Number(input.value);
    if (!Number.isFinite(value)) return;
    shares[input.dataset.share] = value;
    const base = (effective.shares || {})[input.dataset.share];
    // Inputs show one decimal, so compare at that precision.
    if (base == null || Math.abs(value - Math.round(base * 1000) / 10) > 1e-9) changed = true;
  });
  const sticky = !!(lab.active && lab.active.shares);
  return {
    profiles,
    shares: Object.keys(shares).length && (changed || sticky) ? shares : null,
  };
}
function labProblem(active){
  for (const [key, fields] of Object.entries(active.profiles || {})) {
    for (const [field, value] of Object.entries(fields)) {
      const bounds = lab.limits[field];
      if (bounds && (value < bounds[0] || value > bounds[1])) {
        return `${key}.${field}=${value} is outside ${bounds[0]}..${bounds[1]}.`;
      }
    }
  }
  return "";
}
async function labApply(){
  if (!lab.enabled || !activeCase) return;
  const next = labRead();
  const problem = labProblem(next);
  if (problem) { $("labErr").textContent = problem; return; }
  const previous = lab.active;
  lab.active = next;
  $("labErr").textContent = "";
  const snap = await runCase(activeCase);
  if (snap) labSyncFromServer();
  else {
    // Keep the last good identity so a rejected value cannot poison every
    // later step with the same 400.
    lab.active = previous;
    $("labErr").textContent = lastApiError || "The server rejected those values.";
  }
}
async function labRevert(){
  lab.active = null;
  $("labErr").textContent = "";
  const snap = await runCase(activeCase);
  if (snap) labSyncFromServer();
}
async function initLab(){
  try {
    const info = await api("/api/lab");
    if (!info || !info.enabled) return;
    lab.enabled = true;
    lab.limits = info.limits || {};
    lab.priors = info.priors || {};
    lab.personas = (info.profiles || []).map(p => ({
      key: p.key, label: p.label, name: p.name || p.label,
      archetype: p.archetype || "", tone: p.tone || "#888888",
    }));
    labRenderRows();
    $("labApply").addEventListener("click", labApply);
    $("labRevert").addEventListener("click", labRevert);
    const fromHash = () => {
      if (location.hash === "#lab") labSetOpen(true);
      else if (lab.open) labSetOpen(false);
    };
    window.addEventListener("hashchange", fromHash);
    fromHash();
  } catch (e) { console.error(e); }
}
$("showRoutes").addEventListener("change", () => { markDirty(); rebuildRoutes(); if (snapshot && $("showRoutes").checked) stepOnce(false); });
$("dayBtn").addEventListener("click", () => { const c = meta.cases.find(x => x.key === "midday"); if (c) runCase(c); });
$("nightBtn").addEventListener("click", () => { const c = meta.cases.find(x => x.key === "evening"); if (c) runCase(c); });
$("showTrees").addEventListener("change", ev => { if (treesGroup) treesGroup.visible = ev.target.checked && !perfMode; markDirty(); });
$("showFacilities").addEventListener("change", ev => { if (facilitiesGroup) facilitiesGroup.visible = ev.target.checked; markDirty(); });
$("showContours").addEventListener("change", ev => { if (contoursGroup) contoursGroup.visible = ev.target.checked && !perfMode; markDirty(); });
$("showRhino")?.addEventListener("change", async ev => {
  if (ev.target.checked) {
    try { await loadRhinoGeometry(); } catch (e) { /* reported already */ }
    if (rhinoGroup) rhinoGroup.visible = true;
  } else if (rhinoGroup) rhinoGroup.visible = false;
  flatDirty = true;
  markDirty();
});
if ($("showHomeColours")) {
  $("showHomeColours").checked = HOME_COLOUR_ENABLED;
  $("showHomeColours").addEventListener("change", ev => {
    HOME_COLOUR_ENABLED = ev.target.checked;
    try { localStorage.setItem("kapanHomeColour", ev.target.checked ? "1" : "0"); } catch (e) {}
    if (HOME_COLOUR_ENABLED) syncHomeTints();
    else { clearHomeTints(); flatDirty = true; }
  });
}
$("showBuildingUse")?.addEventListener("change", ev => {
  applyBuildingUse(ev.target.checked);
  markDirty();
});
$("buildingUseLegend")?.addEventListener("click", ev => {
  const entry = ev.target.closest("[data-use]");
  if (entry && !entry.disabled) focusBuildingUse(entry.dataset.use);
});
$("buildingUseMapRows")?.addEventListener("click", ev => {
  const entry = ev.target.closest("[data-use]");
  if (entry && !entry.disabled) focusBuildingUse(entry.dataset.use);
});

// ---------------------------------------------------------------------------
// Rhino exchange: geometry sent from Grasshopper, drawn as its own layer.
// The server stores it converted to absolute UTM; the flat cache below
// carries the same lines in viewer-local space.
// ---------------------------------------------------------------------------
let rhinoGroup = null, rhinoLoaded = false, rhinoLoading = null;
const RHINO_COLOUR = "#8e24aa";
function buildRhinoGeometry(fc){
  if (rhinoGroup) scene.remove(rhinoGroup);
  rhinoGroup = new THREE.Group();
  flatRings.rhino = [];
  const pos = [];
  const addLine = (coords, close = false) => {
    if (!coords || coords.length < 2) return;
    const seq = close ? [...coords, coords[0]] : coords;
    const arr = [];
    for (const [x, y] of seq) {
      const v = localVec3(x, y, 0.25);
      arr.push(v.x, v.y, v.z);
    }
    const geom = new THREE.BufferGeometry();
    geom.setAttribute("position", new THREE.Float32BufferAttribute(arr, 3));
    rhinoGroup.add(new THREE.Line(geom, new THREE.LineBasicMaterial({color: RHINO_COLOUR})));
    flatRings.rhino.push(coords.map(([x, y]) => {
      const v = localVec3(x, y, 0);
      return [v.x, v.z];
    }));
  };
  for (const f of (fc && fc.features) || []) {
    const g = f.geometry;
    if (!g) continue;
    const c = g.coordinates || [];
    if (g.type === "Point") pos.push(c);
    else if (g.type === "MultiPoint") pos.push(...c);
    else if (g.type === "LineString") addLine(c);
    else if (g.type === "MultiLineString") c.forEach(l => addLine(l));
    else if (g.type === "Polygon") c.forEach(r => addLine(r, true));
    else if (g.type === "MultiPolygon") (c || []).forEach(p => (p || []).forEach(r => addLine(r, true)));
  }
  if (pos.length) {
    const arr = [];
    for (const [x, y] of pos) {
      const v = localVec3(x, y, 0.25);
      arr.push(v.x, v.y, v.z);
      const flatPt = localVec3(x, y, 0);
      flatRings.rhino.push([[flatPt.x, flatPt.z]]);
    }
    const geom = new THREE.BufferGeometry();
    geom.setAttribute("position", new THREE.Float32BufferAttribute(arr, 3));
    rhinoGroup.add(new THREE.Points(geom,
      new THREE.PointsMaterial({color: RHINO_COLOUR, size: 2.2, sizeAttenuation: false})));
  }
  rhinoGroup.visible = $("showRhino")?.checked === true;
  scene.add(rhinoGroup);
  rhinoLoaded = true;
  flatDirty = true;
  markDirty();
}
function loadRhinoGeometry(){
  if (rhinoLoading) return rhinoLoading;
  rhinoLoading = api("/api/rhino-geometry")
    .then(fc => { buildRhinoGeometry(fc); return fc; })
    .catch(e => { reportFailure("Rhino exchange", e); throw e; })
    .finally(() => { rhinoLoading = null; });
  return rhinoLoading;
}

// ---------------------------------------------------------------------------
// Frame loop
// ---------------------------------------------------------------------------
let lastFrame = 0;
// Path-following interpolation: each snapshot re-anchors an agent's
// learned street polyline (from -> via junctions -> to) and tick()
// walks its arclength, so walkers follow corners instead of chasing
// snapshot points in straight lines.
function buildEdgeGeom(){
  // Street geometry by node-index pair, in UTM: lets an interpolated walker
  // follow the drawn street (bends included) instead of a straight chord
  // between junctions. Stored edge geometry is not junction-clipped (it may
  // be stored either way round and may overshoot), so each edge is
  // projected, oriented, windowed and anchored at both junctions - the same
  // contract as Polyline.through in src/kapan_abm/geometry.py.
  const idx = meta.node_index || {};
  const prep = pts => {
    const cum = [0];
    for (let i = 1; i < pts.length; i++) {
      cum.push(cum[i-1] + Math.hypot(pts[i][0]-pts[i-1][0], pts[i][1]-pts[i-1][1]));
    }
    return {pts, cum, total: cum[cum.length-1]};
  };
  const proj = (L, x, y) => {
    let bestS = 0, bestD = Infinity;
    for (let i = 1; i < L.pts.length; i++) {
      const a = L.pts[i-1], b = L.pts[i];
      const dx = b[0]-a[0], dy = b[1]-a[1], len2 = dx*dx + dy*dy;
      const t = len2 ? Math.max(0, Math.min(1, ((x-a[0])*dx + (y-a[1])*dy) / len2)) : 0;
      const d = Math.hypot(x-(a[0]+t*dx), y-(a[1]+t*dy));
      if (d < bestD) { bestD = d; bestS = L.cum[i-1] + t*Math.sqrt(len2); }
    }
    return bestS;
  };
  const at = (L, s) => {
    for (let i = 1; i < L.pts.length; i++) {
      if (s <= L.cum[i] || i === L.pts.length - 1) {
        const seg = (L.cum[i] - L.cum[i-1]) || 1;
        const t = Math.max(0, Math.min(1, (s - L.cum[i-1]) / seg));
        return [L.pts[i-1][0] + t*(L.pts[i][0]-L.pts[i-1][0]),
                L.pts[i-1][1] + t*(L.pts[i][1]-L.pts[i-1][1])];
      }
    }
    return L.pts[0];
  };
  const clipped = (raw, a, b) => {
    let L = prep(raw);
    if (L.total <= 0) return null;
    let su = proj(L, a[0], a[1]), sv = proj(L, b[0], b[1]);
    if (sv < su) {
      L = prep(raw.slice().reverse());
      const nu = L.total - su, nv = L.total - sv;
      su = nu; sv = nv;
    }
    if (sv - su < 1) return null;
    const out = [a];
    const push = p => {
      const q = out[out.length-1];
      if (Math.hypot(q[0]-p[0], q[1]-p[1]) > 1e-9) out.push(p);
    };
    push(at(L, su));
    for (let i = 0; i < L.pts.length; i++) {
      if (L.cum[i] > su && L.cum[i] < sv) push(L.pts[i]);
    }
    push(at(L, sv));
    push(b);
    return out;
  };
  edgeGeomUtm = new Map();
  for (const e of meta.edges || []) {
    const iu = idx[e.u], iv = idx[e.v];
    const pts = e.points || [];
    if (iu === undefined || iv === undefined || pts.length < 2) continue;
    const geom = clipped(pts, [nodeUtm[iu].x, nodeUtm[iu].y], [nodeUtm[iv].x, nodeUtm[iv].y]);
    if (!geom) continue;
    edgeGeomUtm.set(iu + "|" + iv, geom);
    edgeGeomUtm.set(iv + "|" + iu, geom.slice().reverse());
  }
}
function buildPathEntry(idxs){
  const pts = [];
  const push = (x, y) => {
    const prev = pts[pts.length - 1];
    if (!prev || prev.x !== x || prev.y !== y) pts.push({x, y});
  };
  for (let k = 0; k < idxs.length; k++) {
    const n = nodeUtm[idxs[k]];
    if (!n) continue;
    if (k === 0) { push(n.x, n.y); continue; }
    const geom = edgeGeomUtm.get(idxs[k - 1] + "|" + idxs[k]);
    if (geom) { for (const [x, y] of geom) push(x, y); }
    else push(n.x, n.y);
  }
  if (pts.length < 2) return null;
  const cum = [0];
  let total = 0;
  for (let i = 1; i < pts.length; i++) {
    total += Math.hypot(pts[i].x - pts[i-1].x, pts[i].y - pts[i-1].y);
    cum.push(total);
  }
  return total ? {pts, cum, total} : null;
}
function projectArclength(entry, x, y){
  let best = 0, bestD = Infinity;
  for (let i = 1; i < entry.pts.length; i++) {
    const a = entry.pts[i-1], b = entry.pts[i];
    const dx = b.x - a.x, dy = b.y - a.y, len2 = dx*dx + dy*dy;
    let t = len2 ? ((x - a.x) * dx + (y - a.y) * dy) / len2 : 0;
    t = clamp(t, 0, 1);
    const px = a.x + dx * t, py = a.y + dy * t;
    const d = (x - px) * (x - px) + (y - py) * (y - py);
    if (d < bestD) { bestD = d; best = entry.cum[i-1] + t * Math.sqrt(len2); }
  }
  return best;
}
function pointAtArclength(entry, s){
  const pts = entry.pts, cum = entry.cum;
  s = clamp(s, 0, entry.total);
  let i = 1;
  while (i < cum.length - 1 && cum[i] < s) i++;
  const segLen = cum[i] - cum[i-1];
  const t = segLen ? (s - cum[i-1]) / segLen : 0;
  return {x: pts[i-1].x + (pts[i].x - pts[i-1].x) * t, y: pts[i-1].y + (pts[i].y - pts[i-1].y) * t};
}
function reanchorPaths(){
  const now = performance.now();
  const paths = snapshot?.paths || [];
  if (Array.isArray(paths) && paths.length && paths.length === agentList.length) {
    // Full routes (reset / cold cache): replace the whole map.
    pathsById = new Map(agentList.map((a, i) => [a.id, paths[i]]));
  } else if (snapshot?.pathUpdates) {
    // Steady-state step: only changed routes arrive.
    for (const [id, idxs] of Object.entries(snapshot.pathUpdates)) pathsById.set(Number(id), idxs);
  }
  agentList.forEach((a, ai) => {
    const to = {x: a.x, y: a.y};
    const idxs = pathsById.get(a.id) || paths[ai];
    let entry = null;
    if (Array.isArray(idxs) && idxs.length >= 2) {
      entry = buildPathEntry(idxs);
      if (entry) pathCache.set(a.id, entry);
    }
    if (!entry) entry = pathCache.get(a.id) || null;
    const st = pathState.get(a.id);
    const cur = displayed.get(a.id) || to;
    const dur = stepIntervalMs();
    if (entry) {
      // Interpolate along the street polyline (so corners are followed) but
      // keep each endpoint's lateral lane offset, which the projection onto
      // the centreline would otherwise erase.
      const fromS = projectArclength(entry, cur.x, cur.y);
      const toS = projectArclength(entry, to.x, to.y);
      const fromP = pointAtArclength(entry, fromS);
      const toP = pointAtArclength(entry, toS);
      const hx = toP.x - fromP.x, hy = toP.y - fromP.y;
      pathState.set(a.id, {
        entry, fromS, toS,
        fromOff: {x: cur.x - fromP.x, y: cur.y - fromP.y},
        toOff: {x: to.x - toP.x, y: to.y - toP.y},
        heading: Math.hypot(hx, hy) > 0.3 ? Math.atan2(hx, hy) : null,
        t0: now, dur, lastNext: a.nextIdx ?? -1,
      });
    } else {
      const via = [];
      if (st && a.status === 0 && st.lastNext >= 0 && a.nextIdx !== st.lastNext && nodeUtm[st.lastNext]) {
        via.push(nodeUtm[st.lastNext]);
      }
      const moved = Math.hypot(to.x - cur.x, to.y - cur.y);
      pathState.set(a.id, {from: {...cur}, via, to, t0: now, dur, lastNext: a.nextIdx ?? -1, entry: null,
        heading: moved > 0.01 ? Math.atan2(to.x - cur.x, to.y - cur.y) : null});
    }
  });
  for (const id of [...pathState.keys()]) if (!targets.has(id)) pathState.delete(id);
  for (const id of [...pathCache.keys()]) if (!targets.has(id)) pathCache.delete(id);
}
function polylinePoint(st, f){
  const pts = [st.from, ...st.via, st.to];
  let total = 0;
  const lens = [];
  for (let i = 1; i < pts.length; i++) {
    const l = Math.hypot(pts[i].x - pts[i-1].x, pts[i].y - pts[i-1].y);
    lens.push(l); total += l;
  }
  if (!total) return st.to;
  let d = total * clamp(f, 0, 1);
  for (let i = 1; i < pts.length; i++) {
    const l = lens[i - 1];
    if (d <= l) {
      const t = l ? d / l : 0;
      return {x: pts[i-1].x + (pts[i].x - pts[i-1].x) * t, y: pts[i-1].y + (pts[i].y - pts[i-1].y) * t};
    }
    d -= l;
  }
  return st.to;
}
// ---------------------------------------------------------------------------
// Flat 2D map view: the same live simulation drawn north-up on a canvas.
// No second model and no second API: street geometry comes from /api/meta
// (the same local polylines the 3D streets are built from), walkers from the
// current snapshot, interpolated by the same `displayed` positions as the
// pawns. The 3D render is skipped while this view is shown, never destroyed,
// so switching back restores the exact camera.
// ---------------------------------------------------------------------------
const flatCanvas = $("flat2d");
const flatCtx = flatCanvas ? flatCanvas.getContext("2d") : null;
// The 2D map's fabric, filled once at boot by the 3D builders (buildings,
// green space, river polylines, facility points), in local x/z space.
const flatRings = {buildings: {osm: [], ml: []}, buildingUse: [], green: [], river: [], facilities: [], rhino: []};
// Home reached: the buildings at a junction take the colour of the LARGEST
// group of walkers that arrived there. Every building attributed to the
// junction is repainted (roof and walls, through the buildings' own vertex
// colours); the 2D view draws a ring there. Cleared when a run restarts.
const homeTints = new Map();               // junction index -> profile label shown
const homeCounts = new Map();              // junction index -> Map(profile label -> arrivals)
const countedArrivals = new Set();         // agent ids already counted once
const buildingPartsByJunction = new Map();  // junction index -> [{bucket, roofStart, ...}]
const buildingColors = {osm: {}, ml: {}};  // bucket -> {roof, wall, roofBase, wallBase}
const flatPhoneMQ = window.matchMedia("(max-width: 600px)");
const flat = {
  w: 0, h: 0, dpr: 1, cx: 0, cz: 0, scale: 1, fit: 1,
  edges: [], core: [], dockInset: 12,
  pointers: new Map(), pinch: 0, pinchMid: null,
  sel: -1, hover: -1, down: null,
  cache: document.createElement("canvas"), cacheKey: "",
};
let viewMode = "3d", flatDirty = true;

function flatResize(){
  if (!flatCtx) return;
  const w = wrap.clientWidth, h = wrap.clientHeight;
  if (!w || !h) return;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  if (flat.w !== w || flat.h !== h || flat.dpr !== dpr) {
    flat.w = w; flat.h = h; flat.dpr = dpr;
    flatCanvas.width = Math.round(w * dpr);
    flatCanvas.height = Math.round(h * dpr);
  }
  // Keep the legend clear of the dock where it floats over the stage
  // (phones); on desktop the dock sits below the stage and this stays 12.
  const sr = wrap.getBoundingClientRect();
  const dr = document.querySelector(".dock")?.getBoundingClientRect();
  flat.dockInset = dr && dr.top < sr.bottom ? Math.max(12, sr.bottom - dr.top + 10) : 12;
  flatDirty = true;
}
new ResizeObserver(flatResize).observe(wrap);
window.addEventListener("resize", flatResize);
flatPhoneMQ.addEventListener?.("change", flatResize);

function flatToScreen(x, z){
  return [(x - flat.cx) * flat.scale + flat.w / 2,
          (z - flat.cz) * flat.scale + flat.h / 2];
}
// Nearest drawn lane to a screen point, in screen space (the same test the
// 3D view uses, so picking feels identical in both views).
function flatPickEdge(sx, sy){
  let best = -1, bestD = 1e9;
  for (const {pts, i} of flat.edges) {
    let prev = null;
    for (const [x, z] of pts) {
      const cur = flatToScreen(x, z);
      if (prev) {
        const d = distToSegment(sx, sy, prev[0], prev[1], cur[0], cur[1]);
        if (d < bestD) { bestD = d; best = i; }
      }
      prev = cur;
    }
  }
  return {index: best, dist: bestD};
}
function flatShowTooltip(i, mx, my){
  const same = flat.hover === i && tooltip.style.display === "block";
  if (flat.hover !== i) { flat.hover = i; flatDirty = true; }
  if (!same) tooltip.innerHTML = edgeTooltipHTML(i);
  tooltip.style.display = "block";
  placeTooltip(mx, my);
}
function flatSelect(i, mx, my){
  flat.sel = i;
  tooltipPinned = true;
  pinnedEdgeIdx = i;
  tooltip.classList.add("pinned");
  flatShowTooltip(i, mx, my);
}
function flatClearSelection(){
  const had = flat.sel >= 0 || flat.hover >= 0;
  flat.sel = -1; flat.hover = -1;
  tooltipPinned = false;
  pinnedEdgeIdx = -1;
  tooltip.classList.remove("pinned");
  tooltip.style.display = "none";
  if (had) flatDirty = true;
}
function flatBounds(){
  let minX = Infinity, maxX = -Infinity, minZ = Infinity, maxZ = -Infinity;
  for (const {pts} of flat.edges) for (const [x, z] of pts) {
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (z < minZ) minZ = z;
    if (z > maxZ) maxZ = z;
  }
  return [minX, maxX, minZ, maxZ];
}
function flatFit(){
  const [minX, maxX, minZ, maxZ] = flatBounds();
  if (!isFinite(minX) || !flat.w || !flat.h) return;
  flat.cx = (minX + maxX) / 2;
  flat.cz = (minZ + maxZ) / 2;
  // The whole network stays in view; the study boundary is emphasized in the
  // drawing, which is what "focus on the marked area" means here.
  flat.fit = Math.min(flat.w / Math.max(1, maxX - minX),
                      flat.h / Math.max(1, maxZ - minZ)) * 0.92;
  flat.scale = flat.fit;
  flatDirty = true;
}
function flatBuild(){
  if (!flatCtx || !meta) return;
  flat.edges = edgesLocal.map((pts, i) => ({
    pts: pts.map(p => [p.x, p.z]),
    e: meta.edges[i] || {},
    i,
  })).filter(o => o.pts.length);
  if (meta.core_bounds) {
    const [cx0, cx1, cy0, cy1] = meta.core_bounds;
    flat.core = [[cx0, cy0], [cx1, cy0], [cx1, cy1], [cx0, cy1]].map(([x, y]) => {
      const v = localVec3(x, y, 0);
      return [v.x, v.z];
    });
  }
  flatResize();
  flatFit();
}
function flatZoomAt(sx, sy, factor){
  const wx = (sx - flat.w / 2) / flat.scale + flat.cx;
  const wz = (sy - flat.h / 2) / flat.scale + flat.cz;
  flat.scale = clamp(flat.scale * factor, flat.fit * 0.25, flat.fit * 14);
  flat.cx = wx - (sx - flat.w / 2) / flat.scale;
  flat.cz = wz - (sy - flat.h / 2) / flat.scale;
  flatDirty = true;
}
function flatPan(dx, dy){
  flat.cx -= dx / flat.scale;
  flat.cz -= dy / flat.scale;
  flatDirty = true;
}
function flatKey(ev){
  // The flat view's keys: arrows/WASD pan, Q zooms in, E zooms out (+/- do
  // the same). Nothing moves immediately - held motion eases in below.
  let dx = 0, dy = 0, zoom = 0;
  if (ev.code === "ArrowLeft" || ev.code === "KeyA") dx = 1;
  else if (ev.code === "ArrowRight" || ev.code === "KeyD") dx = -1;
  else if (ev.code === "ArrowUp" || ev.code === "KeyW") dy = 1;
  else if (ev.code === "ArrowDown" || ev.code === "KeyS") dy = -1;
  else if (ev.code === "KeyQ" || ev.code === "Equal" || ev.code === "NumpadAdd") zoom = 1;
  else if (ev.code === "KeyE" || ev.code === "Minus" || ev.code === "NumpadSubtract") zoom = -1;
  else return false;
  flatHeld.set(ev.code, {dx, dy, zoom, started: performance.now(), moved: false});
  return true;
}
// A release before the first frame still moves by however long the key was
// actually down, at the same uniform speed - never a fixed jump.
function flatRelease(code){
  const act = flatHeld.get(code);
  flatHeld.delete(code);
  if (!act || act.moved || viewMode !== "2d") return;
  const held = Math.min(0.05, Math.max(0, (performance.now() - act.started) / 1000));
  if (act.zoom) flatZoomAt(flat.w / 2, flat.h / 2, Math.exp(act.zoom * 1.2 * held));
  else {
    const len = Math.hypot(act.dx, act.dy) || 1;
    flatPan(act.dx / len * 360 * held, act.dy / len * 360 * held);
  }
}
// Held keys move at a constant speed from the first frame to the last:
// the same 360 px/s pan and zoom rate however long the key stays down,
// and an immediate stop on release (no easing tail to stumble over).
function flatIntegrate(dt){
  if (!flatHeld.size) return;
  let dx = 0, dy = 0, zoom = 0;
  for (const act of flatHeld.values()) {
    act.moved = true;
    dx += act.dx; dy += act.dy; zoom += act.zoom;
  }
  const len = Math.hypot(dx, dy);
  if (len > 1) { dx /= len; dy /= len; }   // diagonals keep the same speed
  if (dx || dy) flatPan(dx * 360 * dt, dy * 360 * dt);
  if (zoom) flatZoomAt(flat.w / 2, flat.h / 2, Math.exp(zoom * 1.2 * dt));
}
// Glass pill helper shared by the legend and the model readout.
function flatPill(ctx, x, y, w, h){
  ctx.fillStyle = "rgba(255,253,248,.92)";
  ctx.strokeStyle = "rgba(27,23,18,.14)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(x, y, w, h, 8);
  else ctx.rect(x, y, w, h);
  ctx.fill(); ctx.stroke();
}
function flatLegend(ctx, w, h){
  // One calm glass key instead of stacked pills: path heat on top, the six
  // walker classes in the middle, lane styles at the foot.
  const ps = (snapshot && snapshot.stats && snapshot.stats.profiles) || {};
  const people = personas.map(p => [p.tone, p.name, ps[p.label] ? (ps[p.label].active || 0) : 0]);
  const hasHeat = heatMax() > 0;
  const pad = 10, colW = 108, cols = 2, rowH = 15;
  const rows = Math.ceil(people.length / cols);
  const boxW = cols * colW + pad * 2;
  const boxH = pad + (hasHeat ? 12 + 7 + 8 + 1 + 7 : 0) + rows * rowH + 4 + 1 + 7 + 12 + pad;
  const x = w - boxW - 10, y = h - flat.dockInset - boxH - (flatPhoneMQ.matches ? 26 : 0);
  flatPill(ctx, x, y, boxW, boxH);
  const gx = x + pad, gw = boxW - pad * 2;
  let cy = y + pad;
  ctx.textBaseline = "middle";
  if (hasHeat) {
    ctx.font = "700 8px system-ui, sans-serif";
    ctx.fillStyle = "#8a8478";
    ctx.textAlign = "left";
    ctx.fillText("PATH HEAT", gx, cy + 6);
    ctx.textAlign = "right";
    ctx.font = "600 8px system-ui, sans-serif";
    ctx.fillText("few → many", gx + gw, cy + 6);
    cy += 12;
    const grad = ctx.createLinearGradient(gx, 0, gx + gw, 0);
    HEAT_RAMP.forEach((c, i) => grad.addColorStop(i / (HEAT_RAMP.length - 1), c));
    ctx.fillStyle = grad;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(gx, cy, gw, 7, 3.5);
    else ctx.rect(gx, cy, gw, 7);
    ctx.fill();
    cy += 7 + 8;
    ctx.strokeStyle = "rgba(27,23,18,.10)";
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(gx, cy + 0.5); ctx.lineTo(gx + gw, cy + 0.5); ctx.stroke();
    cy += 1 + 7;
  }
  ctx.font = "600 9.5px system-ui, sans-serif";
  people.forEach(([tone, name, count], i) => {
    const cx = gx + (i % cols) * colW;
    const yy = cy + Math.floor(i / cols) * rowH + rowH / 2;
    ctx.fillStyle = tone;
    ctx.beginPath(); ctx.arc(cx + 3, yy, 3, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = "#3a352c";
    ctx.textAlign = "left";
    ctx.fillText(name, cx + 11, yy + 0.5);
    ctx.textAlign = "right";
    ctx.fillStyle = "#5b564c";
    ctx.fillText(String(count), cx + colW - 8, yy + 0.5);
  });
  cy += rows * rowH + 4;
  ctx.strokeStyle = "rgba(27,23,18,.10)";
  ctx.beginPath(); ctx.moveTo(gx, cy + 0.5); ctx.lineTo(gx + gw, cy + 0.5); ctx.stroke();
  cy += 1 + 7;
  ctx.font = "600 8.5px system-ui, sans-serif";
  ctx.textBaseline = "middle";
  [["#c8102e", [4, 3], "closed lane"], ["#0f6b63", [], "busiest lane #"]].forEach(([tone, dash, label], i) => {
    const cx = gx + i * colW;
    const yy = cy + 5;
    ctx.strokeStyle = tone; ctx.lineWidth = 2;
    ctx.setLineDash(dash);
    ctx.beginPath(); ctx.moveTo(cx, yy); ctx.lineTo(cx + 10, yy); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = "#5b564c";
    ctx.textAlign = "left";
    ctx.fillText(label, cx + 14, yy + 0.5);
  });
  return boxH;
}
// The heat itself: cumulative walker count per lane, drawn under the walkers.
function drawFlatHeat(ctx){
  const loads = (snapshot && snapshot.loads) || [];
  let max = 0;
  for (const {i, e} of flat.edges) if (e.core) max = Math.max(max, loads[i] || 0);
  if (!max) return;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.globalAlpha = 0.85;
  for (const {pts, i} of flat.edges) {
    const v = loads[i] || 0;
    if (!v) continue;
    const t = Math.sqrt(v / max);
    ctx.strokeStyle = heatColor(t);
    ctx.lineWidth = 2 + 9 * t;
    ctx.beginPath();
    pts.forEach(([x, z], k) => {
      const [sx, sy] = flatToScreen(x, z);
      k ? ctx.lineTo(sx, sy) : ctx.moveTo(sx, sy);
    });
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
}
// A point on a lane polyline at arclength fraction f, for placing a label.
function flatLanePoint(pts, f){
  let total = 0;
  for (let k = 1; k < pts.length; k++) total += Math.hypot(pts[k][0] - pts[k-1][0], pts[k][1] - pts[k-1][1]);
  let want = total * f;
  for (let k = 1; k < pts.length; k++) {
    const d = Math.hypot(pts[k][0] - pts[k-1][0], pts[k][1] - pts[k-1][1]);
    if (want <= d) {
      const t = d ? want / d : 0;
      return [pts[k-1][0] + (pts[k][0] - pts[k-1][0]) * t, pts[k-1][1] + (pts[k][1] - pts[k-1][1]) * t];
    }
    want -= d;
  }
  return pts[pts.length - 1];
}
// The ten busiest lanes, in the same order as Analysis > Busiest lanes, so
// the numbers on the map and in the table name the same lane.
function flatBusiestLanes(n){
  const loads = (snapshot && snapshot.loads) || [];
  return flat.edges
    .map(o => ({o, load: loads[o.i] || 0}))
    .filter(r => r.load > 0)
    .sort((a, b) => b.load - a.load)
    .slice(0, n);
}
// Model state line, the way a Mesa visualiser carries model metrics.
function flatReadout(ctx, w, h){
  const s = (snapshot && snapshot.stats) || {};
  const minute = snapshot ? Math.round(snapshot.minute) : 0;
  const stranded = s.stranded || 0;
  const txt = `t + ${minute} min  ·  ${s.active || 0} walking  ·  ${s.arrived || 0} arrived` +
    (stranded ? `  ·  ${stranded} stranded` : "");
  ctx.font = "600 10.5px system-ui, sans-serif";
  const tw = ctx.measureText(txt).width;
  const pw = tw + 20, ph = 22;
  const x = 10;
  // Phones: the bottom corners already hold the view switcher and the map key,
  // so the readout sits top-left, just under the Simulation | Analysis bar.
  let y = h - flat.dockInset - ph;
  if (flatPhoneMQ.matches && flatCanvas) {
    const tr = document.querySelector(".viewTabs");
    const cr = flatCanvas.getBoundingClientRect();
    const barBottom = tr ? tr.getBoundingClientRect().bottom - cr.top : 0;
    y = Math.max(10, barBottom + 8);
  }
  flatPill(ctx, x, y, pw, ph);
  ctx.fillStyle = "#3a352c";
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(txt, x + 10, y + ph / 2 + 0.5);
}
function flatDraw(){
  if (!flatCtx || !flat.w || !flat.h || !meta) return;
  const ctx = flatCtx, w = flat.w, h = flat.h;
  ctx.setTransform(flat.dpr, 0, 0, flat.dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#f6f3ec";
  ctx.fillRect(0, 0, w, h);

  // The marked area: warm tint inside, brick-red boundary (the 3D band colour).
  if (flat.core.length) {
    const px = flat.core.map(([x, z]) => flatToScreen(x, z));
    ctx.beginPath();
    px.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
    ctx.closePath();
    ctx.fillStyle = "rgba(179,64,42,.055)";
    ctx.fill();
    ctx.strokeStyle = "#b3402a";
    ctx.lineWidth = 2;
    ctx.setLineDash([]);
    ctx.stroke();
  }

  // Static street layer, cached until the view transform changes.
  const key = `${w}x${h}@${flat.cx.toFixed(2)},${flat.cz.toFixed(2)}:${flat.scale.toFixed(5)}`;
  if (flat.cacheKey !== key) {
    flat.cacheKey = key;
    flat.cache.width = Math.round(w * flat.dpr);
    flat.cache.height = Math.round(h * flat.dpr);
    const g = flat.cache.getContext("2d");
    g.setTransform(flat.dpr, 0, 0, flat.dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    g.lineCap = "round";
    g.lineJoin = "round";
    const poly = ring => {
      g.beginPath();
      ring.forEach(([x, z], i) => {
        const [sx, sy] = flatToScreen(x, z);
        i ? g.lineTo(sx, sy) : g.moveTo(sx, sy);
      });
    };
    // The fabric under the streets, so the plan is readable at a glance:
    // green space, rivers, then the building footprints (ML-inferred lighter,
    // as in 3D).
    for (const ring of flatRings.green) {
      poly(ring); g.closePath();
      g.fillStyle = "#e2ead4"; g.fill();
    }
    for (const {pts, big} of flatRings.river) {
      g.beginPath();
      pts.forEach(([x, z], i) => {
        const [sx, sy] = flatToScreen(x, z);
        i ? g.lineTo(sx, sy) : g.moveTo(sx, sy);
      });
      g.strokeStyle = big ? "#a9c0cc" : "#bccdd6";
      g.lineWidth = big ? 3 : 2;
      g.stroke();
    }
    for (const ring of flatRings.rhino) {
      if (ring.length === 1) {
        const [sx, sy] = flatToScreen(ring[0][0], ring[0][1]);
        g.fillStyle = "#8e24aa";
        g.fillRect(sx - 1.5, sy - 1.5, 3, 3);
        continue;
      }
      g.beginPath();
      ring.forEach(([x, z], i) => {
        const [sx, sy] = flatToScreen(x, z);
        i ? g.lineTo(sx, sy) : g.moveTo(sx, sy);
      });
      g.strokeStyle = "#8e24aa";
      g.lineWidth = 1.6;
      g.stroke();
    }
    for (const [kind, rings] of Object.entries(flatRings.buildings)) {
      g.fillStyle = kind === "ml" ? "#f0eee8" : "#e7e4dc";
      g.strokeStyle = kind === "ml" ? "#e4e0d7" : "#d1cbbf";
      g.lineWidth = 0.6;
      for (const ring of rings) {
        poly(ring); g.closePath(); g.fill(); g.stroke();
      }
    }
    if (buildingUseOn) for (const {ring, use} of flatRings.buildingUse) {
      const tone = BUILDING_USE_TONES[use];
      if (!tone) continue;
      g.fillStyle = tone.flat;  // full alpha: the legend colour, exactly
      poly(ring); g.closePath(); g.fill();
    }
    for (const {pts, e} of flat.edges) {
      g.beginPath();
      pts.forEach(([x, z], i) => {
        const [sx, sy] = flatToScreen(x, z);
        i ? g.lineTo(sx, sy) : g.moveTo(sx, sy);
      });
      // Inside the marked area lanes are darker and wider: that is the focus.
      g.strokeStyle = e.core ? "#8f8c85" : "#d3cdc0";
      g.lineWidth = e.core ? 2.1 : 1.3;
      g.stroke();
    }
    // Landmarks last, small dark points over the street layer.
    g.fillStyle = "#6b6459";
    for (const [x, z] of flatRings.facilities) {
      const [sx, sy] = flatToScreen(x, z);
      g.fillRect(sx - 1.5, sy - 1.5, 3, 3);
    }
  }
  ctx.drawImage(flat.cache, 0, 0, w, h);

  // Path heat under the junctions and walkers.
  drawFlatHeat(ctx);

  // Junctions: the graph's nodes, so the space reads as a network and not
  // only as ribbons (Mesa draws the space, then the agents on it).
  ctx.fillStyle = "rgba(90,84,72,.55)";
  for (const n of nodeUtm) {
    const [sx, sy] = flatToScreen(n.x - centerX, -(n.y - centerY));
    if (sx < -4 || sy < -4 || sx > w + 4 || sy > h + 4) continue;
    ctx.beginPath(); ctx.arc(sx, sy, 1.7, 0, Math.PI * 2); ctx.fill();
  }

  // Closed lanes: dashed red, the same meaning as the 3D closure boxes.
  const closedSet = new Set((snapshot?.closed || []).map(([u, v]) => u + "|" + v));
  if (closedSet.size) {
    ctx.strokeStyle = "#c8102e";
    ctx.lineWidth = 2.5;
    ctx.setLineDash([6, 4]);
    for (const {pts, e} of flat.edges) {
      if (!closedSet.has(e.u + "|" + e.v) && !closedSet.has(e.v + "|" + e.u)) continue;
      ctx.beginPath();
      pts.forEach(([x, z], i) => {
        const [sx, sy] = flatToScreen(x, z);
        i ? ctx.lineTo(sx, sy) : ctx.moveTo(sx, sy);
      });
      ctx.stroke();
    }
    ctx.setLineDash([]);
  }

  // Picked lane: ink highlight with endpoint dots, so the tooltip's
  // "Point (A) to Point (B)" can be matched to the drawing. A pinned label
  // follows its lane while the map pans or zooms.
  const pickIdx = flat.sel >= 0 ? flat.sel : flat.hover;
  if (pickIdx >= 0) {
    const sel = flat.edges.find(o => o.i === pickIdx);
    if (sel) {
      ctx.strokeStyle = "#1b1712";
      ctx.lineWidth = flat.sel >= 0 ? 3.4 : 2.6;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.beginPath();
      sel.pts.forEach(([x, z], k) => {
        const [sx, sy] = flatToScreen(x, z);
        k ? ctx.lineTo(sx, sy) : ctx.moveTo(sx, sy);
      });
      ctx.stroke();
      ctx.fillStyle = "#1b1712";
      for (const [x, z] of [sel.pts[0], sel.pts[sel.pts.length - 1]]) {
        const [sx, sy] = flatToScreen(x, z);
        ctx.beginPath(); ctx.arc(sx, sy, 3, 0, Math.PI * 2); ctx.fill();
      }
      if (flat.sel >= 0 && tooltip.style.display !== "none") {
        const [mx, mz] = sel.pts[Math.floor(sel.pts.length / 2)];
        const [tx, ty] = flatToScreen(mx, mz);
        placeTooltip(tx, ty);
      }
    }
  }

  // Agents at their interpolated positions, in the existing profile colours:
  // walking = filled dot with a soft halo, arrived = hollow ring,
  // stranded = amber dot with a dark ring (the Mesa "class" reading).
  const baseR = flatPhoneMQ.matches ? 2.4 : 2.8;
  for (const a of agentList) {
    const d = displayed.get(a.id) || a;
    const [sx, sy] = flatToScreen(d.x - centerX, -(d.y - centerY));
    if (sx < -6 || sy < -6 || sx > w + 6 || sy > h + 6) continue;
    const dimmed = !!isolateProfile && (a.profile || "") !== isolateProfile;
    const tone = "#" + agentHex(a.profile, 0).toString(16).padStart(6, "0");
    if (a.status === 0) {
      ctx.globalAlpha = dimmed ? 0.05 : 0.16;
      ctx.fillStyle = tone;
      ctx.beginPath(); ctx.arc(sx, sy, baseR * 2.3, 0, Math.PI * 2); ctx.fill();
      ctx.globalAlpha = dimmed ? 0.18 : 1;
      ctx.beginPath(); ctx.arc(sx, sy, baseR, 0, Math.PI * 2); ctx.fill();
    } else if (a.status === 1) {
      ctx.globalAlpha = dimmed ? 0.08 : 0.5;
      ctx.strokeStyle = tone; ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.arc(sx, sy, baseR * 0.9, 0, Math.PI * 2); ctx.stroke();
    } else {
      ctx.globalAlpha = dimmed ? 0.15 : 1;
      ctx.fillStyle = "#b45309";
      ctx.beginPath(); ctx.arc(sx, sy, baseR, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = "#3a2a12"; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(sx, sy, baseR + 1.5, 0, Math.PI * 2); ctx.stroke();
    }
  }
  ctx.globalAlpha = 1;

  // Homes reached: a ring in the first arriving agent's colour at the
  // junction (the 3D view tints the roofs there). Drawn live over the
  // cached fabric, so no cache rebuild per arrival.
  for (const [junction, label] of homeTints) {
    const n = nodeUtm[junction];
    if (!n) continue;
    const [sx, sy] = flatToScreen(n.x - centerX, -(n.y - centerY));
    if (sx < -8 || sy < -8 || sx > w + 8 || sy > h + 8) continue;
    const tone = profileInfo(label).tone;
    ctx.strokeStyle = tone;
    ctx.lineWidth = 2.2;
    ctx.beginPath(); ctx.arc(sx, sy, 5.5, 0, Math.PI * 2); ctx.stroke();
    ctx.fillStyle = tone;
    ctx.beginPath(); ctx.arc(sx, sy, 2, 0, Math.PI * 2); ctx.fill();
  }

  // Busiest lanes: the whole lane segment is traced in the interface teal
  // and numbered at its clearest point - the same numbers as Analysis >
  // Busiest lanes (Lane 1 = most walkers). Kept quiet so the streets and the
  // walkers stay the map's subject.
  const busy = flatBusiestLanes(10);
  if (busy.length) {
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.strokeStyle = "rgba(15,107,99,.7)";
    ctx.lineWidth = 2.2;
    for (const {o} of busy) {
      ctx.beginPath();
      o.pts.forEach(([x, z], k) => {
        const [sx, sy] = flatToScreen(x, z);
        k ? ctx.lineTo(sx, sy) : ctx.moveTo(sx, sy);
      });
      ctx.stroke();
    }
    ctx.font = "700 9px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const placed = [];
    busy.forEach(({o}, k) => {
      // Slide along the lane until the number clears the ones already drawn,
      // so a cluster of busy lanes stays legible; if the lane is entirely
      // inside a cluster, take its clearest spot rather than drop the number.
      let at = null, best = null, bestD = -1;
      for (const f of [0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9]) {
        const [mx, mz] = flatLanePoint(o.pts, f);
        const [sx, sy] = flatToScreen(mx, mz);
        if (sx < -10 || sy < -10 || sx > w + 10 || sy > h + 10) continue;
        const d = placed.length ? Math.min(...placed.map(([px, py]) => Math.hypot(px - sx, py - sy))) : Infinity;
        if (d >= 14) { at = [sx, sy]; break; }
        if (d > bestD) { bestD = d; best = [sx, sy]; }
      }
      at = at || best;
      if (!at) return;
      placed.push(at);
      const [sx, sy] = at;
      ctx.lineWidth = 2.5;
      ctx.strokeStyle = "rgba(251,250,247,.9)";
      ctx.strokeText(String(k + 1), sx, sy + 0.5);
      ctx.fillStyle = "#0f6b63";
      ctx.fillText(String(k + 1), sx, sy + 0.5);
    });
    flat.busyPlaced = placed.length;
  }

  flatReadout(ctx, w, h);
  flatLegend(ctx, w, h);
  updateScaleBar(1 / flat.scale);
}
function setViewMode(mode, {persist = true} = {}){
  viewMode = mode === "2d" ? "2d" : "3d";
  document.body.classList.toggle("view2d", viewMode === "2d");
  if (flatCanvas) flatCanvas.hidden = viewMode !== "2d";
  for (const [id, on] of [["view3dBtn", viewMode === "3d"], ["view2dBtn", viewMode === "2d"]]) {
    const b = $(id);
    if (!b) continue;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  }
  if (persist) { try { localStorage.setItem("kapanViewMode", viewMode); } catch (e) {} }
  flatClearSelection();
  clearHeld();
  if (viewMode === "2d") {
    flatResize();
    flatDirty = true;
    if (persist) flatCanvas?.focus({preventScroll: true});
  } else {
    resizeGL();
    forceRenderFrames = Math.max(forceRenderFrames, 5);
  }
}
$("view3dBtn")?.addEventListener("click", () => setViewMode("3d"));
$("view2dBtn")?.addEventListener("click", () => setViewMode("2d"));

if (flatCanvas) {
  flatCanvas.addEventListener("pointerdown", ev => {
    if (viewMode !== "2d") return;
    ev.preventDefault();
    flatCanvas.setPointerCapture(ev.pointerId);
    flat.pointers.set(ev.pointerId, {x: ev.offsetX, y: ev.offsetY});
    flat.down = flat.pointers.size === 1
      ? {x: ev.offsetX, y: ev.offsetY, moved: 0, t: performance.now()}
      : null;
    if (flat.pointers.size === 2) {
      const [a, b] = [...flat.pointers.values()];
      flat.pinch = Math.hypot(a.x - b.x, a.y - b.y);
      flat.pinchMid = {mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2};
    }
  });
  flatCanvas.addEventListener("pointermove", ev => {
    const p = flat.pointers.get(ev.pointerId);
    const nx = ev.offsetX, ny = ev.offsetY;
    if (!p) {
      // Hover (mouse only): preview the lane under the cursor; a pinned
      // label stays until dismissed, exactly like the 3D view.
      if (ev.pointerType !== "mouse" || tooltipPinned || viewMode !== "2d") return;
      const {index, dist} = flatPickEdge(nx, ny);
      if (dist <= 10 && index >= 0 && snapshot) {
        flatShowTooltip(index, nx, ny);
        flatCanvas.style.cursor = "pointer";
      } else {
        if (flat.hover >= 0) { flat.hover = -1; flatDirty = true; }
        tooltip.style.display = "none";
        flatCanvas.style.cursor = "grab";
      }
      return;
    }
    if (flat.down && flat.pointers.size === 1) {
      flat.down.moved += Math.abs(nx - p.x) + Math.abs(ny - p.y);
    }
    if (flat.pointers.size === 1) {
      flatPan(nx - p.x, ny - p.y);
    } else if (flat.pointers.size === 2) {
      p.x = nx; p.y = ny;
      const [a, b] = [...flat.pointers.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      const mid = {mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2};
      if (flat.pinch > 0) {
        flatZoomAt(flat.pinchMid.mx, flat.pinchMid.my, d / flat.pinch);
        flatPan(mid.mx - flat.pinchMid.mx, mid.my - flat.pinchMid.my);
      }
      flat.pinch = d; flat.pinchMid = mid;
      return;
    }
    p.x = nx; p.y = ny;
  });
  const flatEnd = (ev, allowTap) => {
    const down = flat.down;
    flat.pointers.delete(ev.pointerId);
    if (flat.pointers.size < 2) { flat.pinch = 0; flat.pinchMid = null; }
    if (flat.pointers.size || !down) { flat.down = null; return; }
    flat.down = null;
    if (!allowTap || down.moved >= 6 || performance.now() - down.t > 600) return;
    // A tap picks a lane and pins its label + per-character usage;
    // tapping empty ground dismisses it.
    const {index, dist} = flatPickEdge(ev.offsetX, ev.offsetY);
    const thresh = ev.pointerType === "mouse" ? 10 : 18;
    if (dist <= thresh && index >= 0 && snapshot) flatSelect(index, ev.offsetX, ev.offsetY);
    else flatClearSelection();
  };
  flatCanvas.addEventListener("pointerup", ev => flatEnd(ev, true));
  flatCanvas.addEventListener("pointercancel", ev => flatEnd(ev, false));
  flatCanvas.addEventListener("pointerleave", () => {
    if (tooltipPinned) return;
    if (flat.hover >= 0) { flat.hover = -1; flatDirty = true; }
    tooltip.style.display = "none";
  });
  flatCanvas.addEventListener("wheel", ev => {
    if (viewMode !== "2d") return;
    ev.preventDefault();
    flatZoomAt(ev.offsetX, ev.offsetY, Math.exp(-ev.deltaY * 0.0015));
  }, {passive: false});
  flatCanvas.addEventListener("dblclick", () => flatFit());
}

// Aftershock jolt: a short visible shake when the run crosses one of the
// case's event minutes (the closure itself is the model's aftershock).
let quakeUntil = 0;
let quakeSeen = new Set();
function quakeOffset(now){
  const events = (activeCase && activeCase.events) || [];
  if (events.length && snapshot) {
    for (const e of events) {
      const key = `${e.minute}|${e.u}|${e.v}`;
      if (quakeSeen.has(key) || snapshot.minute < e.minute) continue;
      quakeSeen.add(key);
      quakeUntil = now + 3400;
      const banner = $("banner");
      if (banner) {
        banner.classList.remove("runSummary");
        banner.setAttribute("aria-hidden", "false");
        banner.textContent = `Aftershock · t + ${e.minute} min`;
        banner.style.display = "block";
        setTimeout(() => {
          if (banner.textContent.startsWith("Aftershock")) banner.style.display = "none";
        }, 3000);
      }
    }
  }
  if (now >= quakeUntil) return new THREE.Vector3();
  // A strong jolt that decays: metres of camera offset, applied for the draw
  // and subtracted right after it, so the camera never drifts.
  const amp = 3.4 * (1 - (quakeUntil - now) / 3400);
  return new THREE.Vector3(
    (Math.random() - 0.5) * amp,
    (Math.random() - 0.5) * amp * 0.7,
    (Math.random() - 0.5) * amp);
}
function tick(now){
  // One failed frame must not stop the loop (reportFailure says what broke).
  try {
  windTime.value = now / 1000;
  const dt = clamp((now - (lastFrame || now)) / 1000, 0.001, 0.1);
  lastFrame = now;
  if (viewMode === "2d") flatIntegrate(dt);
  for (const [id, t] of targets) {
    const st = pathState.get(id);
    const d = displayed.get(id);
    if (!st || !d) { displayed.set(id, {x: t.x, y: t.y}); continue; }
    let p;
    if (st.entry) {
      const f = clamp((now - st.t0) / st.dur, 0, 1);
      const q = pointAtArclength(st.entry, st.fromS + (st.toS - st.fromS) * f);
      const ox = st.fromOff ? st.fromOff.x + (st.toOff.x - st.fromOff.x) * f : 0;
      const oy = st.fromOff ? st.fromOff.y + (st.toOff.y - st.fromOff.y) * f : 0;
      p = {x: q.x + ox, y: q.y + oy};
    } else {
      p = polylinePoint(st, (now - st.t0) / st.dur);
    }
    d.x = p.x; d.y = p.y;
  }
  for (const id of [...displayed.keys()]) if (!targets.has(id)) displayed.delete(id);
  if (followId !== null) {
    const d = displayed.get(followId);
    if (d) {
      const lp = localVec3(d.x, d.y, 0);
      if (reducedMotionMQ.matches) cam.gTarget.copy(lp);
      else cam.gTarget.lerp(lp, 1 - Math.exp(-dt * 6));
      clampTarget();
    } else followId = null;
  }
  __kapanPerf.frames++;
  let interpolating = false;
  if (!playing) {
    for (const st of pathState.values()) if (now - st.t0 < st.dur) { interpolating = true; break; }
  }
  if (viewMode === "2d") {
    // The 3D view is paused, not torn down: no camera update, no GL draw.
    // Redraw the flat map only when something visible changed.
    if (flatCtx && (playing || interpolating || flatDirty)) {
      flatDraw();
      flatDirty = false;
    }
    // The satellite inset follows the flat map, so it stays live here too.
    updateMiniMap();
    if (satSource === "3d") syncCesium();
  } else if (renderer) {
    const cameraMoving = pointers.size > 0 || cam.vTheta || cam.vPhi ||
      Math.abs(cam.theta - cam.gTheta) > 1e-6 || Math.abs(cam.phi - cam.gPhi) > 1e-6 ||
      Math.abs(cam.radius - cam.gRadius) > 1e-3 ||
      cam.target.distanceToSquared(cam.gTarget) > 1e-6;
    updateCamera(dt);
    updateMiniMap();
    if (satSource === "3d") syncCesium();
    // Render on demand: skip the GL draw when paused, settled and stale.
    if (cameraMoving || playing || interpolating || followId !== null ||
        now - lastSnapshotAt < 1600 || forceRenderFrames > 0) {
      updatePeople(now);
      const shake = quakeOffset(now);
    camera.position.add(shake);
    if (!glLost) renderer.render(scene, camera);
    camera.position.sub(shake);
      __kapanPerf.renders++;
    }
    if (forceRenderFrames > 0) forceRenderFrames--;
  }
  } catch (e) { reportFailure("frame", e); }
  requestAnimationFrame(tick);
}

// ---------------------------------------------------------------------------
// Phone bottom sheet (peek / half / full) + tablet panel collapse.
// The sheet is the sidebar in-flow at <=600px: expanding it shrinks the
// stage instead of covering the transport dock, which stays visible.
// ---------------------------------------------------------------------------
const sheetHandle = $("sheetHandle"), sidebarBody = $("sidebarBody"), sidebarEl = $("sidebar");
let sheetSnap = "peek", sheetDragMoved = false;
function setSheetSnap(snap, focusHandle = false){
  sheetSnap = snap;
  document.body.classList.toggle("sheet-half", snap === "half");
  document.body.classList.toggle("sheet-full", snap === "full");
  if (snap !== "peek") {
    // The sheet is a window too: opening it closes the floating ones.
    closeMenus();
    closeCamPresets();
  }
  if (sidebarEl) sidebarEl.style.height = "";
  if (sheetHandle) {
    sheetHandle.setAttribute("aria-expanded", snap !== "peek" ? "true" : "false");
    const st = sheetHandle.querySelector(".sheetBtn");
    if (st) st.textContent = snap === "peek" ? "Open" : snap === "half" ? "Larger" : "Close";
  }
  if (sidebarBody) {
    // Peek-hiding is a phone-sheet behaviour only: at desktop/tablet widths
    // the sidebar is a permanent rail, and this function runs at boot there
    // too - hiding it unconditionally left an empty column with no way back
    // (the handle is display:none above 600px).
    const phone = window.matchMedia("(max-width: 600px)").matches;
    sidebarBody.inert = phone && snap === "peek"; // sheet content unreachable until opened
    sidebarBody.style.visibility = phone && snap === "peek" ? "hidden" : "";
  }
  if (focusHandle && sheetHandle) sheetHandle.focus({preventScroll: true});
}
if (sheetHandle) {
  sheetHandle.addEventListener("click", () => {
    if (sheetDragMoved) { sheetDragMoved = false; return; }
    setSheetSnap(sheetSnap === "peek" ? "half" : sheetSnap === "half" ? "full" : "peek");
  });
  sheetHandle.addEventListener("keydown", ev => {
    if (ev.key === "ArrowUp") { ev.preventDefault(); setSheetSnap(sheetSnap === "peek" ? "half" : "full"); }
    else if (ev.key === "ArrowDown") { ev.preventDefault(); setSheetSnap(sheetSnap === "full" ? "half" : "peek"); }
    else if (ev.key === "Escape") { ev.preventDefault(); setSheetSnap("peek", true); }
  });
  let dragStart = null, dragLast = null;
  sheetHandle.addEventListener("pointerdown", ev => {
    if (!window.matchMedia("(max-width: 600px)").matches) return;
    sheetDragMoved = false;
    dragStart = {y: ev.clientY, h: sidebarEl.offsetHeight, t: performance.now()};
    dragLast = {y: ev.clientY, t: dragStart.t};
    try { sheetHandle.setPointerCapture(ev.pointerId); } catch (e) { /* synthetic pointers */ }
  });
  sheetHandle.addEventListener("pointermove", ev => {
    if (!dragStart) return;
    const h = clamp(dragStart.h + (dragStart.y - ev.clientY), 56, window.innerHeight - 160);
    if (Math.abs(ev.clientY - dragStart.y) > 6) sheetDragMoved = true;
    dragLast = {y: ev.clientY, t: performance.now()};
    sidebarEl.style.height = h + "px";
    if (sidebarBody) sidebarBody.style.visibility = h > 90 ? "" : "hidden";
  });
  // Snap by direction and speed, not by where the drag happened to end:
  // one deliberate upward swipe opens the sheet fully, and a downward swipe
  // steps back down (a flick from full dismisses in one gesture).
  const endSheetDrag = () => {
    if (!dragStart) return;
    const now = performance.now();
    const dy = dragStart.y - dragLast.y;                 // > 0 means swiped up
    const speed = Math.abs(dy) / Math.max(1, now - dragStart.t);  // px per ms
    const from = sheetSnap;
    dragStart = null;
    if (Math.abs(dy) < 32) { sidebarEl.style.height = ""; return; }  // a tap, not a swipe
    if (dy > 0) {
      setSheetSnap("full");
    } else if (from === "full") {
      setSheetSnap(speed > 0.5 || -dy > 150 ? "peek" : "half");
    } else {
      setSheetSnap("peek");
    }
  };
  sheetHandle.addEventListener("pointerup", endSheetDrag);
  sheetHandle.addEventListener("pointercancel", endSheetDrag);
}
const panelToggleBtn = $("panelToggle");
if (window.matchMedia("(max-height: 500px) and (min-width: 601px)").matches) {
  document.body.classList.add("panel-collapsed"); // landscape phones: map first, Panel opens cases
  if (panelToggleBtn) panelToggleBtn.setAttribute("aria-expanded", "false");
}
if (panelToggleBtn) {
  panelToggleBtn.addEventListener("click", () => {
    const collapsed = document.body.classList.toggle("panel-collapsed");
    panelToggleBtn.setAttribute("aria-expanded", String(!collapsed));
  });
}
window.matchMedia("(max-width: 600px)").addEventListener?.("change", ev => {
  if (!ev.matches) setSheetSnap("peek");
});
setSheetSnap("peek");

// ---------------------------------------------------------------------------
// Performance mode: lighter rendering for low-power devices. Visual only —
// every number on screen still comes from the model.
// ---------------------------------------------------------------------------
function setPerfMode(on){
  perfMode = on;
  perfRenderCap = on ? 400 : Infinity;
  const b = $("perfToggle");
  if (b) { b.setAttribute("aria-pressed", String(on)); b.classList.toggle("active", on); }
  if (renderer) renderer.setPixelRatio(on ? 1 : Math.min(window.devicePixelRatio || 1, 2));
  if (treesGroup) treesGroup.visible = on ? false : $("showTrees").checked;
  if (contoursGroup) contoursGroup.visible = on ? false : $("showContours").checked;
  resizeGL();
  forceRenderFrames = 5;
}
$("perfToggle")?.addEventListener("click", () => setPerfMode(!perfMode));
const layersBtn = $("layersBtn");
const moreBtn = $("moreBtn");
function closeCamPresets(){
  document.body.classList.remove("cam-open");
  $("camBtn")?.setAttribute("aria-expanded", "false");
}
function closeMenus(){
  document.body.classList.remove("layers-open", "more-open");
  if (layersBtn) layersBtn.setAttribute("aria-expanded", "false");
  if (moreBtn) moreBtn.setAttribute("aria-expanded", "false");
  syncScaleLift();
}
// The scale bar sits above the dock; an open menu pushes it up so it is never
// covered (the menu's height is only known at run time).
function syncScaleLift(){
  // How far the open menu reaches above the dock: the scale bar is lifted by
  // exactly that, so it is never covered (heights are only known at runtime).
  const open = document.body.classList.contains("more-open") ? $("moreMenu")
    : document.body.classList.contains("layers-open") ? $("togglesGroup") : null;
  let lift = 0;
  if (open && isPhoneLayout()) {
    const dock = document.querySelector(".dock");
    if (dock) lift = Math.max(0, Math.round(dock.getBoundingClientRect().top - open.getBoundingClientRect().top) + 8);
  }
  document.documentElement.style.setProperty("--menuH", lift + "px");
}
// One window at a time: every popover/panel opener closes the rest first, so
// a phone never stacks menus, camera presets, traits or the sheet on top of
// each other. `except` keeps the window that is being opened.
function closePopovers(except = ""){
  if (except !== "layers" && except !== "more") closeMenus();
  if (except !== "cam") closeCamPresets();
  if (except !== "traits" && $("agentPanel") && !$("agentPanel").hidden) hideAgentPanel();
  if (except !== "help") {
    const hp = $("helpPanel");
    if (hp && !hp.hidden) { hp.hidden = true; $("helpBtn")?.setAttribute("aria-expanded", "false"); }
  }
  if (except !== "sheet" && isPhoneLayout() && sheetSnap !== "peek") setSheetSnap("peek");
}
if (layersBtn || moreBtn) {
  layersBtn?.addEventListener("click", () => {
    closePopovers("layers");
    const open = document.body.classList.toggle("layers-open");
    document.body.classList.remove("more-open");
    layersBtn.setAttribute("aria-expanded", String(open));
    if (moreBtn) moreBtn.setAttribute("aria-expanded", "false");
    syncScaleLift();
  });
  moreBtn?.addEventListener("click", () => {
    closePopovers("more");
    const open = document.body.classList.toggle("more-open");
    document.body.classList.remove("layers-open");
    moreBtn.setAttribute("aria-expanded", String(open));
    if (layersBtn) layersBtn.setAttribute("aria-expanded", "false");
    syncScaleLift();
  });
  document.addEventListener("keydown", ev => {
    if (ev.key === "Escape") closeMenus();
  });
}
// Tapping the map dismisses whatever window floats over it.
$("stage")?.addEventListener("pointerdown", ev => {
  if (ev.target.closest(".stagebar")) return;
  closeMenus();
  closeCamPresets();
}, {passive: true});
// The phone layout is width <= 600 OR a short landscape screen (the same
// two queries the CSS uses); width alone misses an 844px-wide phone held sideways.
function isPhoneLayout(){
  return window.matchMedia("(max-width: 600px)").matches ||
    window.matchMedia("(max-height: 500px) and (min-width: 601px)").matches;
}
// ---------------------------------------------------------------------------
// Phone layout: the bottom bar keeps only Play, Speed and More. Reset moves
// into More, the layer toggles live inside it (so no separate Layers button),
// and the camera presets collapse behind one View button. Nodes are moved,
// never duplicated, so every id and listener survives.
// ---------------------------------------------------------------------------
// ---------------------------------------------------------------------------
// Map | Charts: the stage shows one or the other, crossfading between them.
// The simulation keeps running in both (the charts are fed by the same
// snapshots), so switching never restarts a run.
// ---------------------------------------------------------------------------
function setStageView(name){
  const charts = name === "charts";
  document.body.classList.toggle("chartsView", charts);
  // The stage switch is a window change too: floating menus belong to the map.
  closeMenus();
  closeCamPresets();
  $("tabMap")?.setAttribute("aria-selected", String(!charts));
  $("tabCharts")?.setAttribute("aria-selected", String(charts));
  // The Map view is the working/analysis space (its side panel); the Charts
  // view is the clean story, so the panel steps aside for it.
  if (charts) {
    // Repaint what can only measure itself while visible: hidden canvases
    // otherwise keep the fallback size and stretch when shown.
    renderRouteChoices(true);
    renderHeat();
    renderSpatialFlow(true);
    if (profileView) renderAgentPanel(profileView, true);
  }
}
$("tabMap")?.addEventListener("click", () => setStageView("map"));
$("tabCharts")?.addEventListener("click", () => setStageView("charts"));
document.querySelector(".viewTabs")?.addEventListener("keydown", ev => {
  if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
  ev.preventDefault();
  const next = document.body.classList.contains("chartsView") ? "map" : "charts";
  setStageView(next);
  $(next === "map" ? "tabMap" : "tabCharts")?.focus();
});
// ---------------------------------------------------------------------------
// Analysis tabs: All is one long page with every chart; each agent tab shows
// only that agent's charts (their heat map, lane flow, route card, walk tally
// and sparkline). Selecting an agent also isolates them on the map, so the tab
// and the view always agree - the old Profile control now has no job.
// ---------------------------------------------------------------------------
let profileView = "";
// One line on a phone: the seven tabs share the width, so each gets a short
// label (the full name stays the accessible name via aria-label).
function tabShortName(name){
  if (name === "All walkers") return "All";
  if (name === "Sexual Minority") return "S.M.";
  return name;
}
function buildProfileTabs(){
  const nav = $("analysisNav"), views = $("analysisViews");
  if (!nav || !views) return;
  const tab = (label, name, tone) =>
    `<button type="button" role="tab" id="nav-${label || "all"}" data-profile="${esc(label)}" ` +
    `aria-label="${esc(name)}" aria-selected="${label ? "false" : "true"}" aria-controls="view-${label || "all"}"` +
    `${label ? ' tabindex="-1"' : ""}>` +
    `${tone ? `<span class="pDot" style="background:${tone}"></span>` : ""}` +
    `<span class="tabFull">${esc(name)}</span>` +
    `<span class="tabShort" aria-hidden="true">${esc(tabShortName(name))}</span></button>`;
  nav.innerHTML = tab("", "All walkers", "") +
    personas.map(p => tab(p.label, p.name, p.tone)).join("");
  views.insertAdjacentHTML("beforeend", personas.map(p => `
    <section role="tabpanel" id="view-${esc(p.label)}" aria-labelledby="nav-${esc(p.label)}" tabindex="0" hidden>
      <div class="agHead"><span class="pDot" style="background:${p.tone}"></span>
        <h3>${esc(p.name)}</h3><p class="agArch">${esc(p.archetype || "")}</p></div>
      <div class="agStats" role="list" aria-label="${esc(p.name)}: live totals"></div>
      <div class="viewGrid">
        <section class="chartCard" aria-label="Where ${esc(p.name)} walked">
          <div class="agHeat"><canvas class="agHeatCanvas" role="img" aria-label="Grid heat map of the lanes ${esc(p.name)} used"></canvas></div>
        </section>
        <section class="chartCard" aria-label="Lane flow for ${esc(p.name)}"><div class="agFlow"></div></section>
      </div>
      <div class="agRoute"></div>
      <section class="chartCard agSparkCard" aria-label="${esc(p.name)} walking over time">
        <h4 class="cardTitle">Walking over time</h4>
        <svg class="agSpark" viewBox="0 0 260 40" preserveAspectRatio="none" aria-hidden="true"></svg>
      </section>
    </section>`).join(""));
}
function setProfileView(label){
  profileView = label || "";
  for (const b of document.querySelectorAll("#analysisNav [data-profile]")) {
    const on = b.dataset.profile === profileView;
    b.setAttribute("aria-selected", String(on));
    b.tabIndex = on ? 0 : -1;
  }
  const all = $("view-all");
  if (all) all.hidden = !!profileView;
  for (const p of personas) {
    const sec = $(`view-${p.label}`);
    if (sec) sec.hidden = p.label !== profileView;
  }
  setIsolateProfile(profileView || null);
  if (profileView) renderAgentPanel(profileView, true);
}
let agRouteAt = 0;
function renderAgentPanel(label, force = false){
  const sec = $(`view-${label}`);
  if (!sec || sec.hidden || !snapshot) return;
  const p = personas.find(x => x.label === label) || {name: label, tone: "#555"};
  const s = ((snapshot.stats && snapshot.stats.profiles) || {})[label] || {};
  const a = anState.data || {};
  const beh = ((a.behaviour || {}).profiles || []).find(r => r.label === label) || {};
  const rel = ((a.reliability || {}).profiles || []).find(r => r.label === label) || {};
  const mean = beh.mean_travel_min ?? rel.mean_travel_min ?? s.mean_travel_min;
  const half = beh.ci95_half ?? rel.ci95_half;
  const tiles = [
    ["Walking now", s.active ?? "–", ""],
    ["Arrived", s.arrived ?? "–", ""],
    ["Mean walk", mean == null ? "–" : Number(mean).toFixed(1), "min"],
    ["95 % half", half == null ? "–" : `± ${Number(half).toFixed(2)}`, "min"],
    ["Median", beh.median_travel_min ?? "–", "min"],
    ["Speed", beh.mean_speed ?? "–", "m/min"],
    ["Unlit share", beh.unlit_share == null ? "–" : (100 * Number(beh.unlit_share)).toFixed(1), "%"],
  ];
  const stats = sec.querySelector(".agStats");
  if (stats) {
    stats.innerHTML = tiles.map(([k, v, u]) =>
      `<div class="agTile" role="listitem"><span class="k">${k}</span>` +
      `<b>${esc(String(v))}${u ? `<small> ${u}</small>` : ""}</b></div>`).join("");
  }
  const loads = (snapshot.loadsByProfile || {})[label] || [];
  drawHeatGrid(sec.querySelector(".agHeatCanvas"), loads, heatRampFor(label));
  const flowHost = sec.querySelector(".agFlow");
  if (flowHost) {
    const ramp = heatRampFor(label);
    const f = flowMapSVG(loads, "", ramp);
    flowHost.innerHTML = `<h4 class="cardTitle">Lane flow</h4>` +
      `<div class="spMapWrap">${f.svg}</div>` + graduatedLegend(f.maxLoad, ramp) +
      (!f.maxLoad ? `<p class="cardNote" data-empty>No walks yet.</p>` : "");
  }
  const now = performance.now();
  const routeHost = sec.querySelector(".agRoute");
  if (routeHost && (force || now - agRouteAt > 3000)) {
    agRouteAt = now;
    const row = routeAnalysis().rows.find(r => r.p.label === label);
    routeHost.innerHTML = row && row.count
      ? routeCardHTML(row, (snapshot.params && snapshot.params.profiles) || {})
      : "";
  }
  const spark = sec.querySelector(".agSpark");
  if (spark) {
    const vals = profileSeries[label] || [];
    spark.innerHTML = vals.length > 1
      ? `<path style="stroke:${p.tone}" d="${sparkD(vals, 260, 40)}"/>`
      : `<text x="0" y="24" style="font-size:10px;fill:var(--faint)">Walking history appears as the run advances.</text>`;
  }
}
// The header's metadata is read from the same state the rest of the page
// shows - nothing is invented when a value is missing.
function updateAnalysisHeader(){
  const exp = $("anExperiment"), sc = $("anScenario");
  const st = $("anStatus"), up = $("anUpdated");
  if (!exp) return;
  exp.textContent = snapshot
    ? `${activeCase ? activeCase.name : snapshot.scenario} · seed ${snapshot.seed}`
    : "–";
  if (sc) sc.textContent = snapshot
    ? ((meta?.cases || []).find(c => c.scenario === snapshot.scenario && c.trips === snapshot.trips)?.name || snapshot.scenario)
    : "–";
  if (st) st.textContent = $("runState")?.textContent || "Ready";
  if (up) up.textContent = snapshot ? fmtMinute(snapshot.minute) : "–";
}
// Per-view renderers for the /api/analysis payload: each view owns its
// containers, so a later view can never overwrite an earlier one's numbers.
function anHistCard(host, {no, title, note, hist, stats = "", tone = "#0072B2", unit = ""}){
  if (!host) return;
  const has = hist && hist.counts && hist.counts.length;
  host.innerHTML = cardHead({
    no, title, note, source: "Mesa simulation output", unit,
  }) + (has
    ? anSvgHistogram(hist.bins, hist.counts, tone) + (stats ? `<p class="anLine">${stats}</p>` : "")
    : `<p class="cardNote" data-empty>No arrivals yet - the histograms appear as walkers finish.</p>`);
}
// A new run must not inherit the previous run's cards. It is repainted with
// the empty payload (the same empty states a t=0 analysis render shows) and
// refilled by the next (throttled) analysis render.
function clearAnalysisViews(){
  anPaintView("movement", {
    movement: {travel: {bins: [], counts: []}, speed: {bins: [], counts: []}},
    behaviour: {profiles: []},
  });
  anPaintView("morphology", {morphology: {lanes: [], width_vs_density: {rho: null, n: 0},
    betweenness_vs_count: {rho: null, n: 0}}});
  anPaintView("behaviour", {behaviour: {kruskal: {H: null, df: null, n: 0}}});
  anPaintView("spatial", {morphology: {lanes: []}});
  anPaintView("comparison", {compare: null});
  anPaintView("reliability", {});
  spState.last = 0;  // the flow map repaints from the fresh run, no stale lanes
}
function anPaintView(name, payload){
  if (!payload) return;
  if (name === "morphology") {
    const mo = payload.morphology || {};
    const lanes = mo.lanes || [];
    const scatterCard = (host, {no, title, note, xKey, yKey, unitX, unitY, rho, n, tone}) => {
      if (!host) return;
      host.innerHTML = cardHead({
        no, title, note, source: "Mesa simulation output", unit: `${unitX} × ${unitY}`,
      }) + (lanes.length
        ? anSvgScatter(lanes, xKey, yKey, tone)
        : `<p class="cardNote" data-empty>No lane has carried a walker yet.</p>`) +
        (rho == null
          ? `<p class="anLine">Rank correlation unavailable (n = ${n}).</p>`
          : `<p class="anLine">Spearman rho ${rho} (n = ${n}). The tested p-value is in the R report.</p>`);
    };
    const wd = mo.width_vs_density || {}, bc = mo.betweenness_vs_count || {};
    scatterCard($("moWidth"), {
      no: "MORPHOLOGY / 01", title: "Lane width vs walker density",
      note: "Does a wider lane carry walkers more thinly? Each point is one used lane.",
      xKey: "width", yKey: "density", unitX: "m", unitY: "walkers/m²",
      rho: wd.rho, n: wd.n, tone: "#0072B2",
    });
    scatterCard($("moBetweenness"), {
      no: "MORPHOLOGY / 02", title: "Betweenness vs walkers",
      note: "Do lanes that connect more of the network carry more walking?",
      xKey: "betweenness", yKey: "count", unitX: "centrality", unitY: "walkers",
      rho: bc.rho, n: bc.n, tone: "#009E73",
    });
    const host = $("moLanes");
    if (host) {
      const top = [...lanes].sort((a, b) => b.count - a.count).slice(0, 10);
      host.innerHTML = cardHead({
        no: "MORPHOLOGY / 03", title: "Busiest lanes",
        note: "The ten lanes with the most walkers, with their modelled width (OSM-measured where tagged, class fallback otherwise) and density. Hover a lane for its junction pair.",
        source: "Mesa simulation output", unit: "walkers · m · walkers/m²",
      }) + (top.length
        ? `<div class="anTableScroll"><table class="anTable"><thead><tr><th>Lane</th><th>width</th><th>walkers</th>` +
          `<th>density</th><th>betweenness</th></tr></thead><tbody>` +
          top.map((r, i) => `<tr><td title="${esc(r.u)}-${esc(r.v)}">Lane ${i + 1}</td><td>${r.width}</td>` +
            `<td>${r.count}</td><td>${r.density}</td><td>${r.betweenness}</td></tr>`).join("") +
          `</tbody></table></div>`
        : `<p class="cardNote" data-empty>No lane has carried a walker yet.</p>`);
    }
  }
  if (name === "behaviour") {
    // The H statistic only - the tested p-value is the R pipeline's, and the
    // card says so instead of implying the page computed one.
    const k = ((payload.behaviour || {}).kruskal) || {};
    const host = $("bhKruskal");
    if (host) {
      host.innerHTML = cardHead({
        no: "BEHAVIOUR / 02", title: "Kruskal-Wallis H",
        note: "One rank test across the six profiles' arrival travel times: large H means they differ by more than chance.",
        source: "Mesa simulation output", unit: "H statistic",
      }) + (k.H == null || !k.n
        ? `<p class="cardNote" data-empty>Not enough arrivals for a Kruskal-Wallis test yet (n = ${k.n ?? 0}).</p>`
        : `<p class="anLine">H = <b>${k.H}</b> · df ${k.df} · n ${k.n}</p>` +
          `<p class="anSub">The tested p-value is in the R report.</p>`);
    }
  }
  if (name === "spatial") {
    // Rankings over the same per-lane table the Morphology view plots: one
    // computation on the server, several readings here.
    const lanes = ((payload.morphology || {}).lanes) || [];
    const rankCard = (host, {no, title, note, score, fmt, unit}) => {
      if (!host) return;
      const top = [...lanes].sort((a, b) => score(b) - score(a)).slice(0, 8);
      host.innerHTML = cardHead({
        no, title, note, source: "Mesa simulation output", unit,
      }) + (top.length
        ? `<ol class="spRank">` + top.map(r =>
            `<li><span class="spName">${esc(pointLabel(r.u))} → ${esc(pointLabel(r.v))}</span>` +
            `<b>${fmt(r)}</b></li>`).join("") + `</ol>`
        : `<p class="cardNote" data-empty>No lane has carried a walker yet.</p>`);
    };
    rankCard($("spCentrality"), {
      no: "SPATIAL / 02", title: "Centrality",
      note: "Lanes ranked by betweenness: how much of the network's shortest paths run through them.",
      score: r => r.betweenness || 0,
      fmt: r => (r.betweenness || 0).toFixed(3),
      unit: "betweenness",
    });
    rankCard($("spBottlenecks"), {
      no: "SPATIAL / 03", title: "Bottlenecks",
      note: "Lanes ranked by walkers per metre of width: a narrow lane carrying many walkers ranks high.",
      score: r => (r.count || 0) / Math.max(0.1, r.width || 0),
      fmt: r => `${((r.count || 0) / Math.max(0.1, r.width || 0)).toFixed(1)} /m`,
      unit: "walkers per metre",
    });
  }
  if (name === "comparison") {
    // Baseline vs current, without good/bad colouring: the dots are exact
    // values, the bar only connects them, and every difference is printed.
    const c = payload.compare;
    const chart = $("cmpChart"), desc = $("cmpDescribe"), empty = $("cmpEmpty");
    if (!chart || !desc || !empty) return;
    if (!c) {
      chart.innerHTML = "";
      desc.innerHTML = "";
      empty.innerHTML = cardHead({
        no: "COMPARISON", title: "Baseline vs current",
        note: "The previous run is kept when the scenario or seed changes.",
      }) + `<p class="cardNote" data-empty>No comparison run yet - switch scenario or replay to start one.</p>`;
      return;
    }
    empty.innerHTML = "";
    const p = c.previous || {}, n = c.current || {};
    const fmt = (v, d = 1) => v == null ? "–" : Number(v).toFixed(d);
    const rows = [
      {label: "Arrived", base: p.arrived, now: n.arrived, d: 0},
      {label: "Mean travel", base: p.mean_travel_min, now: n.mean_travel_min, d: 2},
      {label: "Minute", base: p.minute, now: n.minute, d: 1},
    ];
    const W = AN_W, rowH = 56, top = 16;
    const H = top + rows.length * rowH;
    const x0 = 168, x1 = W - 150;
    let body = "";
    rows.forEach((r, i) => {
      const y = top + i * rowH + 20;
      body += `<text x="0" y="${y + 4}" style="font-size:12px;font-weight:650;fill:var(--ink-soft)">${esc(r.label)}</text>`;
      if (r.base == null || r.now == null) {
        body += `<text x="${x0}" y="${y + 4}" style="font-size:11px;fill:var(--faint)">no arrivals yet</text>`;
        return;
      }
      const max = Math.max(r.base, r.now, 1e-9);
      const bx = x0 + (r.base / max) * (x1 - x0);
      const nx = x0 + (r.now / max) * (x1 - x0);
      const diff = r.now - r.base;
      const pct = r.base ? (100 * diff / Math.abs(r.base)) : null;
      body += `<line x1="${bx.toFixed(1)}" y1="${y}" x2="${nx.toFixed(1)}" y2="${y}" style="stroke:var(--line);stroke-width:3"/>` +
        `<circle cx="${bx.toFixed(1)}" cy="${y}" r="4" style="fill:var(--ink)"/>` +
        `<circle cx="${nx.toFixed(1)}" cy="${y}" r="5.5" style="fill:var(--ui-accent)"/>` +
        `<text x="${W}" y="${y + 4}" text-anchor="end" style="font-size:11px;fill:var(--muted);font-variant-numeric:tabular-nums">` +
        `${fmt(r.base, r.d)} → ${fmt(r.now, r.d)} (${diff >= 0 ? "+" : ""}${fmt(diff, r.d)}` +
        `${pct == null ? "" : `, ${pct >= 0 ? "+" : ""}${pct.toFixed(0)} %`})</text>`;
    });
    chart.innerHTML = cardHead({
      no: "COMPARISON / 01", title: "Baseline vs current",
      note: "One row per measure; the left dot is the baseline run, the right dot the current one.",
      source: "Mesa simulation output", unit: "walkers · minutes",
    }) + `<svg class="anChart dumbbell" viewBox="0 0 ${W} ${H}" role="img" ` +
      `aria-label="Dumbbell comparison: previous and current run for arrivals, mean travel time and minute">${body}</svg>`;
    desc.innerHTML = cardHead({
      no: "COMPARISON / 02", title: "The two runs",
      note: activeCase ? `${activeCase.no} · ${activeCase.name} - ${activeCase.brief}` : "",
      source: "Mesa simulation output",
    }) +
      `<p class="anLine">Baseline: ${esc(p.scenario)} seed ${p.seed} · ${p.arrived} arrived · mean ${fmt(p.mean_travel_min, 2)} min</p>` +
      `<p class="anLine">Current: ${esc(n.scenario)} seed ${n.seed} · ${n.arrived} arrived · mean ${fmt(n.mean_travel_min, 2)} min</p>` +
      `<p class="anSub">A square is a run, not a judgement: no change is coloured good or bad.</p>`;
    // Lane overlap: each dot is one lane, its position the two runs' entries.
    // Colour is categorical (shared / baseline-only / current-only), not a
    // judgement.
    const lanes = c.lanes;
    if (lanes && Array.isArray(lanes.baseline) && lanes.baseline.length) {
      const W = AN_W, H = 240, pad = 36;
      const maxL = Math.max(1, ...lanes.baseline, ...lanes.current);
      const X = v => pad + (v / maxL) * (W - 2 * pad - 10);
      const Y = v => H - pad - (v / maxL) * (H - 2 * pad);
      let dots = "";
      for (let i = 0; i < lanes.baseline.length; i++) {
        const a = lanes.baseline[i], b = lanes.current[i];
        if (!a && !b) continue;
        const tone = a > 0 && b > 0 ? "#009E73" : a > 0 ? "#0072B2" : "#D55E00";
        dots += `<circle cx="${X(a).toFixed(1)}" cy="${Y(b).toFixed(1)}" r="2.6" style="fill:${tone}" opacity=".75"><title>lane ${i + 1}: baseline ${a} - current ${b}</title></circle>`;
      }
      const sp = lanes.spearman || {};
      chart.innerHTML += cardHead({
        no: "COMPARISON / 03", title: "Lane overlap",
        note: "Each dot is one lane: baseline entries on x, current entries on y. Dots on the dashed diagonal were used equally in both runs.",
        source: "Mesa simulation output", unit: "walker entries",
      }) +
        `<svg class="anChart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Lane overlap scatter between the baseline and the current run">` +
        `<line x1="${X(0)}" y1="${Y(0)}" x2="${X(maxL)}" y2="${Y(maxL)}" style="stroke:var(--line-2);stroke-dasharray:4 4"/>` +
        `<line x1="${pad}" y1="${H - pad}" x2="${W - pad - 10}" y2="${H - pad}" style="stroke:var(--line)"/>` +
        `<line x1="${pad}" y1="${pad - 12}" x2="${pad}" y2="${H - pad}" style="stroke:var(--line)"/>` +
        dots +
        `<text x="${W - pad}" y="${H - 12}" text-anchor="end" style="font-size:11px;fill:var(--muted)">baseline entries →</text>` +
        `<text x="4" y="${pad - 16}" style="font-size:11px;fill:var(--muted)">current ↑</text>` +
        `</svg>` +
        `<p class="anLine">${lanes.used_both} lanes used by both · ${lanes.baseline_only} baseline only · ` +
        `${lanes.current_only} current only · Jaccard ${lanes.jaccard ?? "–"} · ρ ${sp.rho ?? "–"}</p>` +
        `<p class="anSub">Green: both runs · blue: baseline only · orange: current only. Rank correlation over lanes: ${sp.rho ?? "–"} (n = ${sp.n ?? 0}).</p>`;
    }
  }
  if (name === "reliability") {
    const rel = payload.reliability || {};
    const rows = rel.profiles || [];
    const k = ((payload.behaviour || {}).kruskal) || {};
    const mo = payload.morphology || {};
    const wd = mo.width_vs_density || {}, bc = mo.betweenness_vs_count || {};
    const ci = $("rlCI");
    if (ci) {
      // One dot per profile with arrivals and a whisker for its 95 % half-width;
      // all rows share one scale so the whiskers can be compared by eye.
      const W = AN_W, rowH = 30, top = 14;
      const H = top + Math.max(1, rows.length) * rowH + 8;
      const x0 = 168, x1 = W - 128;
      const max = rows.reduce((m, r) =>
        Math.max(m, (r.mean_travel_min || 0) + (r.ci95_half || 0)), 1e-9);
      const X = v => x0 + (v / max) * (x1 - x0);
      const body = rows.map((r, i) => {
        const y = top + i * rowH + 11;
        const m = r.mean_travel_min || 0;
        const half = r.ci95_half == null ? 0 : r.ci95_half;
        const p = personas.find(q => q.label === r.label) || {name: r.label, tone: "#555"};
        return `<circle cx="6" cy="${y}" r="4" style="fill:${p.tone}"/>` +
          `<text x="16" y="${y + 4}" style="font-size:12px;fill:var(--ink-soft)">${esc(p.name)}</text>` +
          `<line x1="${X(Math.max(0, m - half)).toFixed(1)}" y1="${y}" x2="${X(m + half).toFixed(1)}" y2="${y}" style="stroke:var(--ink-soft);stroke-width:2"/>` +
          `<circle cx="${X(m).toFixed(1)}" cy="${y}" r="4.5" style="fill:var(--ui-accent)"><title>${esc(r.label)}: n ${r.n}</title></circle>` +
          `<text x="${W}" y="${y + 4}" text-anchor="end" style="font-size:11px;fill:var(--muted);font-variant-numeric:tabular-nums">` +
          `${m.toFixed(2)} ± ${half.toFixed(2)}</text>`;
      }).join("");
      ci.innerHTML = cardHead({
        no: "RELIABILITY / 01", title: "Mean travel ± 95 % half-width",
        note: "One dot per profile with arrivals; the whisker is the 95 % half-width of its mean, all rows on one scale.",
        source: "Mesa simulation output", unit: "minutes",
      }) + (rows.length
        ? `<svg class="anChart" viewBox="0 0 ${W} ${H}" role="img" ` +
          `aria-label="Dot-whisker of mean travel time per profile with 95 % half-widths">${body}</svg>`
        : `<p class="cardNote" data-empty>No profile has arrived yet.</p>`);
    }
    const st = $("rlStats");
    if (st) {
      const row = (label, value, def) =>
        `<tr><td><b>${label}</b></td><td>${value}</td><td class="anSub">${def}</td></tr>`;
      st.innerHTML = cardHead({
        no: "RELIABILITY / 02", title: "Statistics",
        note: "Each value with what it tests and on how many walkers or lanes.",
        source: "Mesa simulation output",
      }) + `<table class="anTable"><tbody>` +
        row("Kruskal-Wallis H", k.H ?? "–",
          `rank test of travel time across profiles · df ${k.df ?? "–"} · n ${k.n ?? 0}`) +
        row("Spearman rho", wd.rho ?? "–", `lane width ↔ walker density · n ${wd.n ?? 0}`) +
        row("Spearman rho", bc.rho ?? "–", `lane betweenness ↔ walkers · n ${bc.n ?? 0}`) +
        `</tbody></table>` +
        `<p class="anSub">The tested p-values are in the R report - this page prints statistics, not significance.</p>`;
    }
    const statement = $("rlStatement");
    if (statement) {
      statement.innerHTML = cardHead({
        no: "RELIABILITY / 03", title: "What this run is",
        source: "Mesa simulation output",
      }) +
        `<p class="anLine">Evidence status: not calibrated, not validated - no field observations of Kapan pedestrians exist yet. Weights are expert priors; see the evidence register.</p>` +
        `<p class="anSub">${esc(rel.note || "")}</p>`;
    }
  }
  if (name === "movement") {
    const m = payload.movement || {};
    anHistCard($("mvTravel"), {
      no: "MOVEMENT / 01", title: "Travel time",
      note: "Minutes walked per arrived trip.",
      hist: m.travel, tone: "#0072B2", unit: "minutes",
      stats: m.mean_travel_min == null ? "" :
        `mean ${m.mean_travel_min} min · median ${m.median_travel_min} min · p90 ${m.p90_travel_min} min`,
    });
    anHistCard($("mvSpeed"), {
      no: "MOVEMENT / 02", title: "Walking speed",
      note: "Metres per minute of arrived walkers.",
      hist: m.speed, tone: "#009E73", unit: "m/min",
    });
    const rows = (payload.behaviour && payload.behaviour.profiles) || [];
    const host = $("mvProfiles");
    if (host) {
      host.innerHTML = cardHead({
        no: "MOVEMENT / 03", title: "By profile",
        note: "Arrived walkers per profile: sample size, mean travel time with its 95 % half-width, median, speed and unlit share.",
        source: "Mesa simulation output", unit: "minutes · m/min · share",
      }) + (rows.length
        ? `<table class="anTable"><thead><tr><th>Profile</th><th>n</th><th>mean ± 95 %</th>` +
          `<th>median</th><th>speed</th><th>unlit</th></tr></thead><tbody>` +
          rows.map(r => `<tr><td>${esc(r.label)}</td><td>${r.n}</td>` +
            `<td>${r.mean_travel_min}${r.ci95_half == null ? "" : " ± " + r.ci95_half}</td>` +
            `<td>${r.median_travel_min}</td><td>${r.mean_speed}</td>` +
            `<td>${(Number(r.unlit_share) * 100).toFixed(1)} %</td></tr>`).join("") +
          `</tbody></table>`
        : `<p class="cardNote" data-empty>No profile has arrived yet.</p>`);
    }
  }
}
$("analysisNav")?.addEventListener("click", ev => {
  const tab = ev.target.closest("[data-profile]");
  if (tab) setProfileView(tab.dataset.profile);
});
$("analysisNav")?.addEventListener("keydown", ev => {
  const tabs = [...document.querySelectorAll("#analysisNav [data-profile]")];
  if (!tabs.length) return;
  if (ev.key === "Home" || ev.key === "End") {
    ev.preventDefault();
    const edge = tabs[ev.key === "Home" ? 0 : tabs.length - 1];
    setProfileView(edge.dataset.profile);
    edge.focus();
    return;
  }
  if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
  ev.preventDefault();
  const i = Math.max(0, tabs.findIndex(t => t.dataset.profile === profileView));
  const next = tabs[(i + (ev.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
  setProfileView(next.dataset.profile);
  next.focus();
});
const phoneLayoutMQ = window.matchMedia(
  "(max-width: 600px), (max-height: 500px) and (min-width: 601px)");
const transportEl = document.querySelector(".transport");
const dockEl = document.querySelector(".dock");
function layoutPhoneBar(){
  // Local lookups so this can also run early (the Agents/? buttons are made
  // mid-script, before the layout consts exist): nothing here is TDZ-bound.
  const phone = isPhoneLayout();
  const transportEl = document.querySelector(".transport"), dockEl = document.querySelector(".dock");
  const reset = $("resetBtn"), layers = $("layersBtn"), toggles = $("togglesGroup"),
        more = $("moreMenu"), cases = $("caseList"), casesTitle = $("casesTitle"),
        layersBlock = $("layersBlock"), layersHost = $("layersHost"),
        stats = document.querySelector(".stats"), agents = $("agentsBtn"),
        satToggleBtn = $("satToggle"),
        people = $("peopleBlock"), aside = $("sidebar"),
        sheetLabel = document.querySelector("#sheetHandle .sheetLabel");
  if (!reset || !more || !toggles || !transportEl) return;
  // The stage runs under the bottom dock; overlays anchor from its height.
  document.documentElement.style.setProperty("--dockH", (dockEl ? dockEl.offsetHeight : 0) + "px");
  // The behaviour editor lives with People at every size (the wordmark is the
  // entry point the author preferred on the phone).
  if (agents && people) {
    const sum = people.querySelector("summary");
    agents.innerHTML = '<span class="agBig">Agents</span>' +
      '<span class="agSub">Edit behaviour <span aria-hidden="true">→</span></span>';
    if (sum && agents.previousElementSibling !== sum) sum.after(agents);
  }
  if (phone) {
    if (reset.parentElement !== more) more.prepend(reset);
    if (layers) layers.hidden = true;
    // Scenarios sit beside Play so a visitor can try the cases without
    // opening the sheet; the sheet keeps people and layers.
    const play = $("playBtn");
    if (cases && play && cases.parentElement !== transportEl) transportEl.insertBefore(cases, play.nextSibling);
    if (casesTitle) casesTitle.hidden = true;
    if (cases) { cases.setAttribute("aria-label", "Scenarios"); cases.removeAttribute("aria-labelledby"); }
    // Phones have no floating inset; keep its satellite-view action in More.
    if (satToggleBtn && satToggleBtn.parentElement !== more) more.appendChild(satToggleBtn);
    if (satToggleBtn) {
      satToggleBtn.textContent = "Satellite view";
      satToggleBtn.title = "Open side-by-side satellite view";
      satToggleBtn.setAttribute("aria-label", "Open side-by-side satellite view");
    }
    if (layersBlock) layersBlock.hidden = false;
    if (layersHost && toggles.parentElement !== layersHost) layersHost.appendChild(toggles);
    // The headline numbers ride in the sheet's handle row, right of its label.
    if (stats && aside && stats.parentElement !== aside) {
      aside.insertBefore(stats, $("sheetHandle")?.nextSibling || null);
    }
    if (sheetLabel) sheetLabel.textContent = "People & layers";
  } else {
    const speedWrap = transportEl.querySelector(".simSpeedWrap");
    if (reset.parentElement !== transportEl) transportEl.insertBefore(reset, speedWrap);
    if (layers) layers.hidden = false;
    if (cases && casesTitle) casesTitle.after(cases);
    if (casesTitle) casesTitle.hidden = false;
    if (cases) { cases.setAttribute("aria-labelledby", "casesTitle"); cases.removeAttribute("aria-label"); }
    if (satToggleBtn && satToggleBtn.parentElement === more) toggles.appendChild(satToggleBtn);
    if (satToggleBtn) {
      satToggleBtn.textContent = "Mini map";
      satToggleBtn.title = "Satellite mini map";
      satToggleBtn.setAttribute("aria-label", "Satellite mini map");
    }
    if (layersBlock) layersBlock.hidden = true;
    if (toggles.parentElement === layersHost && dockEl) dockEl.insertBefore(toggles, more);
    if (stats && dockEl && stats.parentElement !== dockEl) dockEl.insertBefore(stats, document.querySelector(".viewTabs"));
    if (sheetLabel) sheetLabel.textContent = "Cases, people & results";
  }
}
phoneLayoutMQ.addEventListener?.("change", layoutPhoneBar);
layoutPhoneBar();
const camBtn = $("camBtn");
camBtn?.addEventListener("click", () => {
  closePopovers("cam");
  const open = document.body.classList.toggle("cam-open");
  camBtn.setAttribute("aria-expanded", String(open));
});
for (const id of ["viewOrbit", "viewTop", "viewStreet", "viewFollow"]) {
  $(id)?.addEventListener("click", () => {
    document.body.classList.remove("cam-open");
    camBtn?.setAttribute("aria-expanded", "false");
  });
}
$("satToggle")?.addEventListener("click", () => {
  if (isPhoneLayout()) {
    // Phones: the tile steers both satellite surfaces - close the pane,
    // dismiss the mini inset, or open the half screen.
    if (document.body.classList.contains("splitView")) setSplitView(false);
    else if (document.body.classList.contains("sat-open")) {
      document.body.classList.remove("sat-open");
      mountCesiumHost();
      syncSatToggle();
      markDirty();
    } else setSplitView(true);
  } else {
    setMiniMap(!document.body.classList.contains("sat-open"));
  }
  closeMenus();
});
// The satellite inset is part of the map by default on desktop and tablet;
// the Layers entry still hides it (and the hide is remembered). Phones never
// show the inset - there the same entry (inside More) opens the side-by-side
// view instead.
let miniPref = "1";
try { miniPref = localStorage.getItem("kapanMiniMap") || "1"; } catch (e) {}
if (!isPhoneLayout() && miniPref !== "0") {
  document.body.classList.add("sat-open");
  $("satToggle")?.setAttribute("aria-pressed", "true");
  mountCesiumHost();
  markDirty();
}
function perfAutoDetect(){
  const hc = navigator.hardwareConcurrency || 8;
  return hc <= 4 || (navigator.deviceMemory && navigator.deviceMemory <= 4);
}

// ---------------------------------------------------------------------------
// Offline view (PWA): /sw.js caches the shell and the map data, and the last
// state the server sent is kept, so the app still opens without a network.
// The model runs in the Python server, so offline is read-only: the map and
// the last numbers are shown, nothing is stepped.
// ---------------------------------------------------------------------------
const OFFLINE_KEY = "kapanOfflineState";
let offlineMode = false, offlineSnapshot = null, lastRawSnapshot = null;
let offlineSavedAt = 0, offlineMetaJson = "";
function saveOfflineState(){
  if (offlineMode || !meta || !lastRawSnapshot) return;
  const now = Date.now();
  if (now - offlineSavedAt < 2000) return;   // snapshots arrive every tick; 2 s is plenty
  offlineSavedAt = now;
  try {
    // Meta never changes within a run, so it is serialised once.
    if (!offlineMetaJson) offlineMetaJson = JSON.stringify(meta);
    localStorage.setItem(OFFLINE_KEY, `{"meta":${offlineMetaJson},` +
      `"snapshot":${JSON.stringify(lastRawSnapshot)},"savedAt":${now}}`);
  } catch (e) { /* full or private storage: the offline view is simply unavailable */ }
}
function loadOfflineState(){
  try {
    const saved = JSON.parse(localStorage.getItem(OFFLINE_KEY) || "null");
    return saved && saved.meta && saved.snapshot ? saved : null;
  } catch (e) { return null; }
}
function showOfflineBar(saved){
  let el = $("offlineBar");
  if (!el) {
    el = document.createElement("div");
    el.id = "offlineBar";
    el.setAttribute("role", "status");
    document.body.appendChild(el);
  }
  const m = Math.round((saved && saved.snapshot && saved.snapshot.minute) || 0);
  el.innerHTML = `<span><b>Offline view</b> - the state received at t + ${m} min. ` +
    `The simulation server is unreachable, so the run is read-only.</span>` +
    `<button type="button" id="offlineRetry">Try again</button>`;
  el.hidden = false;
  $("offlineRetry")?.addEventListener("click", retryOnline);
}
function enterOfflineMode(){
  offlineMode = true;
  document.body.classList.add("offlineMode");
  for (const id of ["playBtn", "stepBtn", "resetBtn", "exportBtn", "figureBtn", "agentsBtn", "simSpeedSel"]) {
    const b = $(id);
    if (b) b.disabled = true;
  }
  document.querySelectorAll("#caseList .case").forEach(b => { b.disabled = true; });
  setRunState("Offline");
}
async function retryOnline(){
  const btn = $("offlineRetry");
  try {
    await api("/api/meta");
    location.reload();   // back online: rebuild the world from the live server
  } catch (e) {
    if (btn) btn.textContent = "Still unreachable";
  }
}
window.addEventListener("online", () => { if (offlineMode) retryOnline(); });
// The 2 s throttle may skip the newest snapshot; keep it when the page leaves.
window.addEventListener("pagehide", () => { if (!offlineMode) { offlineSavedAt = 0; saveOfflineState(); } });
// One small notice at a time (update available, idle warning): the text plus
// one action button, styled by its variant class.
function toastNote(id, cls, text, actionLabel, action){
  let el = document.getElementById(id);
  if (!el) {
    el = document.createElement("div");
    el.id = id;
    el.className = "toastNote " + cls;
    el.setAttribute("role", "status");
    document.body.appendChild(el);
  }
  el.innerHTML = `<span>${esc(text)}</span>` +
    (actionLabel ? `<button type="button">${esc(actionLabel)}</button>` : "");
  if (actionLabel) el.querySelector("button").addEventListener("click", () => { action(); el.remove(); });
  return el;
}
// The worker updates itself in the background (skipWaiting + claim); the open
// page keeps its old code until it reloads, so offer the reload instead of
// looking stale. sw.js's CACHE name is bumped in the same deploy.
function showUpdatePrompt(){
  toastNote("updateToast", "updateToast", "A new version of the simulation is available.",
    "Refresh", () => location.reload());
}
if ("serviceWorker" in navigator) {
  const hadController = !!navigator.serviceWorker.controller;
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(e => console.warn("Offline cache unavailable", e));
  });
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    // clients.claim() also fires this on the very first install: ignore it.
    if (hadController) showUpdatePrompt();
  });
}
// First visit: one short orientation card, dismissed for good. It says what
// the page is (a live run, priors not measurements) before the map does.
(function firstVisit(){
  let seen = true;
  try { seen = localStorage.getItem("kapanIntroSeen") === "1"; } catch (e) { seen = true; }
  if (seen) return;
  const el = document.createElement("div");
  el.id = "introCard";
  el.className = "introCard";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-label", "About this simulation");
  el.innerHTML = `<b>This is a live simulation, not a recording.</b>` +
    `<p>Press play to run it, switch scenarios in the panel, and open Layers for what the map draws. ` +
    `Behaviour comes from expert priors - not measured Kapan walking.</p>` +
    `<button type="button" id="introOk">Got it</button>`;
  document.body.appendChild(el);
  $("introOk").addEventListener("click", () => {
    try { localStorage.setItem("kapanIntroSeen", "1"); } catch (e) {}
    el.remove();
  });
})();

// The server frees a session after 30 idle minutes; a paused tab makes no
// requests, so warn before the reset and let one tap keep the run alive
// (a warning beats the "restored after a reset" note that follows a loss).
const IDLE_WARN_MS = 25 * 60 * 1000;
function checkIdle(){
  if (document.hidden || idleWarned || offlineMode || !snapshot) return;
  if (Date.now() - lastServerAt < IDLE_WARN_MS) return;
  idleWarned = true;
  toastNote("idleToast", "idleToast", "Still there? Your run will be freed after 30 idle minutes.",
    "Keep my run", async () => {
      try { await api("/api/state"); lastServerAt = Date.now(); idleWarned = false; }
      catch (e) { idleWarned = false; }
    });
}
setInterval(checkIdle, 60 * 1000);

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------
// A short health ping before the heavy boot call: a sleeping Render
// instance answers nothing, so the "waking" message follows a real signal
// instead of an arbitrary timer. An HTTP answer of any kind means the host
// is up (a static host has no /health route and 404s). Never throws.
async function pingHealth(timeoutMs = 3500){
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(API_BASE + "/health", {signal: controller.signal, cache: "no-store"});
    return res.ok || res.status === 404;
  } catch (e) { return false; }
  finally { clearTimeout(timer); }
}
(async function init(){
  // A free Render instance sleeps when idle and takes ~half a minute to
  // wake: say so instead of looking frozen, and retry with a growing wait.
  const wakeMsg = "Waking the simulation server (it sleeps when idle) - usually under a minute…";
  const showWake = () => {
    const el = $("loading");
    if (el && el.style.display !== "none") el.textContent = wakeMsg;
  };
  if (!(await pingHealth())) showWake();
  let lastError = null;
  // With no network at all, do not sit through the retry waits: restore now.
  const attempts = navigator.onLine === false ? 1 : 4;
  for (let attempt = 0; attempt < attempts && !meta; attempt++) {
    try {
      meta = await api("/api/meta");
    } catch (e) {
      lastError = e;
      if (attempt < attempts - 1) {
        showWake();
        // Growing waits, never a tight poll: a sleeping instance is shared.
        await new Promise(r => setTimeout(r, 4000 * (attempt + 1)));
      }
    }
  }
  if (!meta) {
    const saved = loadOfflineState();
    if (saved) {
      // Offline: open the last state the server sent, read-only.
      meta = saved.meta;
      offlineSnapshot = saved.snapshot;
      offlineMode = true;
      $("loading").textContent = "Offline - restoring the last received state…";
    } else {
      console.error(lastError);
      $("loading").textContent = API_BASE
        ? `Could not reach the simulation server at ${API_BASE}.`
        : "Could not reach the simulation server.";
      return;
    }
  }
  personas = meta.profiles || [];
  personaByLabel = new Map(personas.map(p => [p.label, p]));
  const [minx, maxx, miny, maxy] = meta.bounds;
  centerX = (minx + maxx) / 2; centerY = (miny + maxy) / 2;
  WORLD_RECT = {
    minX: (minx - centerX) - 90, maxX: (maxx - centerX) + 90,
    minZ: -(maxy - centerY) - 90, maxZ: -(miny - centerY) + 90,
  };
  nodeUtm = (meta.nodes || []).map(([x, y]) => ({x, y}));
  buildEdgeGeom();

  const caseList = $("caseList");
  // The dock on a phone shows the cases as short chips; the full name stays
  // the accessible name and the sheet keeps it on wider screens.
  const caseShort = c => c.name === "Normal day" ? "Day" : c.name === "Earthquake" ? "Quake"
    : c.name === "Core lane cut" ? "Cut" : c.name;
  for (const c of meta.cases) {
    const b = document.createElement("button");
    b.className = "case"; b.dataset.key = c.key; b.type = "button";
    b.setAttribute("aria-pressed", "false");
    b.setAttribute("aria-label", c.name);
    b.innerHTML = `<span class="no">${c.no}</span><span class="ct"><b>` +
      `<span class="cFull">${c.name}</span>` +
      `<span class="cShort" aria-hidden="true">${caseShort(c)}</span></b></span>`;
    b.title = c.watch ? `${c.brief} — ${c.watch}` : c.brief;
    b.addEventListener("click", () => runCase(c));
    caseList.appendChild(b);
  }

  const legend = $("legend");
  for (const p of personas) {
    const div = document.createElement("div");
    div.className = "agent"; div.dataset.profile = p.label;
    div.setAttribute("role", "listitem");
    div.dataset.name = p.name;
    div.title = `${p.archetype} - ${p.line} (click: show only this agent + traits)`;
    div.tabIndex = 0;
    div.setAttribute("role", "button");
    div.setAttribute("aria-expanded", "false");
    div.setAttribute("aria-pressed", "false");
    div.setAttribute("aria-label", `${p.name}, ${p.archetype} - click to show only this agent and its traits`);
    div.addEventListener("click", () => activateAgentRow(p.label));
    div.addEventListener("keydown", ev => {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); activateAgentRow(p.label); }
    });
    div.innerHTML =
      `<span class="who"><span class="dot" style="background:${p.tone}"></span>` +
      `<span class="nm">${esc(p.name)}</span><span class="arch">${esc(p.archetype || "")}</span></span>` +
      `<span class="n">0</span><span class="ar">0</span><span class="av">–</span>`;
    legend.appendChild(div);
  }
  initAnalysisControls();
  buildProfileTabs();

  try { initGL(); } catch (e) {
    $("loading").textContent = "WebGL / 3D library unavailable in this browser.";
    console.error(e); return;
  }
  buildStreets();
  flatBuild();
  try {
    if (localStorage.getItem("kapanViewMode") === "2d") setViewMode("2d", {persist: false});
  } catch (e) {}
  buildPeople();
  if (perfAutoDetect()) setPerfMode(true);
  initSlopeToggle();
  bindPointerControls();
  resizeGL();
  resetView();

  // Load the real-world layers after first paint; the live simulation
  // (streets + walkers) does not wait for the heavy geojson layers.
  const loadLayers = () => {
    $("loading").textContent = "Loading map layers…";
    const layers = ["buildings", "green", "trees", "facilities", "river", "bridges", "contours"];
    layers.forEach(async name => {
      try {
        if (name === "buildings") {
          // The use classification rides alongside the footprints; if it is
          // missing the buildings simply stay untyped.
          try {
            const res = await fetch("/static/data/building_use.json");
            if (res.ok) buildingUse = await res.json();
          } catch (e) { console.warn("building use layer unavailable", e); }
        }
        const res = await fetch(`/static/data/${name}.geojson`);
        if (!res.ok) throw new Error(`${name} HTTP ${res.status}`);
        const gj = await res.json();
        if (name === "buildings") buildBuildings(gj);
        if (name === "green") buildGreen(gj);
        if (name === "trees") buildTrees(gj);
        if (name === "facilities") buildFacilities(gj);
        if (name === "river") buildRiver(gj);
        if (name === "bridges") buildBridges(gj);
        if (name === "contours") buildContours(gj);
        if (name === "buildings") $("loading").style.display = "none";
      } catch (e) {
        console.error(e);
        if (name === "buildings") $("loading").textContent = "Buildings layer unavailable — streets & walkers still live.";
      }
    });
  };
  if (window.requestIdleCallback) requestIdleCallback(loadLayers, {timeout: 2500});
  else setTimeout(loadLayers, 700);

  if (offlineMode) {
    // Draw the restored state and stop: every control that needs the server
    // is disabled, the camera and the 2D view still work.
    applySnapshot(offlineSnapshot, {freshRun: true});
    const c = meta.cases.find(x => x.scenario === offlineSnapshot.scenario) || meta.cases[0];
    if (c) setCaseUI(c);
    enterOfflineMode();
    showOfflineBar({snapshot: offlineSnapshot});
    requestAnimationFrame(tick);
    return;
  }
  // Default case: the first case the server offers (Normal day), then start
  // the clock. Cases are data, so trimming the list needs no change here.
  const snap = await api("/api/state");
  applySnapshot(snap, {freshRun: true});
  const first = meta.cases[0];
  if (first) {
    if (snap.scenario !== first.scenario || snap.trips !== first.trips) {
      await runCase(first);
    } else {
      setCaseUI(first);
      if (snap.minute > 0) await runCase(first);
    }
  }
  await initLab();
  requestAnimationFrame(tick);
  setPlaying(true);
})();
