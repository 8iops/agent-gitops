import * as T from "../exhibit/three.module.min.js";
const $ = (id) => document.getElementById(id),
  canvas = document.querySelector("canvas"),
  scene = new T.Scene(),
  root = new T.Group(),
  camera = new T.PerspectiveCamera(34, 1, 0.1, 100),
  renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: true }),
  V = T.Vector3,
  tau = Math.PI * 2;
const local = location.host === "127.0.0.1:8766",
  api = "/v1/world/";
let token = "",
  generation = 0,
  cursor = "0",
  agents = [],
  events = [],
  owned = [],
  allowed = false,
  publicCount = 0,
  onlineUsers = 0,
  selected = "",
  replay = false,
  mode = 0,
  spread = false,
  zoom = 1,
  drag,
  items = [],
  follow = false,
  reduce = matchMedia("(prefers-reduced-motion: reduce)").matches,
  stream,
  historyBase = [],
  pending = new Map();
const names = ["∞　INFINITY", "01　MÖBIUS", "02　KLEIN"];
scene.add(root, new T.HemisphereLight(0xffffff, 0x687285, 1.55));
for (const [x, y, z, p] of [
  [-4, 6, 3, 2.8],
  [2, 1, -4, 4],
  [3, -4, 2, 1.2],
]) {
  const l = new T.DirectionalLight(0xffffff, p);
  l.position.set(x, y, z);
  scene.add(l);
}
const env = document.createElement("canvas");
env.width = 1024;
env.height = 512;
const ctx = env.getContext("2d");
ctx.fillStyle = "#242734";
ctx.fillRect(0, 0, 1024, 512);
ctx.fillStyle = "#fff";
for (const r of [
  [0, 0, 1024, 140],
  [60, 220, 140, 270],
  [480, 130, 44, 320],
  [690, 200, 280, 180],
  [0, 465, 1024, 47],
])
  ctx.fillRect(...r);
scene.environment = new T.CanvasTexture(env);
scene.environment.mapping = T.EquirectangularReflectionMapping;
renderer.setPixelRatio(Math.min(devicePixelRatio, 1.75));
function resize() {
  renderer.setSize(innerWidth, innerHeight, false);
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
}
onresize = resize;
resize();
function curve(i, n) {
  const f = (i + 0.5) / n - 0.5,
    r = 0.31 + (spread ? 0.27 : 0),
    pts = [];
  for (let j = 0; j < 240; j++) {
    const a = (j / 240) * tau,
      b = f * tau + 2 * a,
      C = Math.cos,
      S = Math.sin;
    let x, y, z;
    if (!mode) {
      x = 1.79 * C(a) + r * C(b);
      y = 1.01 * S(2 * a) + r * S(b);
      z = 0.64 * S(a) + r * C(b);
    } else if (mode === 1) {
      const t = a * 2,
        w = (f + 0.515) * (spread ? 1.02 : 0.72),
        R = 1.48 + w * C(t / 2);
      x = R * C(t);
      y = R * S(t) * 0.64 + w * S(t / 2) * 0.77;
      z = R * S(t) * 0.77 - w * S(t / 2) * 0.64;
    } else {
      const v = (f + 0.5) * Math.PI,
        h = C(a) * S(v) - S(a) * S(2 * v),
        k = S(a) * S(v) + C(a) * S(2 * v),
        R = 1.44 + r * 1.4 * h;
      x = R * C(2 * a);
      y = R * S(2 * a) * 0.56 + 0.62 * k;
      z = R * S(2 * a) * 0.83 - 0.42 * k;
    }
    pts.push(new V(x, y + (spread ? f * 0.96 : 0), z));
  }
  return new T.CatmullRomCurve3(pts, true);
}
const box = new T.BoxGeometry(0.12, 0.062, 0.062),
  roof = new T.BoxGeometry(0.064, 0.038, 0.052),
  shell = new T.MeshStandardMaterial({ color: 0xff5a0a }),
  glass = new T.MeshStandardMaterial({ color: 0x222733 }),
  axis = new V(1, 0, 0);
function vehicle() {
  const car = new T.Mesh(box, shell),
    cab = new T.Mesh(roof, glass);
  cab.position.set(-0.01, 0.04, 0);
  car.add(cab);
  car.visible = false;
  return car;
}
function current() {
  return replay ? events.slice(0, +$("time").value) : events;
}
function match(d) {
  let q = $("search").value.trim().toLowerCase();
  return (
    (!$("filter").value || d.state === $("filter").value) &&
    (!q ||
      [d.displayName, d.agentRef, d.activityCategory]
        .join(" ")
        .toLowerCase()
        .includes(q) ||
      events.some(
        (e) => e.ref === d.agentRef && e.trace.toLowerCase().includes(q),
      ))
  );
}
function button(parent, text, fn) {
  let b = document.createElement("button");
  b.textContent = text;
  b.onclick = fn;
  $(parent).append(b);
  return b;
}
function rebuild() {
  const old = new Map(
    items.map((it) => [it.ref, it.mesh.geometry.attributes.position.array]),
  );
  for (const i of items) {
    i.mesh.geometry.dispose();
    i.mesh.material.dispose();
  }
  root.clear();
  items = [];
  $("results").replaceChildren();
  let visible = agents.filter(match);
  const logged = !!token,
    n = logged ? agents.length : Math.min(publicCount || 24, 48);
  if (selected && !visible.some((d) => d.agentRef === selected)) deselect();
  for (const d of visible)
    button("results", d.displayName + "　·　" + d.state, () =>
      pick(d.agentRef),
    );
  if (!logged) $("results").textContent = "匿名视图仅显示在线规模";
  $("count").textContent = logged
    ? visible.length + " / " + agents.length + "　AGENTS"
    : onlineUsers + " 在线用户 · " + publicCount + " 在线会话";
  const shown = logged
    ? visible
    : Array.from({ length: n }, (_, i) => ({ agentRef: "anon" + i }));
  const stride = Math.max(1, Math.ceil(shown.length / 100));
  shown.forEach((d, j) => {
    const ref = d.agentRef;
    if (j % stride && ref !== selected) return;
    const idx = logged ? agents.indexOf(d) : j,
      path = curve(idx, Math.max(n, 1));
    const geom = new T.TubeGeometry(
      path,
      240,
      Math.min(0.053, 0.58 / Math.min(100, n)),
      8,
      true,
    );
    const mesh = new T.Mesh(
      geom,
      new T.MeshStandardMaterial({
        metalness: 0.76,
        roughness: 0.22,
        transparent: true,
      }),
    );
    const car = vehicle();
    mesh.userData.ref = car.userData.ref = ref;
    root.add(mesh, car);
    const from = old.get(ref);
    items.push({
      ref,
      d,
      path,
      mesh,
      car,
      idx,
      from,
      to: from ? geom.attributes.position.array.slice() : null,
      start: performance.now(),
    });
  });
  $("caption").textContent = names[mode];
  paint();
}
function paint() {
  const list = current(),
    seen = new Map();
  for (const e of list)
    if (!["presence", "ready", "receipt"].includes(e.kind)) seen.set(e.ref, e);
  for (const it of items) {
    const { ref, idx, mesh, d } = it,
      m = mesh.material,
      active = selected === ref;
    it.ev = seen.get(ref);
    m.color.set(
      active || (!selected && idx % 12 < 4)
        ? 0xff560c
        : idx % 12 < 6
          ? 0x262e38
          : 0xc6cbd1,
    );
    m.metalness = active || idx % 12 < 4 ? 0.28 : 0.8;
    m.opacity = selected && !active ? 0.055 : 1;
    m.depthWrite = m.opacity === 1;
    m.emissive.set(
      d.state === "degraded" || it.ev?.kind.endsWith("error")
        ? 0xa30000
        : active
          ? 0x8c2902
          : 0,
    );
  }
  if (bridge) {
    root.remove(bridge);
    bridge.geometry.dispose();
    bridge = null;
  }
  for (const it of items)
    if (it.ev?.kind === "handoff" && (!selected || it.ref === selected)) {
      const to = items.find((i) => i.ref === it.ev.detail.target);
      if (!to) continue;
      const a = it.path.getPointAt(0.16),
        b = to.path.getPointAt(0.39);
      const curve = new T.QuadraticBezierCurve3(
        a,
        a
          .clone()
          .lerp(b, 0.5)
          .add(new V(0, 0.55, 0.6)),
        b,
      );
      bridge = new T.Mesh(
        new T.TubeGeometry(curve, 56, 0.018, 8, false),
        shell,
      );
      bridge.userData = { curve, ref: it.ref, at: Date.parse(it.ev.at) };
      root.add(bridge);
      break;
    }
  if (!selected) return;
  let it = items.find((i) => i.ref === selected);
  if (!it) return;
  const { d, ev } = it;
  $("title").textContent = d.displayName;
  $("info").textContent =
    [d.activityCategory, d.state, d.roleTitle].filter(Boolean).join(" · ") +
    "\n" +
    d.agentRef +
    "\n心跳 " +
    new Date(d.heartbeatAt).toLocaleTimeString() +
    (ev
      ? "\n" +
        ev.kind +
        " · " +
        new Date(ev.at).toLocaleTimeString() +
        "\n" +
        ev.trace +
        "\n" +
        JSON.stringify(ev.detail)
      : "");
  const actions = $("actions");
  actions.replaceChildren();
  if (ev)
    button("actions", follow ? "退出跟随" : "跟随事件", () => {
      follow = !follow;
      paint();
    });
  if (ev?.kind === "handoff")
    button("actions", "前往接收方", () => pick(ev.detail.target));
  if (
    replay ||
    !allowed ||
    !owned.includes(selected) ||
    !list.some((e) => e.kind === "ready" && e.ref === selected)
  )
    return;
  for (const [op, name] of Object.entries({
    dispatch: "派发",
    pause: "暂停",
    resume: "恢复",
    handoff: "交接",
    cancel: "取消任务",
    stop: "停止 Agent",
  }))
    button("actions", name, () => command(op, name));
}
function deselect() {
  selected = "";
  follow = false;
  $("card").hidden = true;
  $("receipt").textContent = "";
  paint();
}
function pick(ref) {
  if (!token || !agents.some((a) => a.agentRef === ref)) {
    openMenu();
    return;
  }
  $("menu").close();
  selected = ref;
  follow = false;
  $("card").hidden = false;
  $("receipt").textContent = "";
  if (!items.some((i) => i.ref === ref)) rebuild();
  paint();
}
async function request(path, opts = {}) {
  const r = await fetch(api + path, {
    ...opts,
    headers: {
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
    },
    cache: "no-store",
  });
  if (!r.ok) throw Error(String(r.status));
  return (await r.json()).result;
}
async function command(action, name) {
  const ref = selected,
    who = agents.find((d) => d.agentRef === ref).displayName;
  const session = generation;
  const payload = await new Promise((resolve) => {
    const dlg = document.createElement("dialog");
    const form = document.createElement("form");
    form.method = "dialog";
    const label = document.createElement("h3");
    label.textContent = name + " · " + who + " (" + ref + ")";
    form.append(label);
    const field = document.createElement(
      action === "handoff" ? "select" : "textarea",
    );
    if (action === "handoff") {
      for (const agent of agents)
        if (agent.agentRef !== ref && owned.includes(agent.agentRef))
          field.add(new Option(agent.displayName, agent.agentRef));
    }
    if (action === "dispatch" || action === "handoff") {
      field.required = true;
      field.placeholder = local ? "输入 SHA-256 迭代任务文本" : "输入任务";
      form.append(field);
    }
    const ok = document.createElement("button");
    ok.value = "yes";
    ok.className = "on";
    ok.textContent = "确认" + name;
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.textContent = "返回";
    cancel.onclick = () => dlg.close();
    form.append(cancel, ok);
    dlg.append(form);
    document.body.append(dlg);
    dlg.onclose = () => {
      resolve(dlg.returnValue === "yes" ? field.value : null);
      dlg.remove();
    };
    dlg.showModal();
  });
  if (payload === null || session !== generation || replay || selected !== ref)
    return;
  const id = crypto.randomUUID();
  pending.set(id, ref);
  $("receipt").textContent = "正在提交…";
  try {
    await request("commands", {
      method: "POST",
      body: JSON.stringify({ id, ref, action, payload }),
    });
    if (pending.has(id) && selected === ref)
      $("receipt").textContent = "已排队 · 等待回执";
    setTimeout(() => {
      if (pending.delete(id) && selected === ref)
        $("receipt").textContent = "未收到回执 · 结果未知";
    }, 32000);
  } catch {
    pending.delete(id);
    if (selected === ref)
      $("receipt").textContent = "未确认受理，请检查权限和会话";
  }
}
function apply(rows, e) {
  const i = rows.findIndex((a) => a.agentRef === e.ref);
  if (e.kind === "ended" && i >= 0) rows.splice(i, 1);
  if (e.kind === "presence") {
    if (i < 0) rows.push(e.detail);
    else rows[i] = { ...rows[i], ...e.detail };
  }
}
function ingest(e) {
  if (BigInt(e.cursor) <= BigInt(cursor)) return;
  cursor = e.cursor;
  events.push(e);
  $("time").max = events.length;
  if (e.kind === "receipt" && pending.has(e.trace)) {
    const ref = pending.get(e.trace);
    pending.delete(e.trace);
    if (selected === ref)
      $("receipt").textContent =
        e.detail.action +
        " · " +
        (e.detail.state === "applied" ? "已执行" : "已拒绝");
  }
  if (e.kind === "receipt" && e.detail.action === "stop")
    status("停止 · " + (e.detail.state === "applied" ? "已执行" : "已拒绝"));
  if (replay) return;
  $("time").value = events.length;
  if (
    e.kind === "presence" &&
    agents.some((d) => d.agentRef === e.ref) &&
    !$("filter").value
  ) {
    apply(agents, e);
    const item = items.find((i) => i.ref === e.ref);
    if (item) item.d = e.detail;
    paint();
    return;
  }
  if (["ended", "presence"].includes(e.kind)) {
    apply(agents, e);
    rebuild();
  } else paint();
}
function status(msg, ok = false) {
  $("status").textContent = msg;
  $("status").classList.toggle("ok", ok);
}
async function connect(key) {
  const id = ++generation;
  stream?.abort();
  stream = new AbortController();
  token = key;
  events = [];
  $("time").max = "0";
  $("time").value = "0";
  $("search").value = $("filter").value = "";
  $("tip").hidden = true;
  agents = [];
  owned = [];
  pending.clear();
  historyBase = [];
  cursor = "0";
  publicCount = 0;
  onlineUsers = 0;
  replay = false;
  allowed = false;
  deselect();
  rebuild();
  $("login").textContent = token
    ? "退出当前视图"
    : local
      ? "进入本地实验室"
      : "User Hub 登录";
  try {
    if (!token) {
      do {
        const res = await fetch(api + "public", { signal: stream.signal });
        if (!res.ok) throw Error();
        const a = await res.json();
        if (id !== generation) return;
        publicCount = a.onlineSessions;
        onlineUsers = a.onlineUsers;
        rebuild();
        status(local ? "本地匿名" : "匿名在线", true);
        await new Promise((r) => setTimeout(r, 30000));
      } while (id === generation);
      return;
    }
    const s = await request("snapshot");
    if (id !== generation) return;
    agents = s.agents;
    owned = s.owned;
    allowed = s.control;
    cursor = s.cursor;
    let after = "0";
    while (BigInt(after) < BigInt(cursor)) {
      const page = await request("history?after=" + after);
      if (id !== generation) return;
      if (!page.length) break;
      events.push(...page.filter((e) => BigInt(e.cursor) <= BigInt(cursor)));
      after = page.at(-1).cursor;
    }
    historyBase = agents.filter(
      (d) => !events.some((e) => e.ref === d.agentRef && e.kind === "presence"),
    );
    $("time").max = $("time").value = events.length;
    $("time").value = events.length;
    rebuild();
    while (id === generation) {
      try {
        const r = await fetch(api + "events?after=" + cursor, {
          headers: { Authorization: "Bearer " + token },
          signal: stream.signal,
        });
        if (id !== generation) return;
        if ([401, 403].includes(r.status)) {
          connect("");
          return;
        }
        if (
          !r.ok ||
          !r.headers.get("Content-Type")?.startsWith("text/event-stream")
        )
          throw Error();
        if (!replay)
          status(
            local ? "本地实验室" : s.directoryPartial ? "部分在线" : "实时",
            true,
          );
        let buf = "";
        for await (const chunk of r.body.pipeThrough(new TextDecoderStream())) {
          if (id !== generation) return;
          buf += chunk;
          const lines = buf.split("\n");
          buf = lines.pop();
          for (const line of lines)
            if (line.startsWith("data: ")) ingest(JSON.parse(line.slice(6)));
        }
      } catch {
        if (id !== generation) return;
        status("连接中断 · 重连中");
        await new Promise((r) => setTimeout(r, 2000));
      }
    }
  } catch (err) {
    if (id === generation && token && ["401", "403"].includes(err.message))
      return connect("");
    if (id === generation) status("数据不可用");
  }
}
function openMenu() {
  $("menu").showModal();
  $("nav").setAttribute("aria-expanded", "true");
}
$("menu").onclose = () => $("nav").setAttribute("aria-expanded", "false");
$("nav").onclick = $("status").onclick = openMenu;
$("close").onclick = () => $("menu").close();
$("exit").onclick = deselect;
$("login").onclick = async () => {
  $("menu").close();
  if (token) return connect("");
  if (local) return connect(await (await fetch("/local-session")).json());
  const url = new URL("https://auth.re8ch.com/");
  url.searchParams.set("return_to", location.href);
  url.searchParams.set("handoff", "opener");
  url.hash = "home";
  loginWindow = window.open(url, "re8ch-user-hub");
};
$("search").oninput = $("filter").onchange = rebuild;
$("modes")
  .querySelectorAll("button")
  .forEach(
    (b, i) =>
      (b.onclick = () => {
        mode = i;
        document.querySelector("#modes .on").classList.remove("on");
        b.classList.add("on");
        rebuild();
        $("menu").close();
      }),
  );
$("motion").onclick = () => {
  reduce = !reduce;
  $("motion").textContent = reduce ? "恢复动效" : "减少动效";
};
$("spread").onclick = () => {
  spread = !spread;
  $("spread").textContent = spread ? "收束纤维" : "展开纤维";
  rebuild();
  $("menu").close();
};
function seek(live) {
  replay = !live;
  agents = structuredClone(historyBase);
  if (live) $("time").value = events.length;
  for (const e of current()) apply(agents, e);
  status(
    live ? (local ? "本地实验室" : "实时") : "回放 · " + $("time").value,
    live,
  );
  rebuild();
}
$("time").oninput = () => seek(false);
$("live").onclick = () => seek(true);
$("reset").onclick = () => {
  zoom = 1;
  root.rotation.set(0, 0, 0);
  $("search").value = $("filter").value = "";
  spread = false;
  $("spread").textContent = "展开纤维";
  deselect();
  seek(true);
  $("menu").close();
};
const ray = new T.Raycaster();
function hit(e) {
  ray.setFromCamera(
    new T.Vector2(
      (e.clientX / innerWidth) * 2 - 1,
      1 - (e.clientY / innerHeight) * 2,
    ),
    camera,
  );
  return ray.intersectObjects(
    items.flatMap((i) => (i.car.visible ? [i.car, i.mesh] : [i.mesh])),
    false,
  )[0]?.object.userData.ref;
}
canvas.onpointerdown = (e) => {
  drag = [e.clientX, e.clientY, root.rotation.x, root.rotation.y];
  canvas.setPointerCapture(e.pointerId);
  $("tip").hidden = true;
};
canvas.onpointermove = (e) => {
  if (drag) {
    root.rotation.y = drag[3] + (e.clientX - drag[0]) * 0.006;
    root.rotation.x = drag[2] + (e.clientY - drag[1]) * 0.006;
    return;
  }
  if (!token) return;
  let ref = hit(e),
    d = agents.find((a) => a.agentRef === ref);
  $("tip").hidden = !d;
  if (d) {
    $("tip").textContent = d.displayName + " · " + d.state;
    $("tip").style.left = Math.min(innerWidth - 150, e.clientX + 14) + "px";
    $("tip").style.top = e.clientY + 14 + "px";
  }
};
canvas.onpointerleave = () => ($("tip").hidden = true);
canvas.onpointerup = (e) => {
  if (drag && Math.hypot(e.clientX - drag[0], e.clientY - drag[1]) < 5) {
    let ref = hit(e);
    if (ref) pick(ref);
    else deselect();
  }
  drag = null;
};
canvas.onpointercancel = () => (drag = null);
canvas.ondblclick = (e) => {
  if (selected && hit(e) === selected) {
    follow = true;
    paint();
  }
};
canvas.onwheel = (e) => {
  e.preventDefault();
  zoom = T.MathUtils.clamp(zoom * Math.exp(-e.deltaY * 0.001), 0.6, 3);
};
document.onkeydown = (e) => {
  if (e.key === "Escape" && !$("menu").open) {
    if (follow) {
      follow = false;
      paint();
    } else if (selected) deselect();
    else if (replay) seek(true);
  }
};
const origin = new V(),
  target = new V(),
  look = new V();
function frame(t) {
  requestAnimationFrame(frame);
  let focus;
  if (bridge) bridge.visible = replay || Date.now() - bridge.userData.at < 4000;
  for (const it of items) {
    const { mesh, path, car, ev } = it;
    if (it.from) {
      const a = reduce ? 1 : Math.min(1, (t - it.start) / 650),
        u = a * a * (3 - 2 * a),
        attr = mesh.geometry.attributes.position;
      for (let i = 0; i < attr.array.length; i++)
        attr.array[i] = it.from[i] * (1 - u) + it.to[i] * u;
      attr.needsUpdate = true;
      if (a === 1) it.from = null;
    }
    const age = ev ? (replay ? 0 : Date.now() - Date.parse(ev.at)) : Infinity;
    car.visible =
      !!ev &&
      ["message", "tool.progress", "tool.start", "handoff"].includes(ev.kind) &&
      age < 2200 &&
      !it.from;
    if (car.visible) {
      const u =
        ev.detail?.progress != null
          ? ev.detail.progress / 100
          : reduce
            ? 0.4
            : Math.max(0, age / 2200);
      const track =
        bridge?.userData.ref === it.ref ? bridge.userData.curve : path;
      car.position.copy(track.getPointAt(u));
      car.quaternion.setFromUnitVectors(
        axis,
        track.getTangentAt(u).normalize(),
      );
    }
    if (selected === it.ref) focus = it;
  }
  if (!reduce && !drag && !selected && !replay) root.rotation.y += 0.00065;
  root.updateMatrixWorld();
  const point = focus
    ? root.localToWorld(
        (focus.car.visible
          ? focus.car.position
          : focus.path.getPointAt(0.06)
        ).clone(),
      )
    : origin;
  target.copy(follow ? point : origin);
  look.lerp(target, reduce ? 1 : 0.09);
  const distance =
    Math.max(
      [6.65, 8.4, 7.35][mode] * (spread ? 1.25 : 1),
      8.1 / camera.aspect,
    ) / zoom;
  camera.position.lerp(
    target.clone().add(new V(0, 0, follow ? 2.4 : distance)),
    reduce ? 1 : 0.1,
  );
  camera.lookAt(look);
  renderer.render(scene, camera);
  if (focus) {
    const a = point.clone().project(camera),
      card = $("card");
    card.style.left =
      Math.max(
        10,
        Math.min(
          innerWidth - card.offsetWidth - 10,
          ((1 + a.x) * innerWidth) / 2 + 24,
        ),
      ) + "px";
    card.style.top =
      Math.max(
        80,
        Math.min(
          innerHeight - card.offsetHeight - 45,
          ((1 - a.y) * innerHeight) / 2 - 60,
        ),
      ) + "px";
  }
}
camera.position.z = 7;
let bridge, loginWindow;
window.addEventListener("message", (e) => {
  if (
    !local &&
    loginWindow &&
    e.source === loginWindow &&
    e.origin === "https://auth.re8ch.com" &&
    e.data?.type === "re8ch-gotrue-session"
  )
    connect(e.data.session?.access_token || "");
});
connect("");
requestAnimationFrame(frame);
