"use strict";
// Gym Tracker frontend, part 3 of 4: Food (log, search, scanner, favourites, recipes, week).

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
const sourceBadge = (f) => `<span class="chip">${{ off: "Open Food Facts", generic: "Generic", insa: "INSA table", recipe: "Recipe" }[f.source] || "Your food"}</span>`;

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

    let favs = { categories: [], foods: [] }, usual = [], meals = [], cat = "", tab = "all", searching = false;
    // Saved meals: one row each, "+ Add" logs every food at once
    const mealRow = (m) => `<div class="food-row"><button class="pick" data-meal="${m.id}">
        <div>${esc(m.name)}${m.shared && m.created_by !== S.user ? ` <span class="muted">from ${esc(m.created_by)}</span>` : ""}</div>
        <div class="item-sub">${m.items.length} food${m.items.length === 1 ? "" : "s"}, ${r0(m.totals.kcal)} kcal, <span class="mp">P</span> ${r0(m.totals.protein)}</div></button>
        <button class="btn btn-sm quick-add" data-mlog="${m.id}" aria-label="Add ${esc(m.name)}">+ Add</button></div>`;
    const norm_ = (x) => x.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    const onlineDone = new Set();
    const TABS = [["all", "All"], ["fav", "Favourites"], ["recipe", "Recipes"], ["mine", "My foods"]];
    const inTab = (f) => tab === "all" || (tab === "fav" && f.favorite) || (tab === "recipe" && f.source === "recipe")
      || (tab === "mine" && (f.times > 0 || f.source === "custom" || f.source === "recipe"));
    // A catalogue product has no id until it is used: then the Pi copies it to our foods (own)
    const key = (f) => f.id ?? (f.ref ? `r${f.ref}` : `b${f.barcode}`);
    const own = async (f) => (f.id ? f : { ...f, ...(await api(`foods/${f.ref ? `reference/${encodeURIComponent(f.ref)}` : `barcode/${f.barcode}`}?user=${U()}`)) });
    const row = (f, extra = "") => `<div class="food-row"><button class="pick" data-food="${key(f)}">
        <div>${f.favorite ? `<span class="star" aria-label="Favourite">★</span> ` : ""}${esc(f.name)}${f.brand ? ` <span class="muted">${esc(f.brand)}</span>` : ""}</div>
        <div class="item-sub">${extra || `${r0(f.kcal)} kcal, <span class="mp">P</span> ${num(f.protein)} <span class="mc">C</span> ${num(f.carbs)} <span class="mf">F</span> ${num(f.fat)} per 100 ${f.unit}`}</div></button>
        <button class="btn btn-sm quick-add" data-qadd="${key(f)}" data-qg="${f.usual_grams || f.last_grams || f.serving_g || 100}"
          aria-label="Add ${num(f.usual_grams || f.last_grams || f.serving_g || 100)} ${f.unit} of ${esc(f.name)}">+ ${num(f.usual_grams || f.last_grams || f.serving_g || 100)} ${f.unit}</button></div>`;
    const pool = () => [...results, ...usual, ...favs.foods];
    // Nothing typed, in order: usual for this meal (5), saved meals, recent (5, more on request), favourites
    // (folded unless you opened them). Recent skips what is usual; favourites are always complete, or a filter on
    // Protein would miss one that happens to be higher up.
    let favsOpen = (() => { try { return localStorage.getItem("gym.favs.open") === "1"; } catch { return false; } })();
    let recentAll = false;
    const home = () => {
      const top = usual.slice(0, 5);
      const seen = new Set(top.map((f) => f.id));
      const recentFull = results.filter((f) => !seen.has(f.id));
      const recent = recentAll ? recentFull : recentFull.slice(0, 5);
      const favList = favs.foods.filter((f) => !cat || f.category === cat);
      return `${top.length ? `<h2 style="margin-top:14px">Usual for ${mealName.toLowerCase()}</h2>
          ${top.map((f) => row(f, `${num(f.usual_grams)} ${f.unit}, ${r0(f.kcal * f.usual_grams / 100)} kcal, ${f.times_at_meal}× at ${mealName.toLowerCase()}`)).join("")}` : ""}
        ${meals.length ? `<h2 style="margin-top:14px">Meals</h2>${meals.slice(0, 4).map(mealRow).join("")}` : ""}
        ${recent.length ? `<h2 style="margin-top:14px">Recent</h2>${recent.map((f) => row(f)).join("")}
          ${!recentAll && recentFull.length > 5 ? `<button class="btn-link" data-recentall>Show ${recentFull.length - 5} more</button>` : ""}` : ""}
        ${favs.foods.length ? `<button class="fold-head" style="margin-top:14px" data-favs aria-expanded="${favsOpen}"><span>Favourites <span class="muted">(${favs.foods.length})</span></span><span class="muted fold-arrow">›</span></button>
          ${favsOpen ? `${favs.categories.length ? `<div class="chips-row">${["", ...favs.categories].map((c) => `<button class="btn btn-sm ${c === cat ? "btn-primary" : ""}" data-cat="${esc(c)}">${c ? esc(c) : "All"}</button>`).join("")}</div>` : ""}
            ${favList.map((f) => row(f)).join("") || `<p class="small muted">Nothing in this category.</p>`}` : ""}` : ""}
        ${!usual.length && !favs.foods.length && !recent.length && !meals.length ? `<p class="muted" style="margin-top:12px">Foods you log show up here: the usual ones for each meal first. Tap ☆ on a food to keep it in favourites.</p>` : ""}`;
    };
    // A search result: the name, then whose it is and the pack (what tells two of them apart), then the numbers
    const hit = (f) => {
      const g = f.usual_grams || f.last_grams || f.serving_g || 100;
      const who = [f.brand, f.quantity].filter(Boolean).map(esc).join(", ") || (f.source === "generic" ? "Plain food" : f.source === "insa" ? "Plain food, INSA table" : f.source === "recipe" ? "Your recipe" : f.source === "custom" ? "Your food" : "");
      return `<div class="food-row hit"><button class="pick" data-food="${key(f)}">
        <div class="hit-name">${f.favorite ? `<span class="star" aria-label="Favourite">★</span> ` : ""}${esc(f.name)}</div>
        ${who || f.times ? `<div class="item-sub">${who}${f.times ? `${who ? ", " : ""}<b>${f.times}× logged</b>` : ""}</div>` : ""}
        <div class="item-sub">${r0(f.kcal)} kcal, <span class="mp">P</span> ${num(f.protein)} <span class="mc">C</span> ${num(f.carbs)} <span class="mf">F</span> ${num(f.fat)}</div></button>
        <button class="btn btn-sm quick-add" data-qadd="${key(f)}" data-qg="${g}" aria-label="Add ${num(g)} ${f.unit} of ${esc(f.name)}">+ ${num(g)} ${f.unit}</button></div>`;
    };
    let asked = 0;  // answers can come back out of order while typing: only the last question counts
    const find = async (online, quiet = false) => {
      const mine = ++asked;
      let found = null;
      try {
        found = await api(`foods?user=${U()}&q=${encodeURIComponent(term)}${online ? "&online=true" : ""}`);
      } catch (e) {
        // The automatic search stays silent; the button says what happened, without "Not saved" (nothing was being saved)
        if (!quiet && mine === asked) online ? toast("Open Food Facts is not answering right now. Try again later, scan the barcode or create the food.") : fail(e);
      }
      if (mine !== asked) return;
      if (found) results = found;
      const fl = $("#fl", body);
      if (!fl) return;  // the sheet moved on (scan, amount) before the search came back
      $("#fmake", body).classList.toggle("hidden", !!term);  // "Create" comes at the end of the results instead
      if (!term) { fl.innerHTML = home(); return; }
      const shown = results.filter(inTab);
      const mealHits = tab === "all" ? meals.filter((m) => norm_(term).split(/\s+/).every((w) => norm_(m.name).includes(w))) : [];
      const none = !shown.length && !mealHits.length;
      fl.innerHTML = `<div class="chips-row tabs-row">${TABS.map(([k, l]) => `<button class="btn btn-sm ${k === tab ? "btn-primary" : ""}" data-tab="${k}">${l}</button>`).join("")}</div>`
        + mealHits.map(mealRow).join("")
        + (shown.length ? `<p class="small muted per100">Values per 100 g or ml</p>${shown.map(hit).join("")}` : "")
        + (none ? `<p class="muted" style="margin:14px 0 4px">${tab !== "all" ? `Nothing here for "${esc(term)}". Try All.` : searching ? "Looking further, in Open Food Facts..." : `Nothing found for "${esc(term)}". Fewer words often help, or scan the barcode.`}</p>` : "")
        + (tab === "all" && !searching ? `${none ? "" : `<p class="small muted" style="margin:16px 0 0">Not the one you want?</p>`}
          <div class="row" style="margin-top:6px;flex-wrap:wrap">${onlineDone.has(term) ? "" : `<button class="btn btn-sm" data-online>Search more online</button>`}
          <button class="btn btn-sm" data-scan>Scan the barcode</button><button class="btn btn-sm" data-new>Create it</button></div>` : "");
    };
    const searchOnlineNow = () => { onlineDone.add(term); return find(true); };
    // The catalogue on the Pi answers at once. Only when it has little that fits, look online too, after a pause
    const few = () => results.filter((f) => f.match >= 0.85).length < 4;
    const findOnline = async () => {
      const t0 = term;
      if (t0.length < 3 || onlineDone.has(t0) || !few()) return;
      onlineDone.add(t0); searching = true;
      if (!results.length) await find(false);
      searching = false;
      if (term === t0) await find(true, true);
    };
    const search = () => {
      body.classList.add("search-sheet");
      body.innerHTML = `
        <div class="search-top"><div class="spread"><h1 style="margin:0">${mealName}</h1><button class="btn-link" data-x>Close</button></div>
        <form class="row" id="fform" style="margin-top:8px" action="#" novalidate><button type="button" class="btn btn-primary" data-scan style="flex:none">Scan</button>
          <input id="fq" type="search" enterkeyhint="search" placeholder="Food or brand" aria-label="Search foods" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" value="${esc(term)}"></form></div>
        <div class="row" id="fmake" style="margin-top:8px;flex-wrap:wrap"><button class="btn btn-sm" data-new>Create food</button><button class="btn btn-sm" data-recipe>New recipe</button></div>
        <div id="fl" class="list" style="margin-top:4px"></div>`;
      let t;
      let tOnline;
      $("#fq", body).oninput = (ev) => {
        term = ev.target.value.trim(); clearTimeout(t); clearTimeout(tOnline);
        t = setTimeout(async () => { await find(false); body.scrollTop = 0; }, 120);
        tOnline = setTimeout(findOnline, 1000);
      };
      // The keyboard's Search key puts the keyboard away, to read the list. A form submit is reliable on iOS, unlike
      // keydown during predictive text.
      $("#fform", body).onsubmit = async (ev) => {
        ev.preventDefault();
        clearTimeout(t); clearTimeout(tOnline);
        term = $("#fq", body).value.trim();
        $("#fq", body).blur();
        await find(false);
        if (term && few() && !onlineDone.has(term)) searchOnlineNow();
      };
      Promise.all([api(`nutrition/suggestions?user=${U()}&meal=${meal}&day=${day}`), api(`foods/favorites?user=${U()}`), api(`meals?user=${U()}`)])
        .then(([u, fv, ms]) => { usual = u; favs = fv; meals = ms; if (!term) find(false); }).catch(() => {});
      find(false);
    };
    const logMeal = async (m, factor, b) => {
      if (b) b.disabled = true;
      try { await api(`meals/${m.id}/log`, { method: "POST", body: { user: S.user, day, meal, factor } }); toast(`${m.name} added`); close(true); }
      catch (e) { if (b) b.disabled = false; fail(e); }
    };
    // A saved meal before adding it: its foods and the portion (you may eat more or less than when it was saved)
    const mealPreview = (m) => {
      let factor = 1;
      const render = () => {
        body.innerHTML = `<div class="spread"><button class="btn-link" data-back>Back</button><button class="btn-link" data-x>Close</button></div>
          <h1 style="margin:4px 0 2px">${esc(m.name)}</h1>
          <p class="small muted">${m.shared ? `Shared${m.created_by !== S.user ? ` by ${esc(m.created_by)}` : ""}` : "Only you"}. ${r0(m.totals.kcal * factor)} kcal, <span class="mp">P</span> ${r0(m.totals.protein * factor)} <span class="mc">C</span> ${r0(m.totals.carbs * factor)} <span class="mf">F</span> ${r0(m.totals.fat * factor)}</p>
          <div class="list">${m.items.map((i) => `<div class="item spread"><span>${esc(i.name)}</span><span class="muted">${num(Math.round(i.grams * factor))} ${i.unit}</span></div>`).join("")}</div>
          <p class="small muted" style="margin:14px 0 4px">Portion</p>
          <div class="chips-row">${[0.5, 0.75, 1, 1.25, 1.5].map((f) => `<button class="btn btn-sm ${f === factor ? "btn-primary" : ""}" data-f="${f}">${f * 100}%</button>`).join("")}</div>
          <button class="btn btn-primary btn-block btn-big" data-addmeal style="margin-top:14px">Add to ${mealName.toLowerCase()}</button>
          ${m.created_by === S.user ? `<button class="btn btn-block btn-danger" data-delmeal style="margin-top:8px">Delete this meal</button>` : ""}`;
      };
      render();
      body.onclick = async (ev) => {
        const b = ev.target.closest("button");
        if (!b) return;
        if (b.hasAttribute("data-x")) return close(null);
        if (b.hasAttribute("data-back")) { body.onclick = searchClick; return search(); }
        if (b.dataset.f) { factor = Number(b.dataset.f); return render(); }
        if (b.hasAttribute("data-addmeal")) return logMeal(m, factor, b);
        if (b.hasAttribute("data-delmeal")) {
          if (!confirm(`Delete "${m.name}"? Foods already logged stay.`)) return;
          await api(`meals/${m.id}`, { method: "DELETE" }).catch(fail);
          meals = meals.filter((x) => x.id !== m.id); toast("Meal deleted"); body.onclick = searchClick; return search();
        }
      };
    };
    const amount = (f, g0 = null) => {
      let g = g0 || f.usual_grams || f.last_grams || f.serving_g || 100;
      const chips = [...new Set([f.serving_g, f.last_grams, 100].filter(Boolean))].sort((a, b) => a - b);
      const step = f.unit === "ml" ? 25 : g >= 100 ? 10 : 5;
      const max = Math.max(500, (f.serving_g || 0) * 3, g * 2);
      // Live update without re-rendering, so the keyboard and the slider keep focus
      const update = (from) => {
        if (from !== "input") $("#fg", body).value = num(g);
        if (from !== "slider") $("#fr", body).value = Math.min(g, max);
        const p = per(f, g || 0), r1 = (n) => num(Math.round(n * 10) / 10);
        $("#part", body).innerHTML = `<b>${num(g || 0)} ${f.unit}:</b> ${r0(p.kcal)} kcal, <span class="mp">P</span> ${r1(p.protein)} <span class="mc">C</span> ${r1(p.carbs)} <span class="mf">F</span> ${r1(p.fat)}`;
        $("#mb", body).innerHTML = macroBlock(dayData.totals, dayData.goals, per(f, g));
        body.querySelectorAll("[data-g]").forEach((c) => c.classList.toggle("btn-primary", Number(c.dataset.g) === g));
      };
      const render = () => {
        body.oninput = null;
        body.innerHTML = `
          <div class="spread"><button class="btn-link" data-back>Back</button><button class="btn-link" data-x>Close</button></div>
          <h1 style="margin:4px 0 2px">${esc(f.name)}</h1>
          <p class="muted small">${f.brand ? `${esc(f.brand)}, ` : ""}per 100 ${f.unit}: ${r0(f.kcal)} kcal, <span class="mp">P</span> ${num(f.protein)} <span class="mc">C</span> ${num(f.carbs)} <span class="mf">F</span> ${num(f.fat)}</p>
          <div class="row small" style="margin:-4px 0 8px;flex-wrap:wrap">${sourceBadge(f)}<button class="btn-link" data-edit>${f.source === "recipe" ? "Edit recipe" : "Edit food"}</button>
            <button class="btn-link" data-fav>${f.favorite ? `★ ${f.category ? esc(f.category) : "Favourite"}` : "☆ Add to favourites"}</button></div>
          ${labelCheck(f) ? `<p class="small warn">Label check: the macros add up to ${labelCheck(f)} kcal per 100 ${f.unit}, not ${r0(f.kcal)}. If the label says otherwise, tap Edit food.</p>` : ""}
          ${f.credit ? `<p class="small muted" style="margin:0 0 10px">${esc(f.credit)}</p>` : ""}
          <div class="row" style="flex-wrap:wrap">${chips.map((c) => `<button class="btn btn-sm" data-g="${c}">${c === f.serving_g && f.serving_label && !/^[\d.,]+\s*(g|ml)$/i.test(f.serving_label) ? esc(f.serving_label) : `${num(c)} ${f.unit}`}</button>`).join("")}</div>
          <div class="stepper">
            <button class="btn" data-step="-${step}" aria-label="${step} ${f.unit} less">−</button>
            <label class="field" style="flex:1">Amount, ${f.unit}<input id="fg" inputmode="decimal" value="${num(g)}"></label>
            <button class="btn" data-step="${step}" aria-label="${step} ${f.unit} more">+</button>
          </div>
          <input id="fr" type="range" min="0" max="${max}" step="${step}" value="${Math.min(g, max)}" aria-label="Amount slider">
          <p id="part" class="part"></p>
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
          <label class="field">Name<input id="rn" value="${esc(r?.name || "")}" placeholder="e.g. Chicken and rice"></label>
          <h2>Ingredients</h2><div id="ri">${ingredients()}</div>
          <input id="rq" type="search" placeholder="Add an ingredient" autocomplete="off" style="margin-top:8px" value="${esc(rq)}">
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
            if (rh) rh.innerHTML = hits.map((f) => `<button class="pick" data-ih="${key(f)}"><div>${esc(f.name)}${f.brand ? ` <span class="muted">${esc(f.brand)}</span>` : ""}</div>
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
          const f = await own(hits.find((x) => key(x) == b.dataset.ih)).catch(fail);
          if (!f) return;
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
        await searchOnlineNow();
        return;
      }
      if (b.hasAttribute("data-new")) return create();
      if (b.hasAttribute("data-recipe")) return recipe();
      if (b.hasAttribute("data-cat")) { cat = b.dataset.cat; $("#fl", body).innerHTML = home(); return; }
      if (b.hasAttribute("data-favs")) {
        favsOpen = !favsOpen;
        try { localStorage.setItem("gym.favs.open", favsOpen ? "1" : "0"); } catch { /* private mode */ }
        $("#fl", body).innerHTML = home(); return;
      }
      if (b.hasAttribute("data-recentall")) { recentAll = true; $("#fl", body).innerHTML = home(); return; }
      if (b.dataset.tab && b.closest("#fl")) { tab = b.dataset.tab; return find(false); }
      if (b.dataset.qadd) {
        // One tap: log the usual amount straight away
        b.disabled = true;
        try {
          const f = await own(pool().find((x) => key(x) == b.dataset.qadd));
          close(await api("nutrition/entries", { method: "POST", body: { user: S.user, day, meal, food_id: f.id, grams: Number(b.dataset.qg) } }));
        }
        catch (e) { b.disabled = false; fail(e); }
        return;
      }
      if (b.dataset.mlog) return logMeal(meals.find((m) => m.id == b.dataset.mlog), 1, b);
      if (b.dataset.meal) return mealPreview(meals.find((m) => m.id == b.dataset.meal));
      if (b.dataset.food) {
        try { return amount(await own(pool().find((f) => key(f) == b.dataset.food))); } catch (e) { return fail(e); }
      }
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
  const [hist, goals, energy] = await Promise.all([api(`nutrition/history?user=${U()}&days=7&until=${end}`), api(`nutrition/goals?user=${U()}`),
    api(`body/energy?user=${U()}`).catch(() => null)]);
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
      ${energy ? `<h2 class="spread"><span>Maintenance</span><a class="btn-link small" href="#/weight">Weight</a></h2>${energyBlock(energy)}` : ""}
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

// ---------- body weight ----------
const kgText = (v) => `${num(Math.round(v * 10) / 10)} kg`;
const signed = (v, d = 1) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${num(Math.abs(Math.round(v * 10 ** d) / 10 ** d))}`;

// Quick weigh-in: starts from the last weight, ±0.1 kg steps, one Save
function weightSheet(start) {
  return new Promise((resolve) => {
    let kg = start || 75;
    const sh = openSheet("");
    const body = sh.querySelector(".sheet-body");
    const done = (v) => { closeSheet(); resolve(v); };
    sh.onclick = (ev) => { if (ev.target === sh) done(false); };
    body.innerHTML = `<div class="spread"><h1 style="margin:0">Weight today</h1><button class="btn-link" data-x>Close</button></div>
      <p class="small muted">Same conditions every day: morning, after the toilet, before eating. The trend smooths the rest.</p>
      <div class="stepper"><button class="btn" data-d="-0.1" aria-label="0.1 kg less">−</button>
        <label class="field" style="flex:1">kg<input id="wk" inputmode="decimal" value="${num(kg)}"></label>
        <button class="btn" data-d="0.1" aria-label="0.1 kg more">+</button></div>
      <button class="btn btn-primary btn-block btn-big" data-save style="margin-top:14px">Save weight</button>`;
    body.onclick = async (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      if (b.hasAttribute("data-x")) return done(false);
      if (b.dataset.d) { kg = Math.round(((parseNum($("#wk", body).value) || kg) + Number(b.dataset.d)) * 10) / 10; $("#wk", body).value = num(kg); return; }
      if (b.hasAttribute("data-save")) {
        kg = parseNum($("#wk", body).value);
        if (!(kg > 20 && kg < 400)) return toast("Type the weight in kg");
        b.disabled = true;
        try { await api("body/weight", { method: "PUT", body: { user: S.user, day: isoDay(new Date()), kg } }); toast("Weight saved"); done(true); }
        catch (e) { b.disabled = false; fail(e); }
      }
    };
  });
}

// Weight and trend over 90 days: dots are weigh-ins, the line is the trend
function weightChart(entries) {
  if (entries.length < 2) return "";
  const W = 354, H = 170, P = 8;
  const t0 = new Date(entries[0].day).getTime(), t1 = new Date(entries.at(-1).day).getTime() || t0 + 1;
  const vals = entries.flatMap((e) => [e.kg, e.trend]);
  const lo = Math.min(...vals) - 0.3, hi = Math.max(...vals) + 0.3;
  const x = (d) => P + ((new Date(d).getTime() - t0) / Math.max(1, t1 - t0)) * (W - 2 * P);
  const y = (v) => P + (1 - (v - lo) / (hi - lo)) * (H - 2 * P);
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Weight and trend, ${entries.length} weigh-ins">
    ${entries.map((e) => `<circle cx="${x(e.day).toFixed(1)}" cy="${y(e.kg).toFixed(1)}" r="3" style="fill:var(--dust)"/>`).join("")}
    <polyline fill="none" style="stroke:var(--blue-text)" stroke-width="3" stroke-linejoin="round" points="${entries.map((e) => `${x(e.day).toFixed(1)},${y(e.trend).toFixed(1)}`).join(" ")}"/>
  </svg>
  <div class="axis"><span>${fmtDate(entries[0].day + "T12:00:00")}</span><span>${kgText(lo + 0.3)} to ${kgText(hi - 0.3)}</span><span>${fmtDate(entries.at(-1).day + "T12:00:00")}</span></div>`;
}

// What the numbers say about calories: maintenance from intake and weight change, and the suggested goal
// What the numbers say, for you and your nutritionist. The goals are theirs: the app never proposes or changes them.
function energyBlock(e) {
  if (!e) return "";
  if (e.status !== "ready") {
    const bits = [["weigh_ins", "weigh-ins"], ["span_days", "days between first and last"], ["food_days", "full days of food logged"]]
      .map(([k, l]) => `${Math.min(e.have[k], e.need[k])} of ${e.need[k]} ${l}`);
    return `<p class="muted small">The maintenance estimate needs about 2 weeks of data (last ${e.window_days} days): ${bits.join(", ")}. Weigh in most mornings and log full days.</p>`;
  }
  const g = e.current_goal;
  const atGoal = g ? ((g - e.maintenance) * 7) / 7700 : null;
  return `<div class="figures">
      <div class="figure"><b>${num(e.maintenance)}</b><span class="small muted">kcal a day keeps your weight (estimated)</span></div>
      <div class="figure"><b>${signed(e.rate_kg_week, 2)}</b><span class="small muted">kg a week lately, eating ${num(e.intake_avg)} kcal on average</span></div></div>
    ${g ? `<p class="small" style="margin-top:10px">Your goal of <b>${num(g)} kcal</b> is ${signed(g - e.maintenance, 0)} kcal on maintenance: about <b>${signed(atGoal, 2)} kg a week</b> on days you hit it.</p>` : ""}
    <p class="small muted" style="margin-top:6px">From your last ${e.window_days} days of food and weigh-ins. Useful to show your nutritionist; your goals stay as they set them.</p>`;
}

async function viewWeight() {
  const [w, e] = await Promise.all([api(`body/weight?user=${U()}&days=90`), api(`body/energy?user=${U()}`)]);
  view.innerHTML = `
    <div class="spread"><h1 style="margin:0">Weight</h1><button class="btn btn-sm btn-primary" data-log>${w.logged_today ? "Edit today" : "Log weight"}</button></div>
    ${w.latest ? `<div class="figures" style="margin-top:14px">
        <div class="figure"><b>${kgText(w.latest.trend)}</b><span class="small muted">trend (today's weigh-in ${kgText(w.latest.kg)})</span></div>
        <div class="figure"><b>${w.change_7d == null ? "–" : signed(w.change_7d, 1)}</b><span class="small muted">kg in a week</span></div></div>
      <div style="margin-top:12px">${weightChart(w.entries)}</div>` : `<p class="muted" style="margin-top:14px">No weigh-ins yet. One a day, in the morning, is enough.</p>`}
    <h2>Maintenance</h2>
    ${energyBlock(e)}
    ${w.entries.length ? `<h2>Weigh-ins</h2><div class="list">${w.entries.slice().reverse().slice(0, 30).map((x) => `<div class="item spread">
        <span>${dayLabel(x.day)}</span><span><b>${kgText(x.kg)}</b> <span class="small muted">trend ${kgText(x.trend)}</span>
        <button class="btn-link" data-del="${x.day}" aria-label="Remove ${dayLabel(x.day)}" style="margin-left:8px">Remove</button></span></div>`).join("")}</div>` : ""}`;
  view.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.hasAttribute("data-log")) { if (await weightSheet(w.latest?.kg)) route(); return; }
    if (b.dataset.del) { await api(`body/weight?user=${U()}&day=${b.dataset.del}`, { method: "DELETE" }).catch(fail); return route(); }
  };
}

// Save what you logged in a meal as a saved meal (shared by default, so the other person can log it too)
function saveMealSheet(day, meal, items, others) {
  let shared = true;
  const mealName = Object.fromEntries(MEALS)[meal];
  const sh = openSheet("");
  const body = sh.querySelector(".sheet-body");
  sh.onclick = (ev) => { if (ev.target === sh) closeSheet(); };
  const render = (name = "") => {
    body.innerHTML = `<div class="spread"><h1 style="margin:0">Save as meal</h1><button class="btn-link" data-x>Close</button></div>
      <p class="small muted">${items.length} food${items.length === 1 ? "" : "s"} from ${mealName.toLowerCase()}, ${r0(items.reduce((a, x) => a + x.kcal, 0))} kcal. Next time it is one tap.</p>
      <label class="field">Name<input id="mn" value="${esc(name)}" placeholder="e.g. Arroz de frango" maxlength="80" enterkeyhint="done"></label>
      ${others.length ? `<div class="seg" role="radiogroup" aria-label="Who sees it" style="margin-top:12px">
        <button role="radio" data-sh="1" aria-checked="${shared}" class="${shared ? "on" : ""}">Shared with ${esc(others.join(", "))}</button>
        <button role="radio" data-sh="0" aria-checked="${!shared}" class="${shared ? "" : "on"}">Only me</button></div>` : ""}
      <button class="btn btn-primary btn-block btn-big" data-save style="margin-top:14px">Save meal</button>`;
  };
  render();
  body.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.hasAttribute("data-x")) return closeSheet();
    if (b.dataset.sh) { shared = b.dataset.sh === "1"; return render($("#mn", body).value); }
    if (b.hasAttribute("data-save")) {
      const name = $("#mn", body).value.trim();
      if (!name) return toast("Give the meal a name");
      b.disabled = true;
      try {
        await api("meals", { method: "POST", body: { user: S.user, name, shared, from_day: day, from_meal: meal } });
        closeSheet(); toast(`Saved: find it under Meals when you add food`);
      } catch (e) { b.disabled = false; fail(e); }
    }
  };
}

// Copy a meal you ate together into the other person's log, at their portion
function shareMealSheet(day, meal, items, others) {
  return new Promise((resolve) => {
    let factor = 1, to = others[0];
    const mealName = Object.fromEntries(MEALS)[meal];
    const sh = openSheet("");
    const body = sh.querySelector(".sheet-body");
    const done = (v) => { closeSheet(); resolve(v); };
    sh.onclick = (ev) => { if (ev.target === sh) done(false); };
    const kcal = items.reduce((a, x) => a + x.kcal, 0);
    const render = () => {
      body.innerHTML = `<div class="spread"><h1 style="margin:0">Copy to ${others.length === 1 ? esc(to) : "..."}</h1><button class="btn-link" data-x>Close</button></div>
        <p class="small muted">Your ${mealName.toLowerCase()} (${items.length} food${items.length === 1 ? "" : "s"}) goes to their ${mealName.toLowerCase()} on ${dayLabel(day).toLowerCase()}.</p>
        ${others.length > 1 ? `<div class="chips-row">${others.map((u) => `<button class="btn btn-sm ${u === to ? "btn-primary" : ""}" data-to="${esc(u)}">${esc(u)}</button>`).join("")}</div>` : ""}
        <p class="small muted" style="margin:12px 0 4px">Their portion</p>
        <div class="chips-row">${[0.5, 0.75, 1, 1.25, 1.5].map((f) => `<button class="btn btn-sm ${f === factor ? "btn-primary" : ""}" data-f="${f}">${f * 100}%</button>`).join("")}</div>
        <p class="small" style="margin-top:8px">${r0(kcal * factor)} kcal for ${esc(to)}</p>
        <button class="btn btn-primary btn-block btn-big" data-go style="margin-top:12px">Copy to ${esc(to)}</button>`;
    };
    render();
    body.onclick = async (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      if (b.hasAttribute("data-x")) return done(false);
      if (b.dataset.to) { to = b.dataset.to; return render(); }
      if (b.dataset.f) { factor = Number(b.dataset.f); return render(); }
      if (b.hasAttribute("data-go")) {
        b.disabled = true;
        try { await api("nutrition/copy", { method: "POST", body: { user: S.user, from_day: day, to_day: day, meal, to_user: to, factor } }); done(true); }
        catch (e) { b.disabled = false; fail(e); }
      }
    };
  });
}

async function viewFood(dayArg) {
  const openGoals = dayArg === "goals";  // #/food/goals (from Me) opens the goals sheet straight away
  const day = dayArg && /^\d{4}-\d{2}-\d{2}$/.test(dayArg) ? dayArg : isoDay(new Date());
  const [d, prev] = await Promise.all([
    api(`nutrition/day?user=${U()}&day=${day}`), api(`nutrition/day?user=${U()}&day=${shiftDay(day, -1)}`),
  ]);
  const g = d.goals || {};
  const others = S.config.users.filter((u) => u !== S.user);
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
        <div class="row" style="flex-wrap:wrap;column-gap:20px"><button class="btn-link" data-add="${m}">Add</button>
          ${items.length ? `<button class="btn-link" data-savemeal="${m}">Save as meal</button>
            ${others.length ? `<button class="btn-link" data-share="${m}">Copy to ${others.length === 1 ? esc(others[0]) : "..."}</button>` : ""}` : ""}
          ${!items.length && prev.meals[m].length ? `<button class="btn-link" data-repeat="${m}">Repeat yesterday (${r0(prev.meals[m].reduce((a, x) => a + x.kcal, 0))} kcal)</button>` : ""}</div>`;
    }).join("")}
    <button class="btn btn-block" data-goals style="margin-top:28px">${g.kcal ? "Edit goals" : "Set daily goals"}</button>
    <p class="small muted" style="margin-top:16px">Product data from Open Food Facts (ODbL).</p>`;
  const reload = () => route();
  if (openGoals) setTimeout(() => view.querySelector("[data-goals]")?.click(), 0);  // after the handler below is set
  view.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    try {
      if (b.hasAttribute("data-quick")) { if (await addFoodFlow(day, mealNow(), d)) reload(); return; }
      if (b.dataset.add) { if (await addFoodFlow(day, b.dataset.add, d)) reload(); return; }
      if (b.dataset.savemeal) return saveMealSheet(day, b.dataset.savemeal, d.meals[b.dataset.savemeal], others);
      if (b.dataset.share) { if (await shareMealSheet(day, b.dataset.share, d.meals[b.dataset.share], others)) toast("Copied"); return; }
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
