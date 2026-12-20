import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import release  # noqa: E402


@pytest.mark.parametrize("subject,body,bump", [
    ("feat: plate calculator", "", "minor"),
    ("fix(ui): finish re-renders", "", "patch"),
    ("perf: faster history", "", "patch"),
    ("feat!: new export format", "", "major"),
    ("refactor: tidy", "BREAKING CHANGE: removes /api/old", "major"),
    ("docs: features", "", "none"),
    ("chore(release): v1.2.3 [skip ci]", "", "none"),
    ("Random message", "", "none"),
])
def test_classify(subject, body, bump):
    assert release.classify(subject, body)[0] == bump


@pytest.mark.parametrize("version,bump,expected", [
    ("0.3.0", "patch", "0.3.1"), ("0.3.4", "minor", "0.4.0"), ("0.3.4", "major", "0.4.0"),
    ("1.2.3", "major", "2.0.0"), ("1.2.3", "none", "1.2.3"),
])
def test_bump(version, bump, expected):
    assert release.bump_version(version, bump) == expected


def test_plan_and_apply_in_a_repo(tmp_path, monkeypatch):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "gym").mkdir()
    (tmp_path / "gym" / "config.yaml").write_text('name: X\nversion: "0.3.0"\n')
    (tmp_path / "gym" / "CHANGELOG.md").write_text("# Changelog\n\n## 0.3.0\n- old\n")
    git("init", "-q", "-b", "main")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base")
    git("tag", "v0.3.0")
    for msg in ["docs: readme", "fix: comma in weights", "feat: notes import"]:
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", msg)
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.setattr(release, "CONFIG", tmp_path / "gym" / "config.yaml")
    monkeypatch.setattr(release, "CHANGELOG", tmp_path / "gym" / "CHANGELOG.md")
    bump, version, entries = release.plan()
    assert (bump, version) == ("minor", "0.4.0")
    release.apply(version, entries)
    assert 'version: "0.4.0"' in (tmp_path / "gym" / "config.yaml").read_text()
    log = (tmp_path / "gym" / "CHANGELOG.md").read_text()
    assert log.startswith("# Changelog\n\n## 0.4.0\n### Features\n- notes import\n### Fixes\n- comma in weights\n")
    assert "readme" not in log
    assert release.plan(force="patch")[0] == "minor"   # force never lowers
    git("tag", "v0.4.0")
    assert release.plan()[0] == "none"
    assert release.plan(force="patch")[1] == "0.4.1"
