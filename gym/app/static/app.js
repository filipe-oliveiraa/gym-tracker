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
    const tab = { "": "home", train: "train", workout: "train", routines: "train", routine: "train", food: "food", foodweek: "food", weight: "progress",
      progress: "progress", history: "progress", exercises: "progress", exercise: "progress", me: "me" }[page || ""];
    document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("on", a.dataset.tab === tab));
    window.scrollTo(0, 0);
    if (page === "workout") return await viewWorkout(arg);
    if (page === "train") return await viewTrain(arg);
    if (page === "me") return viewMe();
    if (page === "progress") return arg === "exercises" ? await viewExercises() : arg === "muscles" ? await viewMuscles(arg2) : await viewHistory();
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
// A link inside an open sheet navigates away: close the sheet first
window.addEventListener("hashchange", () => { if (!$("#sheet").classList.contains("hidden")) closeSheet(); route(); });
route();
