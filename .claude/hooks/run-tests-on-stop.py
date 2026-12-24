#!/usr/bin/env python3
"""SessionStart + Stop hook: run the unit tests of each changed platform, block the turn on failure.

SessionStart saves a content fingerprint of ios/ and android/. Stop runs the suites of any platform
whose fingerprint has moved since it was last settled (session start, a pass, or giving up).
A failure blocks the stop up to MAX_BLOCKS times per prompt; then the turn ends with a warning.
A missing toolchain never blocks. State and logs live in <git-dir>/claude-stop-tests/.
"""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PLATFORMS = ("ios", "android")
MAX_BLOCKS = 3
# Must stay below the Stop hook's `timeout` in settings.json: Claude Code discards the output of a
# hook that times out, so the turn would end unchecked. The override exists for testing this script.
SUITE_TIMEOUT = float(os.environ.get("STOP_TESTS_SUITE_TIMEOUT", 25 * 60))
STATE_MAX_AGE = 14 * 24 * 3600

FAILURE_LINE = re.compile(
    r"(?:^|\s)error: |^e: |recorded an issue|\bFAILED\b|^Failing tests:|^FAILURE:|AssertionError|What went wrong")
running = set()


class Unverified(Exception):
    """The suite cannot run on this machine."""


class SuiteFailed(Exception):
    pass


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=True, timeout=60).stdout


def find_root(cwd):
    """Git root of the session's current directory (follows worktrees), else the project directory."""
    for directory in (cwd, os.environ.get("CLAUDE_PROJECT_DIR")):
        if not directory:
            continue
        try:
            root = Path(os.fsdecode(git(directory, "rev-parse", "--show-toplevel")).rstrip("\n"))
        except (OSError, subprocess.SubprocessError):
            continue
        if all((root / p).is_dir() for p in PLATFORMS):
            return root
    return None


def fingerprint(root, platform):
    listed = git(root, "ls-files", "-z", "-co", "--exclude-standard", "--", platform)
    digest = hashlib.sha256()
    for name in sorted(set(listed.split(b"\0"))):
        if not name or name.endswith(b".md"):
            continue
        path = os.path.join(os.fsencode(root), name)
        try:
            content = os.readlink(path) if os.path.islink(path) else Path(os.fsdecode(path)).read_bytes()
        except OSError:
            continue  # deleted in the working tree
        digest.update(name + b"\0" + hashlib.sha256(content).digest())
    return digest.hexdigest()


def has_uncommitted_changes(root, platform):
    return bool(git(root, "status", "--porcelain", "-uall", "--", platform, ":(exclude,glob)**/*.md").strip())


def load_state(path):
    try:
        state = json.loads(path.read_text())
        baselines = state["baselines"]
        if isinstance(baselines, dict) and isinstance(state["blocks"], int):
            return state
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"baselines": {}, "blocks": 0}


def save_state(path, state):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state))
    temporary.replace(path)


def kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def on_terminate(signum, _frame):
    for process in list(running):
        kill_group(process)
    os._exit(128 + signum)


def run(command, cwd, log, deadline):
    """Run one step, appending its output to the log. Raise SuiteFailed on a non-zero exit or timeout."""
    log.write(("$ " + " ".join(command) + "\n").encode())
    log.flush()
    process = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=log,
                               stderr=subprocess.STDOUT, start_new_session=True)
    running.add(process)
    try:
        code = process.wait(timeout=max(0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        kill_group(process)
        process.wait()
        raise SuiteFailed("`%s` was stopped: the %s-minute limit ran out"
                          % (" ".join(command), round(SUITE_TIMEOUT / 60, 1)))
    finally:
        running.discard(process)
    if code != 0:
        raise SuiteFailed("`%s` exited with code %d" % (" ".join(command), code))


def works(*command):
    try:
        return subprocess.run(command, capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def newest_iphone():
    """UDID of an iPhone on the newest available iOS runtime (as in ci.yml, "Pick simulator")."""
    try:
        listing = subprocess.run(["xcrun", "simctl", "list", "devices", "available", "--json"],
                                 capture_output=True, check=True, timeout=120).stdout
        runtimes = json.loads(listing)["devices"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None
    # Plain "…iOS-27-3" only: device-specific runtimes look like "…iOS-27-2-iPhone19-4".
    ios = sorted((k for k in runtimes if re.search(r"\.iOS(-\d+)+$", k)),
                 key=lambda k: [int(p) for p in k.rsplit("iOS-", 1)[1].split("-")], reverse=True)
    for runtime in ios:
        for device in runtimes[runtime]:
            if device["name"].startswith("iPhone"):
                return device["udid"]
    return None


def test_ios(root, log, deadline):
    if not works("swift", "--version"):
        raise Unverified("Swift is not installed")
    run(["swift", "test"], root / "ios/Packages/CheckInCore", log, deadline)

    if not works("xcodebuild", "-version"):
        raise Unverified("Xcode is not installed, so only the CheckInCore package was tested")
    if not shutil.which("xcodegen"):
        raise Unverified("xcodegen is not installed, so only the CheckInCore package was tested")
    simulator = newest_iphone()
    if not simulator:
        raise Unverified("no iPhone simulator is available, so only the CheckInCore package was tested")
    run(["xcodegen", "generate"], root / "ios", log, deadline)
    run(["xcodebuild", "test", "-project", "CheckInSOS.xcodeproj", "-scheme", "CheckInSOS",
         "-destination", "platform=iOS Simulator,id=" + simulator, "-derivedDataPath", "build/DerivedData",
         "-skip-testing:CheckInSOSUITests", "CODE_SIGNING_ALLOWED=NO"], root / "ios", log, deadline)


def test_android(root, log, deadline):
    java_home = os.environ.get("JAVA_HOME")
    java = os.path.join(java_home, "bin", "java") if java_home else "java"
    if not works(java, "-version"):
        raise Unverified("no working Java found; set JAVA_HOME to a JDK 17+ "
                         "(for example under `env` in .claude/settings.local.json)")
    has_sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if not has_sdk and not (root / "android/local.properties").exists():
        raise Unverified("no Android SDK found; set ANDROID_HOME")
    run(["./gradlew", "test"], root / "android", log, deadline)


def test_platform(platform, root, log_path):
    """Return (outcome, detail), where outcome is "pass", "fail" or "unverified"."""
    suite = {"ios": test_ios, "android": test_android}[platform]
    try:
        with open(log_path, "wb") as log:
            suite(root, log, time.monotonic() + SUITE_TIMEOUT)
        return "pass", ""
    except Unverified as reason:
        return "unverified", str(reason)
    except SuiteFailed as failure:
        return "fail", str(failure)


def failure_report(platform, detail, log_path):
    lines = [l.rstrip()[:300] for l in log_path.read_text(errors="replace").splitlines() if l.strip()]
    matches = list(dict.fromkeys(l for l in lines if FAILURE_LINE.search(l) and not l.startswith("$ ")))
    return "## %s\n%s\n\nFailing lines:\n%s\n\nEnd of log:\n%s\n\nFull log: %s" % (
        platform, detail, "\n".join(matches[:25]) or "(none recognised)", "\n".join(lines[-15:]), log_path)


def on_stop(root, state, state_path, data):
    baselines = state["baselines"]
    if not data.get("stop_hook_active"):
        state["blocks"] = 0  # first stop since a new prompt

    current = {p: fingerprint(root, p) for p in PLATFORMS}
    for platform in PLATFORMS:
        if platform not in baselines:
            # No SessionStart baseline. "" never matches, so a commit can't hide untested changes.
            baselines[platform] = "" if has_uncommitted_changes(root, platform) else current[platform]
    changed = [p for p in PLATFORMS if baselines[p] != current[p]]
    save_state(state_path, state)
    if not changed:
        return {}

    logs = {p: state_path.with_name("%s-%s.log" % (state_path.stem, p)) for p in changed}
    with ThreadPoolExecutor(len(changed)) as pool:
        futures = {p: pool.submit(test_platform, p, root, logs[p]) for p in changed}
        results = {p: f.result() for p, f in futures.items()}

    failed = [p for p in changed if results[p][0] == "fail"]
    warnings = ["%s changes were not verified: %s." % (p, results[p][1])
                for p in changed if results[p][0] == "unverified"]
    give_up = bool(failed) and state["blocks"] >= MAX_BLOCKS
    for platform in changed:
        if results[platform][0] == "pass" or (give_up and platform in failed):
            baselines[platform] = current[platform]

    output = {}
    if give_up:
        warnings.insert(0, "Unit tests are STILL FAILING (%s) after %d attempts to fix them. Logs: %s" % (
            ", ".join(failed), MAX_BLOCKS, ", ".join(str(logs[p]) for p in failed)))
    elif failed:
        state["blocks"] += 1
        output["decision"] = "block"
        output["reason"] = (
            "Unit tests failed, so the turn can't end yet (block %d of %d).\n"
            "Fix the source code. Do not edit, skip, disable or delete tests to make them pass. If a failure "
            "does not come from your own changes, leave that work alone and tell the user about it.\n\n%s"
            % (state["blocks"], MAX_BLOCKS,
               "\n\n".join(failure_report(p, results[p][1], logs[p]) for p in failed)))
    if warnings:
        output["systemMessage"] = "\n".join(warnings)
    save_state(state_path, state)
    return output


def main():
    signal.signal(signal.SIGTERM, on_terminate)
    signal.signal(signal.SIGINT, on_terminate)
    data = json.load(sys.stdin)
    root = find_root(data.get("cwd"))
    if root is None:
        return {}
    directory = root / os.fsdecode(git(root, "rev-parse", "--git-dir")).rstrip("\n") / "claude-stop-tests"
    directory.mkdir(exist_ok=True)
    session = re.sub(r"[^\w-]", "_", str(data.get("session_id") or "unknown"))
    state_path = directory / (session + ".json")
    state = load_state(state_path)

    if data.get("hook_event_name") == "SessionStart":
        for old in directory.iterdir():
            if time.time() - old.stat().st_mtime > STATE_MAX_AGE:
                old.unlink()
        for platform in PLATFORMS:
            if platform not in state["baselines"]:  # resume and compaction keep the old baseline
                state["baselines"][platform] = fingerprint(root, platform)
        save_state(state_path, state)
        return {}
    return on_stop(root, state, state_path, data)


if __name__ == "__main__":
    try:
        result = main()
    except Exception as error:  # a bug here must never trap the session
        result = {"systemMessage": "run-tests-on-stop.py failed, so unit tests were not checked: %r" % error}
    if result:
        print(json.dumps(result))
