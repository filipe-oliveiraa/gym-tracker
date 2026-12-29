"use strict";
// Gym Tracker frontend, part 4 of 4: router and start. Loaded last: everything it calls is defined by now.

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
    const [, page, arg, arg2] = (location.hash || "#/").split("/");
    if (page !== "workout") { Wake.wanted = false; Wake.off(); }
    const tab = tabOf(location.hash);
    document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("on", a.dataset.tab === tab));
    scroller.scrollTo(0, 0);
    if (page === "workout") return await viewWorkout(arg);
    if (page === "train") return await viewTrain(arg);
    if (page === "me") return viewMe();
    if (page === "progress") return arg === "exercises" ? await viewExercises() : arg === "history" ? await viewHistory()
      : arg === "muscles" ? await viewMuscles(arg2) : await viewProgress();
    if (page === "history") return await viewHistory();
    if (page === "exercises") return await viewExercises();
    if (page === "exercise") return await viewExercise(arg);
    if (page === "routines") return await viewRoutines();
    if (page === "routine") return await viewRoutine(arg);
    if (page === "food") return await viewFood(arg);
    if (page === "foodweek") return await viewFoodWeek(arg);
    if (page === "weight") return await viewWeight();
    return await viewHome();
  } catch (e) {
    view.innerHTML = `<h1>Can't reach the Pi</h1><p class="muted">${esc(e.message)}. Check that Tailscale is on, then try again.</p>
      <button class="btn btn-primary" onclick="location.reload()">Try again</button>`;
  }
}
function tabOf(hash) {
  const page = (hash || "#/").split("/")[1] || "";
  return { "": "home", train: "train", workout: "train", routines: "train", routine: "train", food: "food", foodweek: "food", weight: "progress",
    progress: "progress", history: "progress", exercises: "progress", exercise: "progress", me: "me" }[page] || "home";
}

// ---------- tabs keep their place (like iOS tab bars) ----------
// Each tab remembers the page and scroll you left it on. Tapping a tab brings you back there; tapping the tab you
// are already on goes to its start. With a workout open, Train always goes back to the workout. Other tabs start
// over after 30 minutes away, since what they show is about "now" (today's food, this week).
const Tabs = {
  KEEP_MS: 30 * 60 * 1000,
  state: (() => { try { return JSON.parse(localStorage.getItem("gym.tabs")) || {}; } catch { return {}; } })(),
  cur: location.hash || "#/",
  remember(hash, y) {
    this.state[tabOf(hash)] = { hash, y: Math.round(y), at: Date.now() };
    try { localStorage.setItem("gym.tabs", JSON.stringify(this.state)); } catch { /* private mode */ }
  },
  async target(tab, root) {
    const st = this.state[tab];
    if (tab === "train") {
      const a = await api(`workouts/active?user=${encodeURIComponent(S.user)}`).catch(() => null);
      if (a) {
        const hash = `#/workout/${a.id}`;
        return { hash, y: st && st.hash === hash ? st.y : null };
      }
      if (st && st.hash.startsWith("#/workout")) return { hash: root, y: null };  // that workout is finished
    }
    if (st && Date.now() - st.at < this.KEEP_MS) return { hash: st.hash, y: st.y };
    return { hash: root, y: null };
  },
};
let restoreY = null;
$("#tabs").addEventListener("click", async (ev) => {
  const a = ev.target.closest("a[data-tab]");
  if (!a) return;
  ev.preventDefault();
  const root = a.getAttribute("href");
  const tab = a.dataset.tab;
  if (tabOf(location.hash) === tab) {           // tapping the tab you are on: back to its start
    if (location.hash === root || (root === "#/" && !location.hash)) scroller.scrollTo({ top: 0, behavior: "smooth" });
    else location.hash = root;
    return;
  }
  const t = await Tabs.target(tab, root);
  restoreY = t.y;
  if (location.hash === t.hash) route(); else location.hash = t.hash;
});

// A link inside an open sheet navigates away: close the sheet first
window.addEventListener("hashchange", async () => {
  Tabs.remember(Tabs.cur, scroller.scrollTop);     // where you were on the page you just left
  Tabs.cur = location.hash || "#/";
  if (!$("#sheet").classList.contains("hidden")) closeSheet();
  const y = restoreY;
  restoreY = null;
  await route();
  if (y) requestAnimationFrame(() => scroller.scrollTo(0, y));
});
window.addEventListener("pagehide", () => Tabs.remember(Tabs.cur, scroller.scrollTop));
route();
