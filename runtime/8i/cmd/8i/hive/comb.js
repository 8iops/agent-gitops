// The 3D comb. It draws what app.js gives it and decides nothing about access.
//
// One cell is one agent: the hexagonal shell is its isolation boundary, the icon
// is the agent with its state as a ring, and the plates are task records. Cells never touch or link to each
// other. Edges run from the caller's inbox to cells the caller may dispatch to and, when
// the page passes a loop, along the delivery steps around the comb and from a step to the
// cells whose tasks touched it. An edge shows a path that work takes, never access.
//
// A cell may carry the environment of one run. Its parts then stand around the model in
// the core, and the camera moves there until the person resets the view.
import * as T from './three.module.min.js';

// A canvas cannot read the stylesheet, so each theme has its own colors here.
const THEMES = {
  dark: {
    states: {on: 0x6cdcb0, work: 0xffbf40, late: 0xff9a76, '': 0x8f8e95}, faint: 1,
    // How a delivery step starts the next one: by an event, by hand, or not at all yet.
    paths: {auto: [0x6cdcb0, 0.8], hand: [0xb8bccb, 0.5], none: [0xff9a76, 0.75]},
    shell: 0xdfe6f5, plate: 0xaeb8cf, solid: 0xf3f1ed, glow: 0x666666, wire: 0xb8bccb, touch: 0x7aa2ff,
  },
  light: {
    states: {on: 0x12805a, work: 0xc98500, late: 0xb8401a, '': 0x85858c}, faint: 1.7,
    paths: {auto: [0x12805a, 0.9], hand: [0x6d7488, 0.75], none: [0xb8401a, 0.8]},
    shell: 0x6f86b5, plate: 0x8d9bbb, solid: 0x5a6274, glow: 0x000000, wire: 0x7b8398, touch: 0x2f62d0,
  },
};
const DASHES = {hand: [0.32, 0.22], none: [0.12, 0.2]};
const SHELL = 1.12, HEIGHT = 1.85, PITCH = 2.72;
const HOME_YAW = -0.25;
const calm = matchMedia('(prefers-reduced-motion: reduce)');

// Pointy-top hex lattice. Each row is half a pitch out of phase with
// its neighbours. Filters and task counts never change a cell's coordinates.
function lattice(count) {
  const rows = Math.max(1, Math.round(Math.sqrt(count / 1.2)));
  const width = Math.floor(count / rows), extra = count % rows;
  const start = Math.floor((rows - extra) / 2);
  const points = [];
  for (let r = 0; r < rows; r++) {
    const n = width + (r >= start && r < start + extra ? 1 : 0);
    const row = r - (rows - 1) / 2;
    const shift = (r + n + width) % 2 ? 0.5 : 0;
    for (let q = 0; q < n; q++) {
      points.push([(q - (n - 1) / 2 + shift) * PITCH, row * PITCH * Math.sqrt(3) / 2, -row * 0.56]);
    }
  }
  const xs = points.map(([x]) => x);
  const centre = (Math.min(...xs) + Math.max(...xs)) / 2;
  return points.map(([x,z,y]) => [x - centre,z,y]);
}

export function mount(box, onPick) {
  const canvas = document.createElement('canvas');
  const labels = document.createElement('div');
  labels.className = 'cells';
  canvas.setAttribute('aria-hidden', 'true');
  const renderer = new T.WebGLRenderer({canvas, antialias: true, alpha: true});
  box.replaceChildren(canvas, labels);
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new T.Scene(), world = new T.Group(), camera = new T.PerspectiveCamera(32, 1, 0.1, 200);
  scene.add(world, new T.HemisphereLight(0xffffff, 0x30303a, 2.4));
  const sun = new T.DirectionalLight(0xffffff, 2.2);
  sun.position.set(-4, 9, 6);
  scene.add(sun);

  const start = () => layout() === 'row' ? 0.79 : 0.88;
  let yaw = HOME_YAW, pitch = 0, zoom = 1, bounds = [], shape = '', latest = [], drag = null, frame = 0, alive = true;
  let tags = [], pulses = [], shells = [], signature = '', inbox = true, ring = null;
  let whole = [], near = null, close = true;
  const sizes = new WeakMap();
  const root = document.documentElement;
  let look = THEMES[root.dataset.theme] || THEMES.dark;

  function dispose() {
    world.traverse(o => { o.geometry?.dispose(); o.material?.dispose(); });
    world.clear();
  }

  function cell(c, x, z, y) {
    const color = look.states[c.state], group = new T.Group(), dim = c.pass ? 1 : 0.3;
    const hex = new T.CylinderGeometry(SHELL, SHELL, HEIGHT, 6);
    const shell = new T.Mesh(hex, new T.MeshStandardMaterial({color: look.shell, transparent: true, opacity: 0.14 * dim * look.faint, roughness: 0.2, depthWrite: false}));
    // A dashed shell is a personal computer: its owner, not the platform, isolates it.
    const line = {color, transparent: true, opacity: 0.74 * dim};
    const edges = new T.LineSegments(new T.EdgesGeometry(hex), c.local ? new T.LineDashedMaterial({...line, dashSize: 0.13, gapSize: 0.1}) : new T.LineBasicMaterial(line));
    if (c.local) edges.computeLineDistances();
    if (c.active) {
      shell.material.color.set(look.states.work); shell.material.opacity = 0.3;
      edges.material.color.set(look.states.work); edges.material.opacity = 1;
    }
    shell.userData.ref = c.ref;
    shells.push(shell);
    const base = new T.Mesh(new T.CylinderGeometry(SHELL, SHELL, 0.1, 6),
      new T.MeshBasicMaterial({color: c.local ? look.touch : look.plate, transparent: true, opacity: 0.29 * dim, depthWrite: false}));
    base.position.y = -HEIGHT / 2;
    group.add(base, shell, edges);
    for (let i = 0; i < Math.min(c.memory, 5); i++) {
      const plate = new T.Mesh(new T.CylinderGeometry(0.7, 0.7, 0.08, 6),
        new T.MeshStandardMaterial({color: look.plate, transparent: true, opacity: 0.52 * dim, roughness: 0.5}));
      plate.position.y = -0.78 + i * 0.13;
      group.add(plate);
    }
    group.position.set(x, y, z);
    return {group};
  }

  const layout = () => box.clientWidth > box.clientHeight * 1.05 ? 'row' : 'stagger';
  function update(groups, linked = true, loop = null) {
    latest = groups; inbox = linked; ring = loop;
    if (shape !== layout()) pitch = start();
    shape = layout();
    const next = shape + inbox + JSON.stringify([groups, loop]);
    if (next === signature) return;
    signature = next;
    const focused = document.activeElement?.dataset?.cell, opened = near?.ref;
    dispose();
    near = null;
    pulses = []; tags = []; bounds = []; shells = [];
    labels.replaceChildren();
    const clusters = groups.map(g => {
      const list = [...g.cells].sort((a,b) => a.ref.localeCompare(b.ref));
      const spots = lattice(list.length);
      return {...g, list, spots, size: Math.max(...spots.map(s => Math.hypot(s[0], s[1]))) + 1.45};
    });
    // Place each device on its own branch. Fit the actual footprint, including
    // compact local groups with only one or two CLIs.
    const centres = [];
    let depth = 0;
    const columns = shape === 'row' ? Math.ceil(Math.sqrt(clusters.length)) : 1;
    for (let i = 0; i < clusters.length; i += columns) {
      const row = clusters.slice(i, i + columns);
      const widths = row.map(g => Math.max(...g.spots.map(([x]) => Math.abs(x))) * 2 + 3.8);
      let left = -widths.reduce((a,b) => a + b, 0) / 2;
      const half = Math.max(...row.flatMap(g => g.spots.map(([,z]) => Math.abs(z))));
      row.forEach((g,j) => {
        centres.push([left + widths[j] / 2, depth + half]);
        left += widths[j];
      });
      depth += 2 * half + 6.8;
    }
    for (const c of centres) c[1] -= (depth - 6.8) / 2;
    const outside = Math.max(...clusters.map((g,i) => Math.abs(centres[i][0]) + Math.max(...g.spots.map(([x]) => Math.abs(x))))) + 1.65;
    const back = Math.min(...clusters.map((g,i) => centres[i][1] + Math.min(...g.spots.map(p => p[1]))));
    const top = new T.Vector3(0, 3.3, back - 3.6);
    if (inbox) {
      const hub = new T.Mesh(new T.OctahedronGeometry(0.34), new T.MeshStandardMaterial({color: look.solid, emissive: look.glow, roughness: 0.4}));
      hub.position.copy(top);
      world.add(hub);
      bounds.push(top.clone().add(new T.Vector3(0, 1.9, 0)));
      tag('我的收件箱', 'hub', top.clone().add(new T.Vector3(0, 1.25, 0)));
    }

    const stops = loop ? circuit(loop, clusters, centres) : null;

    clusters.forEach((g, i) => {
      const [cx, cz] = centres[i];
      const at = g.spots.map(([x, z, y]) => [cx + x, cz + z, y]);
      const fork = new T.Vector3(cx, 2.1, Math.min(...at.map(p => p[1])) - 1.84);
      const local = g.list[0].local;
      const wire = local ? look.touch : look.wire;
      const trunk = new T.CurvePath();
      if (i >= columns) {
        const side = (i % 2 ? 1 : -1) * outside;
        const corner = new T.Vector3(side, fork.y, fork.z - 1.4);
        trunk.add(new T.CubicBezierCurve3(top, new T.Vector3(side, top.y, top.z), new T.Vector3(side, fork.y, top.z), corner));
        trunk.add(new T.QuadraticBezierCurve3(corner, new T.Vector3(side, fork.y, fork.z), fork));
        bounds.push(corner);
      } else {
        trunk.add(new T.CubicBezierCurve3(top, top.clone().setZ(top.z + 1), fork.clone().setZ(fork.z - 1), fork));
      }
      if (inbox && g.list.some(c => c.linked)) path(trunk, wire, 0.7);
      tag(g.label + ' · ' + g.list.length, local ? 'group local' : 'group', fork);
      bounds.push(fork.clone().add(new T.Vector3(0, 0, -0.8)));
      for (const [x,z,y] of at) {
        bounds.push(new T.Vector3(x - 1.28, y + 1.2, z - 1.3), new T.Vector3(x + 1.28, y - 1.25, z + 1.9));
      }
      g.list.forEach((c, n) => {
        const [x, z, y] = at[n], made = cell(c, x, z, y);
        world.add(made.group);
        tag(c.name, 'cell ' + c.state, new T.Vector3(x, y + 0.65, z), c);
        if (c.parts) {
          surround(c, x, z, y);
          if (c.ref !== opened) close = true;
        }
        for (const step of stops && c.steps || []) {
          const from = stops.get(step), to = new T.Vector3(x, y + 0.65, z);
          const middle = from.clone().lerp(to, 0.5).setY(Math.max(from.y, to.y) + 1.6);
          path(new T.QuadraticBezierCurve3(from, middle, to), look.touch, c.pass ? 1 : 0.2);
        }
        if (!c.linked) return;
        const end = new T.Vector3(x, y + HEIGHT / 2, z);
        const bend = fork.clone().lerp(end, 0.42);
        bend.x = x;
        // Leave the centre lane clear of the first agent on deeper rows.
        const lane = Math.abs(x - cx) < 0.2 && z - fork.z > 3 ? x + 1.45 : x;
        const curve = new T.CubicBezierCurve3(fork, new T.Vector3(lane, fork.y, fork.z + 0.25), bend, end);
        path(curve, c.open ? look.states.work : wire, (c.open ? 0.85 : 0.36 * look.faint) * (c.pass ? 1 : 0.16));
        if (c.open && c.pass) {
          const bead = new T.Mesh(new T.SphereGeometry(0.09, 12, 12), new T.MeshBasicMaterial({color: look.states.work}));
          world.add(bead);
          pulses.push({bead, curve, offset: n * 0.37});
        }
      });
    });
    whole = bounds;
    if (focused) labels.querySelector(`[data-cell="${CSS.escape(focused)}"]`)?.focus({preventScroll: true});
    // A covered window gets no frames, and new labels without one would all lie in the corner.
    cancelAnimationFrame(frame);
    paint(performance.now());
  }

  function path(curve, color, opacity, dash) {
    const line = {color, transparent: true, opacity};
    const drawn = new T.Line(new T.BufferGeometry().setFromPoints(curve.getPoints(60)),
      dash ? new T.LineDashedMaterial({...line, dashSize: dash[0], gapSize: dash[1]}) : new T.LineBasicMaterial(line));
    if (dash) drawn.computeLineDistances();
    world.add(drawn);
  }

  // The parts of one run around its model. A line shows how well the part is recorded.
  function surround(c, x, z, y) {
    const core = new T.Vector3(x, y + 0.65, z), at = [];
    near = {ref: c.ref, points: []};
    c.parts.forEach((part, i) => {
      const angle = (i + 0.5) * Math.PI * 2 / c.parts.length - Math.PI / 2;
      const spot = new T.Vector3(x + 2.5 * Math.cos(angle), y + 2.3, z + 2.5 * Math.sin(angle));
      const [color, opacity] = look.paths[part.kept];
      const mark = new T.Mesh(new T.CylinderGeometry(0.26, 0.26, 0.16, 6),
        new T.MeshStandardMaterial({color, emissive: color, emissiveIntensity: 0.3, roughness: 0.4}));
      mark.position.copy(spot);
      world.add(mark);
      path(new T.LineCurve3(core, spot), color, opacity, DASHES[part.kept]);
      tag(part.name + '\n' + part.value, 'part ' + part.kept, spot.clone().add(new T.Vector3(0, -0.55, 0)));
      at.push(spot);
      for (const [dx, dy] of [[-1.5, 0], [1.5, 0], [0, 0.6], [0, -1.3]]) near.points.push(spot.clone().add(new T.Vector3(dx, dy, 0)));
    });
    near.points.push(new T.Vector3(x, y - 1.6, z + 1));
    const orbit = new T.CatmullRomCurve3(at, true);
    path(orbit, look.wire, 0.3);
    const bead = new T.Mesh(new T.SphereGeometry(0.08, 12, 12), new T.MeshBasicMaterial({color: look.solid}));
    world.add(bead);
    pulses.push({bead, curve: orbit, offset: 0});
  }

  // The delivery loop runs around the clusters. A step's turn is its place on the circle
  // and its lift the height, so the learning steps pass above the release steps.
  function circuit(loop, clusters, centres) {
    const reach = axis => Math.max(...clusters.map((g, i) => Math.abs(centres[i][axis]) + g.size));
    // A rounded rectangle holds the clusters closer than an ellipse. It grows until every
    // cluster is inside, so no step hides behind a cell.
    const bend = v => Math.sign(v) * Math.abs(v) ** 0.7, wide = reach(0), deep = reach(1);
    const grow = 0.12 + Math.max(...clusters.flatMap((g, i) => Array.from({length: 16}, (_, k) =>
      (Math.abs((centres[i][0] + g.size * Math.cos(k * Math.PI / 8)) / wide) ** (2 / 0.7) +
       Math.abs((centres[i][1] + g.size * Math.sin(k * Math.PI / 8)) / deep) ** (2 / 0.7)) ** 0.35)));
    const spot = (turn, lift) => {
      const angle = turn * Math.PI * 2 - Math.PI * 0.75;
      return new T.Vector3(grow * wide * bend(Math.cos(angle)), lift - 0.6, grow * deep * bend(Math.sin(angle)));
    };
    const steps = new Map(loop.steps.map(s => [s.ref, s])), stops = new Map();
    for (const s of loop.steps) {
      const at = spot(s.turn, s.lift);
      const mark = new T.Mesh(new T.CylinderGeometry(0.3, 0.3, 0.22, 6),
        new T.MeshStandardMaterial({color: look.solid, emissive: look.glow, roughness: 0.4}));
      mark.position.copy(at);
      world.add(mark);
      stops.set(s.ref, at);
      for (const [x, y] of [[-1, 0], [1, 0], [0, 0.6], [0, -1.1]]) bounds.push(at.clone().add(new T.Vector3(x, y, 0)));
      tag(s.name, 'step', at.clone().add(new T.Vector3(0, -0.75, 0)));
    }
    loop.links.forEach(([from, to, kind], n) => {
      const a = steps.get(from), b = steps.get(to), end = b.turn < a.turn ? b.turn + 1 : b.turn;
      const curve = new T.CatmullRomCurve3(Array.from({length: 25}, (_, i) =>
        spot(a.turn + (end - a.turn) * i / 24, a.lift + (b.lift - a.lift) * i / 24)));
      path(curve, ...look.paths[kind], DASHES[kind]);
      if (kind !== 'auto') return;
      const bead = new T.Mesh(new T.SphereGeometry(0.11, 12, 12), new T.MeshBasicMaterial({color: look.paths.auto[0]}));
      world.add(bead);
      pulses.push({bead, curve, offset: n * 0.29});
    });
    return stops;
  }

  function tag(text, kind, at, c) {
    const node = document.createElement(c ? 'button' : 'span');
    node.className = 'tag ' + kind;
    if (!c) node.textContent = text;
    else {
      const mark = document.createElement('span'), name = document.createElement('span');
      mark.className = 'mark'; name.className = 'name';
      name.textContent = text;
      if (c.face) {
        const face = document.createElement('img');
        face.src = c.face; face.alt = ''; face.draggable = false;
        mark.append(face);
      } else { mark.textContent = /^[\x20-\x7e]+$/.test(text) ? text.slice(0, 2) : [...text][0]; mark.setAttribute('aria-hidden', 'true'); }
      node.append(mark, name);
      node.title = c.stateLabel;
      node.dataset.cell = c.ref;
      node.setAttribute('aria-label', (c.title || c.name) + (c.local ? '，本地，' : '，') + c.stateLabel);
      node.setAttribute('aria-pressed', String(c.active));
      node.classList.toggle('faded', !c.pass);
      node.onclick = () => onPick(c.ref);
    }
    labels.append(node);
    tags.push({node, at, cell: !!c});
  }

  // Put every cluster in view for the current angle, then apply the person's zoom.
  function frameAll() {
    const away = new T.Vector3(Math.cos(pitch) * Math.sin(yaw), Math.sin(pitch), Math.cos(pitch) * Math.cos(yaw));
    const target = new T.Vector3(), point = new T.Vector3(), side = new T.Vector3(), up = new T.Vector3();
    const slope = Math.tan(camera.fov * Math.PI / 360);
    let distance = 30;
    const aim = d => {
      camera.position.copy(target).addScaledVector(away, d);
      camera.lookAt(target);
      camera.updateMatrixWorld();
    };
    for (let i = 0; i < 7; i++) {
      aim(distance);
      const box = [Infinity, -Infinity, Infinity, -Infinity];
      for (const b of bounds) {
        point.copy(b).project(camera);
        box[0] = Math.min(box[0], point.x); box[1] = Math.max(box[1], point.x);
        box[2] = Math.min(box[2], point.y); box[3] = Math.max(box[3], point.y);
      }
      side.setFromMatrixColumn(camera.matrixWorld, 0);
      up.setFromMatrixColumn(camera.matrixWorld, 1);
      target.addScaledVector(side, (box[0] + box[1]) / 2 * distance * slope * camera.aspect)
        .addScaledVector(up, (box[2] + box[3]) / 2 * distance * slope);
      distance *= Math.max(box[1] - box[0], box[3] - box[2]) / 1.88;
    }
    aim(distance / zoom);
  }

  function paint(now) {
    frame = 0;
    bounds = near && close ? near.points : whole;
    labels.classList.toggle('near', bounds !== whole);
    if (!alive || !box.clientWidth) return;
    // The canvas may be wider than its box, to run on under a floating panel. The scene is
    // framed for the box and only drawn further to the right.
    const w = box.clientWidth, h = box.clientHeight, full = Math.max(w, canvas.clientWidth);
    if (canvas.dataset.size !== full + 'x' + h) {
      canvas.dataset.size = full + 'x' + h;
      renderer.setSize(full, h, false);
    }
    camera.aspect = w / h;
    camera.clearViewOffset();
    camera.updateProjectionMatrix();
    frameAll();
    if (full > w) camera.setViewOffset(w, h, 0, 0, full, h);
    for (const p of pulses) p.bead.position.copy(p.curve.getPoint(calm.matches ? 0.6 : (now / 2200 + p.offset) % 1));
    renderer.render(scene, camera);
    const point = new T.Vector3(), scale = h / (2 * Math.tan(camera.fov * Math.PI / 360));
    const icons = [];
    for (const {node, at, cell} of tags) {
      // An icon is as large as the space inside its shell, and never too small to tell or press.
      let anchor = '-50%';
      if (cell) {
        const size = Math.round(Math.min(84, Math.max(24, 0.72 * scale / camera.position.distanceTo(at))));
        if (node.dataset.size !== String(size)) { node.dataset.size = size; node.style.setProperty('--size', size + 'px'); }
        anchor = -size / 2 + 'px';
        icons.push({node, size});
      }
      point.copy(at).project(camera);
      const x = (point.x + 1) * full / 2, y = (1 - point.y) * h / 2;
      if (cell) Object.assign(icons.at(-1), {x, y, z: point.z});
      node.style.transform = `translate(-50%,${anchor}) translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`;
      node.style.zIndex = String(1000 - Math.round(point.z * 900));
    }
    declutter(icons);
    // With no task in flight and no loop the comb is still, so it costs nothing while open.
    if (pulses.length && !calm.matches && !document.hidden) draw();
  }
  // In a crowded view a name gives way to the icons and names it would cover. The nearest
  // cell goes first, the open one before all, and pointing at an icon always shows its name.
  function declutter(icons) {
    const open = i => i.node.getAttribute('aria-pressed') === 'true', shown = [];
    icons.sort((a, b) => open(b) - open(a) || a.z - b.z);
    for (const i of icons) {
      if (!sizes.has(i.node)) sizes.set(i.node, i.node.lastChild.offsetWidth);
      const half = sizes.get(i.node) / 2, left = i.x - half, right = i.x + half, top = i.y + i.size / 2 + 8, bottom = top + 14;
      const blocked = icons.some(o => o !== i && left < o.x + o.size / 2 - 7 && right > o.x - o.size / 2 + 7 && top < o.y + o.size / 2 && bottom > o.y - o.size / 2)
        || shown.some(o => left < o.right && right > o.left && top < o.bottom && bottom > o.top);
      i.node.classList.toggle('crowded', blocked && !open(i));
      if (!blocked || open(i)) shown.push({left, right, top, bottom});
    }
  }
  function draw() { if (!frame && alive) frame = requestAnimationFrame(paint); }

  // The cell itself is a target too, not only its label. A drag never picks.
  const ray = new T.Raycaster(), aimed = new T.Vector2();
  function hit(e) {
    const area = canvas.getBoundingClientRect();
    aimed.set((e.clientX - area.left) / area.width * 2 - 1, 1 - (e.clientY - area.top) / area.height * 2);
    ray.setFromCamera(aimed, camera);
    return ray.intersectObjects(shells, false)[0]?.object.userData.ref;
  }
  canvas.onpointerup = e => {
    if (!drag || Math.hypot(e.clientX - drag[0], e.clientY - drag[1]) > 5) return;
    const ref = hit(e);
    if (ref) onPick(ref);
  };
  canvas.onpointerdown = e => { drag = [e.clientX, e.clientY, yaw, pitch]; canvas.setPointerCapture(e.pointerId); };
  canvas.onpointermove = e => {
    if (!drag) { canvas.classList.toggle('aim', !!hit(e)); return; }
    yaw = drag[2] - (e.clientX - drag[0]) * 0.008;
    pitch = Math.min(1.45, Math.max(0.3, drag[3] + (e.clientY - drag[1]) * 0.006));
    draw();
  };
  canvas.onlostpointercapture = () => { drag = null; };
  const watch = new ResizeObserver(() => { if (latest.length && layout() !== shape) update(latest, inbox, ring); else draw(); });
  watch.observe(box); watch.observe(canvas);
  const wake = () => draw();
  document.addEventListener('visibilitychange', wake);
  const themed = new MutationObserver(() => {
    const next = THEMES[root.dataset.theme] || THEMES.dark;
    if (next === look) return;
    look = next; signature = '';
    if (latest.length) update(latest, inbox, ring);
  });
  themed.observe(root, {attributes: true, attributeFilter: ['data-theme']});
  return {
    update,
    zoom(by) { zoom = by ? Math.min(3, Math.max(0.6, zoom * by)) : 1; if (!by) { yaw = HOME_YAW; pitch = start(); close = false; } draw(); },
    dispose() {
      alive = false;
      cancelAnimationFrame(frame);
      watch.disconnect(); themed.disconnect();
      document.removeEventListener('visibilitychange', wake);
      dispose();
      renderer.dispose();
      box.replaceChildren();
    },
  };
}
