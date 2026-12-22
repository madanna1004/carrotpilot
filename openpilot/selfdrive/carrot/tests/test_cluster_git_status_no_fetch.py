import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cluster"))

from cluster_git_status import GitBranchStatusProvider


def _git(cwd, *args):
  return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _commit(work, text):
  (work / "a.txt").write_text(text)
  _git(work, "add", "a.txt")
  _git(work, "commit", "-qm", text)
  _git(work, "push", "-q", "origin", "HEAD:main")


def _repos(tmp_path):
  origin = tmp_path / "origin.git"
  work = tmp_path / "work"
  device = tmp_path / "device"
  _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
  _git(tmp_path, "clone", "-q", str(origin), str(work))
  _git(work, "config", "user.name", "t")
  _git(work, "config", "user.email", "t@example.invalid")
  _commit(work, "first")
  _git(tmp_path, "clone", "-q", str(origin), str(device))
  fetch_head = device / ".git" / "FETCH_HEAD"
  if fetch_head.exists():
    fetch_head.unlink()
  return work, device


def _status(device):
  return GitBranchStatusProvider(device)._read_status()


def test_up_to_date_branch_is_ok_and_git_is_untouched(tmp_path):
  _, device = _repos(tmp_path)
  refs = _git(device, "show-ref")
  status = _status(device)
  assert (status.state, status.detail) == ("ok", "")
  assert _git(device, "show-ref") == refs
  assert not (device / ".git" / "FETCH_HEAD").exists()


def test_unfetched_remote_commits_show_pull_without_fetching(tmp_path):
  work, device = _repos(tmp_path)
  _commit(work, "second")
  refs = _git(device, "show-ref")
  status = _status(device)
  assert (status.state, status.detail) == ("pull", "git pull 가능")
  assert _git(device, "show-ref") == refs
  assert not (device / ".git" / "FETCH_HEAD").exists()


def test_commits_fetched_by_carrot_web_are_counted(tmp_path):
  work, device = _repos(tmp_path)
  _commit(work, "second")
  _commit(work, "third")
  _git(device, "fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main")
  status = _status(device)
  assert (status.state, status.detail) == ("pull", "git pull 가능 +2")


def test_deleted_remote_branch_is_reported(tmp_path):
  _, device = _repos(tmp_path)
  _git(device, "checkout", "-q", "-b", "gone")
  _git(device, "config", "branch.gone.remote", "origin")
  _git(device, "config", "branch.gone.merge", "refs/heads/gone")
  assert _status(device).state == "missing"
