"""End-to-end smoke test: a phone-sized browser logs a full workout, including a dropped connection.

Usage: python tests/e2e.py [--chrome /path/to/chrome] [--shots DIR]
Starts the app on a free port with a throwaway data folder, drives it with Playwright, exits non-zero on failure.
"""
import argparse
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent

# Measures the current screen: touch targets (WCAG 2.5.8 minimum 24 px, Apple 44 pt), text contrast (WCAG AA),
# text under 12 px, sideways overflow and controls without a name. Same checks as docs/ux-review.md.
AUDIT_JS = (Path(__file__).parent / "ux_audit.js").read_text()



def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def lan_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]


def barcode_png(path):
    """EAN-13 image for the photo scan; returns the 13-digit code."""
    import barcode
    from barcode.writer import ImageWriter
    code = barcode.get("ean13", "560123456789", writer=ImageWriter())
    code.save(str(path)[:-4], options={"module_width": 0.4, "module_height": 18, "quiet_zone": 8, "write_text": False})
    return code.get_fullcode()


def fake_camera(path, ean_png):
    """A 1280x720 y4m 'camera' showing the barcode tilted 25 degrees, a bit blurred, on a busy background."""
    from PIL import Image, ImageFilter
    bc = Image.open(ean_png).convert("RGB")
    bc = bc.resize((int(bc.width * 0.9), int(bc.height * 0.9))).rotate(25, expand=True, fillcolor=(235, 230, 220))
    frame = Image.new("RGB", (1280, 720), (60, 70, 80))
    frame.paste(bc, ((1280 - bc.width) // 2, (720 - bc.height) // 2))
    frame = frame.filter(ImageFilter.GaussianBlur(1.2))
    png = Path(path).with_suffix(".png")
    frame.save(png)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-i", str(png), "-t", "3", "-r", "10",
                    "-pix_fmt", "yuv420p", str(path)], check=True)


def live_scan_check(port, data, chrome):
    """Live camera scanning on a secure origin (localhost), fed by a fake camera showing a tilted barcode."""
    y4m = Path(data) / "cam.y4m"
    fake_camera(y4m, Path(data) / "ean.png")
    with sync_playwright() as p:
        browser = p.chromium.launch(**({"executable_path": chrome} if chrome else {}), args=[
            "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", f"--use-file-for-fake-video-capture={y4m}"])
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        base = f"http://127.0.0.1:{port}/"
        page.goto(base)
        page.get_by_role("button", name="Sam").click()
        page.locator('#tabs a[data-tab="food"]').click()
        page.get_by_role("button", name="Scan or add food").click()
        page.get_by_role("button", name="Scan", exact=True).click()
        expect(page.locator(".cam-aim")).to_be_visible()
        expect(page.locator(".sheet h1")).to_contain_text("Iogurte grego", timeout=20000)   # read by itself
        browser.close()


# An iPhone 15 on iOS 26 as measured on a real one: 291 px of keyboard, and a glass bar of 68 px that floats above it
IPHONE = """const has = CSS.supports.bind(CSS); CSS.supports = (...a) => a[0] === "-webkit-touch-callout" || has(...a);
window.keyboard = (open, bounce = 0) => {
  const v = visualViewport, set = (k, get) => Object.defineProperty(v, k, { configurable: true, get });
  delete v.height; delete v.offsetTop;
  if (open) { set("height", () => innerHeight - 291); set("offsetTop", () => bounce); }
  v.dispatchEvent(new Event(bounce ? "scroll" : "resize"));
};"""


def drag(page, x, y, dy):
    """A finger, slowly, so that touchmove runs as on a phone."""
    cdp = page.context.new_cdp_session(page)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    for i in range(1, 11):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y + dy * i / 10}]})
        page.wait_for_timeout(16)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome")
    ap.add_argument("--shots")
    args = ap.parse_args()
    port, data = free_port(), tempfile.mkdtemp()
    catalog = str(Path(data) / "catalog.db")
    subprocess.run([sys.executable, "-m", "app.foodsearch", "build", catalog], cwd=ROOT / "gym", check=True)
    env = {**os.environ, "DATA_DIR": data, "GYM_USERS": "Alex,Sam", "CATALOG_DB": catalog}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", str(port)],
                              cwd=ROOT / "gym", env=env)
    # Use the machine's LAN address, not localhost: like a phone on plain HTTP over Tailscale, this is not a
    # secure context, so the barcode scanner takes the photo path.
    lan = lan_ip()
    base = f"http://{lan}:{port}/"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz")
                break
            except OSError:
                time.sleep(0.2)
        with sync_playwright() as p:
            browser = p.chromium.launch(**({"executable_path": args.chrome} if args.chrome else {}))
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            ctx.add_init_script(IPHONE)
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            shot = (lambda n: page.screenshot(path=f"{args.shots}/{n}.png")) if args.shots else (lambda n: None)

            page.goto(base)
            page.get_by_role("button", name="Alex").click()
            page.locator('#tabs a[data-tab="train"]').click()
            page.get_by_role("button", name="Start empty workout").click()
            page.get_by_role("button", name="Add exercise").click()
            page.locator("#ex-q").fill("bench press")
            page.locator(".pick", has_text="Bench Press").first.click()
            page.get_by_label("Weight, set 1").fill("60")
            page.get_by_label("Reps, set 1").fill("5")
            page.get_by_label("Reps, set 1").blur()
            page.get_by_role("button", name="Add set").click()          # set 2 copies set 1
            expect(page.get_by_label("Weight, set 2")).to_have_value("60")
            page.get_by_label("Weight, set 1").fill("62,5")   # comma from the PT keypad
            page.get_by_label("Weight, set 1").blur()
            expect(page.get_by_label("Weight, set 2")).to_have_value("62.5")  # change carried to the next set
            expect(page.locator("tr.next")).to_have_count(1)
            page.get_by_label("Set 1 done").click()
            expect(page.locator("#rest")).to_be_visible()
            expect(page.locator("#rest-next")).to_contain_text("Next: set 2, 62.5 × 5")   # same exercise: no name, so it fits
            expect(page.locator("tr.done")).to_have_count(1)
            page.locator("#rest").get_by_role("button", name="15 seconds more").click()
            page.locator("#rest-range").fill("60")                              # drag the bar: 1:00 left
            expect(page.locator("#rest-left")).to_have_text(re.compile(r"^(1:00|0:59)$"))
            shot("rest-bar")

            # iOS 26, back from another app: fixed bars glued to the document. It never scrolls, so they stay at the bottom
            page.add_style_tag(content=".tabs, .rest { position: absolute !important }")
            page.mouse.move(195, 300)
            page.mouse.wheel(0, 250)
            page.wait_for_timeout(400)
            assert page.evaluate("document.querySelector('#view').getBoundingClientRect().top") < -50, "the content scrolls"
            assert page.evaluate("Math.round(document.querySelector('#tabs').getBoundingClientRect().bottom - innerHeight)") == 0
            assert page.evaluate("scrollY") == 0
            shot("glued")
            page.reload()
            expect(page.locator("#rest")).to_be_visible()
            assert page.evaluate("localStorage.getItem('gym.rest.1')") is None   # +15 changes this rest only

            page.get_by_role("button", name="Plates").click()
            expect(page.locator(".sheet")).to_contain_text("20 + 1.25 kg per side")
            shot("plates")
            page.get_by_role("button", name="Close").click()

            # Connection drops mid-set: the tick stays, the change is queued, then synced
            ctx.set_offline(True)
            page.get_by_label("Set 2 done").click()
            expect(page.locator("#sync")).to_be_visible()
            expect(page.locator("tr.done")).to_have_count(2)
            shot("offline")
            ctx.set_offline(False)
            expect(page.locator("#sync")).to_be_hidden(timeout=15000)

            # Unilateral exercise: left and right reps, weight per dumbbell
            page.get_by_role("button", name="Add exercise").click()
            page.locator("#ex-q").fill("bulgarian")
            page.locator(".pick", has_text="Bulgarian Split Squat").first.click()
            sec = page.locator("section.ex", has_text="Bulgarian Split Squat")
            expect(sec).to_contain_text("kg per dumbbell, one side at a time")
            sec.get_by_label("Weight, set 1").fill("16")
            sec.get_by_label("Left reps, set 1").fill("10")
            sec.get_by_label("Set 1 done").click()
            expect(page.locator("#toast")).to_contain_text("right side")
            sec.get_by_label("Right reps, set 1").fill("9")
            sec.get_by_label("Set 1 done").click()
            expect(sec.locator("tr.done")).to_have_count(1)
            # Bench Press is finished and we moved on: it folds to one line, tap to open again
            bench = page.locator("section.ex", has_text="Bench Press")
            expect(bench).to_have_class(re.compile("folded"))
            expect(bench.locator(".fold-sum")).to_contain_text("2 sets, top 62.5 × 5")
            shot("unilateral")
            bench.locator(".fold-sum").click()
            expect(bench).not_to_have_class(re.compile("folded"))

            page.locator("#wnotes").fill("Felt strong")
            page.locator("#wnotes").blur()
            page.get_by_role("button", name="Finish").click()
            expect(page.locator(".wo-head")).to_contain_text("Close")
            shot("finished")
            page.locator('#tabs a[data-tab="train"]').click()               # Train shows what was done today
            expect(page.locator("#view")).to_contain_text("Done today")
            page.locator('#tabs a[data-tab="progress"]').click()
            expect(page.locator("#view")).to_contain_text("Trends show up after an exercise is in two workouts")
            expect(page.locator("#view")).to_contain_text("muscles in the 10 to 20 sets range")
            page.locator('#view a[href="#/progress/history"]').click()
            expect(page.locator(".item")).to_have_count(1)
            expect(page.locator(".item")).to_contain_text("3 sets")
            page.get_by_role("link", name="‹ Progress").click()
            page.locator('#view a[href="#/progress/exercises"]').click()
            page.locator(".item", has_text="Bench Press").first.click()
            expect(page.locator(".records")).to_contain_text("62.5 kg")
            shot("exercise")
            # Superset, warm-up and note in a second workout
            page.locator('#tabs a[data-tab="train"]').click()
            page.get_by_role("button", name="Start empty workout").click()
            for name in ("Dumbbell Curl", "Triceps Pushdown"):
                page.get_by_role("button", name="Add exercise").click()
                page.locator("#ex-q").fill(name)
                page.locator(".pick", has_text=name).first.click()
                expect(page.locator("section.ex", has_text=name)).to_be_visible()   # wait for the re-render
            curl = page.locator("section.ex", has_text="Dumbbell Curl")
            tri = page.locator("section.ex", has_text="Triceps Pushdown")
            curl.get_by_role("button", name="More for Dumbbell Curl").click()
            page.locator(".sheet").get_by_role("button", name="Superset with Triceps Pushdown").click()
            expect(page.locator(".ss-label")).to_contain_text("Superset")
            curl.get_by_label("Weight, set 1").fill("12")
            curl.get_by_label("Reps, set 1").fill("10")
            curl.get_by_label("Set 1 done").click()
            expect(page.locator("#toast")).to_contain_text("Now Triceps Pushdown")
            expect(page.locator("#rest")).to_be_hidden()                      # no rest inside a superset round
            tri.get_by_label("Weight, set 1").fill("25")
            tri.get_by_label("Reps, set 1").fill("12")
            tri.get_by_label("Set 1 done").click()
            expect(page.locator("#rest")).to_be_visible()                     # rest after the round
            # RIR: pick what was left on set 1, then a drop set straight after it (no rest in between)
            curl.get_by_label("Reps in reserve, set 1").click()
            page.locator('.sheet [data-f="rir"][data-v="0"]').click()
            expect(curl.get_by_label("Reps in reserve, set 1")).to_have_text("0")
            curl.get_by_role("button", name="Drop set").click()
            expect(curl.locator("tr.drop")).to_have_count(1)
            expect(curl.locator("tr.drop [data-f='weight']")).to_have_value("10")   # 12 kg x 0.8, per dumbbell steps
            curl.locator("tr.drop").scroll_into_view_if_needed()
            shot("drop")
            expect(page.locator("#rest")).to_be_hidden()
            curl.locator("tr.drop [data-f='reps']").fill("6")
            curl.locator("tr.drop button.plate").click()
            curl.get_by_role("button", name="Add set").click()
            curl.locator("button.setno").nth(1).click()                       # mark the new set as warm-up
            expect(curl.locator("tr.warm")).to_have_count(1)
            curl.locator(".ex-note").fill("Seat 3")
            curl.locator(".ex-note").blur()
            shot("superset")
            # A long note is readable whole while writing and afterwards; the return key finishes it
            note, long = curl.locator(".ex-note"), "Only 12 on sets 4 and 5. Seat 3, narrow grip, slow on the way down. " * 3
            one_line = note.bounding_box()["height"]
            note.fill(long)
            whole = "(n) => n.scrollHeight <= n.clientHeight + 1 && n.scrollWidth <= n.clientWidth + 1"
            assert note.evaluate(whole) and note.bounding_box()["height"] > 3 * one_line / 2, "the note is cut"
            note.press("Enter")
            expect(note).not_to_be_focused()
            page.reload()
            expect(note).to_have_value(long.strip())
            assert note.evaluate(whole), "the saved note is cut"
            note.scroll_into_view_if_needed()
            shot("note")
            page.once("dialog", lambda d: d.accept())
            page.get_by_role("button", name="Discard workout").click()
            expect(page.get_by_role("button", name="Start empty workout")).to_be_visible()

            # Routines live under Train: create one, it becomes the suggested next workout
            page.locator('#tabs a[data-tab="train"]').click()
            page.get_by_role("link", name="New routine").click()
            page.locator("#rname").fill("Push")
            page.get_by_role("button", name="Add exercise").click()
            page.locator("#ex-q").fill("Bench Press")
            page.locator(".pick", has_text="Bench Press").first.click()
            page.locator("details.rx [data-plan]").fill("2 0")
            page.locator('details.rx [data-k="rep_min"]').fill("3")       # rep range 3 to 5
            page.locator('details.rx [data-k="reps"]').fill("5")
            page.get_by_role("button", name="Save routine").click()
            expect(page.locator("#view")).to_contain_text("1 exercise")
            shot("routines")
            page.get_by_role("link", name="‹ Train").click()
            page.get_by_role("button", name="Start Push").click()
            expect(page.locator("section.ex", has_text="Bench Press")).to_be_visible()
            # Last time both sets reached 5 reps (top of the range): the app says go up, Apply raises the weight
            hint = page.locator(".up-hint")
            expect(hint).to_contain_text("Go up")
            expect(hint).to_contain_text("62.5 to 65 kg")
            shot("progression")
            hint.get_by_role("button", name="Apply").click()
            expect(page.get_by_label("Weight, set 1")).to_have_value("65")
            expect(page.get_by_label("Reps, set 1")).to_have_value("3")
            expect(page.locator(".up-hint")).to_have_count(0)
            page.once("dialog", lambda d: d.accept())
            page.get_by_role("button", name="Discard workout").click()
            expect(page.get_by_role("button", name="Start empty workout")).to_be_visible()

            # Cardio: log a session from Train, the week count goes up
            page.get_by_role("button", name="Log cardio").click()
            page.locator(".sheet").get_by_role("button", name="Bike").click()
            page.locator(".sheet").get_by_role("button", name="Save cardio").click()
            expect(page.locator("#view")).to_contain_text("1 of 2 this week")
            expect(page.locator("#view")).to_contain_text("Bike, 35 min")
            shot("cardio")
            # The cardio plan lives in Routines: 3 x 40 min at 120 to 150 bpm
            page.locator("#view").get_by_role("link", name="Edit", exact=True).click()
            page.get_by_role("button", name="Edit", exact=True).click()
            page.locator(".sheet").get_by_role("button", name="3 a week").click()
            page.locator("#pm").fill("40")
            page.locator("#pl").fill("120")
            page.locator("#ph").fill("150")
            page.locator(".sheet").get_by_role("button", name="Save plan").click()
            expect(page.locator("#view")).to_contain_text("3 × 40 min, treadmill, 120 to 150 bpm")
            page.get_by_role("link", name="‹ Train").click()
            expect(page.locator("#view")).to_contain_text("1 of 3 this week")

            # Machines: name two cable towers on the exercise, then pick one inside a workout
            page.locator('#tabs a[data-tab="progress"]').click()          # back where Progress was left
            expect(page.locator("#view h1")).to_be_visible()
            page.locator('#tabs a[data-tab="progress"]').click()          # tapping it again: its start
            expect(page).to_have_url(re.compile(r"#/progress$"))
            page.locator('#view a[href="#/progress/exercises"]').click()
            page.locator(".item", has_text="Triceps Pushdown").first.click()
            for m in ("Big cables", "Small cables"):
                page.locator("#vname").fill(m)
                page.locator("#vname").press("Enter")
                expect(page.locator(".list")).to_contain_text(m)
            page.locator('#tabs a[data-tab="train"]').click()
            page.get_by_role("button", name="Start empty workout").click()
            page.get_by_role("button", name="Add exercise").click()
            page.locator("#ex-q").fill("Triceps Pushdown")
            page.locator(".pick", has_text="Triceps Pushdown").first.click()
            tri = page.locator("section.ex", has_text="Triceps Pushdown")
            expect(tri.get_by_role("radio", name="Big cables")).to_have_attribute("aria-checked", "true")
            tri.get_by_role("radio", name="Small cables").click()
            expect(tri.get_by_role("radio", name="Small cables")).to_have_attribute("aria-checked", "true")
            shot("machines")
            # Leaving an open workout and tapping Train again lands back in the workout, not on the Train page
            page.locator('#tabs a[data-tab="food"]').click()
            expect(page).to_have_url(re.compile(r"#/food"))
            page.locator('#tabs a[data-tab="train"]').click()
            expect(page.locator("section.ex", has_text="Triceps Pushdown")).to_be_visible()
            # Machine taken: swap in two taps, alternatives for the same muscle first
            tri.locator("[data-menu]").click()
            page.locator(".sheet").get_by_role("button", name=re.compile("Swap exercise")).click()
            expect(page.locator(".sheet h2").first).to_have_text("Also works triceps")
            shot("swap")
            page.locator(".pick", has_text="Overhead Triceps Extension").first.click()
            expect(page.locator("section.ex", has_text="Overhead Triceps Extension")).to_be_visible()
            expect(page.locator("section.ex", has_text="Triceps Pushdown")).to_have_count(0)
            page.once("dialog", lambda d: d.accept())
            page.get_by_role("button", name="Discard workout").click()
            expect(page.get_by_role("button", name="Start empty workout")).to_be_visible()

            # Food: scan a product from a photo, log it, set goals, find a hand-made food by search
            import json as _json
            png = Path(data) / "ean.png"
            ean = barcode_png(png)
            def post_food(payload):
                urllib.request.urlopen(urllib.request.Request(
                    base + "api/foods", method="POST", headers={"Content-Type": "application/json"},
                    data=_json.dumps(payload).encode()))
            post_food({"name": "Iogurte grego", "kcal": 97, "protein": 9, "carbs": 4, "fat": 5, "serving_g": 125,
                       "barcode": ean})
            post_food({"name": "Marmita frango e arroz", "kcal": 150, "protein": 14, "carbs": 18, "fat": 2,
                       "serving_g": 400})
            page.locator('#tabs a[data-tab="food"]').click()
            expect(page.locator(".goal-cta")).to_be_visible()                 # no goals yet: clear call to action
            page.get_by_role("button", name="Scan or add food").click()
            page.locator("#fq").fill("qqzzqq")
            expect(page.locator("#fl")).to_contain_text('Nothing found for "qqzzqq"')
            with page.expect_request(lambda r: "online=true" in r.url):
                page.locator("#fq").press("Enter")                            # little found here: look online
            # The catalogue on the Pi: brand and name together, a typo, and results in sight above the iPhone keyboard
            # (793 px of page, 291 of keyboard, 68 of the glass bar iOS 26 floats over the page)
            page.set_viewport_size({"width": 393, "height": 793})
            page.wait_for_timeout(300)                                        # the resize resets both, so set them after
            page.evaluate("keyboard(true)")
            page.locator("#fq").fill("iogrute grego")
            expect(page.locator(".hit").first).to_contain_text("Iogurte grego")
            page.locator("#fq").fill("milbona high protein natural")
            expect(page.locator(".hit").first).to_contain_text("Milbona, 125 g")
            third = page.locator(".hit").nth(2).bounding_box()
            assert third["y"] + third["height"] <= 793 - 291 - 68, f"fewer than 3 results in sight while typing: {third}"
            shot("food-search")
            # The page bounces under a finger and reports nonsense: the room for the keyboard stays. Dragging puts it away
            page.evaluate("keyboard(true, -212)")
            assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--kb')") == "291px"
            page.locator("#fq").focus()
            drag(page, 200, 420, -80)
            assert page.evaluate("document.activeElement.tagName") != "INPUT", "the keyboard stays open"
            page.evaluate("keyboard(false)")
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator(".hit .pick").first.click()                          # copied to our foods, portion = the pack
            expect(page.locator(".sheet #fg")).to_have_value("125")
            # What this portion has, and it follows the amount
            first = page.locator(".sheet #part").inner_text()
            assert first.startswith("125 g:"), first
            page.locator(".sheet #fg").fill("0")
            expect(page.locator(".sheet #part")).to_have_text("0 g: 0 kcal, P 0 C 0 F 0")
            page.locator(".sheet #fg").fill("250")
            expect(page.locator(".sheet #part")).to_contain_text("250 g:")
            extra = page.evaluate("""() => {
              const b = document.querySelector('.sheet-body'), h = () => b.scrollHeight, s = b.style;
              s.height = 'auto'; const a = h(); document.querySelector('#part').style.display = 'none'; const c = h();
              document.querySelector('#part').style.display = ''; s.height = ''; return a - c; }""")
            assert extra <= 16, f"the line takes {extra} px"       # the screen is full: Add has to stay in sight
            shot("food-portion")
            page.locator(".sheet").get_by_role("button", name="Back").click()
            page.locator("#fq").fill("")
            page.get_by_role("button", name="Scan", exact=True).click()
            expect(page.locator(".sheet")).to_contain_text("The camera needs the secure address")   # plain HTTP here
            page.locator("#snap").set_input_files(str(png))
            expect(page.locator(".sheet h1")).to_contain_text("Iogurte grego", timeout=15000)
            # Label check: wrong kcal on the label is flagged, and the food can be fixed in place
            expect(page.locator(".sheet .warn")).to_have_count(0)
            page.locator(".sheet").get_by_role("button", name="Edit food").click()
            page.locator('[data-n="kcal"]').fill("27")
            expect(page.locator("#lc")).to_contain_text("The macros add up to 97 kcal")
            page.locator('[data-n="kcal"]').fill("97")
            page.get_by_role("button", name="Save food").click()
            expect(page.locator(".sheet h1")).to_contain_text("Iogurte grego")
            page.locator(".sheet").get_by_role("button", name="125 g").click()
            page.locator(".sheet [data-add]").click()
            expect(page.locator('#view [data-macro="kcal"]')).to_contain_text("121")
            page.get_by_role("button", name="Set daily goals").click()
            page.locator('[data-k="kcal"]').fill("2600")
            page.get_by_role("button", name="% of calories").click()
            page.locator('[data-k="protein"]').fill("25")              # 25% of 2600 kcal = 162.5 g
            expect(page.locator("#gsum")).to_contain_text("Protein 163 g (25%)")
            page.get_by_role("button", name="Save goals").click()
            expect(page.locator('#view [data-macro="kcal"]')).to_contain_text("2479 kcal left")
            expect(page.locator('#view [data-macro="protein"]')).to_contain_text("151 g left")
            page.locator('[data-add="lunch"]').click()
            page.locator("#fq").fill("marmita")
            page.locator(".pick", has_text="Marmita frango e arroz").first.click()
            # Live preview: now + this food = after, and what is left
            expect(page.locator('.sheet [data-macro="protein"]')).to_contain_text("11 + 56 = 67")
            expect(page.locator('.sheet [data-macro="protein"]')).to_contain_text("95 g left")
            page.locator(".sheet").get_by_role("button", name="10 g more").click()
            expect(page.locator(".sheet #fg")).to_have_value("410")
            expect(page.locator('.sheet [data-macro="kcal"]')).to_contain_text("121 + 615 = 736")
            shot("food-add")
            page.locator(".sheet").get_by_role("button", name="10 g less").click()
            page.locator(".sheet [data-add]").click()
            expect(page.locator('#view [data-macro="kcal"]')).to_contain_text("721")
            shot("food")
            page.locator('#tabs a[data-tab="home"]').click()
            expect(page.locator('#view [data-macro="kcal"]')).to_contain_text("721")   # Home summarises today
            shot("home")
            # Favourites with a category, one-tap add of the usual amount, and a recipe
            page.locator('#tabs a[data-tab="food"]').click()
            page.locator('[data-add="dinner"]').click()
            page.locator("#fq").fill("marmita")
            page.locator(".sheet .pick", has_text="Marmita frango e arroz").first.click()
            page.locator(".sheet").get_by_role("button", name="☆ Add to favourites").click()
            page.locator(".sheet").get_by_role("button", name="Protein", exact=True).click()
            expect(page.locator(".sheet [data-fav]")).to_contain_text("★ Protein")
            page.locator(".sheet").get_by_role("button", name="Back").click()
            page.locator("#fq").fill("")
            fav_head = page.locator(".sheet .fold-head", has_text="Favourites")
            expect(fav_head).to_have_attribute("aria-expanded", "false")          # folded by default, one line
            expect(page.locator(".sheet .pick", has_text="Marmita frango e arroz")).to_have_count(1)   # shown in Recent
            fav_head.click()
            expect(fav_head).to_have_attribute("aria-expanded", "true")
            # In Recent, and in Favourites too, which are always complete
            expect(page.locator(".sheet .pick", has_text="Marmita frango e arroz")).to_have_count(2)
            page.locator(".sheet [data-cat='Protein']").click()
            below = page.locator(".sheet .fold-head ~ .pick, .sheet .fold-head ~ * .pick", has_text="Marmita frango e arroz")
            expect(below).to_have_count(1)
            order = page.locator(".sheet h2, .sheet .fold-head").all_inner_texts()
            heads = [t for t in order if t.startswith(("Recent", "Favourites"))]
            assert heads[0].startswith("Recent"), order   # Recent above Favourites
            shot("food-favourites")
            page.locator(".sheet").get_by_role("button", name="Add 400 g of Marmita frango e arroz").first.click()
            expect(page.locator('#view [data-macro="kcal"]')).to_contain_text("1321")
            page.locator('[data-add="snack"]').click()
            page.get_by_role("button", name="New recipe").click()
            page.locator("#rn").fill("Batido de banana")
            page.locator("#rq").fill("banana")
            page.locator("[data-ih]", has_text="Banana").first.click()
            page.locator("[data-ig='0']").fill("120")
            expect(page.locator("#rs")).to_contain_text("Whole dish: 107 kcal")
            shot("recipe")
            page.get_by_role("button", name="Save recipe").click()
            expect(page.locator(".sheet h1")).to_contain_text("Batido de banana")
            expect(page.locator(".sheet")).to_contain_text("Recipe")
            page.locator(".sheet [data-add]").click()
            expect(page.locator("#view")).to_contain_text("Batido de banana")
            page.get_by_role("tab", name="Week").click()
            expect(page.locator("#view")).to_contain_text("Daily average")
            expect(page.locator("#view")).to_contain_text("1 logged day")
            expect(page.locator("#view")).to_contain_text("maintenance estimate needs about 2 weeks")
            shot("food-week")
            # A dinner eaten together: save it as a meal (shared) and copy it to Sam at 75%
            page.get_by_role("tab", name="Day").click()
            page.locator('[data-savemeal="snack"]').click()
            page.locator("#mn").fill("Batido da tarde")
            page.locator(".sheet").get_by_role("button", name="Save meal").click()
            page.locator('[data-share="snack"]').click()
            page.locator(".sheet").get_by_role("button", name="75%").click()
            page.locator(".sheet").get_by_role("button", name="Copy to Sam").click()
            expect(page.locator("#toast")).to_contain_text("Copied")
            # the saved meal is one tap away when adding food
            page.locator('[data-add="dinner"]').click()
            expect(page.locator(".sheet")).to_contain_text("Meals")
            shot("meals")
            page.locator(".sheet").get_by_role("button", name="Add Batido da tarde").click()
            expect(page.locator("#view")).to_contain_text("Batido de banana")
            # Body weight from Home
            page.locator('#tabs a[data-tab="home"]').click()
            page.locator("#view").get_by_role("button", name="Log weight").click()
            page.locator("#wk").fill("78,4")
            page.locator(".sheet").get_by_role("button", name="Save weight").click()
            expect(page.locator("#view")).to_contain_text("78.4 kg")
            page.locator("#view").get_by_role("link", name=re.compile("Weight")).click()
            expect(page.locator("#view")).to_contain_text("trend")
            expect(page.locator("#view")).not_to_contain_text("as my goal")      # goals are the person's own
            shot("weight")
            # Sets per muscle this week
            page.goto(base + "#/progress/muscles")
            expect(page.locator("#view")).to_contain_text("Chest")
            shot("muscles")
            # Accessibility floor on the main screens: nothing under 24 px, readable contrast, no sideways scroll
            for route_ in ("#/", "#/train", "#/food", "#/foodweek", "#/weight", "#/progress", "#/progress/history",
                           "#/progress/muscles", "#/progress/exercises", "#/routines", "#/me"):
                page.goto(base + route_)
                page.wait_for_timeout(400)
                found = page.evaluate(AUDIT_JS)
                problems = {k: v for k, v in found.items() if k in ("tiny", "contrast", "font", "overflow", "unnamed") and v}
                assert not problems, f"{route_}: {problems}"
            assert not errors, errors
            browser.close()
        live_scan_check(port, data, args.chrome)
        print("e2e OK")
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
