"""Automatic versioning from Conventional Commits.

  python tools/release.py plan [--force patch|minor|major]   -> prints bump=, version=, tag= (GitHub output format)
  python tools/release.py apply [--force ...]  -> also writes config.yaml, CHANGELOG.md, /tmp/release-notes.md

Rules (commits since the last vX.Y.Z tag):
  feat: ...            -> minor        fix: / perf: ...  -> patch
  type!: ... or "BREAKING CHANGE" in the body -> major (minor while the version is 0.x)
  docs/ci/test/chore/refactor/style/build, merges and non-conventional subjects -> no release
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "gym" / "config.yaml"
CHANGELOG = ROOT / "gym" / "CHANGELOG.md"
SUBJECT = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?(?P<bang>!)?: (?P<text>.+)$")
RANK = {"none": 0, "patch": 1, "minor": 2, "major": 3}
SECTIONS = {"feat": "Features", "fix": "Fixes", "perf": "Performance"}


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def last_tag():
    try:
        return git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*")
    except subprocess.CalledProcessError:
        return None


def commits(since):
    rng = f"{since}..HEAD" if since else "HEAD"
    raw = git("log", rng, "--no-merges", "--format=%s%x1f%b%x1e")
    return [tuple(c.strip().split("\x1f", 1)) for c in raw.split("\x1e") if c.strip()]


def classify(subject, body=""):
    """Returns (bump, type, text) for one commit."""
    m = SUBJECT.match(subject.strip())
    if not m:
        return "none", None, subject
    t = m["type"]
    if m["bang"] or "BREAKING CHANGE" in body:
        return "major", t, m["text"]
    return {"feat": "minor", "fix": "patch", "perf": "patch"}.get(t, "none"), t, m["text"]


def bump_version(version, bump):
    major, minor, patch = (int(x) for x in version.split("."))
    if bump == "major" and major == 0:
        bump = "minor"  # 0.x: breaking changes bump the minor
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    if bump == "patch":
        return f"{major}.{minor}.{patch + 1}"
    return version


def current_version():
    m = re.search(r'^version: "?([0-9]+\.[0-9]+\.[0-9]+)"?', CONFIG.read_text(), re.M)
    return m[1]


def plan(force=None):
    tag = last_tag()
    entries, bump = [], "none"
    for subject, *rest in commits(tag):
        b, t, text = classify(subject, rest[0] if rest else "")
        if RANK[b] > RANK[bump]:
            bump = b
        if t in SECTIONS or b == "major":
            entries.append((t, text, b == "major"))
    if force:
        bump = max(bump, force, key=RANK.get)
    base = tag[1:] if tag else current_version()
    return bump, bump_version(base, bump), entries


def notes(version, entries):
    lines = [f"## {version}"]
    for t, title in SECTIONS.items():
        items = [f"- {text[:1].upper()}{text[1:]}{' (breaking)' if brk else ''}" for typ, text, brk in entries if typ == t]
        if items:
            lines += [f"### {title}", *items]
    other = [f"- {text} (breaking)" for typ, text, brk in entries if brk and typ not in SECTIONS]
    if other:
        lines += ["### Other", *other]
    if len(lines) == 1:
        lines.append("- Maintenance release.")
    return "\n".join(lines) + "\n"


def apply(version, entries):
    cfg = CONFIG.read_text()
    CONFIG.write_text(re.sub(r'^version: .*$', f'version: "{version}"', cfg, count=1, flags=re.M))
    text = notes(version, entries)
    log = CHANGELOG.read_text()
    CHANGELOG.write_text(log.replace("# Changelog\n", f"# Changelog\n\n{text}", 1))
    Path("/tmp/release-notes.md").write_text(text)


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "plan"
    force = argv[argv.index("--force") + 1] if "--force" in argv else None
    if force and force not in ("patch", "minor", "major"):
        force = None
    bump, version, entries = plan(force)
    if cmd == "apply" and bump != "none":
        apply(version, entries)
    print(f"bump={bump}\nversion={version}\ntag=v{version}")


if __name__ == "__main__":
    main(sys.argv)
