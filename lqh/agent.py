"""Run a fresh review session through a documented provider CLI."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time

from . import ci, state
from .repository import LqhError

MAX_OUTPUT = 2_000_000
EXECUTABLES = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
TOKEN_FIELDS = (
    "input_tokens", "output_tokens", "cached_input_tokens", "cache_read_tokens",
    "cache_read_input_tokens", "cache_creation_input_tokens", "thinking_tokens", "total_tokens",
)
LOGIN = re.compile(r"not (?:logged in|authenticated)|(?:login|authentication) required|please (?:sign|log) in|\bunauthorized\b|\b401\b", re.I)
TRANSIENT = re.compile(r"\b(?:429|502|503|504)\b|temporarily unavailable|connection reset|rate limit", re.I)


def command(provider, executable, model, prompt):
    model_args = ["--model", model] if model else []
    if provider == "codex":
        return [executable, "-a", "never", "exec", "--json", "--ephemeral",
                "--sandbox", "read-only", "--skip-git-repo-check", *model_args, "-"], prompt
    if provider == "claude":
        return [executable, "-p", "--output-format", "json", "--tools", "",
                *model_args], prompt
    message = json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"
    return [executable, "--mode", "plan", "--input-format", "stream-json",
            "--output-format", "stream-json", *model_args], message


def parse_output(provider, output):
    if provider == "codex":
        events = [json.loads(line) for line in output.splitlines() if line.strip()]
        if not all(isinstance(event, dict) for event in events):
            raise ValueError("Invalid Codex event")
        completed = next(event for event in reversed(events) if event.get("type") == "turn.completed")
        message = next(event["item"]["text"] for event in reversed(events)
                       if event.get("type") == "item.completed"
                       and isinstance(event.get("item"), dict)
                       and event["item"].get("type") == "agent_message")
        envelope = completed
        session = next((event.get("thread_id") for event in events
                        if event.get("type") == "thread.started"), None)
    else:
        if provider == "antigravity":
            events = [json.loads(line) for line in output.splitlines() if line.strip()]
            envelope = next(event.get("result") for event in reversed(events)
                            if isinstance(event, dict) and event.get("event") == "result")
        else:
            envelope = json.loads(output)
        if not isinstance(envelope, dict):
            raise ValueError("Invalid provider response")
        if provider == "claude":
            if envelope.get("is_error"):
                raise ValueError("Claude returned an error")
            message = envelope.get("structured_output") or envelope.get("result")
            session = envelope.get("session_id")
        else:
            if envelope.get("status") != "SUCCESS":
                raise ValueError("Antigravity did not report success")
            message = envelope.get("structured_output") or envelope.get("response")
            session = envelope.get("conversation_id")
    if isinstance(message, str):
        wrapped = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", message.strip(), re.DOTALL)
        report = json.loads(wrapped[1] if wrapped else message)
    else:
        report = message
    if not isinstance(report, dict):
        raise ValueError("Review must be a JSON object")
    report.pop("_provider_model", None)
    reported_model = envelope.get("model")
    if provider == "codex" and not reported_model:
        reported_model = next((event["model"] for event in events if isinstance(event.get("model"), str)), None)
    if isinstance(reported_model, str) and reported_model.strip():
        report["_provider_model"] = reported_model.strip()
    raw_usage = envelope.get("usage")
    usage = {key: raw_usage[key] for key in TOKEN_FIELDS if isinstance(raw_usage, dict)
             and type(raw_usage.get(key)) is int and raw_usage[key] >= 0}
    return report, usage, session if isinstance(session, str) else None


@contextmanager
def job_lock(root, task_id, run_id):
    with (state.workspace(root) / f"agent-{task_id}.{run_id}.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
        else:
            import fcntl
        try:
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise LqhError("Agent run is already active") from exc
        yield


def query(root, task_id, run_id, stop=False):
    with state.database(root, write=stop) as db:
        task = state.load(db, task_id)
        job = task.get("agent_runs", {}).get(state.identifier(run_id))
        if job is None:
            raise LqhError(f"Unknown agent run {run_id}")
        if stop and job["status"] == "running":
            job["stop_requested"] = True
            state.save(db, task)
    return job


def kill_child(process):
    if os.name == "nt":
        system = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        taskkill = system / "System32" / "taskkill.exe"
        try:
            subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def invoke(argv, prompt, timeout, stopped):
    env = {key: value for key, value in os.environ.items()
           if key not in ("LQH_REDMINE_API_KEY", ci.KEY_VARIABLE)}
    with (
        tempfile.TemporaryDirectory(prefix="lqh-agent-") as cwd,
        tempfile.TemporaryFile() as stdin,
        tempfile.TemporaryFile() as stdout,
        tempfile.TemporaryFile() as stderr,
    ):
        stdin.write(prompt.encode("utf-8"))
        stdin.seek(0)
        try:
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=stdin, stdout=stdout,
                                       stderr=stderr, start_new_session=os.name != "nt")
        except OSError:
            return "unavailable", None, ""
        deadline = time.monotonic() + timeout
        try:
            while process.poll() is None:
                if stopped():
                    return "stopped", None, ""
                if time.monotonic() >= deadline:
                    return "timed-out", None, ""
                if max(os.fstat(stdout.fileno()).st_size, os.fstat(stderr.fileno()).st_size) > MAX_OUTPUT:
                    return "output-limit", None, ""
                time.sleep(0.1)
        except KeyboardInterrupt:
            return "stopped", None, ""
        finally:
            if process.poll() is None:
                kill_child(process)
        stdout.seek(0)
        stderr.seek(0)
        raw = stdout.read(MAX_OUTPUT + 1)
        errors = stderr.read(MAX_OUTPUT + 1)
        if max(len(raw), len(errors)) > MAX_OUTPUT:
            return "output-limit", process.returncode, ""
        output = raw.decode("utf-8", "replace")
        diagnostic = output[-4096:] + errors.decode("utf-8", "replace")[-4096:]
        if process.returncode == 0:
            return "completed", 0, output
        if LOGIN.search(diagnostic):
            return "login-required", process.returncode, ""
        if process.returncode == 75 or TRANSIENT.search(diagnostic):
            return "transient", process.returncode, ""
        return "provider-error", process.returncode, ""


def start(root, args, capture, save_review):
    task_id, run_id = state.identifier(args.task), state.identifier(args.run_id)
    if not 0 <= args.retries <= 5:
        raise LqhError("Agent retries must be between 0 and 5")
    executable = args.executable or EXECUTABLES[args.provider]
    if args.executable:
        executable = str(Path(executable).resolve())
    else:
        executable = shutil.which(executable) or executable
    if os.name == "nt" and Path(executable).suffix.lower() in (".cmd", ".bat"):
        raise LqhError("Use the provider's native executable on Windows or review interactively")
    with job_lock(root, task_id, run_id):
        with state.database(root, write=True) as db:
            task = state.load(db, task_id)
            fingerprint, prompt = capture(root, task, args)
            settings = {"provider": args.provider, "model": args.model, "reviewer": args.reviewer,
                        "executable": executable, "fingerprint": fingerprint,
                        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest()}
            runs = task.setdefault("agent_runs", {})
            job = runs.get(run_id)
            if job is not None:
                if job["settings"] != settings:
                    raise LqhError("Agent run settings or candidate changed. Use a new run ID")
                if job["status"] == "completed":
                    return job
                if not args.resume:
                    raise LqhError("Agent run already exists. Use --resume")
                if job["status"] == "running":
                    job["attempts"].append({"status": "interrupted", "exit_code": None})
            elif args.resume:
                raise LqhError("Cannot resume an unknown agent run")
            else:
                job = runs[run_id] = {"id": run_id, "settings": settings, "attempts": []}
            job.update(status="running", stop_requested=False)
            job.pop("error", None)
            job.pop("usage", None)
            job.pop("provider_session", None)
            state.save(db, task)

        argv, stdin = command(args.provider, executable, args.model, prompt)
        def stopped():
            return query(root, task_id, run_id)["stop_requested"]

        for attempt in range(args.retries + 1):
            result, code, output = ("stopped", None, "") if stopped() else invoke(argv, stdin, args.timeout, stopped)
            retry = result == "transient" and attempt < args.retries
            with state.database(root, write=True) as db:
                task = state.load(db, task_id)
                job = task["agent_runs"][run_id]
                if job["stop_requested"]:
                    result, retry = "stopped", False
                attempt_details = {}
                if result == "completed":
                    try:
                        report, usage, session = parse_output(args.provider, output)
                    except (ValueError, KeyError, StopIteration):
                        result = "invalid-output"
                    else:
                        job.update(usage=usage, provider_session=session)
                        attempt_details.update(usage=usage, provider_session=session)
                        try:
                            if getattr(args, "triage_review", False):
                                _, current_prompt = capture(root, task, args)
                                if current_prompt != prompt:
                                    raise LqhError("Triage input changed during the agent run. Start a new run")
                            review = save_review(root, task, args, fingerprint, report)
                        except LqhError as exc:
                            result = "review-rejected"
                            job["error"] = str(exc)
                        else:
                            job["review"] = review["review"]
                            job["review_recorded"] = review.get("recorded", True)
                            for field in ("verification", "triage"):
                                if field in review:
                                    job[field] = review[field]
                job["attempts"].append({"status": result, "exit_code": code, **attempt_details})
                job["status"] = "running" if retry else result
                state.save(db, task)
            if not retry:
                return job
            time.sleep(min(0.25 * 2 ** attempt, 2))
