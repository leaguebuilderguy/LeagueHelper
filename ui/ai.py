"""Choose the AI provider and send one prompt: Gemini directly, or the OpenCode program.

OpenCode signs in by itself. LeagueHelper never reads or stores its logins; it
only starts the program, hands it the prompt and reads the answer.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

try:
    from . import gemini
except ImportError:
    import gemini

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROVIDERS = ("auto", "gemini", "opencode")
LEGACY_MODEL = "opencode-go/deepseek-v4.1-flash"
CLAUDE_MODEL = "claude-agent/haiku"
AGENT = "lol-coach"
# The prompt already carries every coaching rule, so the agent only has to stay out of the way.
AGENT_TEXT = """---
description: LeagueHelper live coach
mode: primary
permission:
  "*": deny
---
Answer only from the message, in exactly the output format it asks for. Use no tools.
"""
TEST_PROMPT = (
    "You coach a ranked League of Legends jungler. Game time 14:10. Dragon spawns at 15:20. "
    "Your team is 2 kills ahead, and the enemy jungler died 5 seconds ago with a 24 second respawn. "
    "Ward coverage and wave state are unknown. Answer with the line ===COACH===, then DO NOW: one "
    "sentence, WHY: one sentence, RISK: one sentence. Nothing else."
)
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*/[A-Za-z0-9._:/-]+(#[A-Za-z0-9_-]+)?$")
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def data_dir():
    return os.path.dirname(gemini.key_path())


def settings_path():
    return os.path.join(data_dir(), "ai_provider.json")


def read_settings():
    """{'provider', 'model'}; a missing or broken file means the automatic choice."""
    result = {"provider": "auto", "model": ""}
    try:
        with open(settings_path(), "r", encoding="utf-8-sig") as handle:
            saved = json.load(handle)
    except (OSError, ValueError):
        return result
    if isinstance(saved, dict):
        if saved.get("provider") in PROVIDERS:
            result["provider"] = saved["provider"]
        if isinstance(saved.get("model"), str) and _MODEL_RE.match(saved["model"]):
            result["model"] = saved["model"]
    return result


def write_settings(payload):
    if not isinstance(payload, dict) or payload.get("provider") not in PROVIDERS:
        raise ValueError("provider must be auto, gemini or opencode")
    model = payload.get("model", "")
    if not isinstance(model, str) or (model.strip() and not _MODEL_RE.match(model.strip())):
        raise ValueError("The model must look like claude-agent/haiku.")
    if payload["provider"] == "opencode" and not model.strip():
        model = CLAUDE_MODEL
    path = settings_path()
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump({"provider": payload["provider"], "model": model.strip()}, handle)
    os.replace(temp, path)
    return status()


def find_opencode():
    """The OpenCode command line program. The folder its own installer uses comes first."""
    name = "opencode.exe" if os.name == "nt" else "opencode"
    path = os.path.join(os.path.expanduser("~"), ".opencode", "bin", name)
    return path if os.path.isfile(path) else shutil.which("opencode")


def active():
    """'gemini', 'opencode' or None. AutoCoach.ps1 applies the same rule."""
    chosen = read_settings()["provider"]
    if chosen == "opencode":
        return "opencode"
    if gemini.has_key():
        return "gemini"
    return "opencode" if chosen == "auto" and find_opencode() else None


def opencode_model(fallback=""):
    """Dashboard choice, then LEAGUEHELPER_MODEL, then the caller's or coach_model.txt's model."""
    found = [read_settings()["model"], os.environ.get("LEAGUEHELPER_MODEL", "").strip(), fallback]
    try:
        with open(os.path.join(ROOT, "coach_model.txt"), "r", encoding="utf-8-sig") as handle:
            found += [line.strip() for line in handle if line.strip() and not line.startswith("#")][:1]
    except OSError:
        pass
    return next((model for model in found if model and _MODEL_RE.match(model)), LEGACY_MODEL)


def model_name():
    return opencode_model() if active() == "opencode" else gemini.MODEL


def status():
    saved = read_settings()
    return {"ok": True, "provider": saved["provider"], "model": saved["model"] or CLAUDE_MODEL,
            "active": active(), "opencodeFound": bool(find_opencode()), "geminiKey": gemini.has_key()}


def _kill_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        process.kill()
    process.wait()


def _run_opencode(args, text, timeout):
    exe = find_opencode()
    if not exe:
        raise RuntimeError("The OpenCode command line program is not installed. The desktop app alone is not enough.")
    # A folder of our own, so the agent needs no copying and no project files reach the AI.
    work = os.path.join(data_dir(), "opencode")
    agents = os.path.join(work, ".opencode", "agents")
    os.makedirs(agents, exist_ok=True)
    agent_file = os.path.join(agents, AGENT + ".md")
    try:
        with open(agent_file, "r", encoding="utf-8") as handle:
            current = handle.read()
    except OSError:
        current = None
    if current != AGENT_TEXT:
        with open(agent_file, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(AGENT_TEXT)
    env = dict(os.environ)
    # Claude Code installs here, and Windows does not always add it to PATH.
    env["PATH"] = env.get("PATH", "") + os.pathsep + os.path.join(os.path.expanduser("~"), ".local", "bin")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    # Files, not pipes: a helper process that keeps a pipe open must not block the answer.
    with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        source.write(text.encode("utf-8"))
        source.seek(0)
        process = subprocess.Popen([exe] + args, stdin=source, stdout=out, stderr=err,
                                   cwd=work, env=env, creationflags=flags)
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(process)
            raise RuntimeError("OpenCode did not answer within %d seconds." % timeout)
        out.seek(0)
        err.seek(0)
        answer = _ANSI_RE.sub("", out.read().decode("utf-8", "replace")).strip()
        problem = _ANSI_RE.sub("", err.read().decode("utf-8", "replace")).strip()
    if code != 0 or not answer:
        raise RuntimeError("OpenCode: %s" % (problem or "it returned no answer (exit code %s)" % code)[-400:])
    return answer


def _opencode(prompt, timeout, fallback_model=""):
    # --title: without it OpenCode spends a second AI call on naming the session.
    return _run_opencode(["run", "--standalone", "--model", opencode_model(fallback_model), "--agent", AGENT,
                          "--title", "LeagueHelper", "--archived"], str(prompt), timeout)


def generate(prompt, timeout=120, fallback_model=""):
    if active() == "opencode":
        return _opencode(prompt, timeout, fallback_model)
    return gemini.generate(prompt, timeout=timeout)


def test_opencode():
    """Time one real, short coaching answer through OpenCode."""
    started = time.monotonic()
    try:
        answer = _opencode(TEST_PROMPT, 90)
    except RuntimeError as exc:
        if "odel" not in str(exc):
            raise
        try:
            listed = _run_opencode(["models", "--standalone"], "", 30).split()
        except RuntimeError:
            listed = []
        names = [name for name in listed if name.startswith("claude-agent/")]
        raise RuntimeError(str(exc) + (" Available: " + ", ".join(names[:12]) if names else ""))
    return {"ok": True, "model": opencode_model(), "answer": answer[:600],
            "latencyMs": int((time.monotonic() - started) * 1000)}
