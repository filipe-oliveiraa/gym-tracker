"use strict";
// Gym Tracker frontend, part 2 of 4: Home, Train (workouts, routines, cardio), Progress and Me.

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

// The week: a checklist of the active plan's routines. Done ones are ticked (any order), the next is the first
// not done yet, Monday starts clean. GET /api/week does the counting.
const weekDots = (wk) => wk.routines.map((r) => `<span class="wk-dot ${r.done_day ? "on" : ""}" aria-hidden="true"></span>`).join("");
function weekChecklist(wk, startable = true) {
  return `<div class="list">${wk.routines.map((r) => `<div class="routine-row wk-row${r.id === wk.next_id ? " next" : ""}">
      <span class="wk-tick ${r.done_day ? "on" : ""}" aria-hidden="true">${r.done_day ? "✓" : ""}</span>
      <span style="flex:1;min-width:0"><span class="item-title">${esc(r.name)}</span>
        <span class="small muted">${r.done_day ? `done ${dayLabel(r.done_day).toLowerCase()}` : `${r.exercises} exercise${r.exercises === 1 ? "" : "s"}`}</span></span>
      ${startable && !r.done_day ? `<button class="btn btn-sm${r.id === wk.next_id ? " btn-primary" : ""}" data-routine="${r.id}" aria-label="Start ${esc(r.name)}">Start</button>` : ""}
    </div>`).join("")}</div>`;
}
const planSwitch = (wk) => (wk.plans.length > 1 ? `<div class="seg seg-sm" role="radiogroup" aria-label="Plan you are following" style="margin-bottom:10px">${wk.plans.map((p) =>
  `<button data-plan="${esc(p)}" role="radio" aria-checked="${p === wk.plan}" class="${p === wk.plan ? "on" : ""}">${esc(p)}</button>`).join("")}</div>` : "");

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
  const [active, routines, sum, food, done, cardio, weight, wk] = await Promise.all([
    api(`workouts/active?user=${U()}`), api(`routines?user=${U()}`), api(`summary?user=${U()}`),
    api(`nutrition/day?user=${U()}&day=${isoDay(new Date())}`).catch(() => null), api(`workouts?user=${U()}&limit=20`),
    api(`cardio?user=${U()}`).catch(() => null), api(`body/weight?user=${U()}&days=14`).catch(() => null),
    api(`week?user=${U()}`),
  ]);
  const next = routines.find((r) => r.id === wk.next_id);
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
      : wk.total && !next ? `${today.length ? "" : ""}<a class="item spread" href="#/train"><div><div class="item-title">Week done ✓</div>
        <div class="item-sub">All ${wk.total} workouts${wk.plan ? ` of ${esc(wk.plan)}` : ""} this week. Something extra? Train has them all.</div></div><span class="muted">›</span></a>`
      : today.length ? `<a class="item" href="#/workout/${today[0].id}"><div class="item-title">Done today: ${esc(today[0].name)}</div>
        <div class="item-sub">${today[0].sets} set${today[0].sets === 1 ? "" : "s"}, ${kg(today[0].volume)} lifted</div></a>`
      : `<a class="btn btn-primary btn-block btn-big" href="#/train">Go to Train</a>`}
    ${wk.total && !active ? `<a class="item spread" href="#/train" style="margin-top:10px"><span>Workouts this week${wk.plan && wk.plans.length > 1 ? ` (${esc(wk.plan)})` : ""}</span>
      <span class="wk-dots">${weekDots(wk)} <span class="${wk.done >= wk.total ? "ok-text" : "muted"}">${wk.done} of ${wk.total}</span></span></a>
      ${wk.streak ? `<p class="small muted" style="margin:2px 0 0">${wk.streak} complete week${wk.streak === 1 ? "" : "s"} in a row</p>` : ""}` : ""}
    ${cardio && cardio.goal_per_week ? `<a class="item spread" href="#/train" style="margin-top:4px"><span>Cardio this week</span>
      <span class="${cardio.this_week >= cardio.goal_per_week ? "ok-text" : "muted"}">${cardio.this_week} of ${cardio.goal_per_week}${cardio.this_week >= cardio.goal_per_week ? " ✓" : ""}</span></a>` : ""}
    ${weight ? `<div class="item spread" style="margin-top:4px"><a href="#/weight" style="flex:1;min-height:var(--tap);display:flex;flex-direction:column;justify-content:center;color:inherit">
        <span>Weight ${weight.latest ? `<b>${kgText(weight.latest.trend)}</b>` : ""}</span>
        <span class="small muted">${weight.latest ? `${weight.change_7d == null ? "trend" : `${signed(weight.change_7d, 1)} kg this week`}${weight.logged_today ? ", logged today" : ""}` : "Weigh in in the morning to track the trend"}</span></a>
      ${weight.logged_today ? `<span class="ok-text" aria-label="Logged today">✓</span>` : `<button class="btn btn-sm" data-weigh>Log weight</button>`}</div>` : ""}
    ${food ? `<h2 class="spread"><span>Food today</span><a class="btn-link small" href="#/food">Open</a></h2>
      <a href="#/food" class="home-macros" aria-label="Food today">${macroMini(food.totals, food.goals || {})}</a>` : ""}
    <h2>Consistency</h2>
    <div class="figures"><div class="figure"><b>${sum.week}</b><span class="small muted">workouts in the last 7 days</span></div>
      <div class="figure"><b>${sum.total}</b><span class="small muted">workouts logged</span></div></div>
    <div class="bars" aria-label="Workouts per week, last 12 weeks">${sum.weeks.map((w, i) =>
      `<div class="${i === sum.weeks.length - 1 ? "now" : ""}" style="height:${(w / max) * 100}%" title="${w} workouts"></div>`).join("")}</div>
    <div class="axis" style="margin-top:6px"><span>12 weeks ago</span><span>This week</span></div>
    ${sum.recent_prs.length ? `<h2>New records, last 30 days</h2><div class="list">` + sum.recent_prs.slice(0, 5).map((p) => `
      <a class="item spread" href="#/exercise/${p.exercise_id}"><div><div class="item-title">${esc(p.name)}</div>
        <div class="item-sub">${p.kind === "reps" ? `${p.reps} reps` : `${num(p.weight)} kg × ${p.reps}`}, ${ago(p.started_at)}</div></div>
        <span class="chip record">${p.kind === "reps" ? `${p.value} reps` : kg(p.e1rm)}</span></a>`).join("") + `</div>` : ""}`;
  view.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (b?.dataset.routine) startWorkout(b, b.dataset.routine);
    if (b?.hasAttribute("data-weigh") && await weightSheet(weight?.latest?.kg)) route();
  };
}

// Train: start a routine, see what was done on any day (‹ ›), manage routines
async function viewTrain(dayArg) {
  const day = dayArg && /^\d{4}-\d{2}-\d{2}$/.test(dayArg) ? dayArg : isoDay(new Date());
  const isToday = day === isoDay(new Date());
  const [active, routines, done, cardio, wk] = await Promise.all([
    api(`workouts/active?user=${U()}`), api(`routines?user=${U()}`), api(`workouts?user=${U()}&limit=400`),
    api(`cardio?user=${U()}&days=1&until=${day}`), api(`week?user=${U()}`),
  ]);
  const inPlan = new Set(wk.routines.map((r) => r.id));
  const others = routines.filter((r) => !inPlan.has(r.id));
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
      ${routines.length ? `${isToday ? `${planSwitch(wk)}<div class="spread" style="margin-bottom:6px"><span class="small muted">This week${wk.plan ? `, ${esc(wk.plan)}` : ""}</span>
          <span class="small ${wk.done >= wk.total ? "ok-text" : "muted"}">${wk.done} of ${wk.total} done${wk.done >= wk.total && wk.total ? " ✓" : ""}</span></div>
        ${weekChecklist(wk)}` : `<div class="list">${routines.map((r) => `<div class="routine-row"><span class="item-title" style="flex:1">${esc(r.name)}</span>
          <button class="btn btn-sm" data-routine="${r.id}" aria-label="Add ${esc(r.name)} on this day">Add</button></div>`).join("")}</div>`}
        ${isToday && others.length ? `<details class="fold" style="margin-top:10px"><summary class="small muted">Other routines (${others.length})</summary>
          <div class="list">${others.map((r) => `<div class="routine-row"><span style="flex:1;min-width:0"><span class="item-title">${esc(r.name)}</span>
            <span class="small muted">${r.items.length} exercise${r.items.length === 1 ? "" : "s"}</span></span>
            <button class="btn btn-sm" data-routine="${r.id}" aria-label="Start ${esc(r.name)}">Start</button></div>`).join("")}</div></details>` : ""}`
        : `<p class="muted">Save your usual sessions (Push, Pull, Legs) as routines: every set then opens with last time's weights.</p>`}
      <button class="btn btn-block" data-start style="margin-top:12px">${isToday ? "Start empty workout" : "Empty workout on this day"}</button>` : ""}
    ${!isToday ? `<a class="btn-link" href="#/train" style="display:inline-block;margin-top:18px">Back to today</a>` : ""}
    <h2 class="spread"><span>Cardio</span><span class="small muted">${cardio.this_week} of ${cardio.goal_per_week} this week${cardio.this_week >= cardio.goal_per_week && cardio.goal_per_week ? " ✓" : ""}</span></h2>
    <p class="small muted" style="margin-top:-6px">Plan: ${esc(planText(cardio.plan))}. <a class="btn-link" href="#/routines">Edit</a></p>
    ${cardioDay.length ? `<div class="list">${cardioDay.map((c) => `<div class="item spread"><div><div class="item-title">${esc(c.kind)}, ${c.minutes} min</div>
        <div class="item-sub">${c.avg_bpm ? `${c.avg_bpm} bpm average` : "No heart rate"}${c.notes ? `, ${esc(c.notes)}` : ""}</div></div>
        <button class="btn-link" style="flex:none" data-cdel="${c.id}" aria-label="Remove ${esc(c.kind)} ${c.minutes} min">Remove</button></div>`).join("")}</div>` : ""}
    <button class="btn btn-block" data-cardio style="margin-top:10px">Log cardio${isToday ? "" : " on this day"}</button>
    <div class="row" style="margin-top:22px;gap:24px"><a class="btn-link" href="#/routines">Edit routines</a><a class="btn-link" href="#/routine/new">New routine</a></div>`;
  view.onclick = (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.hasAttribute("data-start") || b.dataset.routine) startWorkout(b, b.dataset.routine, isToday ? null : day);
    if (b.dataset.plan && b.dataset.plan !== wk.plan) api("week/plan", { method: "PUT", body: { user: S.user, plan: b.dataset.plan } }).then(() => route()).catch(fail);
    if (b.hasAttribute("data-cardio")) cardioSheet(day, cardio.plan).then((ok) => ok && route());
    if (b.dataset.cdel) api(`cardio/${b.dataset.cdel}`, { method: "DELETE" }).then(() => { toast("Removed"); route(); }).catch(fail);
  };
}

// Log a cardio session: type, minutes (35 by default), optional average heart rate
const CARDIO_KINDS = ["Treadmill", "Bike", "Elliptical", "Stairs", "Outdoor", "Other"];
const zoneText = (p) => (p.bpm_min && p.bpm_max ? `${p.bpm_min} to ${p.bpm_max} bpm` : p.bpm_min ? `${p.bpm_min}+ bpm` : p.bpm_max ? `up to ${p.bpm_max} bpm` : "");
const planText = (p) => [`${p.per_week} × ${p.minutes} min`, p.kind.toLowerCase(), zoneText(p)].filter(Boolean).join(", ");

function cardioSheet(day, plan) {
  return new Promise((resolve) => {
    const KINDS = CARDIO_KINDS;
    let kind = plan.kind, minutes = plan.minutes;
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
        <label class="field" style="margin-top:10px">Average heart rate, bpm (optional)${zoneText(plan) ? `, plan ${zoneText(plan)}` : ""}<input id="cb" inputmode="numeric" pattern="[0-9]*" placeholder="e.g. 135"></label>
        <button class="btn btn-primary btn-block btn-big" data-save style="margin-top:14px">Save cardio</button>
        <p class="small muted" style="margin-top:12px">Plan: ${esc(planText(plan))}. <a class="btn-link" href="#/routines">Change it in Routines</a></p>`;
    };
    render();
    body.onclick = async (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      if (b.hasAttribute("data-x")) return done(false);
      if (b.dataset.k) { kind = b.dataset.k; minutes = parseNum($("#cm", body).value) || minutes; const bpm = $("#cb", body).value; render(); $("#cb", body).value = bpm; return; }
      if (b.dataset.m) { minutes = Math.max(1, (parseNum($("#cm", body).value) || 0) + Number(b.dataset.m)); $("#cm", body).value = minutes; return; }
      if (b.hasAttribute("data-save")) {
        minutes = Math.round(parseNum($("#cm", body).value));
        const bpm = Math.round(parseNum($("#cb", body).value)) || null;
        if (!(minutes > 0)) return toast("Add the minutes");
        b.disabled = true;
        try {
          await api("cardio", { method: "POST", body: { user: S.user, day, kind, minutes, avg_bpm: bpm } });
          toast("Cardio saved"); done(true);
        } catch (e) { b.disabled = false; fail(e); }
      }
    };
  });
}

// Progress: History and Exercises under one tab
// Sub-pages of Progress go back to the overview
function progressBack(title) {
  return `<a href="#/progress" class="btn-link" style="display:inline-flex">‹ Progress</a><h1 style="margin-top:4px">${title}</h1>`;
}

// Progress: answers "am I getting stronger, and where not?" in one screen. Only what is worth acting on.
async function viewProgress() {
  const [st, m] = await Promise.all([api(`progress/strength?user=${U()}`), api(`progress/muscles?user=${U()}`)]);
  const [lo, hi] = m.range;
  const low = m.muscles.filter((x) => x.sets < lo).map((x) => x.muscle);
  const inRange = m.muscles.filter((x) => x.sets >= lo && x.sets <= hi).length;
  const row = (x, arrow, cls, sub) => `<a class="item spread" href="#/exercise/${x.exercise_id}">
      <div><div><span class="${cls}" aria-hidden="true">${arrow}</span> ${esc(x.name)}</div><div class="item-sub">${sub}</div></div><span class="muted">›</span></a>`;
  view.innerHTML = `<h1>Progress</h1>
    <h2>Strength</h2>
    ${st.up.length || st.stalled.length ? `<div class="list">
      ${st.up.map((x) => row(x, "↑", "ok-text", `${esc(x.best)}, ${esc(x.note)}`)).join("")}
      ${st.stalled.map((x) => row(x, "→", "muted", esc(x.note))).join("")}</div>
      ${st.stalled.length ? `<p class="small muted" style="margin-top:8px">Stalled: try one more rep at the same weight next time, or ask your coach about a change.</p>` : ""}`
      : `<p class="muted">${st.exercises.length ? "Holding steady: no new bests and nothing stalled." : "Trends show up after an exercise is in two workouts."}</p>`}
    <h2>This week</h2>
    <a class="item spread" href="#/progress/muscles"><div><div>${m.muscles.length ? `${inRange} of ${m.muscles.length} muscles in the ${lo} to ${hi} sets range` : "No sets yet this week"}</div>
      ${low.length ? `<div class="item-sub">Below: ${esc(low.slice(0, 4).join(", "))}${low.length > 4 ? "…" : ""}</div>` : ""}</div><span class="muted">›</span></a>
    <div class="list" style="margin-top:18px">
      <a class="item spread" href="#/progress/exercises"><div><div class="item-title">Exercises</div><div class="item-sub">Records and charts per exercise</div></div><span class="muted">›</span></a>
      <a class="item spread" href="#/progress/history"><div><div class="item-title">History</div><div class="item-sub">Past workouts, to look back or fix one</div></div><span class="muted">›</span></a>
    </div>`;
}

// Working sets per muscle in a week (Monday to Sunday) against the usual 10 to 20 range
async function viewMuscles(weekArg) {
  const m = await api(`progress/muscles?user=${U()}${weekArg ? `&week=${weekArg}` : ""}`);
  const [lo, hi] = m.range;
  const thisWeek = m.to >= isoDay(new Date());
  const top = Math.max(hi + 4, ...m.muscles.map((x) => x.sets));
  const state = (n) => (n < lo ? "low" : n > hi ? "high" : "ok");
  view.innerHTML = `${progressBack("Sets per muscle")}
    <div class="spread"><a class="icon-btn btn" href="#/progress/muscles/${shiftDay(m.from, -7)}" aria-label="Previous week">‹</a>
      <span class="small">${thisWeek ? "This week" : `${fmtDate(m.from + "T12:00:00")} to ${fmtDate(m.to + "T12:00:00")}`}</span>
      ${thisWeek ? `<span class="icon-btn btn" aria-hidden="true" style="opacity:.3">›</span>` : `<a class="icon-btn btn" href="#/progress/muscles/${shiftDay(m.from, 7)}" aria-label="Next week">›</a>`}</div>
    <p class="small muted">Working sets per muscle (warm-ups and drop sets not counted). About ${lo} to ${hi} hard sets a week is the usual range for growth; the shaded band shows it.</p>
    ${m.muscles.length ? `<div class="list">${m.muscles.map((x) => `<details class="item mus">
        <summary><div class="spread"><span class="item-title">${esc(x.muscle)}</span>
          <span class="mus-n ${state(x.sets)}">${x.sets} set${x.sets === 1 ? "" : "s"}${state(x.sets) === "low" ? ", low" : state(x.sets) === "high" ? ", high" : ""}</span></div>
          <div class="mus-bar"><div class="band" style="left:${(lo / top) * 100}%;width:${((hi - lo) / top) * 100}%"></div>
            <div class="fill ${state(x.sets)}" style="width:${(x.sets / top) * 100}%"></div></div></summary>
        <div class="item-sub" style="margin-top:6px">${x.exercises.map((e) => `${esc(e.name)} ${e.sets}`).join(", ")}</div></details>`).join("")}</div>
      <p class="small muted" style="margin-top:10px">${m.total_sets} working sets in total. Each exercise counts for its main muscle only.</p>`
      : `<p class="muted" style="margin-top:14px">No sets logged ${thisWeek ? "this week yet" : "that week"}.</p>`}`;
}

// Me: who is using the app, goals, data, settings
function viewMe() {
  view.innerHTML = `
    <div class="spread"><h1>${esc(S.user)}</h1><button class="btn-link" data-switch>Switch person</button></div>
    ${secureHint()}
    <div class="list" style="margin-top:10px">
      <a class="item" href="#/weight"><div class="item-title">Weight</div><div class="item-sub">Trend, goal and maintenance calories</div></a>
      <a class="item" href="#/food/goals"><div class="item-title">Daily food goals</div><div class="item-sub">Calories, protein, carbs and fat</div></a>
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
  const nextOf = (e) => e.sets.find((x) => !x.done);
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
  const hiddenUp = new Set();
  const pendingUp = (e) => (hiddenUp.has(e.exercise_id) ? [] : e.progress || []).filter((p) => { const s = e.sets.find((x) => x.id === p.set_id); return s && !s.done && s.weight === p.from; });
  const upHint = (e) => {
    const up = pendingUp(e);
    if (!up.length) return "";
    const nums = up.map((p) => e.sets.filter((x) => x.kind === "normal" && x.position <= p.position).length);
    return `<div class="up-hint"><div><b>↑ Go up${up.length === e.sets.filter((x) => x.kind === "normal").length ? "" : ` on set${nums.length > 1 ? "s" : ""} ${nums.join(", ")}`}</b>
      <div class="small">Last time you hit ${e.rep_max} reps at the planned RIR. ${load(up[0].from)} to ${load(up[0].to)} kg, aim for ${e.rep_min}+ reps.</div></div>
      <div class="up-actions"><button class="btn btn-sm btn-primary" data-goup="${e.exercise_id}">Apply</button>
        <button class="btn-link" data-noup="${e.exercise_id}">Not now</button></div></div>`;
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
          ${!e.previous.length ? `<div class="ex-last">First time logging this one</div>` : e.unilateral ? `<div class="ex-last">Last time ${setsText(e.previous)}</div>` : ""}
          ${e.last_note && !e.note ? `<div class="ex-last">Last note: ${esc(e.last_note)}</div>` : ""}
          <table class="sets${e.unilateral ? " uni" : ""}"><thead><tr><th>Set</th>${e.unilateral ? "" : "<th>Last</th>"}<th>kg</th>${e.unilateral ? "<th>Left</th><th>Right</th>" : `<th>${e.unit === "seconds" ? "Sec" : "Reps"}</th>`}<th>RIR</th><th><span class="sr">Done</span></th></tr></thead><tbody>
          ${e.sets.map((s, i) => { const label = s.kind === "warmup" ? "W" : s.kind === "drop" ? "↓" : String(++n); return `<tr class="${s.done ? "done" : ""}${s.kind === "warmup" ? " warm" : ""}${s.kind === "drop" ? " drop" : ""}" data-set="${s.id}">
            <td class="n">${s.kind === "drop" ? `<span class="setno" aria-label="Drop set">↳<small>drop</small></span>` : `<button class="setno" data-kind aria-label="Set ${label}: tap to mark as warm-up or working set">${label}</button>`}</td>
            ${e.unilateral ? "" : `<td class="prev">${e.previous[i] ? `<button data-copy="${i}" aria-label="Use last time">${load(e.previous[i].weight)}×${repsText(e.previous[i])}</button>` : "–"}</td>`}
            <td class="in"><input type="text" inputmode="decimal" data-f="weight" value="${s.weight ? num(s.weight) : ""}" placeholder="0" aria-label="Weight, set ${i + 1}"></td>
            <td class="in"><input type="text" inputmode="numeric" pattern="[0-9]*" data-f="reps" value="${s.reps || ""}" placeholder="0" aria-label="${e.unilateral ? "Left reps" : e.unit === "seconds" ? "Seconds" : "Reps"}, set ${i + 1}"></td>
            ${e.unilateral ? `<td class="in"><input type="text" inputmode="numeric" pattern="[0-9]*" data-f="reps_r" value="${s.reps_r || ""}" placeholder="0" aria-label="Right reps, set ${i + 1}"></td>` : ""}
            <td class="rir"><button data-rir aria-label="Reps in reserve, set ${i + 1}" class="${s.rir != null ? "set" : ""}">${s.rir != null ? s.rir : s.target_rir != null ? s.target_rir : "–"}</button></td>
            <td><button class="plate" data-done aria-label="Set ${i + 1} done" aria-pressed="${!!s.done}">✓</button></td></tr>`; }).join("")}
          </tbody></table>
          <div class="grow" data-v="${esc(e.note || "")}"><textarea class="ex-note" data-note="${e.exercise_id}" rows="1" enterkeyhint="done" placeholder="Add a note: seat, grip, how it felt" maxlength="500" aria-label="Note for ${esc(e.name)}">${esc(e.note || "")}</textarea></div>
          ${e.unit === "seconds" && live && nextOf(e) ? `<button class="btn btn-block" data-hold="${e.exercise_id}" style="margin-top:6px">⏱ Start ${nextOf(e).reps || 30} s hold</button>` : ""}
          <div class="ex-foot"><button class="btn-link" data-addset="${e.exercise_id}">Add set</button>
            ${e.sets.some((x) => x.done && x.kind !== "warmup") ? `<button class="btn-link" data-drop="${e.exercise_id}">Drop set</button>` : ""}
            </div>
        </section>`; }).join("")}
      <button class="btn btn-block btn-big" data-addex style="margin-top:18px">Add exercise</button>
      <label class="field" style="margin-top:24px">Notes<div class="grow" data-v="${esc(w.notes)}"><textarea id="wnotes" rows="3" placeholder="How it felt, machine settings, pain to watch...">${esc(w.notes)}</textarea></div></label>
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
    S.wDone = live ? w.exercises.reduce((t, e) => t + e.sets.filter((x) => x.done).length, 0) : null;
    view.querySelectorAll("tr.next").forEach((r) => r.classList.remove("next"));
    const n = live && nextSet();
    if (n) view.querySelector(`tr[data-set="${n.s.id}"]`)?.classList.add("next");
    return n;
  };
  const nextLabel = (n, cur = null) => (n ? `Next: ${n.e === cur ? "" : `${n.e.name}, `}${n.s.kind === "warmup" ? "warm-up" : n.s.kind === "drop" ? "drop set" : `set ${n.e.sets.slice(0, n.i + 1).filter((x) => x.kind === "normal").length}`}, ${n.e.unit === "seconds" ? `${n.s.reps} s` : `${load(n.s.weight)} × ${repsText(n.s)}`}${n.s.target_rir != null ? `, RIR ${n.s.target_rir}` : ""}` : "All sets done: add an exercise or finish");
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
          else Rest.start(Rest.forEx(e.exercise_id, e.rest_s), e.exercise_id, nextLabel(n, e));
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
      if (b.dataset.noup) { hiddenUp.add(Number(b.dataset.noup)); return render(); }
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
            ${live && e.sets.some((x) => !x.done) ? `<button class="pick" data-a="swap"><b>Swap exercise</b><div class="item-sub">Machine taken? Do another one in its place</div></button>` : ""}
            ${nextEx ? `<button class="pick" data-a="ss">${paired ? "Unlink superset" : `Superset with ${esc(nextEx.name)}`}<div class="item-sub">${paired ? "Back to normal sets and rests" : "One set of each, then rest"}</div></button>` : ""}
            ${e.sets.length > 1 ? `<button class="pick" data-a="rmset">Remove last set</button>` : ""}
            <button class="pick" data-a="history">History and records</button>
            <button class="pick" data-a="rmex" style="color:var(--red-text)">Remove from this workout</button>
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
            if (bb.dataset.a === "swap") {
              const nx = await pickExercise(w.exercises.map((x) => x.exercise_id), { title: `Swap ${e.name}`, muscle: e.muscle });
              if (!nx) return;
              w = await api(`workouts/${id}/exercises/${e.exercise_id}/replace`, { method: "POST", body: { exercise_id: nx.id } });
              toast(`Now ${nx.name}`);
              return render();
            }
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
      if (b.dataset.hold) {
        // Holds (plank): count the set's seconds down on the timer bar; tick the set when it ends
        const e = w.exercises.find((x) => x.exercise_id == b.dataset.hold);
        const s = nextOf(e);
        const v = Math.round(parseNum(view.querySelector(`tr[data-set="${s.id}"] [data-f="reps"]`)?.value || "")) || s.reps || 30;
        Rest.start(v, null, `Hold: ${e.name}`);
        return;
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
        location.hash = live ? "#/train" : "#/progress/history";
      }
    } catch (e) { fail(e); }
  };
}

async function viewHistory() {
  const list = await api(`workouts?user=${U()}&limit=200`);
  view.innerHTML = progressBack("History") + (list.length ? `<div class="list">` + list.map((w) => `
    <a class="item" href="#/workout/${w.id}">
      <div class="spread"><span class="item-title">${esc(w.name)}${w.source === "import" ? ` <span class="chip">Imported</span>` : ""}</span><span class="small muted">${fmtDate(w.started_at)}</span></div>
      <div class="item-sub">${dur(mins(w.started_at, w.ended_at))}, ${w.sets} set${w.sets === 1 ? "" : "s"}, ${kg(w.volume)} lifted</div>
      <div class="small" style="margin-top:4px">${esc(w.exercise_names.join(", "))}</div></a>`).join("") + `</div>`
    : `<p class="muted">Finished workouts show up here.</p><a class="btn btn-primary" href="#/train">Start a workout</a>`);
}

async function viewExercises() {
  const [all, st] = await Promise.all([exercises(true), api(`progress/strength?user=${U()}`).catch(() => ({ exercises: [] }))]);
  const trend = Object.fromEntries(st.exercises.map((x) => [x.exercise_id, x]));
  view.innerHTML = `${progressBack("Exercises")}<input id="q" type="search" placeholder="Search by name or muscle" style="margin-bottom:8px"><div id="list" class="list"></div>`;
  const render = () => {
    const qv = $("#q").value.toLowerCase();
    const hits = all.filter((e) => !qv || e.name.toLowerCase().includes(qv) || e.muscle.toLowerCase().includes(qv));
    hits.sort((a, b) => (b.last_used || "").localeCompare(a.last_used || "") || a.name.localeCompare(b.name));
    $("#list").innerHTML = hits.map((e) => `<a class="item spread" href="#/exercise/${e.id}">
      <div><div>${trend[e.id] && trend[e.id].status !== "steady" ? `<span class="${trend[e.id].status === "up" ? "ok-text" : "muted"}" aria-label="${trend[e.id].status === "up" ? "Going up" : "Stalled"}">${trend[e.id].status === "up" ? "↑" : "→"}</span> ` : ""}${esc(e.name)}</div>
        <div class="item-sub">${trend[e.id] ? `${esc(trend[e.id].best)}, ` : ""}${esc(e.muscle)}, ${esc(e.equipment.toLowerCase())}</div></div>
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
      <div class="seg" role="radiogroup" aria-label="What a set counts" style="margin-top:8px">
        <button data-unit="reps" class="${st.exercise.unit !== "seconds" ? "on" : ""}">Reps</button>
        <button data-unit="seconds" class="${st.exercise.unit === "seconds" ? "on" : ""}">Seconds (holds)</button></div>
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
    if (b.dataset.wm || b.dataset.uni || b.dataset.unit) {
      const body = b.dataset.wm ? { weight_mode: b.dataset.wm } : b.dataset.unit ? { unit: b.dataset.unit } : { unilateral: b.dataset.uni === "1" };
      api(`exercises/${id}`, { method: "PATCH", body }).then((ex) => { st.exercise = ex; S.exercises = null; render(); toast("Saved"); }).catch(fail);
    }
  };
}

// Routines manager: the "back office" of Train. Order here is the order of the week's checklist.
// The cardio part of the plan: sessions a week, minutes, type, heart-rate zone
function cardioPlanSheet(plan) {
  return new Promise((resolve) => {
    let p = { ...plan };
    const sh = openSheet("");
    const body = sh.querySelector(".sheet-body");
    const done = (v) => { closeSheet(); resolve(v); };
    sh.onclick = (ev) => { if (ev.target === sh) done(null); };
    const keep = () => { p.minutes = Math.round(parseNum($("#pm", body).value)) || p.minutes; p.bpm_min = Math.round(parseNum($("#pl", body).value)) || null; p.bpm_max = Math.round(parseNum($("#ph", body).value)) || null; };
    const render = () => {
      body.innerHTML = `<div class="spread"><h1 style="margin:0">Cardio plan</h1><button class="btn-link" data-x>Close</button></div>
        <p class="small muted" style="margin:10px 0 4px">Sessions a week</p>
        <div class="chips-row">${[0, 1, 2, 3, 4, 5, 6].map((n) => `<button class="btn btn-sm ${n === p.per_week ? "btn-primary" : ""}" data-n="${n}" aria-label="${n} a week">${n}</button>`).join("")}</div>
        <div class="stepper" style="margin-top:10px"><button class="btn" data-m="-5" aria-label="5 minutes less">−</button>
          <label class="field" style="flex:1">Minutes each<input id="pm" inputmode="numeric" pattern="[0-9]*" value="${p.minutes}"></label>
          <button class="btn" data-m="5" aria-label="5 minutes more">+</button></div>
        <p class="small muted" style="margin:10px 0 4px">Usually on</p>
        <div class="chips-row">${CARDIO_KINDS.map((k) => `<button class="btn btn-sm ${k === p.kind ? "btn-primary" : ""}" data-k="${k}">${k}</button>`).join("")}</div>
        <div class="row" style="margin-top:10px">
          <label class="field" style="flex:1">Heart rate from<input id="pl" inputmode="numeric" pattern="[0-9]*" placeholder="e.g. 120" value="${p.bpm_min || ""}"></label>
          <label class="field" style="flex:1">to, bpm<input id="ph" inputmode="numeric" pattern="[0-9]*" placeholder="e.g. 150" value="${p.bpm_max || ""}"></label></div>
        <button class="btn btn-primary btn-block btn-big" data-save style="margin-top:14px">Save plan</button>`;
    };
    render();
    body.onclick = async (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      if (b.hasAttribute("data-x")) return done(null);
      if (b.dataset.n) { keep(); p.per_week = Number(b.dataset.n); return render(); }
      if (b.dataset.k) { keep(); p.kind = b.dataset.k; return render(); }
      if (b.dataset.m) { keep(); p.minutes = Math.max(5, p.minutes + Number(b.dataset.m)); $("#pm", body).value = p.minutes; return; }
      if (b.hasAttribute("data-save")) {
        keep(); b.disabled = true;
        try { const saved = await api("cardio/plan", { method: "PUT", body: { user: S.user, ...p } }); toast("Cardio plan saved"); done(saved); }
        catch (e) { b.disabled = false; fail(e); }
      }
    };
  });
}

async function viewRoutines() {
  let list = await api(`routines?user=${U()}`);
  const render = () => {
    view.innerHTML = `<a href="#/train" class="btn-link" style="display:inline-flex">‹ Train</a>
      <div class="spread"><h1>Routines</h1><a class="btn btn-sm btn-primary" href="#/routine/new">New routine</a></div>
      ${list.length ? `<p class="small muted" style="margin-top:-6px">This order is the order of the week's checklist in Train. Give routines a plan (in each routine) to follow one plan at a time.</p>
        <div class="list">${list.map((r, i) => `<div class="routine-row" style="align-items:center">
          <a href="#/routine/${r.id}" style="flex:1;min-width:0;min-height:var(--tap);display:flex;align-items:center;gap:8px">
            <span class="item-title">${esc(r.name)}</span><span class="small muted">${r.plan ? `${esc(r.plan)}, ` : ""}${r.items.length} exercise${r.items.length === 1 ? "" : "s"}</span><span class="muted" style="margin-left:auto">›</span></a>
          <button class="icon-btn" data-up="${i}" aria-label="Move ${esc(r.name)} up" ${i ? "" : "disabled"}>↑</button>
          <button class="icon-btn" data-down="${i}" aria-label="Move ${esc(r.name)} down" ${i < list.length - 1 ? "" : "disabled"}>↓</button></div>`).join("")}</div>`
      : `<p class="muted">A routine is a saved session (Push, Pull, Legs). Start it from Train and every set opens with last time's weights.</p>`}
      <h2>Cardio</h2>
      <div class="item spread"><div><div class="item-title">${plan.per_week ? esc(planText(plan)) : "No cardio planned"}</div>
        <div class="item-sub">${plan.per_week ? "Log sessions from Train; Home shows the week" : "Set how many sessions a week you aim for"}</div></div>
        <button class="btn btn-sm" data-cplan>Edit</button></div>`;
  };
  let plan = (await api(`cardio?user=${U()}`)).plan;
  render();
  view.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (b?.hasAttribute("data-cplan")) { const p = await cardioPlanSheet(plan); if (p) { plan = p; render(); } return; }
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
  let r = { name: "", plan: "", items: [] };
  const open = new Set();  // exercises expanded for editing; the rest stay one line
  const all = await api(`routines?user=${U()}`);
  if (id !== "new") r = all.find((x) => x.id == id) || r;
  const plans = [...new Set(all.map((x) => x.plan).filter(Boolean))];
  const render = () => {
    view.innerHTML = `
      <a href="#/routines" class="btn-link" style="display:inline-flex">‹ Routines</a>
      <h1>${id === "new" ? "New routine" : "Edit routine"}</h1>
      <label class="field">Name<input id="rname" placeholder="Push, Pull, Legs, Upper..." value="${esc(r.name)}"></label>
      <label class="field" style="margin-top:8px">Plan (optional)<input id="rplan" list="rplans" placeholder="e.g. Gym, Home" value="${esc(r.plan || "")}" maxlength="40"></label>
      <datalist id="rplans">${plans.map((p) => `<option value="${esc(p)}">`).join("")}</datalist>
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
    if (ev.target.id === "rplan") r.plan = ev.target.value;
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
        await api(id === "new" ? "routines" : `routines/${id}`, { method: id === "new" ? "POST" : "PUT", body: { user: S.user, name: r.name, plan: (r.plan || "").trim(), items } });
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
