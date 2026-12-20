"""End-to-end smoke test: a phone-sized browser logs a full workout, including a dropped connection.

Usage: python tests/e2e.py [--chrome /path/to/chrome] [--shots DIR]
Starts the app on a free port with a throwaway data folder, drives it with Playwright, exits non-zero on failure.
"""
import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome")
    ap.add_argument("--shots")
    args = ap.parse_args()
    port, data = free_port(), tempfile.mkdtemp()
    env = {**os.environ, "DATA_DIR": data, "GYM_USERS": "Filipe,Sofia"}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
                              cwd=ROOT / "gym", env=env)
    base = f"http://127.0.0.1:{port}/"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "healthz")
                break
            except OSError:
                time.sleep(0.2)
        with sync_playwright() as p:
            browser = p.chromium.launch(**({"executable_path": args.chrome} if args.chrome else {}))
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            shot = (lambda n: page.screenshot(path=f"{args.shots}/{n}.png")) if args.shots else (lambda n: None)

            page.goto(base)
            page.get_by_role("button", name="Filipe").click()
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
            expect(page.locator("#rest-next")).to_contain_text("Next: Bench Press, set 2, 62.5 × 5")
            expect(page.locator("tr.done")).to_have_count(1)
            page.locator("#rest").get_by_role("button", name="15 seconds more").click()
            assert page.evaluate("localStorage.getItem('gym.rest.1')") == "135"   # remembered for this exercise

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
            shot("unilateral")

            page.locator("#wnotes").fill("Felt strong")
            page.locator("#wnotes").blur()
            page.get_by_role("button", name="Finish").click()
            expect(page.locator(".wo-head")).to_contain_text("Close")
            shot("finished")
            page.get_by_role("link", name="History").click()
            expect(page.locator(".item")).to_have_count(1)
            expect(page.locator(".item")).to_contain_text("3 sets")
            page.get_by_role("link", name="Exercises").click()
            page.locator(".item", has_text="Bench Press").first.click()
            expect(page.locator(".records")).to_contain_text("62.5 kg")
            shot("exercise")
            assert not errors, errors
            browser.close()
        print("e2e OK")
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
