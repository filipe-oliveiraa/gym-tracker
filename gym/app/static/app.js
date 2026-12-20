"use strict";
// Gym Tracker frontend. Vanilla JS, no build step, no network dependencies.
// Relative URLs everywhere so it works on the direct port and under Home Assistant ingress.
// Logging principles: last session pre-fills every set, one tap completes a set and starts the rest
// timer, records are flagged the moment they happen, nothing is lost if the app is closed mid-workout.

const $ = (s, el = document) => el.querySelector(s);
const view = $("#view");
const S = { user: localStorage.getItem("gym.user"), config: null, exercises: null };
const U = () => encodeURIComponent(S.user);

// ---------- helpers ----------
async function api(path, opts = {}) {
  let res;
  try {
    res = await fetch("api/" + path, {
      method: opts.method || "GET",
      headers: opts.body ? { "Content-Type": "application/json" } : {},
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
  } catch (e) {
    const err = new Error("no connection to the Pi");
    err.network = true;
    throw err;
  }
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try { msg = (await res.json()).detail || msg; } catch (e) { /* not json */ }
    throw new Error(typeof msg === "string" ? msg : "Invalid input");
  }
  return res.json();
}
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// iOS shows a comma on the decimal keypad in Portuguese locales
const parseNum = (v) => { const n = parseFloat(String(v).replace(",", ".")); return Number.isFinite(n) && n > 0 ? n : 0; };
const num = (n) => (Math.round(n * 100) / 100).toLocaleString("en", { maximumFractionDigits: 2, useGrouping: false });
const kg = (n) => num(n) + " kg";
const e1rm = (w, r) => (r <= 0 || w <= 0 ? 0 : r === 1 || r > 12 ? w : Math.round(w * (1 + r / 30) * 10) / 10);
const fmtDate = (iso) => {
  const d = new Date(iso);
  const opts = { weekday: "short", day: "numeric", month: "short" };
  if (d.getFullYear() !== new Date().getFullYear()) opts.year = "numeric";
  return d.toLocaleDateString("en-GB", opts);
};
const fmtTime = (iso) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const mins = (a, b) => Math.max(1, Math.round((new Date(b) - new Date(a)) / 60000));
const dur = (m) => (m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`);
const load = (w) => (w > 0 ? num(w) : "BW");
const repsText = (s) => (s.reps_r != null ? `${s.reps}/${s.reps_r}` : `${s.reps}`);
// "W" warm-up, "↓" drop set, "@2" = 2 reps in reserve
const setsText = (sets) => sets.map((s) => `${s.kind === "warmup" ? "W " : s.kind === "drop" ? "↓" : ""}${load(s.weight)}×${repsText(s)}${s.rir != null ? ` @${s.rir}` : ""}`).join("   ");
const effReps = (s) => (s.reps_r != null ? Math.min(s.reps, s.reps_r) : s.reps);
// How the weight is read, shown under the exercise name
const loadHint = (e) => [e.weight_mode === "each" ? (e.equipment === "Dumbbell" ? "kg per dumbbell" : "kg per side") : "",
  e.unilateral ? "one side at a time, left and right reps" : ""].filter(Boolean).join(", ");
const ago = (iso) => {
  const d = Math.round((Date.now() - new Date(iso)) / 86400000);
  return d <= 0 ? "today" : d === 1 ? "yesterday" : d < 14 ? `${d} days ago` : fmtDate(iso);
};

// ---------- outbox: set edits that could not reach the Pi are kept and re-sent ----------
// Only network failures are queued (the server never saw them). HTTP errors are real rejections and roll back.
const Outbox = {
  key: "gym.outbox",
  all() { try { return JSON.parse(localStorage.getItem(this.key) || "{}"); } catch (e) { return {}; } },
  save(o) { localStorage.setItem(this.key, JSON.stringify(o)); this.badge(); },
  put(sid, body) { const o = this.all(); o[sid] = { ...(o[sid] || {}), ...body }; this.save(o); },
  size() { return Object.keys(this.all()).length; },
  badge() {
    const n = this.size(), el = $("#sync");
    el.classList.toggle("hidden", !n);
    el.textContent = `${n} change${n > 1 ? "s" : ""} waiting for connection`;
  },
  async flush() {
    if (this.busy) return;
    this.busy = true;
    try {
      for (const [sid, body] of Object.entries(this.all())) {
        try {
          await api(`sets/${sid}`, { method: "PATCH", body });
        } catch (e) {
          if (e.network) break;               // still offline, try later
          console.warn("Dropped rejected change", sid, e);  // set deleted meanwhile, etc.
        }
        const o = this.all(); delete o[sid]; this.save(o);
      }
    } finally { this.busy = false; }
  },
};
// PATCH a set; on a network failure queue it and report success-ish so the UI stays as the user left it
async function patchSet(sid, body) {
  try {
    if (Outbox.size()) await Outbox.flush();
    if (Outbox.all()[sid]) { Outbox.put(sid, body); return { queued: true, prs: [] }; }
    return await api(`sets/${sid}`, { method: "PATCH", body });
  } catch (e) {
    if (!e.network) throw e;
    Outbox.put(sid, body);
    return { queued: true, prs: [] };
  }
}
window.addEventListener("online", () => Outbox.flush());
setInterval(() => { if (Outbox.size()) Outbox.flush(); }, 10000);

function toast(msg, record) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.toggle("record", !!record);
  t.classList.remove("hidden");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => t.classList.add("hidden"), record ? 3500 : 2500);
}
function fail(e) { console.error(e); toast("Not saved: " + e.message + ". Check the connection and try again."); }

function openSheet(html) {
  const sh = $("#sheet");
  sh.innerHTML = `<div class="sheet-body">${html}</div>`;
  sh.classList.remove("hidden");
  return sh;
}
function closeSheet() { const sh = $("#sheet"); sh.classList.add("hidden"); sh.innerHTML = ""; sh.onclick = null; }

async function exercises(force) {
  if (!S.exercises || force) S.exercises = await api(`exercises?user=${U()}`);
  return S.exercises;
}

// Keep the screen on while a workout is open (Safari 16.4+; silently ignored elsewhere)
const Wake = {
  lock: null,
  async on() { try { if ("wakeLock" in navigator && !this.lock) this.lock = await navigator.wakeLock.request("screen"); } catch (e) { /* not allowed */ } },
  off() { try { this.lock?.release(); } catch (e) { /* ignore */ } this.lock = null; },
};
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && Wake.wanted) { Wake.lock = null; Wake.on(); } });

// Exercise picker: resolves with an exercise object or null
function pickExercise(exclude = []) {
  return new Promise(async (resolve) => {
    let all;
    try { all = (await exercises()).filter((e) => !exclude.includes(e.id)); } catch (e) { fail(e); return resolve(null); }
    const sh = openSheet(`
      <div class="spread"><h1 style="margin:0">Add exercise</h1><button class="btn-link" data-x>Cancel</button></div>
      <input id="ex-q" type="search" placeholder="Search, or type a new name" autocomplete="off" style="margin:14px 0 4px">
      <div id="ex-list"></div>`);
    const body = sh.querySelector(".sheet-body");
    const done = (v) => { closeSheet(); resolve(v); };
    sh.onclick = (ev) => { if (ev.target === sh) done(null); };
    const render = () => {
      const raw = $("#ex-q", sh).value.trim();
      const qv = raw.toLowerCase();
      const hits = all.filter((e) => !qv || e.name.toLowerCase().includes(qv) || e.muscle.toLowerCase().includes(qv));
      hits.sort((a, b) => (b.last_used || "").localeCompare(a.last_used || "") || a.name.localeCompare(b.name));
      const exact = all.some((e) => e.name.toLowerCase() === qv);
      $("#ex-list", sh).innerHTML = (qv && !exact ? `<button class="pick" data-new><b>Create "${esc(raw)}"</b></button>` : "") +
        hits.slice(0, 80).map((e) => `<button class="pick" data-id="${e.id}"><div>${esc(e.name)}</div>
          <div class="item-sub">${esc(e.muscle)}, ${esc(e.equipment.toLowerCase())}${e.last_used ? `, last ${ago(e.last_used)}` : ""}</div></button>`).join("");
    };
    render();
    $("#ex-q", sh).oninput = render;
    body.onclick = async (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      if (b.hasAttribute("data-x")) return done(null);
      if (b.dataset.id) return done(all.find((e) => e.id == b.dataset.id));
      if (b.hasAttribute("data-new")) {
        const name = $("#ex-q", sh).value.trim();
        const muscles = ["Chest", "Back", "Shoulders", "Biceps", "Triceps", "Quads", "Hamstrings", "Glutes", "Calves", "Core", "Cardio", "Other"];
        const equip = ["Barbell", "Dumbbell", "Machine", "Cable", "Bodyweight", "Other"];
        body.innerHTML = `<h1>${esc(name)}</h1>
          <label class="field">Main muscle<select id="m">${muscles.map((m) => `<option>${m}</option>`).join("")}</select></label>
          <label class="field" style="margin-top:12px">Equipment<select id="q">${equip.map((m) => `<option>${m}</option>`).join("")}</select></label>
          <label class="field" style="margin-top:12px">Weight you enter<select id="wm"><option value="total">Total (bar and plates, machine stack)</option><option value="each">Per dumbbell or per side</option></select></label>
          <label class="field" style="margin-top:12px">Sides<select id="uni"><option value="0">Both together</option><option value="1">One side at a time (left and right reps)</option></select></label>
          <button class="btn btn-primary btn-block btn-big" id="mk" style="margin-top:22px">Create exercise</button>
          <button class="btn btn-link btn-block" data-x>Cancel</button>`;
        $("#q", sh).onchange = (ev) => { $("#wm", sh).value = ev.target.value === "Dumbbell" ? "each" : "total"; };
        $("#mk", sh).onclick = async () => {
          try {
            const e = await api("exercises", { method: "POST", body: { name, muscle: $("#m", sh).value, equipment: $("#q", sh).value,
              weight_mode: $("#wm", sh).value, unilateral: $("#uni", sh).value === "1", user: S.user } });
            await exercises(true);
            done(e);
          } catch (err) { fail(err); }
        };
      }
    };
  });
}

// ---------- rest timer (survives reloads; drains left to right) ----------
// Short beep when rest is over. iOS only allows audio after a tap, so the context is unlocked on the first touch.
const Beep = {
  ctx: null,
  unlock() { try { if (!this.ctx) this.ctx = new (window.AudioContext || window.webkitAudioContext)(); this.ctx.resume(); } catch (e) { /* no audio */ } },
  play() {
    if (!this.ctx) return;
    try {
      [0, 0.25].forEach((t) => {
        const o = this.ctx.createOscillator(), g = this.ctx.createGain(), at = this.ctx.currentTime + t;
        o.frequency.value = 880; o.connect(g); g.connect(this.ctx.destination);
        g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(0.4, at + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, at + 0.18);
        o.start(at); o.stop(at + 0.2);
      });
    } catch (e) { /* ignore */ }
  },
};
document.addEventListener("touchstart", () => Beep.unlock(), { once: true, passive: true });
document.addEventListener("click", () => Beep.unlock(), { once: true });

// Rest over while the phone is locked or in another app: the Pi sends an HA push at the end of the rest.
// Scheduled when the page goes to the background, cancelled when it comes back.
const Push = {
  pending: false,
  on() { return S.config?.push_users?.includes(S.user); },
  schedule() {
    if (!this.on() || !Rest.end || Rest.end - Date.now() < 3000) return;
    const body = new Blob([JSON.stringify({ user: S.user, end_ms: Rest.end, label: Rest.label })], { type: "application/json" });
    this.pending = navigator.sendBeacon ? navigator.sendBeacon("api/rest/push", body) : (fetch("api/rest/push", { method: "POST", body, keepalive: true }), true);
  },
  cancel() {
    if (!this.pending) return;
    this.pending = false;
    fetch(`api/rest/push?user=${encodeURIComponent(S.user)}`, { method: "DELETE", keepalive: true }).catch(() => {});
  },
};
document.addEventListener("visibilitychange", () => (document.hidden ? Push.schedule() : Push.cancel()));
window.addEventListener("pagehide", () => Push.schedule());

const Rest = {
  end: Number(localStorage.getItem("gym.restEnd")) || 0,
  total: Number(localStorage.getItem("gym.restTotal")) || 120,
  ex: localStorage.getItem("gym.restEx"),
  label: localStorage.getItem("gym.restLabel") || "",
  save() {
    localStorage.setItem("gym.restEnd", this.end); localStorage.setItem("gym.restTotal", this.total);
    localStorage.setItem("gym.restEx", this.ex || ""); localStorage.setItem("gym.restLabel", this.label);
  },
  // Rest length per exercise: what you last adjusted it to wins over the routine's value
  forEx(exId, fallback) { return Number(localStorage.getItem(`gym.rest.${exId}`)) || fallback || 120; },
  start(seconds, exId, label) {
    if (!seconds) return;
    this.ex = exId; this.label = label || "";
    this.total = seconds; this.end = Date.now() + seconds * 1000; this.buzzed = false; this.save(); this.tick();
  },
  add(s) {
    const left = Math.max(0, this.end - Date.now()) / 1000 + s;
    if (left <= 0) return this.stop();
    this.end = Date.now() + left * 1000; this.buzzed = false;
    this.total = Math.max(15, this.total + s);  // the planned rest, remembered for this exercise
    if (this.ex) localStorage.setItem(`gym.rest.${this.ex}`, this.total);
    this.save(); this.tick();
  },
  stop() { this.end = 0; localStorage.removeItem("gym.restEnd"); Push.cancel(); this.tick(); },
  tick() {
    const el = $("#rest");
    const left = Math.ceil((this.end - Date.now()) / 1000);
    if (!this.end || left < -20) { el.classList.add("hidden"); if (this.end) this.stop(); return; }
    el.classList.remove("hidden");
    el.classList.toggle("over", left <= 0);
    $("#rest-fill").style.transform = `scaleX(${Math.max(0, left / this.total)})`;
    $("#rest-left").textContent = left <= 0 ? "Go" : `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
    $("#rest-next").textContent = this.label;
    if (left <= 0 && !this.buzzed) { this.buzzed = true; Beep.play(); if (navigator.vibrate) navigator.vibrate([200, 100, 200]); }
  },
};
setInterval(() => Rest.tick(), 250);
$("#rest").onclick = (ev) => {
  const v = ev.target.closest("button")?.dataset.rest;
  if (v === "skip") Rest.stop(); else if (v) Rest.add(Number(v));
};

// ---------- plate calculator ----------
const PLATES = [25, 20, 15, 10, 5, 2.5, 1.25];
const PLATE_COLOR = { 25: "var(--red)", 20: "var(--blue)", 15: "var(--yellow)", 10: "var(--green)", 5: "var(--chalk)", 2.5: "var(--dust)", 1.25: "var(--dust)" };
function platesFor(total, bar) {
  let side = Math.max(0, (total - bar) / 2);
  const out = [];
  for (const p of PLATES) while (side >= p - 1e-9) { out.push(p); side = Math.round((side - p) * 1000) / 1000; }
  return { out, rest: side * 2 };
}
function plateSheet(weight, perSide = false) {
  // perSide: the exercise is logged as plates on each side (weight_mode "each"), the bar not included
  let bar = Number(localStorage.getItem("gym.bar")) || 20;
  const sh = openSheet("");
  const body = sh.querySelector(".sheet-body");
  sh.onclick = (ev) => { if (ev.target === sh) closeSheet(); };
  const render = () => {
    const total = perSide ? bar + 2 * (weight || 0) : weight;
    const { out, rest } = platesFor(total, bar);
    body.innerHTML = `<div class="spread"><h1 style="margin:0">Plates</h1><button class="btn-link" data-x>Close</button></div>
      <label class="field" style="margin-top:14px">${perSide ? "Plates on each side, kg" : "Total weight, kg"}<input id="pw" inputmode="decimal" value="${weight ? num(weight) : ""}"></label>
      ${perSide ? `<p class="small muted">With the bar: ${kg(total)} in total</p>` : ""}
      <div class="seg" style="margin-top:12px">${[20, 15, 10].map((b) => `<button data-bar="${b}" class="${b === bar ? "on" : ""}">${b} kg bar</button>`).join("")}</div>
      <h2>Each side</h2>
      ${total < bar ? `<p class="muted">Lighter than the bar.</p>` : out.length ? `<div class="plates">${out.map((p) =>
        `<span class="plate-chip" style="--c:${PLATE_COLOR[p]};--h:${40 + p * 2.4}px;--t:${[15, 5, 2.5, 1.25].includes(p) ? "var(--iron)" : "#fff"}">${num(p)}</span>`).join("")}</div>
        <p class="muted" style="margin-top:10px">${out.map(num).join(" + ")} kg per side</p>` : `<p class="muted">Just the bar.</p>`}
      ${rest > 0.001 ? `<p class="muted">${kg(rest)} can't be made with standard plates.</p>` : ""}`;
    $("#pw", body).oninput = (ev) => { weight = parseNum(ev.target.value); const pos = ev.target.selectionStart; render(); const i = $("#pw", body); i.focus(); i.setSelectionRange(pos, pos); };
  };
  body.onclick = (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.hasAttribute("data-x")) return closeSheet();
    if (b.dataset.bar) { bar = Number(b.dataset.bar); localStorage.setItem("gym.bar", bar); render(); }
  };
  render();
}

// ---------- views ----------
function viewProfile() {
  $("#tabs").classList.add("hidden");
  view.innerHTML = `<div class="profiles"><h1>Who's training?</h1>
    ${S.config.users.map((u) => `<button data-u="${esc(u)}">${esc(u)}</button>`).join("")}</div>`;
  view.onclick = (ev) => {
    const u = ev.target.closest("button")?.dataset.u;
    if (!u) return;
    S.user = u; S.exercises = null;
    localStorage.setItem("gym.user", u);
    location.hash = "#/";
    route();
  };
}

// Next routine in the rotation: the one after the last routine done (matched by id, or by name for imports)
function nextRoutine(routines, done) {
  if (!routines.length) return null;
  const last = done.find((w) => routines.some((r) => r.id === w.routine_id || r.name === w.name));
  if (!last) return routines[0];
  const i = routines.findIndex((r) => r.id === last.routine_id || r.name === last.name);
  return routines[(i + 1) % routines.length];
}

async function startWorkout(b, routineId, day = null) {
  b.disabled = true;
  try {
    const w = await api("workouts", { method: "POST", body: { user: S.user, routine_id: routineId ? Number(routineId) : null, ...(day ? { day } : {}) } });
    location.hash = `#/workout/${w.id}`;
  } catch (e) { fail(e); b.disabled = false; }
}

const secureHint = () => location.protocol === "http:" && S.config.https_url ? `<a class="item" href="${esc(S.config.https_url)}" style="border:0;padding-top:0">
  <div class="item-title" style="color:var(--blue)">Open the secure version</div>
  <div class="item-sub">Needed for the barcode scanner. Add it to the home screen instead of this one.</div></a>` : "";

const sumOf = (list, k) => list.reduce((a, x) => a + (x[k] || 0), 0);

// Home: a summary of today. Training happens in Train, food in Food.
async function viewHome() {
  const [active, routines, sum, food, done, cardio] = await Promise.all([
    api(`workouts/active?user=${U()}`), api(`routines?user=${U()}`), api(`summary?user=${U()}`),
    api(`nutrition/day?user=${U()}&day=${isoDay(new Date())}`).catch(() => null), api(`workouts?user=${U()}&limit=20`),
    api(`cardio?user=${U()}`).catch(() => null),
  ]);
  const next = nextRoutine(routines, done);
  const max = Math.max(1, ...sum.weeks);
  const today = done.filter((w) => isoDay(new Date(w.started_at)) === isoDay(new Date()));
  view.innerHTML = `
    <h1>Hi ${esc(S.user)}</h1>
    ${secureHint()}
    <h2>Training</h2>
    ${active ? `<a class="continue" href="#/workout/${active.id}"><b>Continue ${esc(active.name)}</b>
        <div class="small">Started at ${fmtTime(active.started_at)}</div></a>`
      : next ? `${today.length ? `<a class="item" href="#/workout/${today[0].id}" style="margin-bottom:12px"><div class="item-title">Done today: ${esc(today.map((w) => w.name).join(", "))}</div>
        <div class="item-sub">${sumOf(today, "sets")} set${sumOf(today, "sets") === 1 ? "" : "s"}, ${kg(sumOf(today, "volume"))} lifted</div></a>` : ""}`
        +  `<div class="next-card"><div><div class="small muted">Next workout</div><div class="item-title" style="font-size:22px">${esc(next.name)}</div>
        <div class="item-sub">${next.items.length} exercise${next.items.length === 1 ? "" : "s"}</div></div>
        <button class="btn btn-primary btn-block btn-big" data-routine="${next.id}" style="margin-top:12px">Start ${esc(next.name)}</button>
        <a class="btn-link" href="#/train" style="display:inline-block;margin-top:10px">Other workout</a></div>`
      : today.length ? `<a class="item" href="#/workout/${today[0].id}"><div class="item-title">Done today: ${esc(today[0].name)}</div>
        <div class="item-sub">${today[0].sets} set${today[0].sets === 1 ? "" : "s"}, ${kg(today[0].volume)} lifted</div></a>`
      : `<a class="btn btn-primary btn-block btn-big" href="#/train">Go to Train</a>`}
    ${cardio && cardio.goal_per_week ? `<a class="item spread" href="#/train" style="margin-top:10px"><span>Cardio this week</span>
      <span class="${cardio.this_week >= cardio.goal_per_week ? "ok-text" : "muted"}">${cardio.this_week} of ${cardio.goal_per_week}${cardio.this_week >= cardio.goal_per_week ? " ✓" : ""}</span></a>` : ""}
    ${food ? `<h2 class="spread"><span>Food today</span><a class="btn-link small" href="#/food">Open</a></h2>
      <a href="#/food" class="home-macros" aria-label="Food today">${macroMini(food.totals, food.goals || {})}</a>` : ""}
    <h2>This week</h2>
    <div class="figures"><div class="figure"><b>${sum.week}</b><span class="small muted">workouts in the last 7 days</span></div>
      <div class="figure"><b>${sum.total}</b><span class="small muted">workouts logged</span></div></div>
    <div class="bars" aria-label="Workouts per week, last 12 weeks">${sum.weeks.map((w, i) =>
      `<div class="${i === sum.weeks.length - 1 ? "now" : ""}" style="height:${(w / max) * 100}%" title="${w} workouts"></div>`).join("")}</div>
    <div class="axis" style="margin-top:6px"><span>12 weeks ago</span><span>This week</span></div>
    ${sum.recent_prs.length ? `<h2>New records, last 30 days</h2><div class="list">` + sum.recent_prs.slice(0, 5).map((p) => `
      <a class="item spread" href="#/exercise/${p.exercise_id}"><div><div class="item-title">${esc(p.name)}</div>
        <div class="item-sub">${p.kind === "reps" ? `${p.reps} reps` : `${num(p.weight)} kg × ${p.reps}`}, ${ago(p.started_at)}</div></div>
        <span class="chip record">${p.kind === "reps" ? `${p.value} reps` : kg(p.e1rm)}</span></a>`).join("") + `</div>` : ""}`;
  view.onclick = (ev) => {
    const b = ev.target.closest("button");
    if (b?.dataset.routine) startWorkout(b, b.dataset.routine);
  };
}

// Train: start a routine, see what was done on any day (‹ ›), manage routines
async function viewTrain(dayArg) {
  const day = dayArg && /^\d{4}-\d{2}-\d{2}$/.test(dayArg) ? dayArg : isoDay(new Date());
  const isToday = day === isoDay(new Date());
  const [active, routines, done, cardio] = await Promise.all([
    api(`workouts/active?user=${U()}`), api(`routines?user=${U()}`), api(`workouts?user=${U()}&limit=400`),
    api(`cardio?user=${U()}&days=1&until=${day}`),
  ]);
  const next = nextRoutine(routines, done);
  const onDay = done.filter((w) => isoDay(new Date(w.started_at)) === day);
  const cardioDay = cardio.sessions;
  view.innerHTML = `
    <div class="spread"><h1 style="margin:0">Train</h1>
      <div class="row"><a class="icon-btn btn" href="#/train/${shiftDay(day, -1)}" aria-label="Previous day">‹</a>
        <span class="small" style="min-width:84px;text-align:center">${dayLabel(day)}</span>
        ${isToday ? `<span class="icon-btn btn" aria-hidden="true" style="opacity:.3">›</span>` : `<a class="icon-btn btn" href="#/train/${shiftDay(day, 1)}" aria-label="Next day">›</a>`}</div></div>
    ${active ? `<a class="continue" href="#/workout/${active.id}" style="margin-top:14px"><b>Continue ${esc(active.name)}</b>
        <div class="small">Started at ${fmtTime(active.started_at)}</div></a>` : ""}
    ${onDay.length ? `<h2>${isToday ? "Done today" : "Done this day"}</h2><div class="list">${onDay.map((w) => `<a class="item" href="#/workout/${w.id}">
        <div class="spread"><span class="item-title">${esc(w.name)}</span><span class="small muted">${fmtTime(w.started_at)}</span></div>
        <div class="item-sub">${dur(mins(w.started_at, w.ended_at))}, ${w.sets} set${w.sets === 1 ? "" : "s"}, ${kg(w.volume)} lifted</div></a>`).join("")}</div>`
      : !isToday && !cardioDay.length ? `<p class="muted" style="margin-top:18px">Rest day. Nothing logged on this day.</p>` : ""}
    ${!active ? `<h2>${isToday ? "Start a workout" : "Forgot to log one? Add it to this day"}</h2>
      ${routines.length ? `${next ? `<div class="next-card"><div class="small muted">Next in your rotation</div>
          <div class="spread" style="margin-top:2px"><span class="item-title" style="font-size:22px">${esc(next.name)}</span>
            <span class="small muted">${next.items.length} exercise${next.items.length === 1 ? "" : "s"}</span></div>
          <button class="btn btn-primary btn-block btn-big" data-routine="${next.id}" style="margin-top:12px" aria-label="Start ${esc(next.name)}">Start ${esc(next.name)}</button></div>` : ""}
        <div class="list" style="margin-top:12px">${routines.filter((r) => !next || r.id !== next.id).map((r) => `<div class="routine-row">
          <details><summary><span class="item-title">${esc(r.name)}</span> <span class="small muted">${r.items.length} exercise${r.items.length === 1 ? "" : "s"}</span></summary>
            <div class="item-sub" style="margin-top:4px">${esc(r.items.map((i) => i.name).join(", ")) || "No exercises yet"}</div></details>
          <button class="btn btn-sm" data-routine="${r.id}" aria-label="Start ${esc(r.name)}">Start</button></div>`).join("")}</div>`
        : `<p class="muted">Save your usual sessions (Push, Pull, Legs) as routines: every set then opens with last time's weights.</p>`}
      <button class="btn btn-block" data-start style="margin-top:12px">${isToday ? "Start empty workout" : "Empty workout on this day"}</button>` : ""}
    ${!isToday ? `<a class="btn-link" href="#/train" style="display:inline-block;margin-top:18px">Back to today</a>` : ""}
    <h2 class="spread"><span>Cardio</span><span class="small muted">${cardio.this_week} of ${cardio.goal_per_week} this week${cardio.this_week >= cardio.goal_per_week && cardio.goal_per_week ? " ✓" : ""}</span></h2>
    ${cardioDay.length ? `<div class="list">${cardioDay.map((c) => `<div class="item spread"><div><div class="item-title">${esc(c.kind)}, ${c.minutes} min</div>
        <div class="item-sub">${c.avg_bpm ? `${c.avg_bpm} bpm average` : "No heart rate"}${c.notes ? `, ${esc(c.notes)}` : ""}</div></div>
        <button class="btn-link" style="flex:none" data-cdel="${c.id}" aria-label="Remove ${esc(c.kind)} ${c.minutes} min">Remove</button></div>`).join("")}</div>` : ""}
    <button class="btn btn-block" data-cardio style="margin-top:10px">Log cardio${isToday ? "" : " on this day"}</button>
    <div class="row" style="margin-top:22px"><a class="btn-link" href="#/routines">Edit routines</a><a class="btn-link" href="#/routine/new">New routine</a></div>`;
  view.onclick = (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.hasAttribute("data-start") || b.dataset.routine) startWorkout(b, b.dataset.routine, isToday ? null : day);
    if (b.hasAttribute("data-cardio")) cardioSheet(day, cardio.goal_per_week).then((ok) => ok && route());
    if (b.dataset.cdel) api(`cardio/${b.dataset.cdel}`, { method: "DELETE" }).then(() => { toast("Removed"); route(); }).catch(fail);
  };
}

// Log a cardio session: type, minutes (35 by default, as in the protocol), optional average heart rate
function cardioSheet(day, goal) {
  return new Promise((resolve) => {
    const KINDS = ["Treadmill", "Bike", "Elliptical", "Stairs", "Outdoor", "Other"];
    let kind = localStorage.getItem("gym.cardio.kind") || "Treadmill", minutes = Number(localStorage.getItem("gym.cardio.min")) || 35;
    const sh = openSheet("");
    const body = sh.querySelector(".sheet-body");
    const done = (v) => { closeSheet(); resolve(v); };
    sh.onclick = (ev) => { if (ev.target === sh) done(false); };
    const render = () => {
      body.innerHTML = `<div class="spread"><h1 style="margin:0">Cardio</h1><button class="btn-link" data-x>Close</button></div>
        <p class="small muted">${dayLabel(day)}</p>
        <div class="chips-row">${KINDS.map((k) => `<button class="btn btn-sm ${k === kind ? "btn-primary" : ""}" data-k="${k}">${k}</button>`).join("")}</div>
        <div class="stepper" style="margin-top:10px"><button class="btn" data-m="-5" aria-label="5 minutes less">−</button>
          <label class="field" style="flex:1">Minutes<input id="cm" inputmode="numeric" pattern="[0-9]*" value="${minutes}"></label>
          <button class="btn" data-m="5" aria-label="5 minutes more">+</button></div>
        <label class="field" style="margin-top:10px">Average heart rate, bpm (optional)<input id="cb" inputmode="numeric" pattern="[0-9]*" placeholder="e.g. 135"></label>
        <button class="btn btn-primary btn-block btn-big" data-save style="margin-top:14px">Save cardio</button>
        <p class="small muted" style="margin:14px 0 4px">Goal, sessions a week</p>
        <div class="chips-row">${[0, 1, 2, 3, 4, 5].map((n) => `<button class="btn btn-sm ${n === goal ? "btn-primary" : ""}" data-g="${n}" aria-label="Goal ${n} a week">${n}</button>`).join("")}</div>`;
    };
    render();
    body.onclick = async (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      if (b.hasAttribute("data-x")) return done(false);
      if (b.dataset.k) { kind = b.dataset.k; minutes = parseNum($("#cm", body).value) || minutes; const bpm = $("#cb", body).value; render(); $("#cb", body).value = bpm; return; }
      if (b.dataset.m) { minutes = Math.max(1, (parseNum($("#cm", body).value) || 0) + Number(b.dataset.m)); $("#cm", body).value = minutes; return; }
      if (b.dataset.g) {
        try { goal = (await api("cardio/goal", { method: "PUT", body: { user: S.user, per_week: Number(b.dataset.g) } })).per_week; }
        catch (e) { return fail(e); }
        const keep = { m: $("#cm", body).value, b: $("#cb", body).value }; render(); $("#cm", body).value = keep.m; $("#cb", body).value = keep.b;
        return toast(`Goal: ${goal} a week`);
      }
      if (b.hasAttribute("data-save")) {
        minutes = Math.round(parseNum($("#cm", body).value));
        const bpm = Math.round(parseNum($("#cb", body).value)) || null;
        if (!(minutes > 0)) return toast("Add the minutes");
        b.disabled = true;
        try {
          await api("cardio", { method: "POST", body: { user: S.user, day, kind, minutes, avg_bpm: bpm } });
          localStorage.setItem("gym.cardio.kind", kind); localStorage.setItem("gym.cardio.min", String(minutes));
          toast("Cardio saved"); done(true);
        } catch (e) { b.disabled = false; fail(e); }
      }
    };
  });
}

// Progress: History and Exercises under one tab
function progressSeg(on) {
  return `<div class="seg" role="tablist" style="margin-bottom:14px">
    <a role="tab" href="#/progress" class="${on === "history" ? "on" : ""}" aria-selected="${on === "history"}">History</a>
    <a role="tab" href="#/progress/exercises" class="${on === "exercises" ? "on" : ""}" aria-selected="${on === "exercises"}">Exercises</a></div>`;
}

// Me: who is using the app, goals, data, settings
function viewMe() {
  view.innerHTML = `
    <div class="spread"><h1>${esc(S.user)}</h1><button class="btn-link" data-switch>Switch person</button></div>
    ${secureHint()}
    <div class="list" style="margin-top:10px">
      <a class="item" href="#/food"><div class="item-title">Daily food goals</div><div class="item-sub">Set them at the bottom of Food</div></a>
      <a class="item" href="#/routines"><div class="item-title">Routines</div><div class="item-sub">Edit, reorder, plan RIR per set</div></a>
      <a class="item" href="#/progress/exercises"><div class="item-title">Exercises and machines</div><div class="item-sub">How weight is logged, machines, records</div></a>
      <a class="item" href="api/export.csv?user=${U()}" download><div class="item-title">Download workouts (CSV)</div></a>
      <a class="item" href="api/export/food.csv?user=${U()}" download><div class="item-title">Download food (CSV)</div></a>
      <a class="item" href="api/docs" target="_blank" rel="noopener"><div class="item-title">API docs</div><div class="item-sub">For imports and automations</div></a>
    </div>
    <p class="small muted" style="margin-top:20px">Your data stays on the Pi at home.</p>`;
  view.onclick = (ev) => {
    if (ev.target.closest("[data-switch]")) { localStorage.removeItem("gym.user"); S.user = null; S.exercises = null; route(); }
  };
}

let clockTimer;
async function viewWorkout(id) {
  let w = await api(`workouts/${id}`);
  const live = !w.ended_at;
  if (live) { Wake.wanted = true; Wake.on(); }
  const allSets = () => w.exercises.flatMap((e) => e.sets);
  // Exercises with every set ticked fold to one line during a live workout, so the page shows what is left
  const opened = new Set();
  const allDone = (e) => e.sets.length > 0 && e.sets.every((x) => x.done);
  let lastTicked = null;
  const sameGroup = (e) => {  // the exercise just ticked, or its superset partners
    if (e.exercise_id === lastTicked) return true;
    const t = w.exercises.find((x) => x.exercise_id === lastTicked);
    return !!(t && t.superset && t.superset === e.superset);
  };
  const isFolded = (e) => live && allDone(e) && !opened.has(String(e.exercise_id)) && !sameGroup(e);
  const foldText = (e) => {
    const work = e.sets.filter((x) => x.done && x.kind === "normal");
    const top = work.reduce((a, x) => (x.weight > (a?.weight ?? -1) ? x : a), null);
    return `<span class="ok">✓</span> ${work.length} set${work.length === 1 ? "" : "s"}${e.sets.some((x) => x.kind === "drop" && x.done) ? " + drops" : ""}${top ? `, top ${load(top.weight)} × ${repsText(top)}` : ""}${e.variant ? `, ${esc(e.variant)}` : ""}`;
  };
  const refold = (e) => {
    const sec = view.querySelector(`section[data-ex="${e.exercise_id}"]`);
    if (!sec) return;
    sec.querySelector(".fold-sum").innerHTML = foldText(e);
    sec.classList.toggle("folded", isFolded(e));
  };
  // Double progression: sets that reached the top of the range last time, not raised yet
  const pendingUp = (e) => (e.progress || []).filter((p) => { const s = e.sets.find((x) => x.id === p.set_id); return s && !s.done && s.weight === p.from; });
  const upHint = (e) => {
    const up = pendingUp(e);
    if (!up.length) return "";
    const nums = up.map((p) => e.sets.filter((x) => x.kind === "normal" && x.position <= p.position).length);
    return `<div class="up-hint"><div><b>↑ Go up${up.length === e.sets.filter((x) => x.kind === "normal").length ? "" : ` on set${nums.length > 1 ? "s" : ""} ${nums.join(", ")}`}</b>
      <div class="small">Last time you hit ${e.rep_max} reps at the planned RIR. ${load(up[0].from)} to ${load(up[0].to)} kg, aim for ${e.rep_min}+ reps.</div></div>
      <button class="btn btn-sm btn-primary" data-goup="${e.exercise_id}">Apply</button></div>`;
  };
  const render = () => {
    view.innerHTML = `
      <div class="wo-head spread">
        <div style="flex:1;min-width:0"><input class="wo-title" id="wname" value="${esc(w.name)}" aria-label="Workout name">
          <div class="small muted">${fmtDate(w.started_at)}, ${live ? `<span id="clock"></span>` : dur(mins(w.started_at, w.ended_at))}${w.source === "import" ? `, imported (${esc(w.import_batch)})` : ""}</div></div>
        ${live ? `<button class="btn btn-ok" data-finish>Finish</button>` : `<a class="btn" href="#/train">Close</a>`}
      </div>
      ${w.exercises.map((e, ei) => {
        const nextEx = w.exercises[ei + 1];
        const paired = e.superset && nextEx && nextEx.superset === e.superset;
        let n = 0;
        return `
        <section class="ex${e.superset ? " ss" : ""}${paired ? " ss-joined" : ""}${isFolded(e) ? " folded" : ""}" data-ex="${e.exercise_id}">
          ${e.superset && (ei === 0 || w.exercises[ei - 1].superset !== e.superset) ? `<div class="ss-label">Superset, one set of each, then rest</div>` : ""}
          <div class="spread"><a class="ex-name" href="#/exercise/${e.exercise_id}">${esc(e.name)}</a>
            <div class="row">${e.equipment === "Barbell" ? `<button class="btn btn-sm" data-plates="${e.exercise_id}">Plates</button>` : ""}
            <button class="icon-btn" data-menu="${e.exercise_id}" aria-label="More for ${esc(e.name)}">⋯</button></div></div>
          <button class="fold-sum" data-unfold="${e.exercise_id}" aria-label="${esc(e.name)} done, tap to open">${foldText(e)}</button>
          ${e.variants && e.variants.length ? `<div class="seg seg-sm" role="radiogroup" aria-label="Machine for ${esc(e.name)}">${e.variants.map((v) =>
            `<button data-variant="${esc(v)}" role="radio" aria-checked="${v === e.variant}" class="${v === e.variant ? "on" : ""}">${esc(v)}</button>`).join("")}</div>` : ""}
          ${loadHint(e) || e.rep_max ? `<div class="ex-last">${[loadHint(e), e.rep_max ? `${e.rep_min} to ${e.rep_max} reps` : ""].filter(Boolean).join(", ")}</div>` : ""}
          ${upHint(e)}
          <div class="ex-last">${e.previous.length ? `Last time ${setsText(e.previous)}` : "First time logging this one"}</div>
          ${e.last_note && !e.note ? `<div class="ex-last">Last note: ${esc(e.last_note)}</div>` : ""}
          <table class="sets${e.unilateral ? " uni" : ""}"><thead><tr><th>Set</th>${e.unilateral ? "" : "<th>Last</th>"}<th>kg</th>${e.unilateral ? "<th>Left</th><th>Right</th>" : "<th>Reps</th>"}<th>RIR</th><th><span class="sr">Done</span></th></tr></thead><tbody>
          ${e.sets.map((s, i) => { const label = s.kind === "warmup" ? "W" : s.kind === "drop" ? "↓" : String(++n); return `<tr class="${s.done ? "done" : ""}${s.kind === "warmup" ? " warm" : ""}${s.kind === "drop" ? " drop" : ""}" data-set="${s.id}">
            <td class="n">${s.kind === "drop" ? `<span class="setno" aria-label="Drop set">↓</span>` : `<button class="setno" data-kind aria-label="Set ${label}: tap to mark as warm-up or working set">${label}</button>`}</td>
            ${e.unilateral ? "" : `<td class="prev">${e.previous[i] ? `<button data-copy="${i}" aria-label="Use last time">${load(e.previous[i].weight)}×${repsText(e.previous[i])}</button>` : "–"}</td>`}
            <td class="in"><input type="text" inputmode="decimal" data-f="weight" value="${s.weight ? num(s.weight) : ""}" placeholder="0" aria-label="Weight, set ${i + 1}"></td>
            <td class="in"><input type="text" inputmode="numeric" pattern="[0-9]*" data-f="reps" value="${s.reps || ""}" placeholder="0" aria-label="${e.unilateral ? "Left reps" : "Reps"}, set ${i + 1}"></td>
            ${e.unilateral ? `<td class="in"><input type="text" inputmode="numeric" pattern="[0-9]*" data-f="reps_r" value="${s.reps_r || ""}" placeholder="0" aria-label="Right reps, set ${i + 1}"></td>` : ""}
            <td class="rir"><button data-rir aria-label="Reps in reserve, set ${i + 1}" class="${s.rir != null ? "set" : ""}">${s.rir != null ? s.rir : s.target_rir != null ? s.target_rir : "–"}</button></td>
            <td><button class="plate" data-done aria-label="Set ${i + 1} done" aria-pressed="${!!s.done}">✓</button></td></tr>`; }).join("")}
          </tbody></table>
          <input class="ex-note" data-note="${e.exercise_id}" value="${esc(e.note || "")}" placeholder="${e.last_note ? "Note (last: " + esc(e.last_note) + ")" : "Add a note: seat, grip, how it felt"}" maxlength="200" aria-label="Note for ${esc(e.name)}">
          <div class="ex-foot"><button class="btn-link" data-addset="${e.exercise_id}">Add set</button>
            ${e.sets.some((x) => x.done && x.kind !== "warmup") ? `<button class="btn-link" data-drop="${e.exercise_id}">Drop set</button>` : ""}
            </div>
        </section>`; }).join("")}
      <button class="btn btn-block btn-big" data-addex style="margin-top:18px">Add exercise</button>
      <label class="field" style="margin-top:24px">Notes<textarea id="wnotes" rows="3" placeholder="How it felt, machine settings, pain to watch...">${esc(w.notes)}</textarea></label>
      <button class="btn btn-danger btn-block" data-discard style="margin-top:28px">${live ? "Discard workout" : "Delete workout"}</button>`;
    tickClock();
    setTimeout(markNext, 0);
  };
  // The next set to do: first unticked set, in workout order
  // Supersets are done in rounds: set 1 of each exercise in the group, then set 2 of each, and so on.
  const nextSet = () => {
    const ex = w.exercises;
    for (let k = 0; k < ex.length; k++) {
      const g = ex[k].superset;
      if (!g) { for (const [i, s] of ex[k].sets.entries()) if (!s.done) return { e: ex[k], s, i }; continue; }
      const group = [];
      while (k < ex.length && ex[k].superset === g) group.push(ex[k++]);
      k--;
      const rounds = Math.max(...group.map((e) => e.sets.length));
      for (let i = 0; i < rounds; i++) for (const e of group) if (e.sets[i] && !e.sets[i].done) return { e, s: e.sets[i], i };
    }
    return null;
  };
  const markNext = () => {
    view.querySelectorAll("tr.next").forEach((r) => r.classList.remove("next"));
    const n = live && nextSet();
    if (n) view.querySelector(`tr[data-set="${n.s.id}"]`)?.classList.add("next");
    return n;
  };
  const nextLabel = (n) => (n ? `Next: ${n.e.name}, ${n.s.kind === "warmup" ? "warm-up" : n.s.kind === "drop" ? "drop set" : `set ${n.e.sets.slice(0, n.i + 1).filter((x) => x.kind === "normal").length}`}, ${load(n.s.weight)} × ${repsText(n.s)}${n.s.target_rir != null ? `, RIR ${n.s.target_rir}` : ""}` : "All sets done: add an exercise or finish");
  // A workout added afterwards to a past day has no running clock
  const tickClock = () => { const c = $("#clock"); if (!c) return; const m = mins(w.started_at, new Date().toISOString()); c.textContent = m > 720 ? "logged afterwards" : dur(m); };
  clearInterval(clockTimer);
  if (live) clockTimer = setInterval(tickClock, 15000);
  render();
  markNext();

  const saveField = async (tr, f, val) => {
    const s = allSets().find((x) => x.id == tr.dataset.set);
    if (!s || s[f] === val) return;
    s[f] = val;
    try { await patchSet(s.id, { [f]: val }); } catch (e) { fail(e); }
  };
  // Changing a set's weight or reps carries the change to the later unticked sets that still had the old value
  // (going from 80 to 82.5 on set 1 updates sets 2 and 3 too). Sets you already changed are left alone.
  const cascade = async (tr, f, oldVal, val) => {
    const e = w.exercises.find((x) => x.exercise_id == tr.closest("[data-ex]").dataset.ex);
    const idx = e.sets.findIndex((x) => x.id == tr.dataset.set);
    for (const s of e.sets.slice(idx + 1)) {
      if (s.done || s[f] !== oldVal) continue;
      const input = view.querySelector(`tr[data-set="${s.id}"] [data-f="${f}"]`);
      if (input) input.value = val ? num(val) : "";
      await saveField(input.closest("tr"), f, val);
    }
  };
  view.onchange = (ev) => {
    const inp = ev.target;
    if (inp.id === "wname") return api(`workouts/${id}`, { method: "PATCH", body: { name: inp.value } }).catch(fail);
    if (inp.id === "wnotes") return api(`workouts/${id}`, { method: "PATCH", body: { notes: inp.value } }).catch(fail);
    if (inp.dataset.note) {
      const e = w.exercises.find((x) => x.exercise_id == inp.dataset.note);
      e.note = inp.value.trim();
      return api(`workouts/${id}/exercises/${inp.dataset.note}`, { method: "PATCH", body: { note: e.note } }).catch(fail);
    }
    const tr = inp.closest("tr[data-set]");
    if (!tr || !inp.dataset.f) return;
    const val = inp.dataset.f === "weight" ? parseNum(inp.value) : Math.round(parseNum(inp.value));
    inp.value = val ? num(val) : "";
    const s = allSets().find((x) => x.id == tr.dataset.set);
    const oldVal = s ? s[inp.dataset.f] : undefined;
    if (inp.dataset.f === "weight") {
      const e = w.exercises.find((x) => x.exercise_id == tr.closest("[data-ex]").dataset.ex);
      if (e.best_weight > 0 && val > e.best_weight * 1.5 && val - e.best_weight >= 10) toast(`${num(val)} kg is ${num(val / e.best_weight)}× your best (${num(e.best_weight)}). Typo?`);
    }
    saveField(tr, inp.dataset.f, val).then(() => { if (s && !s.done && oldVal !== val) cascade(tr, inp.dataset.f, oldVal, val); });
  };
  // Select the whole value on focus so typing replaces it
  view.onfocusin = (ev) => { if (ev.target.dataset?.f) setTimeout(() => ev.target.select(), 0); };

  view.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    try {
      if (b.dataset.copy !== undefined) {
        const tr = b.closest("tr");
        const e = w.exercises.find((x) => x.exercise_id == b.closest("[data-ex]").dataset.ex);
        const p = e.previous[Number(b.dataset.copy)];
        $('[data-f="weight"]', tr).value = num(p.weight);
        $('[data-f="reps"]', tr).value = p.reps;
        await saveField(tr, "weight", p.weight);
        await saveField(tr, "reps", p.reps);
        if (e.unilateral && p.reps_r != null) { $('[data-f="reps_r"]', tr).value = p.reps_r; await saveField(tr, "reps_r", p.reps_r); }
        return;
      }
      if (b.hasAttribute("data-done")) {
        const tr = b.closest("tr");
        const e = w.exercises.find((x) => x.exercise_id == b.closest("[data-ex]").dataset.ex);
        const s = e.sets.find((x) => x.id == tr.dataset.set);
        const weight = parseNum($('[data-f="weight"]', tr).value);
        const reps = Math.round(parseNum($('[data-f="reps"]', tr).value));
        const rInput = $('[data-f="reps_r"]', tr);
        const repsR = rInput ? Math.round(parseNum(rInput.value)) : null;
        if (!s.done && reps <= 0) { $('[data-f="reps"]', tr).focus(); return toast("Add the reps first"); }
        if (!s.done && rInput && repsR <= 0) { rInput.focus(); return toast("Add the right side reps"); }
        // Optimistic: tick now, roll back if the server says no
        const next = !s.done;
        lastTicked = e.exercise_id;
        Object.assign(s, { weight, reps, reps_r: repsR, done: next ? 1 : 0 });
        tr.classList.toggle("done", next);
        b.setAttribute("aria-pressed", next);
        const n = markNext();
        if (next && live) {
          // Rest always starts (the next exercise may not be added yet), except between exercises of a superset round
          const idx = e.sets.indexOf(s);
          const sameRound = n && e.superset && n.e.superset === e.superset && n.e !== e && n.i === idx;
          const dropNext = n && n.e === e && n.s.kind === "drop" && n.i === idx + 1;
          if (dropNext) { Rest.stop(); toast(`Drop: ${load(n.s.weight)} kg to failure`); }
          else if (sameRound) { Rest.stop(); toast(`Now ${n.e.name}`); }
          else Rest.start(Rest.forEx(e.exercise_id, e.rest_s), e.exercise_id, nextLabel(n));
          if (!n) $("[data-finish]")?.classList.add("pulse");
          // Bring the next set into view when it is in another exercise or off screen
          const row = n && view.querySelector(`tr[data-set="${n.s.id}"]`);
          if (row) setTimeout(() => row.scrollIntoView({ behavior: "smooth", block: n.e === e ? "nearest" : "center" }), 250);
        }
        // Finished exercises fold once you move on: ticking a set elsewhere folds the others (RIR, drop sets and
        // notes stay reachable on the exercise you just finished)
        if (next) w.exercises.forEach((x) => { if (x !== e && allDone(x) && !opened.has(String(x.exercise_id)) ) refold(x); });
        if (!next) refold(e);
        if (next && navigator.vibrate) navigator.vibrate(15);
        try {
          const r = await patchSet(s.id, rInput ? { weight, reps, reps_r: repsR, done: next } : { weight, reps, done: next });
          if (next && r.prs.length) {
            toast(r.prs.includes("reps") ? `New record: ${e.name}, ${reps} reps`
              : r.prs.includes("weight") ? `New record: heaviest ${e.name}, ${kg(weight)}`
              : `New record: ${e.name}, estimated 1RM ${kg(e1rm(weight, rInput ? Math.min(reps, repsR) : reps))}`, true);
          }
        } catch (err) {
          s.done = next ? 0 : 1; tr.classList.toggle("done", !next); b.setAttribute("aria-pressed", !next);
          markNext();
          if (next) Rest.stop();
          fail(err);
        }
        return;
      }
      if (b.dataset.goup) {
        const e = w.exercises.find((x) => x.exercise_id == b.dataset.goup);
        b.disabled = true;
        for (const p of pendingUp(e)) {
          const upd = { weight: p.to, reps: e.rep_min, ...(e.unilateral ? { reps_r: e.rep_min } : {}) };
          await patchSet(p.set_id, upd);
          Object.assign(e.sets.find((x) => x.id === p.set_id), upd);
        }
        toast("Weight raised. Reps start again from the bottom of the range");
        return render();
      }
      if (b.dataset.unfold) { opened.add(b.dataset.unfold); const e = w.exercises.find((x) => x.exercise_id == b.dataset.unfold); return refold(e); }
      if (b.dataset.variant) {
        // Other machine: sets not ticked yet take that machine's last values (weights differ between machines)
        const exId = b.closest("[data-ex]").dataset.ex;
        if (b.classList.contains("on")) return;
        await Outbox.flush?.();
        w = await api(`workouts/${id}/exercises/${exId}`, { method: "PATCH", body: { variant: b.dataset.variant } }).catch(fail) || w;
        render();
        return;
      }
      if (b.dataset.plates) {
        const sec = b.closest("[data-ex]");
        const rows = [...sec.querySelectorAll("tr[data-set]")];
        const row = rows.find((r) => !r.classList.contains("done")) || rows[rows.length - 1];
        const exo = w.exercises.find((x) => x.exercise_id == sec.dataset.ex);
        return plateSheet(row ? parseNum($('[data-f="weight"]', row).value) : 0, exo?.weight_mode === "each");
      }
      if (b.hasAttribute("data-kind")) {
        const tr = b.closest("tr");
        const s = allSets().find((x) => x.id == tr.dataset.set);
        const kind = s.kind === "warmup" ? "normal" : "warmup";
        s.kind = kind;
        render();
        try { await patchSet(s.id, { kind }); } catch (e) { fail(e); }
        return;
      }
      if (b.hasAttribute("data-rir")) {
        const tr = b.closest("tr");
        const s = allSets().find((x) => x.id == tr.dataset.set);
        const opts = [0, 1, 2, 3, 4, 5];
        const sh = openSheet(`<div class="spread"><h1 style="margin:0">Reps in reserve</h1><button class="btn-link" data-x>Close</button></div>
          <p class="muted small">How many more reps you could have done. 0 = to failure.</p>
          <h2 style="margin-top:12px">This set</h2>
          <div class="rir-pick">${opts.map((v) => `<button class="btn${s.rir === v ? " btn-primary" : ""}" data-v="${v}" data-f="rir">${v}${v === 5 ? "+" : ""}</button>`).join("")}<button class="btn" data-v="-1" data-f="rir">–</button></div>
          <h2>Target</h2>
          <div class="rir-pick">${opts.map((v) => `<button class="btn${s.target_rir === v ? " btn-primary" : ""}" data-v="${v}" data-f="target_rir">${v}${v === 5 ? "+" : ""}</button>`).join("")}<button class="btn" data-v="-1" data-f="target_rir">–</button></div>
          <p class="small muted" style="margin-top:10px">Ticking a set without choosing keeps the target. Targets come from the routine ("RIR per set") or from last time.</p>`);
        sh.onclick = (e2) => { if (e2.target === sh) closeSheet(); };
        sh.querySelector(".sheet-body").onclick = async (e2) => {
          const bb = e2.target.closest("button");
          if (!bb) return;
          if (bb.hasAttribute("data-x")) return closeSheet();
          const v = Number(bb.dataset.v);
          s[bb.dataset.f] = v < 0 ? null : v;
          closeSheet(); render();
          try { await patchSet(s.id, { [bb.dataset.f]: v }); } catch (e) { fail(e); }
        };
        return;
      }
      if (b.dataset.drop) {
        const e = w.exercises.find((x) => x.exercise_id == b.dataset.drop);
        const parent = [...e.sets].reverse().find((x) => x.done && x.kind !== "warmup");
        w = await api("sets", { method: "POST", body: { workout_id: Number(id), exercise_id: e.exercise_id, drop_after: parent.id } });
        Rest.stop();
        render();
        const n = markNext();
        if (n) view.querySelector(`tr[data-set="${n.s.id}"] [data-f="reps"]`)?.focus();
        return;
      }
      if (b.dataset.menu) {
        const ei = w.exercises.findIndex((x) => x.exercise_id == b.dataset.menu);
        const e = w.exercises[ei], nextEx = w.exercises[ei + 1];
        const paired = e.superset && nextEx && nextEx.superset === e.superset;
        const sh = openSheet(`<div class="spread"><h1 style="margin:0">${esc(e.name)}</h1><button class="btn-link" data-x>Close</button></div>
          <div class="list" style="margin-top:12px">
            ${nextEx ? `<button class="pick" data-a="ss">${paired ? "Unlink superset" : `Superset with ${esc(nextEx.name)}`}<div class="item-sub">${paired ? "Back to normal sets and rests" : "One set of each, then rest"}</div></button>` : ""}
            ${e.sets.length > 1 ? `<button class="pick" data-a="rmset">Remove last set</button>` : ""}
            <button class="pick" data-a="history">History and records</button>
            <button class="pick" data-a="rmex" style="color:var(--red)">Remove from this workout</button>
          </div>`);
        sh.onclick = (e2) => { if (e2.target === sh) closeSheet(); };
        sh.querySelector(".sheet-body").onclick = async (e2) => {
          const bb = e2.target.closest("button");
          if (!bb) return;
          if (bb.hasAttribute("data-x")) return closeSheet();
          try {
            if (bb.dataset.a === "history") { closeSheet(); location.hash = `#/exercise/${e.exercise_id}`; return; }
            if (bb.dataset.a === "rmex" && !confirm("Remove this exercise and its sets from the workout?")) return;
            closeSheet();
            if (bb.dataset.a === "ss") w = await api(`workouts/${id}/exercises/${e.exercise_id}`, { method: "PATCH", body: { superset_next: !paired } });
            if (bb.dataset.a === "rmset") w = await api(`sets/${e.sets[e.sets.length - 1].id}`, { method: "DELETE" });
            if (bb.dataset.a === "rmex") w = await api(`workouts/${id}/exercises/${e.exercise_id}`, { method: "DELETE" });
            render();
          } catch (err) { fail(err); }
        };
        return;
      }
      if (b.dataset.ss) {
        w = await api(`workouts/${id}/exercises/${b.dataset.ss}`, { method: "PATCH", body: { superset_next: b.dataset.on === "1" } });
        return render();
      }
      if (b.dataset.addset) { w = await api("sets", { method: "POST", body: { workout_id: Number(id), exercise_id: Number(b.dataset.addset) } }); return render(); }
      if (b.dataset.rmset) { w = await api(`sets/${b.dataset.rmset}`, { method: "DELETE" }); return render(); }
      if (b.dataset.rmex) {
        if (!confirm("Remove this exercise and its sets from the workout?")) return;
        w = await api(`workouts/${id}/exercises/${b.dataset.rmex}`, { method: "DELETE" });
        return render();
      }
      if (b.hasAttribute("data-addex")) {
        const e = await pickExercise(w.exercises.map((x) => x.exercise_id));
        if (!e) return;
        w = await api(`workouts/${id}/exercises`, { method: "POST", body: { exercise_id: e.id } });
        render();
        $(`[data-ex="${e.id}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" });
        return;
      }
      if (b.hasAttribute("data-finish")) {
        await Outbox.flush();
        if (Outbox.size()) return toast("Some sets are not saved yet. Finish when the connection is back.");
        const open = allSets().filter((s) => !s.done).length;
        if (open && !confirm(`${open} set${open > 1 ? "s are" : " is"} not ticked and will be dropped. Finish the workout?`)) return;
        const r = await api(`workouts/${id}`, { method: "PATCH", body: { finish: true } });
        Rest.stop(); clearInterval(clockTimer); Wake.wanted = false; Wake.off();
        toast(r.deleted ? "Nothing was ticked, so the workout was not saved" : "Workout saved");
        if (r.deleted) location.hash = "#/train"; else route();  // same URL, so hashchange would not fire
        return;
      }
      if (b.hasAttribute("data-discard")) {
        if (!confirm(live ? "Discard this workout? Nothing will be saved." : "Delete this workout and its sets?")) return;
        await api(`workouts/${id}`, { method: "DELETE" });
        Rest.stop(); clearInterval(clockTimer); Wake.wanted = false; Wake.off();
        location.hash = live ? "#/train" : "#/progress";
      }
    } catch (e) { fail(e); }
  };
}

async function viewHistory() {
  const list = await api(`workouts?user=${U()}&limit=200`);
  view.innerHTML = `<h1>Progress</h1>${progressSeg("history")}` + (list.length ? `<div class="list">` + list.map((w) => `
    <a class="item" href="#/workout/${w.id}">
      <div class="spread"><span class="item-title">${esc(w.name)}${w.source === "import" ? ` <span class="chip">Imported</span>` : ""}</span><span class="small muted">${fmtDate(w.started_at)}</span></div>
      <div class="item-sub">${dur(mins(w.started_at, w.ended_at))}, ${w.sets} set${w.sets === 1 ? "" : "s"}, ${kg(w.volume)} lifted</div>
      <div class="small" style="margin-top:4px">${esc(w.exercise_names.join(", "))}</div></a>`).join("") + `</div>`
    : `<p class="muted">Finished workouts show up here.</p><a class="btn btn-primary" href="#/train">Start a workout</a>`);
}

async function viewExercises() {
  const all = await exercises(true);
  view.innerHTML = `<h1>Progress</h1>${progressSeg("exercises")}<input id="q" type="search" placeholder="Search by name or muscle" style="margin-bottom:8px"><div id="list" class="list"></div>`;
  const render = () => {
    const qv = $("#q").value.toLowerCase();
    const hits = all.filter((e) => !qv || e.name.toLowerCase().includes(qv) || e.muscle.toLowerCase().includes(qv));
    hits.sort((a, b) => (b.last_used || "").localeCompare(a.last_used || "") || a.name.localeCompare(b.name));
    $("#list").innerHTML = hits.map((e) => `<a class="item spread" href="#/exercise/${e.id}">
      <div><div>${esc(e.name)}</div><div class="item-sub">${esc(e.muscle)}, ${esc(e.equipment.toLowerCase())}</div></div>
      <span class="small muted">${e.last_used ? ago(e.last_used) : ""}</span></a>`).join("");
  };
  $("#q").oninput = render;
  render();
}

function lineChart(points, unit = "kg") {
  const fmt = (v) => (unit === "kg" ? kg(v) : `${num(v)} ${unit}`);
  if (points.length < 2) return `<p class="small muted" style="margin-top:10px">The chart appears after this exercise is in two workouts.</p>`;
  const W = 600, H = 190, pad = 8;
  const ys = points.map((p) => p.y);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  if (hi === lo) { hi += 1; lo -= 1; }
  const m = (hi - lo) * 0.12; lo -= m; hi += m;
  const x = (i) => pad + (i / (points.length - 1)) * (W - 2 * pad);
  const y = (v) => pad + (1 - (v - lo) / (hi - lo)) * (H - 2 * pad);
  let best = -Infinity;
  const dots = points.map((p, i) => { const pr = p.y > best; best = Math.max(best, p.y); return `<circle class="${pr && i ? "pr" : "dot"}" cx="${x(i)}" cy="${y(p.y)}" r="${pr && i ? 6 : 4}"/>`; });
  const d = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.y).toFixed(1)}`).join(" ");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Progress chart">
      <line class="ax" x1="0" x2="${W}" y1="${y(Math.max(...ys))}" y2="${y(Math.max(...ys))}"/>
      <path class="ln" d="${d}"/>${dots.join("")}</svg>
    <div class="axis"><span>${fmtDate(points[0].date)}</span><span>Top line ${fmt(Math.max(...ys))}, yellow dots are records</span><span>${fmtDate(points[points.length - 1].date)}</span></div>`;
}

async function viewExercise(id) {
  let st = await api(`exercises/${id}/stats?user=${U()}`);
  const bodyweight = !st.prs.weight && !!st.prs.reps;
  const labels = bodyweight ? { best_reps: "Best set", total_reps: "Total reps" } : { best_e1rm: "Estimated 1RM", top_weight: "Top weight", volume: "Volume" };
  let metric = localStorage.getItem("gym.metric");
  if (!labels[metric]) metric = Object.keys(labels)[0];
  const render = () => {
    const pr = st.prs;
    view.innerHTML = `
      <button class="btn-link" data-back>Back</button>
      <h1>${esc(st.exercise.name)}</h1>
      ${loadHint(st.exercise) ? `<p class="muted" style="margin-top:-10px">${loadHint(st.exercise)}</p>` : ""}
      ${st.exercise.variants.length ? `<div class="seg seg-sm" role="radiogroup" aria-label="Records for which machine">${[...st.exercise.variants, ""].map((v) =>
        `<button data-vsel="${esc(v)}" role="radio" aria-checked="${v === st.variant}" class="${v === st.variant ? "on" : ""}">${v ? esc(v) : "All"}</button>`).join("")}</div>
        <p class="small muted">Records and charts per machine: the same effort is a different weight on each.</p>` : ""}
      ${bodyweight ? `<div class="records">
        <div><b>${pr.reps.value} reps</b><span class="small muted">best set, ${fmtDate(pr.reps.date)}</span></div>
        <div><b>${st.sessions.length}</b><span class="small muted">sessions logged</span></div>
      </div>` : pr.weight ? `<div class="records">
        <div><b>${kg(pr.weight.value)}</b><span class="small muted">heaviest, ${pr.weight.reps} reps</span></div>
        <div><b>${kg(pr.e1rm.value)}</b><span class="small muted">estimated 1RM, from ${num(pr.e1rm.weight)}×${pr.e1rm.reps}</span></div>
      </div>` : `<p class="muted">No sets logged yet. Add it to a workout and it shows up here.</p>`}
      ${st.sessions.length ? `<h2>Progress</h2>
        <div class="seg" role="tablist">${Object.entries(labels).map(([k, v]) => `<button data-m="${k}" class="${k === metric ? "on" : ""}" role="tab" aria-selected="${k === metric}">${v}</button>`).join("")}</div>
        ${lineChart(st.sessions.map((s) => ({ y: s[metric], date: s.date })), metric.includes("reps") ? "reps" : "kg")}
      <h2>Every session</h2><div class="list">
      ${st.sessions.slice().reverse().map((s) => `<a class="item" href="#/workout/${s.workout_id}">
        <div class="spread"><span class="item-title">${fmtDate(s.date)}</span><span class="small muted">${bodyweight ? `${s.total_reps} reps` : `1RM ${kg(s.best_e1rm)}`}</span></div>
        <div class="item-sub">${setsText(s.sets)}${s.reps_left != null ? `<br>Left ${s.reps_left} reps, right ${s.reps_right}` : ""}</div></a>`).join("")}</div>` : ""}
      <h2>How it is logged</h2>
      <div class="seg" role="radiogroup" aria-label="Weight you enter">
        <button data-wm="total" class="${st.exercise.weight_mode === "total" ? "on" : ""}">Total weight</button>
        <button data-wm="each" class="${st.exercise.weight_mode === "each" ? "on" : ""}">Per dumbbell or side</button></div>
      <div class="seg" role="radiogroup" aria-label="Sides" style="margin-top:8px">
        <button data-uni="0" class="${!st.exercise.unilateral ? "on" : ""}">Both sides together</button>
        <button data-uni="1" class="${st.exercise.unilateral ? "on" : ""}">One side at a time</button></div>
      <h2>Machines</h2>
      <p class="small muted">Do it on more than one machine (say a big and a small cable tower)? Name them and pick one in the workout; each keeps its own last weights.</p>
      <form id="vform" class="row" novalidate><input id="vname" placeholder="Machine name, e.g. Big cables" maxlength="30" autocomplete="off" enterkeyhint="done">
        <button class="btn" style="flex:none">Add</button></form>
      ${(st.exercise.variants || []).length ? `<div class="list" style="margin-top:8px">${st.exercise.variants.map((v, i) => `<div class="item spread"><span>${esc(v)}</span>
        <button class="btn btn-sm" data-vdel="${i}" aria-label="Remove ${esc(v)}">Remove</button></div>`).join("")}</div>` : ""}
      <p class="small muted" style="margin-top:8px">Applies to every workout with this exercise, past ones included. Shared with everyone.</p>`;
    $("#vform").onsubmit = (ev) => {
      ev.preventDefault();
      const v = $("#vname").value.trim();
      if (v) saveVariants([...(st.exercise.variants || []), v]);
    };
  };
  const saveVariants = (variants) => api(`exercises/${id}`, { method: "PATCH", body: { variants } })
    .then((ex) => { st.exercise = ex; S.exercises = null; render(); toast("Saved"); }).catch(fail);
  render();
  view.onclick = (ev) => {
    const b = ev.target.closest("button");
    if (!b || b.closest("#vform")) return;
    if (b.hasAttribute("data-back")) return history.length > 1 ? history.back() : (location.hash = "#/progress/exercises");
    if (b.dataset.m) { metric = b.dataset.m; localStorage.setItem("gym.metric", metric); render(); }
    if (b.dataset.vsel !== undefined) {
      api(`exercises/${id}/stats?user=${U()}&variant=${encodeURIComponent(b.dataset.vsel)}`).then((x) => { st = x; render(); }).catch(fail);
      return;
    }
    if (b.dataset.vdel) return saveVariants(st.exercise.variants.filter((_, i) => i != b.dataset.vdel));
    if (b.dataset.wm || b.dataset.uni) {
      const body = b.dataset.wm ? { weight_mode: b.dataset.wm } : { unilateral: b.dataset.uni === "1" };
      api(`exercises/${id}`, { method: "PATCH", body }).then((ex) => { st.exercise = ex; S.exercises = null; render(); toast("Saved"); }).catch(fail);
    }
  };
}

// Routines manager: the "back office" of Train. Order here is the rotation order Home and Train follow.
async function viewRoutines() {
  let list = await api(`routines?user=${U()}`);
  const render = () => {
    view.innerHTML = `<a href="#/train" class="btn-link" style="display:inline-flex">‹ Train</a>
      <div class="spread"><h1>Routines</h1><a class="btn btn-sm btn-primary" href="#/routine/new">New routine</a></div>
      ${list.length ? `<p class="small muted" style="margin-top:-6px">This order is your rotation: after the last one done, the next is suggested.</p>
        <div class="list">${list.map((r, i) => `<div class="routine-row" style="align-items:center">
          <a href="#/routine/${r.id}" style="flex:1;min-width:0;min-height:var(--tap);display:flex;align-items:center;gap:8px">
            <span class="item-title">${esc(r.name)}</span><span class="small muted">${r.items.length} exercise${r.items.length === 1 ? "" : "s"}</span><span class="muted" style="margin-left:auto">›</span></a>
          <button class="icon-btn" data-up="${i}" aria-label="Move ${esc(r.name)} up" ${i ? "" : "disabled"}>↑</button>
          <button class="icon-btn" data-down="${i}" aria-label="Move ${esc(r.name)} down" ${i < list.length - 1 ? "" : "disabled"}>↓</button></div>`).join("")}</div>`
      : `<p class="muted">A routine is a saved session (Push, Pull, Legs). Start it from Train and every set opens with last time's weights.</p>`}`;
  };
  render();
  view.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (!b || (!b.dataset.up && !b.dataset.down)) return;
    const i = Number(b.dataset.up ?? b.dataset.down), j = b.dataset.up ? i - 1 : i + 1;
    if (j < 0 || j >= list.length) return;
    [list[i], list[j]] = [list[j], list[i]];
    render();
    try { list = await api("routines/order", { method: "PUT", body: { user: S.user, ids: list.map((r) => r.id) } }); }
    catch (e) { fail(e); list = await api(`routines?user=${U()}`); render(); }
  };
}

async function viewRoutine(id) {
  let r = { name: "", items: [] };
  const open = new Set();  // exercises expanded for editing; the rest stay one line
  if (id !== "new") r = (await api(`routines?user=${U()}`)).find((x) => x.id == id) || r;
  const render = () => {
    view.innerHTML = `
      <a href="#/routines" class="btn-link" style="display:inline-flex">‹ Routines</a>
      <h1>${id === "new" ? "New routine" : "Edit routine"}</h1>
      <label class="field">Name<input id="rname" placeholder="Push, Pull, Legs, Upper..." value="${esc(r.name)}"></label>
      <h2>Exercises</h2><div class="list">
      ${r.items.map((it, i) => `<details class="item rx" data-i="${i}" ${open.has(i) ? "open" : ""}>
        <summary class="spread"><span><span class="item-title">${esc(it.name)}</span>
          <span class="small muted">${it.sets} sets, ${it.rep_min ? `${it.rep_min} to ${it.reps}` : it.reps} reps${it.rir_plan ? `, RIR ${esc(it.rir_plan.replaceAll(",", " "))}` : ""}, rest ${it.rest_s}s</span></span><span class="muted">›</span></summary>
        <div class="row" style="margin-top:8px">
          <label class="field" style="flex:1">Sets<input inputmode="numeric" pattern="[0-9]*" data-k="sets" value="${it.sets}"></label>
          <label class="field" style="flex:1">Reps from<input inputmode="numeric" pattern="[0-9]*" data-k="rep_min" value="${it.rep_min || ""}" placeholder="opt."></label>
          <label class="field" style="flex:1">to<input inputmode="numeric" pattern="[0-9]*" data-k="reps" value="${it.reps}"></label>
          <label class="field" style="flex:1">Rest, sec<input inputmode="numeric" pattern="[0-9]*" data-k="rest_s" value="${it.rest_s}"></label>
        </div>
        <label class="field" style="margin-top:8px">RIR per set (optional)<input data-plan inputmode="numeric" placeholder="e.g. 2 2 0 0 0, or one number for all" value="${esc((it.rir_plan || "").replaceAll(",", " "))}"></label>
        <div class="row" style="margin-top:8px"><button class="btn btn-sm" data-up="${i}" aria-label="Move up">↑ Up</button><button class="btn btn-sm" data-down="${i}" aria-label="Move down">↓ Down</button>
          <button class="btn btn-sm btn-danger" data-rm="${i}" aria-label="Remove">Remove</button></div></details>`).join("")}</div>
      <p class="small muted" style="margin-top:8px">With a rep range (say 10 to 12), the workout tells you when a set reached the top at the planned RIR: next time that set goes up in weight.</p>
      <button class="btn btn-block" data-add style="margin-top:12px">Add exercise</button>
      <button class="btn btn-primary btn-block btn-big" data-save style="margin-top:22px">Save routine</button>
      ${id !== "new" ? `<button class="btn btn-danger btn-block" data-delete style="margin-top:12px">Delete routine</button>` : ""}`;
    view.querySelectorAll("details.rx").forEach((d) => { d.ontoggle = () => (d.open ? open.add(+d.dataset.i) : open.delete(+d.dataset.i)); });
  };
  render();
  view.oninput = (ev) => {
    if (ev.target.id === "rname") r.name = ev.target.value;
    const row = ev.target.closest("[data-i]");
    if (row && ev.target.dataset.k) r.items[row.dataset.i][ev.target.dataset.k] = Math.round(parseNum(ev.target.value));
    if (row && ev.target.hasAttribute("data-plan")) r.items[row.dataset.i].rir_plan = ev.target.value.replace(/[^0-9 ,]/g, "");
  };
  view.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    const swap = (i, j) => { if (j < 0 || j >= r.items.length) return; [r.items[i], r.items[j]] = [r.items[j], r.items[i]]; open.clear(); open.add(j); render(); };
    if (b.dataset.up) return swap(+b.dataset.up, +b.dataset.up - 1);
    if (b.dataset.down) return swap(+b.dataset.down, +b.dataset.down + 1);
    if (b.dataset.rm) { r.items.splice(+b.dataset.rm, 1); open.clear(); return render(); }
    try {
      if (b.hasAttribute("data-add")) {
        const e = await pickExercise(r.items.map((i) => i.exercise_id));
        if (e) { r.items.push({ exercise_id: e.id, name: e.name, sets: 3, reps: 10, rest_s: 120, rir_plan: "" }); open.clear(); open.add(r.items.length - 1); render(); }
      }
      if (b.hasAttribute("data-save")) {
        if (!r.name.trim()) { $("#rname").focus(); return toast("Give the routine a name"); }
        const items = r.items.map(({ exercise_id, sets, reps, rep_min, rest_s, rir_plan }) => ({ exercise_id, sets: sets || 1, reps: reps || 1,
          rep_min: rep_min && rep_min < reps ? rep_min : null, rest_s: Math.min(rest_s, 900), rir_plan: rir_plan || "" }));
        await api(id === "new" ? "routines" : `routines/${id}`, { method: id === "new" ? "POST" : "PUT", body: { user: S.user, name: r.name, items } });
        toast("Routine saved");
        location.hash = "#/routines";
      }
      if (b.hasAttribute("data-delete") && confirm("Delete this routine? Past workouts are kept.")) {
        await api(`routines/${id}`, { method: "DELETE" });
        location.hash = "#/routines";
      }
    } catch (e) { fail(e); }
  };
}

// ---------- food ----------
const MEALS = [["breakfast", "Breakfast"], ["lunch", "Lunch"], ["snack", "Snacks"], ["dinner", "Dinner"]];
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const shiftDay = (day, n) => { const d = new Date(day + "T12:00:00"); d.setDate(d.getDate() + n); return isoDay(d); };
const mealNow = () => { const h = new Date().getHours(); return h < 11 ? "breakfast" : h < 16 ? "lunch" : h < 19 ? "snack" : "dinner"; };
const r0 = (v) => Math.round(v || 0);
const per = (f, g) => ({ kcal: f.kcal * g / 100, protein: f.protein * g / 100, carbs: f.carbs * g / 100, fat: f.fat * g / 100 });
const dayLabel = (day) => {
  const t = isoDay(new Date());
  return day === t ? "Today" : day === shiftDay(t, -1) ? "Yesterday" : fmtDate(day + "T12:00:00");
};

// kcal and the three macros against the goals. With `add` (a food being added) each bar shows what you have now
// (solid) and what this food adds (light), and the text says where you end up and what is left.
const MACROS = [["kcal", "Calories", "kcal"], ["protein", "Protein", "g"], ["carbs", "Carbs", "g"], ["fat", "Fat", "g"]];
// Compact version for Home: calories bar, then protein, carbs and fat in one row
function macroMini(t, g) {
  const pct = (k) => (g[k] ? Math.min(100, ((t[k] || 0) / g[k]) * 100) : 0);
  return `<div class="macro macro-kcal" data-macro="kcal"><div class="spread small"><span><b>${r0(t.kcal || 0)}</b>${g.kcal ? ` <span class="muted">of ${r0(g.kcal)} kcal</span>` : " kcal"}</span>
      <span>${g.kcal ? `${r0(Math.max(0, g.kcal - (t.kcal || 0)))} left` : `<span class="muted">no goal</span>`}</span></div>
      <div class="macro-bar"><div class="now" style="width:${pct("kcal")}%"></div></div></div>
    <div class="mini-macros">${[["protein", "Protein"], ["carbs", "Carbs"], ["fat", "Fat"]].map(([k, l]) => `<div class="macro" data-macro="${k}">
      <div class="small"><span class="macro-label">${l}</span></div><div class="macro-bar"><div class="now" style="width:${pct(k)}%"></div></div>
      <div class="small"><b>${r0(t[k] || 0)}</b>${g[k] ? `<span class="muted"> / ${r0(g[k])} g</span>` : " g"}</div></div>`).join("")}</div>`;
}

function macroBlock(totals, goals = {}, add = null) {
  return `<div class="macros">${MACROS.map(([k, label, unit]) => {
    const cur = totals[k] || 0, plus = add ? add[k] || 0 : 0, after = cur + plus, goal = goals[k];
    const pct = (v) => (goal ? Math.min(100, (v / goal) * 100) : 0);
    const over = goal && after > goal;
    const head = add ? `${r0(cur)} <span class="arrow">+ ${r0(plus)}</span> = <b>${r0(after)}</b>` : `<b>${r0(after)}</b>`;
    const tail = goal ? (over ? `<span class="${k === "kcal" ? "over" : "muted"}">${r0(after - goal)} ${unit} over</span>`
      : `${r0(goal - after)} ${unit} left`) : `<span class="muted">no goal</span>`;
    return `<div class="macro${k === "kcal" ? " macro-kcal" : ""}" data-macro="${k}">
      <div class="spread"><span class="macro-label">${label}</span><span class="macro-pct">${goal ? `${r0((after / goal) * 100)}%` : ""}</span></div>
      <div class="macro-bar${over ? " is-over" : ""}"><div class="now" style="width:${pct(cur)}%"></div><div class="add" style="width:${Math.max(0, pct(after) - pct(cur))}%"></div></div>
      <div class="spread small"><span>${head}${goal ? ` <span class="muted">of ${r0(goal)} ${unit}</span>` : ` ${unit}`}</span><span>${tail}</span></div>
    </div>`;
  }).join("")}</div>`;
}

// Label check: protein and carbs 4 kcal/g, fat 9 kcal/g. Catches entries like "banana, 27 kcal".
const labelCheck = (f) => {
  const m = 4 * (f.protein || 0) + 4 * (f.carbs || 0) + 9 * (f.fat || 0);
  return f.kcal > 20 && m > 0 && Math.abs(m - f.kcal) / f.kcal > 0.2 ? Math.round(m) : null;
};
const sourceBadge = (f) => `<span class="chip">${{ off: "Open Food Facts", generic: "Generic", recipe: "Recipe" }[f.source] || "Your food"}</span>`;

// Barcode decoding: zxing-cpp compiled to WebAssembly, loaded only when someone scans (about 1 MB, cached).
// Much more tolerant of tilt, curved packs and blur than the old JavaScript port.
const BARCODE_FORMATS = ["EAN13", "EAN8", "UPCA", "UPCE"];
function zxing() {
  if (window.ZXingWASM?.__ready) return Promise.resolve(window.ZXingWASM);
  return new Promise((ok, ko) => {
    const sc = document.createElement("script");
    sc.src = "static/vendor/zxing-wasm/zxing-reader.js?v=3.1.9";
    sc.onload = () => {
      window.ZXingWASM.prepareZXingModule({ overrides: { locateFile: (p) => (p.endsWith(".wasm") ? "static/vendor/zxing-wasm/zxing_reader.wasm?v=3.1.9" : p) }, fireImmediately: true });
      window.ZXingWASM.__ready = true;
      ok(window.ZXingWASM);
    };
    sc.onerror = () => ko(new Error("barcode library did not load"));
    document.head.appendChild(sc);
  });
}
// EAN/UPC check digit, so a misread never reaches the lookup
const validEan = (c) => {
  if (!/^\d{8}$|^\d{12,13}$/.test(c)) return false;
  const d = c.padStart(13, "0").split("").map(Number);
  const sum = d.slice(0, 12).reduce((a, x, i) => a + x * (i % 2 ? 3 : 1), 0);
  return (10 - (sum % 10)) % 10 === d[12];
};

// Returns a barcode string or null. Live camera on the secure address; a photo of the barcode otherwise.
function scanBarcode() {
  return new Promise(async (resolve) => {
    let Z, stream = null, timer = null, closed = false;
    try { Z = await zxing(); } catch (e) { fail(e); return resolve(null); }
    const stop = () => { closed = true; clearTimeout(timer); stream?.getTracks().forEach((t) => t.stop()); };
    const done = (code) => { stop(); closeSheet(); resolve(code); };
    const live = window.isSecureContext && navigator.mediaDevices?.getUserMedia;
    const sh = openSheet(`
      <div class="spread"><h1 style="margin:0">Scan barcode</h1><button class="btn-link" data-x>Cancel</button></div>
      ${live ? `<div class="cam-wrap"><video id="cam" class="cam" playsinline muted autoplay></video><div class="cam-aim"></div></div>
          <p class="muted small" id="camhint">Hold the barcode inside the box, about 15 cm away. It reads by itself.</p>`
        : `<p><b>The camera needs the secure address.</b> ${S.config.https_url
             ? `Open it once and add it to the home screen.</p><a class="btn btn-primary btn-block btn-big" href="${esc(S.config.https_url)}#/food">Open the secure version</a>`
             : `HTTPS is not set up on the Pi yet (5 minutes, once: runbook "Turn on HTTPS").</p>`}`}
      <details style="margin-top:12px"><summary class="small muted">Use a photo instead</summary>
        <label class="btn btn-block" style="margin-top:8px">Take photo<input id="snap" type="file" accept="image/*" capture="environment" hidden></label></details>
      <label class="field" style="margin-top:14px">Or type the number<input id="code" inputmode="numeric" pattern="[0-9]*" placeholder="5601234567890"></label>
      <button class="btn btn-block" data-typed style="margin-top:8px">Look up</button>`);
    sh.onclick = (ev) => { if (ev.target === sh) done(null); };
    sh.querySelector(".sheet-body").onclick = (ev) => {
      const b = ev.target.closest("button");
      if (b?.hasAttribute("data-x")) done(null);
      if (b?.hasAttribute("data-typed")) { const c = $("#code", sh).value.replace(/\D/g, ""); if (c.length >= 6) done(c); }
    };
    const opts = { formats: BARCODE_FORMATS, tryHarder: true, tryRotate: true, tryInvert: false, maxNumberOfSymbols: 1 };
    $("#snap", sh).onchange = async (ev) => {
      const file = ev.target.files[0];
      if (!file) return;
      const r = (await Z.readBarcodes(file, opts)).find((x) => x.isValid && validEan(x.text));
      if (r) done(r.text); else toast("No barcode found in the photo. Try closer, or type the number.");
    };
    if (!live) return;
    try {
      // Full HD and continuous focus: the default 640x480 stream is too coarse for a 3 cm barcode
      stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: {
        facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 }, advanced: [{ focusMode: "continuous" }] } });
    } catch (e) { $("#camhint", sh).textContent = "Camera not available: " + e.message + ". Use a photo or type the number."; return; }
    if (closed) return stop();
    const track = stream.getVideoTracks()[0];
    try {
      // A little zoom lets you hold the pack farther away, where the lens can focus
      const caps = track.getCapabilities?.() || {};
      if (caps.zoom) await track.applyConstraints({ advanced: [{ zoom: Math.min(caps.zoom.max, Math.max(caps.zoom.min, 1.6)) }] });
    } catch (e) { /* not supported */ }
    const video = $("#cam", sh);
    video.srcObject = stream;
    await video.play().catch(() => {});
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    let last = null;
    const tick = async () => {
      if (closed) return;
      const vw = video.videoWidth, vh = video.videoHeight;
      if (vw) {
        // Decode the aiming box (centre 80% x 50%) at full camera resolution
        const cw = Math.round(vw * 0.8), ch = Math.round(vh * 0.5);
        canvas.width = cw; canvas.height = ch;
        ctx.drawImage(video, (vw - cw) / 2, (vh - ch) / 2, cw, ch, 0, 0, cw, ch);
        try {
          const r = (await Z.readBarcodes(ctx.getImageData(0, 0, cw, ch), opts)).find((x) => x.isValid && validEan(x.text));
          // Two identical reads in a row before accepting: no false positives from a blurred frame
          if (r) { if (r.text === last) { if (navigator.vibrate) navigator.vibrate(30); return done(r.text); } last = r.text; }
        } catch (e) { /* keep trying */ }
      }
      timer = setTimeout(tick, 80);
    };
    tick();
  });
}

// Bottom sheet flow: find a food (recent, search, online, scan, create), then choose the amount. Resolves on add.
function addFoodFlow(day, meal, dayData = { totals: {}, goals: {} }) {
  return new Promise((resolve) => {
    let sh, body;
    const close = (v) => { closeSheet(); resolve(v); };
    // (Re)open this flow's sheet; the scanner borrows the same sheet element while it runs
    const mount = () => { sh = openSheet(""); body = sh.querySelector(".sheet-body"); sh.onclick = (ev) => { if (ev.target === sh) close(null); }; };
    mount();
    const mealName = Object.fromEntries(MEALS)[meal];
    let results = [], term = "";

    let favs = { categories: [], foods: [] }, usual = [], cat = "", tab = "all", searching = false;
    const onlineDone = new Set();
    const TABS = [["all", "All"], ["fav", "Favourites"], ["recipe", "Recipes"], ["mine", "My foods"]];
    const inTab = (f) => tab === "all" || (tab === "fav" && f.favorite) || (tab === "recipe" && f.source === "recipe")
      || (tab === "mine" && (f.times > 0 || f.source === "custom" || f.source === "recipe"));
    const row = (f, extra = "") => `<div class="food-row"><button class="pick" data-food="${f.id}">
        <div>${f.favorite ? `<span class="star" aria-label="Favourite">★</span> ` : ""}${esc(f.name)}${f.brand ? ` <span class="muted">${esc(f.brand)}</span>` : ""}</div>
        <div class="item-sub">${extra || `${r0(f.kcal)} kcal, <span class="mp">P</span> ${num(f.protein)} <span class="mc">C</span> ${num(f.carbs)} <span class="mf">F</span> ${num(f.fat)} per 100 ${f.unit}`}</div></button>
        <button class="btn btn-sm quick-add" data-qadd="${f.id}" data-qg="${f.usual_grams || f.last_grams || f.serving_g || 100}"
          aria-label="Add ${num(f.usual_grams || f.last_grams || f.serving_g || 100)} ${f.unit} of ${esc(f.name)}">+ ${num(f.usual_grams || f.last_grams || f.serving_g || 100)} ${f.unit}</button></div>`;
    const pool = () => [...results, ...usual, ...favs.foods];
    // Nothing typed: what you usually eat at this meal, favourites by category, then recent foods
    const home = () => {
      const shown = cat ? favs.foods.filter((f) => f.category === cat) : favs.foods;
      const seen = new Set([...usual, ...favs.foods].map((f) => f.id));
      const recent = results.filter((f) => !seen.has(f.id));   // no food twice on the same screen
      return `${usual.length ? `<h2 style="margin-top:14px">Usual for ${mealName.toLowerCase()}</h2>
          ${usual.map((f) => row(f, `${num(f.usual_grams)} ${f.unit}, ${r0(f.kcal * f.usual_grams / 100)} kcal, ${f.times_at_meal}× at ${mealName.toLowerCase()}`)).join("")}` : ""}
        ${favs.foods.length ? `<h2 style="margin-top:14px">Favourites</h2>
          ${favs.categories.length ? `<div class="chips-row">${["", ...favs.categories].map((c) => `<button class="btn btn-sm ${c === cat ? "btn-primary" : ""}" data-cat="${esc(c)}">${c ? esc(c) : "All"}</button>`).join("")}</div>` : ""}
          ${shown.map((f) => row(f)).join("")}` : ""}
        ${recent.length ? `<h2 style="margin-top:14px">Recent</h2>${recent.map((f) => row(f)).join("")}` : ""}
        ${!usual.length && !favs.foods.length && !recent.length ? `<p class="muted" style="margin-top:12px">Foods you log show up here: the usual ones for each meal first. Tap ☆ on a food to keep it in favourites.</p>` : ""}`;
    };
    const list = () => results.map((f) => `<button class="pick" data-food="${f.id}">
        <div>${f.favorite ? `<span class="star" aria-label="Favourite">★</span> ` : ""}${esc(f.name)}${f.brand ? ` <span class="muted">${esc(f.brand)}</span>` : ""}${labelCheck(f) ? ` <span class="chip">check</span>` : ""}</div>
        <div class="item-sub">${r0(f.kcal)} kcal, <span class="mp">P</span> ${num(f.protein)} <span class="mc">C</span> ${num(f.carbs)} <span class="mf">F</span> ${num(f.fat)} per 100 ${f.unit}${f.times ? `, last ${num(f.last_grams)} ${f.unit}` : ""}</div></button>`).join("");
    const find = async (online, quiet = false) => {
      try {
        results = await api(`foods?user=${U()}&q=${encodeURIComponent(term)}${online ? "&online=true" : ""}`);
      } catch (e) {
        if (!quiet) return fail(e);       // the automatic search stays silent; the button still reports errors
        online = false; results = await api(`foods?user=${U()}&q=${encodeURIComponent(term)}`).catch(() => results);
      }
      const fl = $("#fl", body);
      if (!fl) return;  // the sheet moved on (scan, amount) before the search came back
      if (!term) { fl.innerHTML = home(); return; }
      // Like MyFitnessPal: one list, your foods first, the database below; tabs to narrow it down
      const shown = results.filter(inTab);
      fl.innerHTML = `<div class="chips-row">${TABS.map(([k, l]) => `<button class="btn btn-sm ${k === tab ? "btn-primary" : ""}" data-tab="${k}">${l}</button>`).join("")}</div>`
        + (shown.map((f) => row(f, `${r0(f.kcal)} kcal, <span class="mp">P</span> ${num(f.protein)} <span class="mc">C</span> ${num(f.carbs)} <span class="mf">F</span> ${num(f.fat)} per 100 ${f.unit}${f.brand ? `, ${esc(f.brand)}` : ""}${f.times ? `, ${f.times}× logged` : ""}`)).join("")
        || (tab !== "all" ? `<p class="muted small" style="margin-top:10px">Nothing here for "${esc(term)}". Try All.</p>` : ""))
        + (searching ? `<p class="muted small" style="margin-top:10px">Searching Open Food Facts...</p>` : "")
        + (tab === "all" && !shown.length && !searching ? "" : tab === "all" && !searching && onlineDone.has(term) ? `<button class="btn btn-block" data-new style="margin-top:10px">Not here? Create "${esc(term)}"</button>` : "");
      if (shown.length || tab !== "all" || searching) return;
      fl.innerHTML += (term
        ? `<button class="btn btn-primary btn-block btn-big" data-online style="margin-top:12px">Search Open Food Facts for "${esc(term)}"</button>
           <button class="btn btn-block" data-new style="margin-top:8px">Create "${esc(term)}" yourself</button>`
        : `<p class="muted" style="margin-top:12px">Foods you log show up here, most used first.</p>`);
    };
    const findOnline = async () => {
      const t0 = term;
      if (!t0 || onlineDone.has(t0)) return;
      onlineDone.add(t0); searching = true;
      await find(false);            // local results now, with "Searching Open Food Facts..." under them
      searching = false;
      if (term === t0) await find(true, true);  // then the merged list (the Pi caches the term for an hour)
    };
    const search = () => {
      body.innerHTML = `
        <div class="spread"><h1 style="margin:0">${mealName}</h1><button class="btn-link" data-x>Close</button></div>
        <form class="row" id="fform" style="margin-top:12px" action="#" novalidate><button type="button" class="btn btn-primary" data-scan style="flex:none">Scan</button>
          <input id="fq" type="search" enterkeyhint="search" placeholder="Search foods" autocomplete="off" autocorrect="off" value="${esc(term)}"></form>
        <div class="row" style="margin-top:8px;flex-wrap:wrap"><button class="btn btn-sm" data-online>Search online</button><button class="btn btn-sm" data-new>Create food</button><button class="btn btn-sm" data-recipe>New recipe</button></div>
        <div id="fl" class="list" style="margin-top:8px"></div>`;
      let t;
      let tOnline;
      $("#fq", body).oninput = (ev) => {
        term = ev.target.value.trim(); clearTimeout(t); clearTimeout(tOnline);
        t = setTimeout(() => find(false), 200);
        // After a pause, also search Open Food Facts by itself (the Pi keeps within its rate limit)
        if (term.length >= 3 && !onlineDone.has(term)) tOnline = setTimeout(() => findOnline(), 900);
      };
      // The keyboard's Search key submits the form: search Open Food Facts (an explicit action, so the rate limit
      // is respected). A form submit is reliable on iOS, unlike keydown during predictive text.
      $("#fform", body).onsubmit = (ev) => {
        ev.preventDefault();
        term = $("#fq", body).value.trim();
        $("#fq", body).blur();
        if (term) body.querySelector("[data-online]")?.click();
      };
      Promise.all([api(`nutrition/suggestions?user=${U()}&meal=${meal}&day=${day}`), api(`foods/favorites?user=${U()}`)])
        .then(([u, fv]) => { usual = u; favs = fv; if (!term) find(false); }).catch(() => {});
      find(false);
    };
    const amount = (f, g0 = null) => {
      let g = g0 || f.usual_grams || f.last_grams || f.serving_g || 100;
      const chips = [...new Set([f.serving_g, f.last_grams, 100].filter(Boolean))];
      const step = f.unit === "ml" ? 25 : g >= 100 ? 10 : 5;
      const max = Math.max(500, (f.serving_g || 0) * 3, g * 2);
      // Live update without re-rendering, so the keyboard and the slider keep focus
      const update = (from) => {
        if (from !== "input") $("#fg", body).value = num(g);
        if (from !== "slider") $("#fr", body).value = Math.min(g, max);
        $("#mb", body).innerHTML = macroBlock(dayData.totals, dayData.goals, per(f, g));
        body.querySelectorAll("[data-g]").forEach((c) => c.classList.toggle("btn-primary", Number(c.dataset.g) === g));
      };
      const render = () => {
        body.oninput = null;
        body.innerHTML = `
          <div class="spread"><button class="btn-link" data-back>Back</button><button class="btn-link" data-x>Close</button></div>
          <h1 style="margin:4px 0 2px">${esc(f.name)}</h1>
          <p class="muted small">${f.brand ? `${esc(f.brand)}, ` : ""}per 100 ${f.unit}: ${r0(f.kcal)} kcal, <span class="mp">P</span> ${num(f.protein)} <span class="mc">C</span> ${num(f.carbs)} <span class="mf">F</span> ${num(f.fat)}</p>
          <div class="row small" style="margin:-4px 0 8px;flex-wrap:wrap">${sourceBadge(f)}<button class="btn-link" data-edit style="min-height:0;padding:4px 0">${f.source === "recipe" ? "Edit recipe" : "Edit food"}</button>
            <button class="btn-link" data-fav style="min-height:0;padding:4px 0">${f.favorite ? `★ ${f.category ? esc(f.category) : "Favourite"}` : "☆ Add to favourites"}</button></div>
          ${labelCheck(f) ? `<p class="small warn">Label check: the macros add up to ${labelCheck(f)} kcal per 100 ${f.unit}, not ${r0(f.kcal)}. If the label says otherwise, tap Edit food.</p>` : ""}
          <div class="row" style="flex-wrap:wrap">${chips.map((c) => `<button class="btn btn-sm" data-g="${c}">${c === f.serving_g && f.serving_label ? esc(f.serving_label) : `${num(c)} ${f.unit}`}</button>`).join("")}</div>
          <div class="stepper">
            <button class="btn" data-step="-${step}" aria-label="${step} ${f.unit} less">−</button>
            <label class="field" style="flex:1">Amount, ${f.unit}<input id="fg" inputmode="decimal" value="${num(g)}"></label>
            <button class="btn" data-step="${step}" aria-label="${step} ${f.unit} more">+</button>
          </div>
          <input id="fr" type="range" min="0" max="${max}" step="${step}" value="${Math.min(g, max)}" aria-label="Amount slider">
          <div id="mb"></div>
          <button class="btn btn-primary btn-block btn-big" data-add style="margin-top:14px">Add to ${mealName.toLowerCase()}</button>`;
        $("#fg", body).oninput = (ev) => { g = parseNum(ev.target.value); update("input"); };
        $("#fr", body).oninput = (ev) => { g = Number(ev.target.value); update("slider"); };
        update();
      };
      render();
      body.onclick = async (ev) => {
        const b = ev.target.closest("button");
        if (!b) return;
        if (b.hasAttribute("data-x")) return close(null);
        if (b.hasAttribute("data-back")) { body.onclick = searchClick; return search(); }
        if (b.hasAttribute("data-edit")) return f.source === "recipe" ? recipe(f) : create("", f.name, f);
        if (b.hasAttribute("data-fav")) return favorite(f, () => amount(f, g));
        if (b.dataset.g) { g = Number(b.dataset.g); return update(); }
        if (b.dataset.step) { g = Math.max(0, Math.round((g + Number(b.dataset.step)) / step) * step); return update(); }
        if (b.hasAttribute("data-add")) {
          if (!(g > 0)) return toast("Enter an amount");
          b.disabled = true;
          try { close(await api("nutrition/entries", { method: "POST", body: { user: S.user, day, meal, food_id: f.id, grams: g } })); }
          catch (e) { b.disabled = false; fail(e); }
        }
      };
    };
    // Favourite: pick a category (or none); tapping the current one again removes it from favourites
    const favorite = (f, back) => {
      const cats = favs.categories.length ? favs.categories : ["Protein", "Carbs", "Snacks", "Drinks"];
      body.innerHTML = `
        <div class="spread"><button class="btn-link" data-back>Back</button><button class="btn-link" data-x>Close</button></div>
        <h1 style="margin:4px 0 6px">Favourite</h1><p class="muted small">${esc(f.name)}. Pick a category, or none.</p>
        <div class="chips-row">${["", ...cats].map((c) => `<button class="btn ${f.favorite && f.category === c ? "btn-primary" : ""}" data-c="${esc(c)}">${c ? esc(c) : "No category"}</button>`).join("")}</div>
        <form id="cform" class="row" style="margin-top:10px" novalidate><input id="cn" placeholder="New category" maxlength="30" enterkeyhint="done"><button class="btn" style="flex:none">Save</button></form>
        ${f.favorite ? `<button class="btn btn-block btn-danger" data-unfav style="margin-top:18px">Remove from favourites</button>` : ""}`;
      const save = async (c) => {
        try {
          const upd = await api(`foods/${f.id}/favorite`, { method: "PUT", body: { user: S.user, category: c } });
          Object.assign(f, { favorite: true, category: upd.category });
          favs = await api(`foods/favorites?user=${U()}`);
          toast(c ? `Saved in ${c}` : "Saved in favourites"); back();
        } catch (e) { fail(e); }
      };
      $("#cform", body).onsubmit = (ev) => { ev.preventDefault(); const c = $("#cn", body).value.trim(); if (c) save(c); };
      body.onclick = async (ev) => {
        const b = ev.target.closest("button");
        if (!b || b.closest("#cform")) return;
        if (b.hasAttribute("data-x")) return close(null);
        if (b.hasAttribute("data-back")) return back();
        if (b.hasAttribute("data-c")) return save(b.dataset.c);
        if (b.hasAttribute("data-unfav")) {
          try { await api(`foods/${f.id}/favorite?user=${U()}`, { method: "DELETE" }); } catch (e) { return fail(e); }
          Object.assign(f, { favorite: false, category: "" });
          favs = await api(`foods/favorites?user=${U()}`).catch(() => favs);
          toast("Removed from favourites"); back();
        }
      };
    };
    // Recipe: ingredients with grams, optional cooked weight; the app works out the values per 100 g
    const recipe = async (editing = null) => {
      const r = editing ? await api(`recipes/${editing.id}?user=${U()}`).catch(fail) : null;
      if (editing && !r) return;
      let items = r ? r.items.map((i) => ({ ...i })) : [];
      let hits = [], rq = "";
      const totals = () => {
        const t = { kcal: 0, protein: 0, carbs: 0, fat: 0, g: 0 };
        items.forEach((i) => { t.g += i.grams; ["kcal", "protein", "carbs", "fat"].forEach((k) => { t[k] += (i[k] || 0) * i.grams / 100; }); });
        return t;
      };
      const summary = () => {
        const t = totals(), cooked = parseNum($("#rc", body)?.value) || t.g, portion = parseNum($("#rp", body)?.value);
        if (!items.length) return `<p class="muted small">Add the ingredients as you weigh them, raw.</p>`;
        const p100 = (k) => (t[k] * 100) / cooked;
        return `<p class="small"><b>Whole dish:</b> ${r0(t.kcal)} kcal, P ${r0(t.protein)} C ${r0(t.carbs)} F ${r0(t.fat)}, ${num(cooked)} g</p>
          <p class="small"><b>Per 100 g:</b> ${r0(p100("kcal"))} kcal, P ${num(Math.round(p100("protein") * 10) / 10)} C ${num(Math.round(p100("carbs") * 10) / 10)} F ${num(Math.round(p100("fat") * 10) / 10)}</p>
          ${portion ? `<p class="small"><b>Per portion (${num(portion)} g):</b> ${r0((p100("kcal") * portion) / 100)} kcal, ${r0((p100("protein") * portion) / 100)} g protein</p>` : ""}`;
      };
      const ingredients = () => items.map((i, n) => `<div class="food-row"><div style="flex:1;min-width:0"><div>${esc(i.name)}</div>
          <div class="item-sub">${r0((i.kcal * i.grams) / 100)} kcal</div></div>
          <input class="grams" data-ig="${n}" inputmode="decimal" value="${num(i.grams)}" aria-label="Grams of ${esc(i.name)}"><span class="small muted">${i.unit || "g"}</span>
          <button class="icon-btn" data-irm="${n}" aria-label="Remove ${esc(i.name)}">×</button></div>`).join("");
      const render = () => {
        body.innerHTML = `
          <div class="spread"><button class="btn-link" data-back>Back</button><button class="btn-link" data-x>Close</button></div>
          <h1 style="margin:4px 0 6px">${r ? "Edit recipe" : "New recipe"}</h1>
          <label class="field">Name<input id="rn" value="${esc(r?.name || "")}" placeholder="e.g. Arroz de frango da Sofia"></label>
          <h2>Ingredients</h2><div id="ri">${ingredients()}</div>
          <input id="rq" type="search" placeholder="Add an ingredient: search your foods" autocomplete="off" style="margin-top:8px" value="${esc(rq)}">
          <div id="rh" class="list"></div>
          <div class="row" style="margin-top:12px">
            <label class="field" style="flex:1">Cooked weight, g<input id="rc" inputmode="decimal" placeholder="optional" value="${r?.cooked_g ? num(r.cooked_g) : ""}"></label>
            <label class="field" style="flex:1">Portion, g<input id="rp" inputmode="decimal" placeholder="optional" value="${r?.serving_g ? num(r.serving_g) : ""}"></label></div>
          <p class="small muted">Weigh the pot after cooking for exact values per 100 g (water and oil change the weight). Empty = sum of the ingredients.</p>
          <div id="rs">${summary()}</div>
          <button class="btn btn-primary btn-block btn-big" data-rsave style="margin-top:12px">Save recipe</button>`;
        let t;
        $("#rq", body).oninput = (ev) => {
          rq = ev.target.value.trim(); clearTimeout(t);
          t = setTimeout(async () => {
            hits = rq ? (await api(`foods?user=${U()}&q=${encodeURIComponent(rq)}&limit=8`).catch(() => [])).filter((f) => !r || f.id !== r.id) : [];
            const rh = $("#rh", body);
            if (rh) rh.innerHTML = hits.map((f) => `<button class="pick" data-ih="${f.id}"><div>${esc(f.name)}${f.brand ? ` <span class="muted">${esc(f.brand)}</span>` : ""}</div>
              <div class="item-sub">${r0(f.kcal)} kcal per 100 ${f.unit}</div></button>`).join("") || (rq ? `<p class="small muted">Not found. Create it first with Create food, or scan it.</p>` : "");
          }, 200);
        };
        body.oninput = (ev) => {
          if (ev.target.dataset.ig != null) { items[ev.target.dataset.ig].grams = parseNum(ev.target.value) || 0; }
          if (ev.target.id !== "rq") $("#rs", body).innerHTML = summary();
        };
      };
      render();
      body.onclick = async (ev) => {
        const b = ev.target.closest("button");
        if (!b) return;
        if (b.hasAttribute("data-x")) return close(null);
        if (b.hasAttribute("data-back")) { body.oninput = null; if (r) return amount({ ...editing, ...r }); body.onclick = searchClick; return search(); }
        if (b.dataset.ih) {
          const f = hits.find((x) => x.id == b.dataset.ih);
          items.push({ food_id: f.id, name: f.name, unit: f.unit, kcal: f.kcal, protein: f.protein, carbs: f.carbs, fat: f.fat, grams: f.last_grams || 100 });
          rq = ""; hits = [];
          const keep = { n: $("#rn", body).value, c: $("#rc", body).value, p: $("#rp", body).value };
          render(); $("#rn", body).value = keep.n; $("#rc", body).value = keep.c; $("#rp", body).value = keep.p; $("#rs", body).innerHTML = summary();
          return;
        }
        if (b.dataset.irm) {
          items.splice(Number(b.dataset.irm), 1);
          $("#ri", body).innerHTML = ingredients(); $("#rs", body).innerHTML = summary();
          return;
        }
        if (b.hasAttribute("data-rsave")) {
          const name = $("#rn", body).value.trim();
          const ok = items.filter((i) => i.grams > 0);
          if (!name || !ok.length) return toast("Give it a name and at least one ingredient");
          const payload = { user: S.user, name, items: ok.map((i) => ({ food_id: i.food_id, grams: i.grams })),
            cooked_g: parseNum($("#rc", body).value) || null, serving_g: parseNum($("#rp", body).value) || null };
          b.disabled = true;
          try {
            const saved = await api(r ? `recipes/${r.id}` : "recipes", { method: r ? "PUT" : "POST", body: payload });
            body.oninput = null; toast(r ? "Recipe updated" : "Recipe saved"); amount(saved);
          } catch (e) { b.disabled = false; fail(e); }
        }
      };
    };
    const create = (barcode = "", name = term, editing = null) => {
      const v = (k) => (editing && editing[k] != null ? num(editing[k]) : "");
      body.innerHTML = `
        <div class="spread"><button class="btn-link" data-back>Back</button><button class="btn-link" data-x>Close</button></div>
        <h1 style="margin:4px 0 6px">${editing ? "Edit food" : "New food"}</h1>
        ${editing?.source === "off" ? `<p class="muted small">From Open Food Facts. Your changes are kept here and never overwritten.</p>` : ""}
        ${barcode ? `<p class="muted small">Barcode ${esc(barcode)} is not in Open Food Facts. Copy the label once and it is saved.</p>` : ""}
        <label class="field">Name<input id="nn" value="${esc(name)}"></label>
        <label class="field" style="margin-top:8px">Brand<input id="nb" value="${esc(editing?.brand || "")}"></label>
        <p class="small muted" style="margin:14px 0 4px">Per 100 <select id="nu" style="width:auto;min-height:0;padding:2px 6px" ${editing ? "disabled" : ""}><option ${editing?.unit === "ml" ? "" : "selected"}>g</option><option ${editing?.unit === "ml" ? "selected" : ""}>ml</option></select>, from the label</p>
        <div class="row">${["kcal", "protein", "carbs", "fat"].map((k) => `<label class="field" style="flex:1">${k === "kcal" ? "kcal" : k[0].toUpperCase() + k.slice(1)}<input data-n="${k}" inputmode="decimal" value="${v(k)}"></label>`).join("")}</div>
        <div class="row" style="margin-top:8px">${["sugar", "fiber", "salt"].map((k) => `<label class="field" style="flex:1">${k[0].toUpperCase() + k.slice(1)}<input data-n="${k}" inputmode="decimal" placeholder="opt." value="${v(k)}"></label>`).join("")}</div>
        <label class="field" style="margin-top:8px">Usual portion, g or ml (optional)<input id="ns" inputmode="decimal" value="${v("serving_g")}"></label>
        <p class="small muted" id="lc"></p>
        <button class="btn btn-primary btn-block btn-big" data-save style="margin-top:12px">Save food</button>`;
      // Live label check while typing
      const readVals = () => Object.fromEntries(["kcal", "protein", "carbs", "fat"].map((k) => [k, parseNum(body.querySelector(`[data-n="${k}"]`).value)]));
      body.oninput = () => { const c = labelCheck(readVals()); $("#lc", body).textContent = c ? `The macros add up to ${c} kcal, check the kcal or the macros.` : ""; };
      body.oninput();
      body.onclick = async (ev) => {
        const b = ev.target.closest("button");
        if (!b) return;
        if (b.hasAttribute("data-x")) return close(null);
        if (b.hasAttribute("data-back")) { body.oninput = null; if (editing) return amount(editing); body.onclick = searchClick; return search(); }
        if (b.hasAttribute("data-save")) {
          const val = (k) => { const el = body.querySelector(`[data-n="${k}"]`); return el.value.trim() === "" ? null : parseNum(el.value); };
          const nm = $("#nn", body).value.trim();
          if (!nm || val("kcal") === null) return toast("Name and kcal are needed");
          const payload = { name: nm, brand: $("#nb", body).value.trim(), unit: $("#nu", body).value, kcal: val("kcal"),
            protein: val("protein") || 0, carbs: val("carbs") || 0, fat: val("fat") || 0, sugar: val("sugar"), fiber: val("fiber"),
            salt: val("salt"), serving_g: parseNum($("#ns", body).value) || null, user: S.user, ...(barcode ? { barcode } : {}) };
          try {
            if (editing) {
              const { name: n2, brand, kcal, protein, carbs, fat, sugar, fiber, salt, serving_g } = payload;
              const patch = Object.fromEntries(Object.entries({ name: n2, brand, kcal, protein, carbs, fat, sugar, fiber, salt, serving_g }).filter(([, x]) => x !== null));
              const upd = await api(`foods/${editing.id}`, { method: "PATCH", body: patch });
              toast("Food updated");
              amount({ ...editing, ...upd });
            } else amount(await api("foods", { method: "POST", body: payload }));
          } catch (e) { fail(e); }
        }
      };
    };
    const searchClick = async (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      if (b.hasAttribute("data-x")) return close(null);
      if (b.hasAttribute("data-online")) {
        if (!term) return toast("Type what to search first");
        b.disabled = true; b.textContent = "Searching...";
        onlineDone.add(term);
        await find(true);
        b.disabled = false; b.textContent = "Search online";
        return;
      }
      if (b.hasAttribute("data-new")) return create();
      if (b.hasAttribute("data-recipe")) return recipe();
      if (b.hasAttribute("data-cat")) { cat = b.dataset.cat; $("#fl", body).innerHTML = home(); return; }
      if (b.dataset.tab && b.closest("#fl")) { tab = b.dataset.tab; return find(false); }
      if (b.dataset.qadd) {
        // One tap: log the usual amount straight away
        b.disabled = true;
        try { close(await api("nutrition/entries", { method: "POST", body: { user: S.user, day, meal, food_id: Number(b.dataset.qadd), grams: Number(b.dataset.qg) } })); }
        catch (e) { b.disabled = false; fail(e); }
        return;
      }
      if (b.dataset.food) return amount(pool().find((f) => f.id == b.dataset.food));
      if (b.hasAttribute("data-scan")) {
        const code = await scanBarcode();
        mount();
        body.onclick = searchClick;
        if (!code) return search();
        body.innerHTML = `<p class="muted">Looking up ${esc(code)}...</p>`;
        try { return amount(await api(`foods/barcode/${code}?user=${U()}`)); }
        catch (e) {
          if (/not found/i.test(e.message)) return create(code, "");
          fail(e); return search();
        }
      }
    };
    body.onclick = searchClick;
    search();
  });
}

// Week: the 7 days ending on `end`. Averages over the days you logged (an empty day is a missing log, not a fast).
async function viewFoodWeek(endArg) {
  const end = endArg && /^\d{4}-\d{2}-\d{2}$/.test(endArg) ? endArg : isoDay(new Date());
  const [hist, goals] = await Promise.all([api(`nutrition/history?user=${U()}&days=7&until=${end}`), api(`nutrition/goals?user=${U()}`)]);
  const days = Array.from({ length: 7 }, (_, i) => shiftDay(end, i - 6));
  const by = Object.fromEntries(hist.map((h) => [h.day, h]));
  const n = hist.length;
  const avg = Object.fromEntries(["kcal", "protein", "carbs", "fat"].map((k) => [k, n ? hist.reduce((a, h) => a + h[k], 0) / n : 0]));
  const g = goals || {};
  const top = Math.max(g.kcal || 0, ...hist.map((h) => h.kcal), 1) * 1.1;
  const proteinDays = g.protein ? hist.filter((h) => h.protein >= g.protein * 0.95).length : null;
  const kcalDays = g.kcal ? hist.filter((h) => Math.abs(h.kcal - g.kcal) <= g.kcal * 0.1).length : null;
  const isThisWeek = end >= isoDay(new Date());
  view.innerHTML = `
    <div class="spread"><h1 style="margin:0">Food</h1>
      <div class="row"><a class="icon-btn btn" href="#/foodweek/${shiftDay(end, -7)}" aria-label="Previous week">‹</a>
        <span class="small" style="min-width:96px;text-align:center">${isThisWeek ? "Last 7 days" : `${fmtDate(days[0] + "T12:00:00")} to ${fmtDate(end + "T12:00:00")}`}</span>
        ${isThisWeek ? `<span class="icon-btn btn" aria-hidden="true" style="opacity:.3">›</span>` : `<a class="icon-btn btn" href="#/foodweek/${shiftDay(end, 7)}" aria-label="Next week">›</a>`}</div></div>
    <div class="seg" role="tablist" style="margin-top:12px"><a role="tab" aria-selected="false" href="#/food">Day</a>
      <a role="tab" class="on" aria-selected="true" href="#/foodweek/${end}">Week</a></div>
    ${n ? `<h2>Daily average <span class="small muted">over ${n} logged day${n === 1 ? "" : "s"}</span></h2>
      ${macroMini(avg, g)}
      ${proteinDays != null || kcalDays != null ? `<div class="figures" style="margin-top:16px">
        ${proteinDays != null ? `<div class="figure"><b>${proteinDays}/${n}</b><span class="small muted">days with protein on goal</span></div>` : ""}
        ${kcalDays != null ? `<div class="figure"><b>${kcalDays}/${n}</b><span class="small muted">days within 10% of calories</span></div>` : ""}</div>` : ""}
      <h2>Calories per day</h2>
      <div class="week-bars" role="img" aria-label="Calories per day">
        ${g.kcal ? `<div class="goal-line" style="bottom:${(g.kcal / top) * 100}%"><span>${r0(g.kcal)}</span></div>` : ""}
        ${days.map((d) => { const h = by[d]; return `<a class="wb" href="#/food/${d}" aria-label="${dayLabel(d)}: ${h ? r0(h.kcal) + " kcal" : "nothing logged"}">
          <div class="wb-bar${h && g.kcal && h.kcal > g.kcal * 1.1 ? " over" : ""}" style="height:${h ? Math.max(2, (h.kcal / top) * 100) : 0}%"></div></a>`; }).join("")}
      </div>
      <div class="week-labels">${days.map((d) => `<span>${new Date(d + "T12:00:00").toLocaleDateString("en-GB", { weekday: "narrow" })}</span>`).join("")}</div>
      <h2>Each day</h2>
      <div class="list">${days.slice().reverse().filter((d) => by[d]).map((d) => `<a class="item spread" style="gap:12px" href="#/food/${d}">
        <span>${dayLabel(d)}</span><span class="small"><b>${r0(by[d].kcal)}</b> kcal, <span class="mp">P</span> ${r0(by[d].protein)} <span class="mc">C</span> ${r0(by[d].carbs)} <span class="mf">F</span> ${r0(by[d].fat)}</span></a>`).join("")}</div>`
      : `<p class="muted" style="margin-top:18px">Nothing logged these 7 days.</p>`}`;
}

async function viewFood(dayArg) {
  const day = dayArg && /^\d{4}-\d{2}-\d{2}$/.test(dayArg) ? dayArg : isoDay(new Date());
  const [d, prev] = await Promise.all([
    api(`nutrition/day?user=${U()}&day=${day}`), api(`nutrition/day?user=${U()}&day=${shiftDay(day, -1)}`),
  ]);
  const g = d.goals || {};
  view.innerHTML = `
    <div class="spread"><h1 style="margin:0">Food</h1>
      <div class="row"><a class="icon-btn btn" href="#/food/${shiftDay(day, -1)}" aria-label="Previous day">‹</a>
        <span class="small" style="min-width:84px;text-align:center">${dayLabel(day)}</span>
        <a class="icon-btn btn" href="#/food/${shiftDay(day, 1)}" aria-label="Next day">›</a></div></div>
    <div class="seg" role="tablist" style="margin-top:12px"><a role="tab" class="on" aria-selected="true" href="#/food/${day}">Day</a>
      <a role="tab" aria-selected="false" href="#/foodweek/${day}">Week</a></div>
    ${!g.kcal && !g.protein ? `<button class="btn btn-block goal-cta" data-goals style="margin-top:14px">Set your daily goals to see what is left</button>` : ""}
    ${macroBlock(d.totals, g)}
    <button class="btn btn-primary btn-block btn-big" data-quick style="margin-top:16px">Scan or add food</button>
    ${MEALS.map(([m, label]) => {
      const items = d.meals[m];
      const kcal = items.reduce((a, x) => a + x.kcal, 0);
      return `<h2 class="spread"><span>${label}</span><span class="small muted">${items.length ? `${r0(kcal)} kcal` : ""}</span></h2>
        <div class="list">${items.map((x) => `<button class="pick" data-entry="${x.id}"><div class="spread"><span>${esc(x.name)}</span><span class="muted">${r0(x.kcal)}</span></div>
          <div class="item-sub">${num(x.grams)} ${x.unit}, <span class="mp">P</span> ${r0(x.protein)} <span class="mc">C</span> ${r0(x.carbs)} <span class="mf">F</span> ${r0(x.fat)}</div></button>`).join("")}</div>
        <div class="row"><button class="btn-link" data-add="${m}">Add</button>
          ${!items.length && prev.meals[m].length ? `<button class="btn-link" data-repeat="${m}">Repeat yesterday (${r0(prev.meals[m].reduce((a, x) => a + x.kcal, 0))} kcal)</button>` : ""}</div>`;
    }).join("")}
    <button class="btn btn-block" data-goals style="margin-top:28px">${g.kcal ? "Edit goals" : "Set daily goals"}</button>
    <p class="small muted" style="margin-top:16px">Product data from Open Food Facts (ODbL).</p>`;
  const reload = () => route();
  view.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    try {
      if (b.hasAttribute("data-quick")) { if (await addFoodFlow(day, mealNow(), d)) reload(); return; }
      if (b.dataset.add) { if (await addFoodFlow(day, b.dataset.add, d)) reload(); return; }
      if (b.dataset.repeat) { await api("nutrition/copy", { method: "POST", body: { user: S.user, from_day: shiftDay(day, -1), to_day: day, meal: b.dataset.repeat } }); toast("Added"); return reload(); }
      if (b.dataset.entry) {
        const x = Object.values(d.meals).flat().find((e) => e.id == b.dataset.entry);
        const sh = openSheet(`<div class="spread"><h1 style="margin:0">${esc(x.name)}</h1><button class="btn-link" data-x>Close</button></div>
          <label class="field" style="margin-top:12px">Amount, ${x.unit}<input id="eg" inputmode="decimal" value="${num(x.grams)}"></label>
          <div class="seg" style="margin-top:12px">${MEALS.map(([m, l]) => `<button data-m="${m}" class="${Object.entries(d.meals).find(([, v]) => v.includes(x))[0] === m ? "on" : ""}">${l}</button>`).join("")}</div>
          <button class="btn btn-primary btn-block btn-big" data-save style="margin-top:16px">Save</button>
          <button class="btn btn-danger btn-block" data-del style="margin-top:8px">Remove</button>`);
        sh.onclick = (e2) => { if (e2.target === sh) closeSheet(); };
        let meal = null;
        sh.querySelector(".sheet-body").onclick = async (e2) => {
          const bb = e2.target.closest("button");
          if (!bb) return;
          if (bb.hasAttribute("data-x")) return closeSheet();
          if (bb.dataset.m) { meal = bb.dataset.m; sh.querySelectorAll("[data-m]").forEach((z) => z.classList.toggle("on", z === bb)); return; }
          try {
            if (bb.hasAttribute("data-save")) await api(`nutrition/entries/${x.id}`, { method: "PATCH", body: { grams: parseNum($("#eg", sh).value) || x.grams, ...(meal ? { meal } : {}) } });
            if (bb.hasAttribute("data-del")) await api(`nutrition/entries/${x.id}`, { method: "DELETE" });
            closeSheet(); reload();
          } catch (e) { fail(e); }
        };
        return;
      }
      if (b.hasAttribute("data-goals")) {
        // Macros in grams or as % of the calories (4 kcal/g protein and carbs, 9 kcal/g fat)
        const KCAL = { protein: 4, carbs: 4, fat: 9 };
        let mode = "g";
        const sh = openSheet("");
        const sb = sh.querySelector(".sheet-body");
        sh.onclick = (e2) => { if (e2.target === sh) closeSheet(); };
        const vals = { kcal: g.kcal || null, protein: g.protein || null, carbs: g.carbs || null, fat: g.fat || null };
        const summary = () => {
          const fromMacros = ["protein", "carbs", "fat"].reduce((a, k) => a + (vals[k] || 0) * KCAL[k], 0);
          const parts = ["protein", "carbs", "fat"].map((k) => `${k[0].toUpperCase() + k.slice(1)} ${vals[k] ? r0(vals[k]) : 0} g${vals.kcal ? ` (${r0(((vals[k] || 0) * KCAL[k] / vals.kcal) * 100)}%)` : ""}`);
          return `${parts.join(", ")}. Macros add up to ${r0(fromMacros)} kcal${vals.kcal ? ` of ${r0(vals.kcal)}` : ""}.`;
        };
        const render = () => {
          sb.innerHTML = `<div class="spread"><h1 style="margin:0">Daily goals</h1><button class="btn-link" data-x>Close</button></div>
            <label class="field" style="margin-top:12px">Calories, kcal<input data-k="kcal" inputmode="decimal" value="${vals.kcal ? r0(vals.kcal) : ""}"></label>
            <div class="seg" style="margin-top:14px"><button data-mode="g" class="${mode === "g" ? "on" : ""}">Grams</button><button data-mode="pct" class="${mode === "pct" ? "on" : ""}">% of calories</button></div>
            <div class="row" style="margin-top:10px">${["protein", "carbs", "fat"].map((k) => `<label class="field" style="flex:1">${k[0].toUpperCase() + k.slice(1)}, ${mode === "g" ? "g" : "%"}
              <input data-k="${k}" inputmode="decimal" value="${vals[k] ? (mode === "g" ? r0(vals[k]) : vals.kcal ? r0((vals[k] * KCAL[k] / vals.kcal) * 100) : "") : ""}"></label>`).join("")}</div>
            <p class="small muted" id="gsum" style="margin-top:10px">${summary()}</p>
            <p class="small muted">Leave a box empty for no goal.</p>
            <button class="btn btn-primary btn-block btn-big" data-save style="margin-top:12px">Save goals</button>`;
          sb.oninput = (e2) => {
            const k = e2.target.dataset.k;
            if (!k) return;
            const v = e2.target.value.trim() ? parseNum(e2.target.value) : null;
            if (k === "kcal" || mode === "g") vals[k] = v;
            else vals[k] = v != null && vals.kcal ? (vals.kcal * v / 100) / KCAL[k] : null;
            $("#gsum", sb).textContent = summary();
          };
        };
        render();
        sb.onclick = async (e2) => {
          const bb = e2.target.closest("button");
          if (!bb) return;
          if (bb.hasAttribute("data-x")) return closeSheet();
          if (bb.dataset.mode) {
            if (bb.dataset.mode === "pct" && !vals.kcal) return toast("Set the calories first");
            mode = bb.dataset.mode; return render();
          }
          if (bb.hasAttribute("data-save")) {
            try { await api(`nutrition/goals?user=${U()}`, { method: "PUT", body: vals }); closeSheet(); reload(); } catch (e) { fail(e); }
          }
        };
      }
    } catch (e) { fail(e); }
  };
}

// ---------- router ----------
async function route() {
  closeSheet();
  view.onchange = view.oninput = view.onclick = view.onfocusin = null;
  clearInterval(clockTimer);
  try {
    Outbox.badge();
    if (Outbox.size()) Outbox.flush();
    if (!S.config) S.config = await api("config");
    // Once HTTPS exists, the plain address forwards to it (camera scanning needs it). Not under the HA panel.
    if (location.protocol === "http:" && S.config.https_url && !location.pathname.includes("/hassio_ingress/")) {
      location.replace(S.config.https_url + location.hash);
      return;
    }
    if (S.config.ingress_user && !S.user) { S.user = S.config.ingress_user; localStorage.setItem("gym.user", S.user); }
    if (!S.user || !S.config.users.includes(S.user)) return viewProfile();
    $("#tabs").classList.remove("hidden");
    const [, page, arg] = (location.hash || "#/").split("/");
    if (page !== "workout") { Wake.wanted = false; Wake.off(); }
    const tab = { "": "home", train: "train", workout: "train", routines: "train", routine: "train", food: "food", foodweek: "food",
      progress: "progress", history: "progress", exercises: "progress", exercise: "progress", me: "me" }[page || ""];
    document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("on", a.dataset.tab === tab));
    window.scrollTo(0, 0);
    if (page === "workout") return await viewWorkout(arg);
    if (page === "train") return await viewTrain(arg);
    if (page === "me") return viewMe();
    if (page === "progress") return arg === "exercises" ? await viewExercises() : await viewHistory();
    if (page === "history") return await viewHistory();
    if (page === "exercises") return await viewExercises();
    if (page === "exercise") return await viewExercise(arg);
    if (page === "routines") return await viewRoutines();
    if (page === "routine") return await viewRoutine(arg);
    if (page === "food") return await viewFood(arg);
    if (page === "foodweek") return await viewFoodWeek(arg);
    return await viewHome();
  } catch (e) {
    view.innerHTML = `<h1>Can't reach the Pi</h1><p class="muted">${esc(e.message)}. Check that Tailscale is on, then try again.</p>
      <button class="btn btn-primary" onclick="location.reload()">Try again</button>`;
  }
}
window.addEventListener("hashchange", route);
route();
