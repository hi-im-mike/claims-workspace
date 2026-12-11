// 3D infrastructure map. Loaded on demand by syncMap() in walkthrough.js; reads the demo's
// globals (state, eventDetails, mapNodes, mapFlows, ...) and draws the same claim story.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';

const POS = {legacy:[-10,-5.6],adapter:[-5.5,-5.6],writeback:[6.5,-5.6],reconcile:[11,-5.6],rabbit:[-5.5,0],indexer:[-2,0],postgres:[1.5,0],extractor:[5,-2],rules:[5,2],api:[8.5,0],ui:[12.6,0],fabric:[-10,5.6],risk:[-3,5.6],scorecard:[4,5.6]};
const PLATES = {legacy:{x:[-12.2,13.6],z:[-6.9,-4.3]},live:{x:[-7.3,6.6],z:[-3.3,3.3]},review:{x:[7,14.4],z:[-1.6,1.6]},batch:{x:[-12.2,5.8],z:[4.3,6.9]}};
const STYLE = {legacy:{base:0x4d4533,accent:0xf0d29a},live:{base:0x21554d,accent:0xa5ead6},review:{base:0x1f4a5c,accent:0x9fd8f0},batch:{base:0x3d3b65,accent:0xd2ccff}};
const EDGES = [['legacy','adapter'],['adapter','rabbit'],['adapter','api',{lift:3.2}],['rabbit','indexer'],['indexer','postgres'],['postgres','extractor'],['postgres','rules'],['extractor','api'],['rules','api'],['api','ui'],['api','writeback'],['writeback','legacy',{lift:3.6}],['writeback','reconcile'],['legacy','fabric',{batch:true,lift:1.2}],['fabric','risk',{batch:true}],['fabric','scorecard',{batch:true,lift:2.2}],['api','scorecard',{dashed:true,lift:1.4}]];
const PACKET = {event:0x9ff5dc, command:0xffd27a, branch:0xff9f7a};
const HOP = 1.1, GAP = 0.3, TAIL = 1.5, Y = 0.45;
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');
const sheetQuery = matchMedia('(max-width: 720px)');
const reduced = () => reduceMotion.matches;

function haloTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d');
  const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grad.addColorStop(0, 'rgba(255,255,255,1)');
  grad.addColorStop(0.35, 'rgba(255,255,255,.45)');
  grad.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grad;
  g.fillRect(0, 0, 64, 64);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function removeAll(group) {
  for (const child of [...group.children]) {
    group.remove(child);
    child.traverse(o => {
      if (o.isCSS2DObject) o.element.remove();
      if (o.material && !o.material.userData.shared) o.material.dispose();
      if (o.geometry && !o.geometry.userData.shared && !o.isSprite) o.geometry.dispose();
    });
  }
}

export function mount(root) {
  let gl = null;
  try {
    const probe = document.createElement('canvas');
    gl = probe.getContext('webgl2') || probe.getContext('webgl');
  } catch { gl = null; }
  if (!gl) return false;
  gl.getExtension('WEBGL_lose_context')?.loseContext();
  let renderer;
  try { renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true }); } catch { return false; }

  const shell = root.querySelector('#map-shell');
  const host = root.querySelector('#map-stage');
  const caption = root.querySelector('#map-caption');
  const inspector = root.querySelector('#map-inspector');
  const controlsBar = root.querySelector('.map-controls');
  const last = eventDetails.length - 1;

  host.querySelector('.map-loading')?.remove();
  root.querySelector('#map-fallback').hidden = true;
  shell.className = 'map-shell is-3d';

  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.domElement.className = 'map-canvas';
  renderer.domElement.setAttribute('role', 'img');
  renderer.domElement.setAttribute('aria-label', '3D map of the claim infrastructure. The step text, step buttons, and inspector carry the same information.');
  host.append(renderer.domElement);
  const labels = new CSS2DRenderer();
  labels.domElement.className = 'map-labels';
  host.append(labels.domElement);

  caption.innerHTML = '<p class="map-step" aria-live="polite"></p><p class="map-stamp"></p><p class="map-outcome"></p><div class="map-chips"></div>';
  const [stepEl, stampEl, outcomeEl, chipsEl] = caption.children;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 250);
  scene.add(new THREE.HemisphereLight(0xe6fbf5, 0x0a1d22, 1.5));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(-8, 16, 10);
  scene.add(sun);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = !reduced();
  controls.dampingFactor = 0.08;
  controls.minPolarAngle = 0.08;
  controls.maxPolarAngle = 1.32;
  controls.screenSpacePanning = false;

  let portrait = false, needsRender = true;
  const xz = id => { const [x, z] = POS[id]; return portrait ? [z * 0.95, x * 0.8] : [x, z]; };

  const nodes = {};
  for (const def of mapNodes) {
    const style = STYLE[def.zone];
    const h = def.id === 'legacy' ? 1.3 : 0.9;
    const geo = def.shape === 'db' ? new THREE.CylinderGeometry(0.72, 0.72, h, 32) : new THREE.BoxGeometry(2.1, h, 1.15);
    const mat = new THREE.MeshStandardMaterial({ color: style.base, roughness: 0.55, metalness: 0.08, emissive: style.accent, emissiveIntensity: 0 });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.y = h / 2;
    mesh.userData.nodeId = def.id;
    const lines = new THREE.LineSegments(new THREE.EdgesGeometry(geo), new THREE.LineBasicMaterial({ color: style.accent, transparent: true, opacity: 0.35 }));
    lines.position.y = h / 2;
    const ring = new THREE.Mesh(new THREE.RingGeometry(1.3, 1.42, 48), new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.85, side: THREE.DoubleSide }));
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.04;
    ring.visible = false;
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'map-label';
    el.innerHTML = '<strong><span class="long">' + esc(def.name) + '</span><span class="short">' + esc(def.short) + '</span></strong><small>' + esc(def.tech) + '</small>';
    el.setAttribute('aria-label', 'Inspect ' + def.name);
    el.addEventListener('click', () => select({ type: 'node', id: def.id }));
    const label = new CSS2DObject(el);
    label.position.set(0, h + 0.15, -0.65);
    label.center.set(0.5, 1);
    const g = new THREE.Group();
    g.add(mesh, lines, ring, label);
    scene.add(g);
    nodes[def.id] = { g, mesh, mat, lines, ring, el };
  }

  const plateGroup = new THREE.Group(), edgeGroup = new THREE.Group(), packetGroup = new THREE.Group();
  scene.add(plateGroup, edgeGroup, packetGroup);
  const edges = new Map();
  const bmin = new THREE.Vector3(), bmax = new THREE.Vector3(), center = new THREE.Vector3();

  function layout() {
    removeAll(plateGroup);
    removeAll(edgeGroup);
    edges.clear();
    host.classList.toggle('is-portrait', portrait);
    for (const def of mapNodes) { const [x, z] = xz(def.id); nodes[def.id].g.position.set(x, 0, z); }
    for (const [zone, p] of Object.entries(PLATES)) {
      let [x0, x1] = p.x, [z0, z1] = p.z;
      if (portrait) [x0, x1, z0, z1] = [z0 * 0.95, z1 * 0.95, x0 * 0.8, x1 * 0.8];
      const style = STYLE[zone];
      const plate = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0, 0.06, z1 - z0), new THREE.MeshStandardMaterial({ color: style.base, transparent: true, opacity: 0.3, roughness: 1 }));
      plate.position.set((x0 + x1) / 2, -0.03, (z0 + z1) / 2);
      const rim = new THREE.LineSegments(new THREE.EdgesGeometry(plate.geometry), new THREE.LineBasicMaterial({ color: style.accent, transparent: true, opacity: 0.25 }));
      rim.position.copy(plate.position);
      const el = document.createElement('span');
      el.className = 'map-zone map-zone-' + zone;
      el.innerHTML = '<span class="long">' + esc(mapZones[zone].name) + '</span><span class="short">' + esc(mapZones[zone].short) + '</span>';
      const tag = new CSS2DObject(el);
      if (portrait) { tag.position.set((x0 + x1) / 2, 0, z1 - 0.1); tag.center.set(0.5, 1); }
      else { tag.position.set(x0 + 0.3, 0, z1 - 0.15); tag.center.set(0, 1); }
      plateGroup.add(plate, rim, tag);
    }
    for (const [a, b, opt = {}] of EDGES) {
      const [ax, az] = xz(a), [bx, bz] = xz(b);
      const A = new THREE.Vector3(ax, Y, az), B = new THREE.Vector3(bx, Y, bz);
      const lift = opt.lift ?? 0.3 + A.distanceTo(B) * 0.05;
      const C = A.clone().lerp(B, 0.5);
      C.y = Y + lift * 2;
      const curve = new THREE.QuadraticBezierCurve3(A, C, B);
      const base = opt.batch ? 0x6f6b9c : opt.dashed ? 0x7d9c97 : 0x4f7a74, hi = opt.batch ? 0xd2ccff : 0xa5ead6;
      let obj, mat;
      if (opt.dashed) {
        mat = new THREE.LineDashedMaterial({ color: base, dashSize: 0.3, gapSize: 0.22, transparent: true, opacity: 0.8 });
        obj = new THREE.Line(new THREE.BufferGeometry().setFromPoints(curve.getPoints(48)), mat);
        obj.computeLineDistances();
      } else {
        mat = new THREE.MeshBasicMaterial({ color: base, transparent: true, opacity: 0.6 });
        obj = new THREE.Mesh(new THREE.TubeGeometry(curve, 48, 0.055, 6, false), mat);
      }
      edgeGroup.add(obj);
      edges.set(a + '|' + b, { curve, mat, base, hi, len: curve.getLength() });
    }
    const xs = [], zs = [];
    for (const id in POS) { const [x, z] = xz(id); xs.push(x); zs.push(z); }
    bmin.set(Math.min(...xs) - 1.4, 0, Math.min(...zs) - 1.2);
    bmax.set(Math.max(...xs) + 1.4, 2.5, Math.max(...zs) + 1.2);
    center.addVectors(bmin, bmax).multiplyScalar(0.5).setY(0);
    highlight();
    placePackets();
  }

  const home = { pos: new THREE.Vector3(), target: new THREE.Vector3() };
  const probeCam = new THREE.PerspectiveCamera(), corner = new THREE.Vector3();
  // Binary-search the camera distance until every corner of the scene (with label headroom) is on screen.
  function fit(apply) {
    const polar = portrait ? 0.42 : 0.48;
    const dir = new THREE.Vector3(0, Math.cos(polar), Math.sin(polar));
    probeCam.fov = camera.fov;
    probeCam.aspect = camera.aspect;
    probeCam.updateProjectionMatrix();
    let lo = 2, hi = 200;
    for (let i = 0; i < 26; i++) {
      const mid = (lo + hi) / 2;
      probeCam.position.copy(center).addScaledVector(dir, mid);
      probeCam.lookAt(center);
      probeCam.updateMatrixWorld();
      let fits = true;
      for (const x of [bmin.x, bmax.x]) for (const y of [0, 1.9]) for (const z of [bmin.z, bmax.z]) {
        corner.set(x, y, z).project(probeCam);
        if (Math.abs(corner.x) > 0.96 || Math.abs(corner.y) > 0.9) fits = false;
      }
      if (fits) hi = mid; else lo = mid;
    }
    const dist = hi;
    home.target.copy(center);
    home.pos.copy(center).addScaledVector(dir, dist);
    controls.minDistance = dist * 0.3;
    controls.maxDistance = dist * 1.6;
    if (apply) resetView();
  }
  function resetView() {
    camera.position.copy(home.pos);
    controls.target.copy(home.target);
    controls.update();
    needsRender = true;
    wake();
  }
  const clampOffset = new THREE.Vector3();
  controls.addEventListener('change', () => {
    clampOffset.copy(controls.target);
    controls.target.clamp(bmin, bmax);
    camera.position.add(clampOffset.subVectors(controls.target, clampOffset));
    needsRender = true;
  });

  const sphereGeo = new THREE.SphereGeometry(0.28, 20, 14), cubeGeo = new THREE.BoxGeometry(0.44, 0.44, 0.44), hitGeo = new THREE.SphereGeometry(0.6, 8, 6);
  const hitMat = new THREE.MeshBasicMaterial({ visible: false });
  for (const shared of [sphereGeo, cubeGeo, hitGeo, hitMat]) shared.userData.shared = true;
  const halo = haloTexture();
  let cur = Math.max(0, Math.min(last, state.step)), packets = [], total = 0, elapsed = 0;
  let playing = false, running = false, speed = 1, selected = null;

  function buildPackets() {
    removeAll(packetGroup);
    let t = 0;
    packets = mapFlows[eventDetails[cur].id].packets.map(def => {
      const color = PACKET[def.command ? 'command' : def.branch ? 'branch' : 'event'];
      const core = new THREE.Mesh(def.command ? cubeGeo : sphereGeo, new THREE.MeshBasicMaterial({ color, transparent: !!def.branch, opacity: def.branch ? 0.7 : 1 }));
      const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: halo, color, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: def.branch ? 0.5 : 0.9 }));
      glow.scale.setScalar(2.4);
      const hit = new THREE.Mesh(hitGeo, hitMat);
      hit.userData.packet = def;
      const el = document.createElement('button');
      el.type = 'button';
      el.className = 'map-packet' + (def.command ? ' is-command' : def.branch ? ' is-branch' : '');
      el.innerHTML = '<code>' + esc(def.event) + '</code>' + (def.command ? '<small>command</small>' : def.branch ? '<small>on timeout</small>' : '');
      el.setAttribute('aria-label', 'Inspect ' + def.event);
      el.addEventListener('click', () => select({ type: 'event', stage: cur, event: def.event }));
      const label = new CSS2DObject(el);
      label.position.y = -0.3;
      label.center.set(0.5, -0.35);
      const g = new THREE.Group();
      g.add(core, glow, hit, label);
      packetGroup.add(g);
      const dur = (def.path.length - 1) * HOP, packet = { def, start: t, dur, g, label, el, hit };
      t += dur + GAP;
      return packet;
    });
    total = t - GAP + TAIL;
  }
  // Packets leave the first block and park just outside the last one, so they never hide inside a mesh.
  function pathPoint(path, local) {
    const hops = path.length - 1;
    const s = local * hops, k = Math.min(Math.floor(s), hops - 1);
    let u = s - k;
    const a = path[k], b = path[k + 1], fwd = edges.get(a + '|' + b), edge = fwd || edges.get(b + '|' + a);
    const lo = k === 0 ? Math.min(0.4, 1.1 / edge.len) : 0, hi = k === hops - 1 ? Math.max(0.6, 1 - 1.5 / edge.len) : 1;
    u = lo + (hi - lo) * u;
    const point = edge.curve.getPoint(fwd ? u : 1 - u);
    point.y += 0.12;
    return point;
  }
  function placePackets() {
    for (const p of packets) {
      const local = (elapsed - p.start) / p.dur;
      const shown = local >= 0;
      p.g.visible = shown;
      p.label.visible = shown;
      if (shown) p.g.position.copy(pathPoint(p.def.path, Math.min(local, 1)));
    }
    needsRender = true;
  }

  function highlight() {
    const flow = mapFlows[eventDetails[cur].id], onPath = new Set(), hot = new Set();
    for (const p of flow.packets) p.path.forEach((id, k) => { onPath.add(id); if (k) hot.add(p.path[k - 1] + '|' + id).add(id + '|' + p.path[k - 1]); });
    for (const [id, n] of Object.entries(nodes)) {
      const active = id === flow.active, path = onPath.has(id);
      n.mat.emissiveIntensity = active ? 0.55 : path ? 0.16 : 0;
      n.lines.material.opacity = active ? 1 : path ? 0.7 : 0.35;
      n.el.classList.toggle('is-active', active);
      n.el.classList.toggle('on-path', path && !active);
      n.el.classList.toggle('is-selected', selected?.type === 'node' && selected.id === id);
      n.ring.visible = selected?.type === 'node' && selected.id === id;
    }
    for (const [key, e] of edges) {
      const on = hot.has(key);
      e.mat.color.setHex(on ? e.hi : e.base);
      e.mat.opacity = on ? 1 : 0.6;
    }
    for (const p of packets) p.el.classList.toggle('is-selected', selected?.type === 'event' && selected.stage === cur && selected.event === p.def.event);
    needsRender = true;
  }

  function renderCaption() {
    const item = eventDetails[cur];
    stepEl.innerHTML = '<strong>Step ' + (cur + 1) + ' of ' + eventDetails.length + ': ' + esc(item.name) + '</strong>';
    stampEl.textContent = item.stamp + ' · ' + item.route;
    outcomeEl.textContent = stageOutcome(cur);
    chipsEl.innerHTML = mapFlows[item.id].packets.map(p => '<button class="map-chip' + (p.command ? ' is-command' : p.branch ? ' is-branch' : '') + '" data-map="event" data-stage="' + cur + '" data-event="' + esc(p.event) + '" aria-label="Inspect ' + esc(p.event) + '">' + esc(p.event) + '</button>').join('');
  }

  function eventHtml(stage, type) {
    const item = eventDetails[stage], entry = catalogEntry(type);
    const command = type === 'append_claim_note', branch = type === 'legacy.note.unconfirmed';
    const json = JSON.stringify(eventPayload(stage, type), null, 2);
    const claimVersion = json.match(/"claim_version": (\d+)/);
    const rows = command
      ? [['Issued by', entry.producer], ['Identity', entry.identity], ['Target', entry.consumers], ['Timestamp', item.stamp]]
      : [['Version', 'schema_version 1' + (claimVersion ? ' · claim_version ' + claimVersion[1] : '')], ['Timestamp', branch ? 'Only on a write-back timeout' : item.stamp], ['Producer', entry.producer], ['Consumers', entry.consumers]];
    const check = stageCheck(stage);
    return '<p class="insp-kind">' + esc(entry.kind) + ' · Step ' + (stage + 1) + '</p><h2><code>' + esc(type) + '</code></h2>' +
      '<dl class="insp-facts">' + rows.map(([k, v]) => '<div><dt>' + k + '</dt><dd>' + esc(v) + '</dd></div>').join('') + '</dl>' +
      '<p class="insp-note">' + esc(entry.trigger) + '</p>' +
      '<h3>Payload excerpt</h3><p class="map-meta">Fictional payload · ' + (detailedTraceAccess() ? 'Authorized workflow view' : 'Role-scoped view') + '</p><pre>' + esc(json) + '</pre>' +
      '<details class="insp-more"><summary>Production control and eval</summary><p>' + esc(item.tip) + '</p><p>' + esc(stageControl(stage)) + '</p><p><strong>' + esc(check[0]) + '.</strong> ' + esc(check[1]) + '</p></details>' +
      (stage !== cur ? '<button class="wire-tab" data-map="goto" data-stage="' + stage + '">Go to step ' + (stage + 1) + '</button>' : '') +
      (item.id === 'scorecard' ? '<div class="actions">' + action(state.role === 'head' ? 'Open leadership dashboard' : 'Switch to leadership dashboard', 'open-leadership', 'cover') + '</div>' : '');
  }
  function nodeHtml(id) {
    const def = mapNodes.find(n => n.id === id), seen = [];
    eventDetails.forEach((item, i) => mapFlows[item.id].packets.forEach(p => { if (p.path.includes(id)) seen.push([i, p.event]); }));
    return '<p class="insp-kind">Component · ' + esc(mapZones[def.zone].name) + '</p><h2>' + esc(def.name) + '</h2><p class="insp-sub">' + esc(def.tech) + '</p><p>' + esc(def.desc) + '</p>' +
      (seen.length ? '<h3>Events through here</h3><ul class="insp-events">' + seen.map(([i, type]) => '<li><button class="event-link" data-map="event" data-stage="' + i + '" data-event="' + esc(type) + '">' + esc(type) + '</button><span>Step ' + (i + 1) + '</span></li>').join('') + '</ul>' : '');
  }
  function renderInspector() {
    const sel = selected || { type: 'event', stage: cur, event: mapFlows[eventDetails[cur].id].packets[0].event };
    inspector.innerHTML = '<button class="insp-close" data-map="close" aria-label="Close inspector">×</button>' + (sel.type === 'node' ? nodeHtml(sel.id) : eventHtml(sel.stage, sel.event));
  }
  function select(sel) {
    selected = sel;
    renderInspector();
    highlight();
    wake();
    if (sheetQuery.matches) {
      inspector.classList.add('open');
      inspector.querySelector('.insp-close').focus({ preventScroll: true });
    }
  }
  function closeSheet() { inspector.classList.remove('open'); }

  function syncControls() {
    const play = controlsBar.querySelector('[data-map="play"]'), speedBtn = controlsBar.querySelector('[data-map="speed"]');
    play.hidden = speedBtn.hidden = reduced();
    play.textContent = playing ? 'Pause' : 'Play';
    play.setAttribute('aria-label', playing ? 'Pause' : 'Play');
    speedBtn.textContent = speed + '×';
    controlsBar.querySelector('[data-map="prev"]').disabled = cur === 0;
    controlsBar.querySelector('[data-map="next"]').disabled = cur === last;
    root.querySelectorAll('.map-dot').forEach((dot, i) => dot.setAttribute('aria-current', String(i === cur)));
  }

  function goTo(index, animate) {
    cur = Math.max(0, Math.min(last, index));
    state.step = cur;
    selected = null;
    buildPackets();
    elapsed = animate ? 0 : total;
    running = !!animate;
    placePackets();
    highlight();
    renderCaption();
    renderInspector();
    syncControls();
    wake();
  }
  function togglePlay() {
    if (playing) { playing = false; running = false; highlight(); }
    else {
      playing = true;
      if (elapsed >= total) goTo(cur >= last ? 0 : cur + 1, true);
      else running = true;
    }
    syncControls();
    wake();
  }
  function advance(dt) {
    elapsed += dt;
    if (elapsed >= total) {
      elapsed = total;
      if (playing && cur < last) { goTo(cur + 1, true); return; }
      running = false;
      playing = false;
      syncControls();
    }
    placePackets();
  }

  root.addEventListener('click', event => {
    const b = event.target.closest('[data-map]');
    if (!b || !root.contains(b)) return;
    const key = b.dataset.map, motion = !reduced();
    if (key === 'play') togglePlay();
    else if (key === 'prev') goTo(cur - 1, motion);
    else if (key === 'next') goTo(cur + 1, motion);
    else if (key === 'restart') { playing = motion; goTo(0, motion); }
    else if (key === 'speed') { speed = speed === 1 ? 2 : 1; syncControls(); }
    else if (key === 'view') resetView();
    else if (key === 'goto') goTo(Number(b.dataset.stage), motion);
    else if (key === 'event') select({ type: 'event', stage: Number(b.dataset.stage), event: b.dataset.event });
    else if (key === 'close') closeSheet();
  });
  root.addEventListener('keydown', event => { if (event.key === 'Escape' && inspector.classList.contains('open')) closeSheet(); });

  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
  function pick(event) {
    const r = renderer.domElement.getBoundingClientRect();
    ndc.set((event.clientX - r.left) / r.width * 2 - 1, -(event.clientY - r.top) / r.height * 2 + 1);
    ray.setFromCamera(ndc, camera);
    const packetHit = ray.intersectObjects(packets.filter(p => p.g.visible).map(p => p.hit), false)[0];
    if (packetHit) return { type: 'event', stage: cur, event: packetHit.object.userData.packet.event };
    const nodeHit = ray.intersectObjects(Object.values(nodes).map(n => n.mesh), false)[0];
    return nodeHit ? { type: 'node', id: nodeHit.object.userData.nodeId } : null;
  }
  let down = null;
  renderer.domElement.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY]; });
  renderer.domElement.addEventListener('pointerup', e => {
    if (!down) return;
    const moved = Math.hypot(e.clientX - down[0], e.clientY - down[1]);
    down = null;
    if (moved > 6) return;
    const hit = pick(e);
    if (hit) select(hit);
  });
  renderer.domElement.addEventListener('pointermove', e => {
    if (e.pointerType !== 'mouse' || e.buttons) return;
    renderer.domElement.style.cursor = pick(e) ? 'pointer' : '';
  });

  let active = false, onscreen = true, firstShow = true, raf = 0, lastTime = 0;
  const shouldRun = () => active && onscreen && !document.hidden;
  function wake() {
    if (raf || !shouldRun()) return;
    lastTime = performance.now();
    raf = requestAnimationFrame(tick);
  }
  function tick(now) {
    raf = 0;
    if (!shouldRun()) return;
    const dt = Math.min((now - lastTime) / 1000, 0.1);
    lastTime = now;
    if (running) advance(dt * speed);
    if (playing && running) {
      const n = nodes[mapFlows[eventDetails[cur].id].active];
      n.mat.emissiveIntensity = 0.45 + 0.2 * Math.sin(now / 220);
      needsRender = true;
    }
    if (controls.update(dt)) needsRender = true;
    if (needsRender) {
      needsRender = false;
      renderer.render(scene, camera);
      labels.render(scene, camera);
    }
    if (!raf) raf = requestAnimationFrame(tick);
  }

  let firstFit = true;
  function resize() {
    const w = host.clientWidth, h = host.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h);
    labels.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    const nextPortrait = w < 640;
    if (nextPortrait !== portrait || firstFit) {
      portrait = nextPortrait;
      firstFit = false;
      layout();
      fit(true);
    } else fit(false);
    needsRender = true;
    wake();
  }
  portrait = (host.clientWidth || innerWidth) < 640;
  layout();
  goTo(cur, false);

  new ResizeObserver(resize).observe(host);
  new IntersectionObserver(([entry]) => { onscreen = entry.isIntersecting; wake(); }).observe(host);
  document.addEventListener('visibilitychange', wake);
  reduceMotion.addEventListener('change', () => {
    controls.enableDamping = !reduced();
    if (reduced()) { playing = false; running = false; elapsed = total; placePackets(); }
    syncControls();
    wake();
  });

  window.claimMap = {
    setActive(on) {
      active = on;
      if (!on) { closeSheet(); return; }
      resize();
      if (firstShow) {
        firstShow = false;
        if (cur === 0 && !reduced()) { playing = true; goTo(0, true); }
      }
      wake();
    },
    refresh() {
      if (state.step !== cur) { playing = false; goTo(state.step, false); }
      else { renderCaption(); renderInspector(); }
    }
  };
  return true;
}
