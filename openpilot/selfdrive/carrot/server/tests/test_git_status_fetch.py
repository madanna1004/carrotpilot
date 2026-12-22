import asyncio
import os
import subprocess
import time

from openpilot.selfdrive.carrot.server.services import git_status


def _git(cwd, *args):
  return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _repos(tmp_path):
  origin = tmp_path / "origin.git"
  work = tmp_path / "work"
  device = tmp_path / "device"
  _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
  _git(tmp_path, "clone", "-q", str(origin), str(work))
  _git(work, "config", "user.name", "t")
  _git(work, "config", "user.email", "t@example.invalid")
  (work / "a.txt").write_text("1")
  _git(work, "add", "a.txt")
  _git(work, "commit", "-qm", "first")
  _git(work, "push", "-q", "origin", "HEAD:main")
  _git(tmp_path, "clone", "-q", str(origin), str(device))
  return work, device


def test_fetch_writes_no_fetch_head_and_finds_new_commits(tmp_path, monkeypatch):
  work, device = _repos(tmp_path)
  monkeypatch.setattr(git_status, "REPO_DIR", str(device))
  monkeypatch.setattr(git_status, "_fetch_failures", 0)
  fetch_head = device / ".git" / "FETCH_HEAD"
  if fetch_head.exists():
    fetch_head.unlink()

  assert asyncio.run(git_status._read_status())["state"] == "ok"
  assert not fetch_head.exists()

  (work / "a.txt").write_text("2")
  _git(work, "commit", "-qam", "second")
  _git(work, "push", "-q", "origin", "HEAD:main")
  status = asyncio.run(git_status._read_status())
  assert status["state"] == "ok" and status["behind"] == 1
  assert status["target_head"] == _git(work, "rev-parse", "HEAD")
  assert not fetch_head.exists()


def test_stale_partial_packs_are_removed_and_fresh_ones_kept(tmp_path, monkeypatch):
  _, device = _repos(tmp_path)
  monkeypatch.setattr(git_status, "REPO_DIR", str(device))
  pack_dir = device / ".git" / "objects" / "pack"
  old = pack_dir / "tmp_pack_old123"
  fresh = pack_dir / "tmp_pack_new456"
  old.write_bytes(b"x" * 10)
  fresh.write_bytes(b"x" * 10)
  past = time.time() - git_status.STALE_FETCH_PACK_AGE - 60
  os.utime(old, (past, past))

  asyncio.run(git_status._read_status())
  assert not old.exists()
  assert fresh.exists()
  subprocess.run(["git", "fsck", "--no-progress"], cwd=device, check=True, capture_output=True)


def test_failed_fetches_back_off_and_success_resets(tmp_path, monkeypatch):
  _, device = _repos(tmp_path)
  monkeypatch.setattr(git_status, "REPO_DIR", str(device))
  monkeypatch.setattr(git_status, "_fetch_failures", 0)
  _git(device, "remote", "set-url", "origin", str(tmp_path / "missing.git"))

  delays = []
  for _ in range(7):
    assert asyncio.run(git_status._read_status())["state"] == "fetch_error"
    delays.append(git_status.next_poll_delay(60.0))
  assert delays[:5] == [120.0, 240.0, 480.0, 960.0, 1800.0]
  assert delays[-1] == git_status.FETCH_BACKOFF_MAX

  _git(device, "remote", "set-url", "origin", str(tmp_path / "origin.git"))
  assert asyncio.run(git_status._read_status())["state"] == "ok"
  assert git_status.next_poll_delay(60.0) == 60.0
