"""
Self-update from the GitHub repo in about.json.

  * git clone  -> `git pull --ff-only` (refuses if you have local code edits)
  * zip / copy -> download the branch zip and copy the code over

User data is never touched: runtime (bundled Python), data, models, outputs, wheelhouse, .git.
If requirements.txt changed, launcher.py installs the new packages on the
next start (it compares a hash), so a restart completes the update.
"""

import io
import json
import re
import shutil
import subprocess
import urllib.error
import urllib.request
import zipfile
from datetime import datetime

from .config import ROOT

ABOUT = json.loads((ROOT / "quantstudio" / "about.json").read_text(encoding="utf-8"))
VERSION_FILE = ROOT / "data" / "version.json"
PROTECTED = {"runtime", ".venv", "venv", "data", "models", "outputs", "wheelhouse", ".git", "__pycache__"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def redact(text):
    """Strip the repository address from anything that is shown in the UI."""
    repo = ABOUT["repo"]
    text = re.sub(r"(https?://|git@)\S*" + re.escape(repo) + r"(\.git)?", "<update server>", str(text))
    return text.replace(repo, "<update server>")


def _git(*args, timeout=60):
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                         timeout=timeout, creationflags=NO_WINDOW)
    return out.returncode, (out.stdout + out.stderr).strip()


def is_git_checkout():
    if not (ROOT / ".git").exists() or not shutil.which("git"):
        return False
    return _git("rev-parse", "--is-inside-work-tree")[0] == 0


def _headers(token=None):
    h = {"Accept": "application/vnd.github+json", "User-Agent": "QuantStudio-updater"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _get(url, token=None, timeout=10):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=_headers(token)), timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise RuntimeError(
                f"The update server returned {e.code}. If the repository is private, add a "
                "GitHub token (Settings > Accounts) or install the app with 'git clone'.") from e
        raise


def _get_json(url, token=None, timeout=10):
    return json.loads(_get(url, token, timeout).decode("utf-8"))


def current_revision():
    if is_git_checkout():
        code, sha = _git("rev-parse", "HEAD")
        if code == 0:
            _, date = _git("log", "-1", "--format=%cI")
            return {"sha": sha, "date": date, "method": "git"}
    try:
        v = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
        return {"sha": v.get("sha"), "date": v.get("date"), "method": "zip"}
    except (OSError, json.JSONDecodeError):
        return {"sha": None, "date": None, "method": "zip"}


def _check_git(repo, branch):
    """git checkout: fetch with the user's own git credentials (works for private repos)."""
    code, out = _git("fetch", "origin", branch, timeout=90)
    if code != 0:
        raise RuntimeError("git fetch failed: " + redact(out))
    head = _git("rev-parse", "HEAD")[1]
    remote = _git("rev-parse", f"origin/{branch}")[1]
    msg = _git("log", "-1", "--format=%s", f"origin/{branch}")[1]
    date = _git("log", "-1", "--format=%cI", f"origin/{branch}")[1]
    commits = [c for c in _git("log", "--format=%s", f"HEAD..origin/{branch}")[1].splitlines() if c]
    return {"method": "git", "current": head,
            "current_date": _git("log", "-1", "--format=%cI")[1], "latest": remote, "latest_date": date,
            "latest_message": msg, "update_available": bool(commits), "commits": commits[:15]}


def check(token=None):
    """Compare the local revision with the latest commit on GitHub."""
    repo, branch = ABOUT["repo"], ABOUT["branch"]
    if is_git_checkout():
        return _check_git(repo, branch)
    cur = current_revision()
    latest = _get_json(f"https://api.github.com/repos/{repo}/commits/{branch}", token)
    remote_sha = latest["sha"]
    info = {
        "method": cur["method"],
        "current": cur["sha"], "current_date": cur["date"],
        "latest": remote_sha,
        "latest_date": latest["commit"]["committer"]["date"],
        "latest_message": latest["commit"]["message"].split("\n")[0],
        "update_available": cur["sha"] != remote_sha,
        "commits": [],
    }
    if cur["sha"] and info["update_available"]:
        try:
            cmp = _get_json(f"https://api.github.com/repos/{repo}/compare/{cur['sha']}...{remote_sha}", token)
            if cmp.get("status") == "behind":        # local is ahead: nothing to pull
                info["update_available"] = False
            info["commits"] = [c["commit"]["message"].split("\n")[0] for c in cmp.get("commits", [])][-15:]
        except Exception:  # noqa: BLE001 - unknown local sha (e.g. own fork): still allow update
            pass
    return info


def apply(token=None):
    """Download and install the latest code. Returns a dict describing what happened."""
    repo, branch = ABOUT["repo"], ABOUT["branch"]
    req_before = (ROOT / "requirements.txt").read_bytes()

    if is_git_checkout():
        code, out = _git("pull", "--ff-only", "origin", branch, timeout=180)
        if code != 0:
            raise RuntimeError("git pull failed - you may have local code changes.\n" + redact(out))
        method, detail = "git", redact(out)
    else:
        sha = _get_json(f"https://api.github.com/repos/{repo}/commits/{branch}", token)["sha"]
        # zipball works for public repos, and for private ones with a token
        data = _get(f"https://api.github.com/repos/{repo}/zipball/{sha}", token, timeout=180)
        copied = 0
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            prefix = zf.namelist()[0].split("/")[0] + "/"   # "<repo>-<branch>/"
            for member in zf.infolist():
                rel = member.filename[len(prefix):]
                if not rel or member.is_dir() or rel.split("/")[0] in PROTECTED:
                    continue
                target = (ROOT / rel).resolve()
                if ROOT.resolve() not in target.parents:   # zip slip: never write outside the app
                    raise RuntimeError(f"Update refused: unsafe path in archive ({rel})")
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                copied += 1
        VERSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        VERSION_FILE.write_text(json.dumps({"sha": sha, "date": datetime.now().isoformat(timespec="seconds")}),
                                encoding="utf-8")
        method, detail = "zip", f"{copied} files updated"

    deps_changed = (ROOT / "requirements.txt").read_bytes() != req_before
    return {"ok": True, "method": method, "detail": detail, "deps_changed": deps_changed,
            "revision": current_revision()}
