"""Claude via the local Claude Code CLI (your subscription login) with a hard daily budget."""
import glob
import json
import os
import re
import shutil
import subprocess

from . import db
from .config import LOCAL_DIR

SANDBOX = LOCAL_DIR / "llm_sandbox"   # empty cwd so no project files/CLAUDE.md are pulled in
SANDBOX.mkdir(exist_ok=True)


class BudgetExceeded(Exception):
    pass


class LLMError(Exception):
    pass


def _version_key(path: str):
    m = re.search(r"claude-code-(\d+)\.(\d+)\.(\d+)", path)
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def find_claude(setting: str = "auto") -> str:
    if setting and setting != "auto":
        return setting
    env = os.environ.get("CLAUDE_BIN")
    if env:
        return env
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    cands = glob.glob(os.path.expanduser("~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude"))
    cands += glob.glob(os.path.expanduser("~/.claude/local/claude"))
    if cands:
        return sorted(cands, key=_version_key)[-1]
    raise LLMError("Claude Code CLI not found. Set llm.claude_bin in config/settings.yaml or CLAUDE_BIN env var.")


def notify(title: str, message: str):
    try:
        safe = lambda s: s.replace('"', "'")
        subprocess.run(["osascript", "-e", f'display notification "{safe(message)}" with title "{safe(title)}"'],
                       timeout=5, capture_output=True)
    except Exception:
        pass


def budget_status(conn, budget: float) -> dict:
    spent = db.llm_spent_today(conn)
    return {"day": db.today(), "spent": round(spent, 4), "budget": budget,
            "pct": round(100 * spent / budget, 1) if budget else 0,
            "hit": spent >= budget, "hit_notified": db.kv_get(conn, "budget_hit_day") == db.today()}


def call(conn, prompt: str, *, system: str, model: str, purpose: str, budget: float, timeout: int = 300,
         claude_bin: str = "auto") -> str:
    spent = db.llm_spent_today(conn)
    if spent >= budget:
        if db.kv_get(conn, "budget_hit_day") != db.today():
            db.kv_set(conn, "budget_hit_day", db.today())
            notify("Job Hunter — LLM budget reached",
                   f"Used ${spent:.2f} of ${budget:.2f} today. AI scoring paused until tomorrow (or raise the budget).")
        raise BudgetExceeded(f"Daily LLM budget reached (${spent:.2f} / ${budget:.2f})")

    cmd = [find_claude(claude_bin), "-p", "--model", model, "--output-format", "json", "--max-turns", "1",
           "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
           "--system-prompt", system]
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, cwd=SANDBOX)
    except subprocess.TimeoutExpired as e:
        raise LLMError("Claude call timed out") from e
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise LLMError(f"Unexpected CLI output: {(proc.stdout or proc.stderr)[:300]}") from e

    usage = data.get("modelUsage") or {}
    inp = sum(v.get("inputTokens", 0) for v in usage.values())
    out = sum(v.get("outputTokens", 0) for v in usage.values())
    cache = sum(v.get("cacheCreationInputTokens", 0) + v.get("cacheReadInputTokens", 0) for v in usage.values())
    cost = float(data.get("total_cost_usd") or 0)
    ok = not data.get("is_error")
    conn.execute(
        "INSERT INTO llm_usage(ts, day, model, purpose, input_tokens, output_tokens, cache_tokens, cost_usd, ok) VALUES(?,?,?,?,?,?,?,?,?)",
        (db.now_iso(), db.today(), model, purpose, inp, out, cache, cost, int(ok)))
    conn.commit()
    if not ok:
        raise LLMError(f"Claude returned an error: {str(data.get('result'))[:300]}")
    return data.get("result") or ""


def extract_json(text: str):
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start = min([i for i in (text.find("["), text.find("{")) if i >= 0], default=-1)
    if start < 0:
        raise LLMError("No JSON in response")
    end = max(text.rfind("]"), text.rfind("}"))
    return json.loads(text[start:end + 1])
