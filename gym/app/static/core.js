"use strict";
// Gym Tracker frontend, part 1 of 4: shared helpers. Vanilla JS, no build step, no network dependencies.
// Files load in order (core, train, food, app) as classic scripts and share one global scope.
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
// opts.title: sheet title; opts.muscle: with nothing typed, that muscle's exercises come first (swap a busy machine)
function pickExercise(exclude = [], opts = {}) {
  return new Promise(async (resolve) => {
    let all;
    try { all = (await exercises()).filter((e) => !exclude.includes(e.id)); } catch (e) { fail(e); return resolve(null); }
    const sh = openSheet(`
      <div class="spread"><h1 style="margin:0">${esc(opts.title || "Add exercise")}</h1><button class="btn-link" data-x>Cancel</button></div>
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
      const row = (e) => `<button class="pick" data-id="${e.id}"><div>${esc(e.name)}</div>
          <div class="item-sub">${esc(e.muscle)}, ${esc(e.equipment.toLowerCase())}${e.last_used ? `, last ${ago(e.last_used)}` : ""}</div></button>`;
      const same = !qv && opts.muscle ? hits.filter((e) => e.muscle === opts.muscle) : [];
      $("#ex-list", sh).innerHTML = (qv && !exact ? `<button class="pick" data-new><b>Create "${esc(raw)}"</b></button>` : "") +
        (same.length ? `<h2 style="margin-top:8px">Also works ${esc(opts.muscle.toLowerCase())}</h2>${same.slice(0, 8).map(row).join("")}<h2>All exercises</h2>` : "") +
        hits.filter((e) => !same.includes(e)).slice(0, 80).map(row).join("");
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
// Sets ticked with the notification's "Done ✓" button while the app was in the background: coming back reloads
// the workout and picks up the rest that the Pi started (S.wDone is how many sets the open workout view had done).
document.addEventListener("visibilitychange", async () => {
  if (document.hidden || !S.user || S.wDone == null || !location.hash.startsWith("#/workout")) return;
  if (document.activeElement?.matches("input, textarea") || Outbox.size()) return;
  try {
    const a = await api(`workouts/active?user=${encodeURIComponent(S.user)}`);
    const done = a ? a.exercises.reduce((t, e) => t + e.sets.filter((x) => x.done).length, 0) : -1;
    if (done === S.wDone) return;
    const st = await api(`rest/state?user=${encodeURIComponent(S.user)}`);
    await route();
    if (st.end_ms > Date.now()) {
      Rest.label = st.label; Rest.end = st.end_ms; Rest.total = Math.max(Rest.total, Math.round((st.end_ms - Date.now()) / 1000));
      Rest.buzzed = false; Rest.save(); Rest.tick();
    }
    document.querySelector("tr.next")?.scrollIntoView({ block: "center" });
  } catch { /* offline: the view stays as it was */ }
});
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
  // Rest length per exercise comes from the routine (Routines > exercise > Rest). −15/+15 change only the rest
  // that is running, never the next ones.
  forEx(exId, fallback) { return fallback || 120; },
  start(seconds, exId, label) {
    if (!seconds) return;
    this.ex = exId; this.label = label || "";
    this.total = seconds; this.end = Date.now() + seconds * 1000; this.buzzed = false; this.save(); this.tick();
  },
  add(s) {
    const left = Math.max(0, this.end - Date.now()) / 1000 + s;
    if (left <= 0) return this.stop();
    this.end = Date.now() + left * 1000; this.buzzed = false;
    this.total = Math.max(15, this.total + s);  // this rest only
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
    const r = $("#rest-range");
    if (!this.dragging) { r.max = Math.max(300, Math.ceil(this.total / 30) * 30); r.value = Math.max(0, left); }
    if (left <= 0 && !this.buzzed) { this.buzzed = true; Beep.play(); if (navigator.vibrate) navigator.vibrate([200, 100, 200]); }
  },
};
setInterval(() => Rest.tick(), 250);
// Drag the bar to set the time left directly (this rest only, like the buttons)
{
  const r = $("#rest-range");
  const set = () => {
    const v = Number(r.value);
    Rest.end = Date.now() + v * 1000; Rest.total = Math.max(15, v); Rest.buzzed = false; Rest.save(); Rest.tick();
  };
  r.addEventListener("pointerdown", () => { Rest.dragging = true; });
  r.addEventListener("input", () => { Rest.dragging = true; set(); });
  const end = () => { if (!Rest.dragging) return; Rest.dragging = false; if (Number(r.value) <= 0) Rest.stop(); else set(); };
  r.addEventListener("change", end);
  r.addEventListener("pointerup", end);
  r.addEventListener("pointercancel", end);
}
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

// The keyboard covers the bottom of the page on iPhone, and iOS 26 floats a 68 px glass bar over the page above it that
// visualViewport does not report. Sheets with a list under a search field leave that much room (--kb, --glass).
// While the page bounces under a finger, iOS 26 reports offsets below zero (WebKit 297779). Taken as they come, the
// sheet shrinks to a strip and stays there.
const keyboardHeight = (inner, v) => { const kb = Math.max(0, inner - v.height); return kb - Math.min(kb, Math.max(0, v.offsetTop)); };
if (window.visualViewport) {
  const ios = !!window.CSS?.supports?.("-webkit-touch-callout", "none");
  const fit = () => {
    const v = window.visualViewport, st = document.documentElement.style;
    const kb = keyboardHeight(window.innerHeight, v);
    st.setProperty("--kb", `${kb}px`);
    document.documentElement.classList.toggle("typing", kb > 100);
    st.setProperty("--glass", ios && kb > 100 ? "68px" : "0px");
  };
  window.visualViewport.addEventListener("resize", fit);
  window.visualViewport.addEventListener("scroll", fit);
  // The last event of a bounce can go missing: look again while somebody types, and when a finger leaves
  let timer = 0;
  document.addEventListener("focusin", () => {
    clearInterval(timer);
    timer = setInterval(() => { fit(); if (!document.activeElement?.matches("input, textarea")) clearInterval(timer); }, 300);
  });
  document.addEventListener("touchend", () => setTimeout(fit, 350), { passive: true });
  fit();
}

// Notes grow with their text (.grow in style.css), so they can always be read whole. In a note of an exercise the return
// key finishes, as on the other fields of a set.
document.addEventListener("input", (ev) => { const g = ev.target.closest?.(".grow"); if (g) g.dataset.v = ev.target.value; });
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.isComposing && ev.target.matches?.(".ex-note")) { ev.preventDefault(); ev.target.blur(); }
});

// Dragging a sheet puts the keyboard away, as in iPhone apps: what is below it comes into view. A drag that has nothing to
// scroll is stopped, or iOS moves the whole page behind the sheet instead.
{
  const sh = $("#sheet");
  let x = 0, y = 0;
  sh.addEventListener("touchstart", (ev) => { x = ev.touches[0].clientX; y = ev.touches[0].clientY; }, { passive: true });
  sh.addEventListener("touchmove", (ev) => {
    const dx = ev.touches[0].clientX - x, dy = ev.touches[0].clientY - y, on = document.activeElement;
    if (ev.touches.length > 1 || Math.abs(dy) <= Math.abs(dx)) return;   // pinching, or a row of chips
    if (Math.abs(dy) > 10 && on !== ev.target && on?.matches("input, textarea")) on.blur();
    const body = $(".sheet-body", sh);
    const room = body?.contains(ev.target) && (dy > 0 ? body.scrollTop > 0 : body.scrollTop + body.clientHeight < body.scrollHeight - 1);
    if (!room && ev.cancelable) ev.preventDefault();
  }, { passive: false });
}

// The scrolling element (see #page in style.css). iOS may leave the document itself a few pixels off after the keyboard
// or another app: put it back.
const scroller = $("#page");
const settle = () => { if (!document.hidden && !document.activeElement?.matches("input, textarea, select")) window.scrollTo(0, 0); };
document.addEventListener("visibilitychange", settle);
window.addEventListener("pageshow", settle);
document.addEventListener("focusout", () => setTimeout(settle, 300));
