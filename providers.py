"""Readers for the other coding agents AI Code Dash shows: OpenAI Codex and Google Antigravity.

Each find_*() lists the local files as path -> change key, and each parse_*() turns one file into the record
server.parse_file() makes for Claude Code, so server.Index treats them alike. The *_limits() functions ask the
tool's own CLI for the plan limits; no login token is read here. Standard library only, no import of server.py.
"""
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

CODEX = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
GEMINI = Path.home() / ".gemini"
AGY_DIRS = [GEMINI / d for d in ("antigravity", "antigravity-ide", "antigravity-cli")]
CLI_TIMEOUT = 45
# Every agy started here (bot.py too) inherits this: its background updater opens a console window of its own.
os.environ["AGY_CLI_DISABLE_AUTO_UPDATE"] = "true"


def blank():
    """An empty parsed file."""
    return {
        "session": None, "cwd": None, "title": None, "prompt": None, "branch": None,
        "entry": None, "first": None, "last": None, "turns": 0, "errors": 0,
        "sub": False, "msgs": [], "tools": Counter(), "skills": Counter(),
        "mcp": Counter(), "agents": Counter(), "apiErrors": [], "compactions": [], "costs": {},
        "turnTs": [], "errTs": [], "toolIds": {},   # when each prompt was typed; (time, tool) of each failed tool call
    }


def iter_json(path, tail_bytes=0):
    with open(path, "rb") as fh:
        if tail_bytes:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - tail_bytes))
            if size > tail_bytes:
                fh.readline()  # drop the partial first line
        for raw in fh:
            try:
                yield json.loads(raw)
            except ValueError:
                continue


def norm_model(m):
    return (m or "").split("/")[-1].replace(".", "-")


def touch(s, ts):
    """Widen the record's first / last time to ts."""
    s["first"], s["last"] = min(s["first"] or ts, ts), max(s["last"] or ts, ts)


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def stat_key(p):
    """(mtime, size), or None for a file that is gone."""
    try:
        st = p.stat()
    except OSError:
        return None
    return st.st_mtime, st.st_size


def listing(paths):
    return {p: key for p in paths if (key := stat_key(p))}


def drive(path):
    """d:\\x and D:\\x are one folder: show it with the capital letter."""
    return path[:1].upper() + path[1:] if path[1:2] == ":" else path


# ---------------------------------------------------------------- Codex

def find_codex():
    return listing(p for d in ("sessions", "archived_sessions") for p in (CODEX / d).glob("**/*.jsonl"))


_codex_titles = {"key": None, "map": {}}
_codex_titles_lock = threading.Lock()


def codex_title(sid):
    idx = CODEX / "session_index.jsonl"
    key = stat_key(idx)
    with _codex_titles_lock:
        if key != _codex_titles["key"]:
            titles = {}   # a renamed session is appended again: the last line wins
            if key:
                try:
                    for d in iter_json(idx):
                        if d.get("id") and d.get("thread_name"):
                            titles[d["id"]] = d["thread_name"]
                except OSError:
                    pass
            _codex_titles.update(key=key, map=titles)
        return _codex_titles["map"].get(sid)


def codex_text(item):
    return " ".join(c.get("text") or "" for c in item.get("content") or []).strip()


def parse_codex(path):
    s, model, effort = blank(), "?", None
    log = s["limitLog"] = []   # (time, window -> percent) for the history chart: each change, else every 15 minutes
    for d in iter_json(path):
        t, p, ts = d.get("type"), d.get("payload") or {}, d.get("timestamp")
        if ts and p.get("type") != "thread_settings_applied":   # also written when an old session is merely opened
            touch(s, ts)
        if t == "session_meta" and not s["session"]:
            s.update(session=p.get("id"), cwd=drive(p.get("cwd") or ""), entry=p.get("originator"),
                     branch=(p.get("git") or {}).get("branch"), sub="subagent" in str(p.get("source")))
        elif t == "turn_context":
            model, effort = norm_model(p.get("model")) or model, p.get("effort")
        elif t == "token_usage_record":   # one per response; input includes the cached part, output the reasoning
            u = p.get("usage") or {}
            r, w = u.get("cached_input_tokens", 0), u.get("cache_write_input_tokens", 0)
            s["msgs"].append((p.get("response_id"), ts, model, u.get("input_tokens", 0) - r - w,
                              u.get("output_tokens", 0), w, 0, r, u.get("reasoning_output_tokens", 0), effort))
        elif t == "event_msg" and p.get("type") == "token_count" and codex_windows([p.get("rate_limits") or {}]):
            # a snapshot without windows (another limit id, "premium") must not replace a real reading
            s["limits"] = {"plan": p["rate_limits"].get("plan_type"), "windows": codex_windows([p["rate_limits"]]), "at": ts}
            t, pct = datetime.fromisoformat(ts).timestamp(), percents(s["limits"])
            if not log or log[-1][1] != pct or t - log[-1][0] >= 900:
                log.append((t, pct))
        elif t == "compacted":
            s["compactions"].append({"t": ts, "trigger": "auto", "preTokens": None, "postTokens": None})
        elif t == "event_msg" and p.get("type") == "item_completed":
            item = p.get("item") or {}
            kind = item.get("type")
            if kind == "UserMessage":
                s["turns"] += 1
                s["turnTs"].append(ts)
                if not s["prompt"]:
                    s["prompt"] = html.unescape(codex_text(item))[:200]
            elif kind in ("FileChange", "WebSearch", "McpToolCall"):
                s["tools"][kind] += 1
                if kind == "McpToolCall":
                    srv = item.get("server") or "?"
                    s["mcp"][srv] += 1
                    if item.get("error") or item.get("status") == "failed":
                        s["errors"] += 1
                        s["errTs"].append((ts, f"mcp: {srv}"))
            elif kind == "CommandExecution":
                if item.get("status") == "failed" or item.get("exit_code") not in (None, 0):
                    s["errors"] += 1
                    s["errTs"].append((ts, "CommandExecution"))
        elif t == "response_item" and p.get("type") in ("function_call", "custom_tool_call"):
            name = p.get("name") or "?"
            s["tools"][name] += 1
            if name == "spawn_agent":
                try:
                    args = json.loads(p.get("arguments") or p.get("input") or "{}")
                except ValueError:
                    args = {}
                s["agents"][args.get("agent_type") or "subagent"] += 1
    s["title"] = codex_title(s["session"])
    return s


def codex_conversation(path, tail_bytes=0):
    """The session as server.conversation() lists one."""
    items = []
    for d in iter_json(path, tail_bytes):
        t, p = d.get("type"), d.get("payload") or {}
        add = lambda k, text, **kw: items.append({"k": k, "t": d.get("timestamp"), "text": text, **kw})
        if t == "response_item" and p.get("type") in ("function_call", "custom_tool_call"):
            add("tool", (p.get("input") or p.get("arguments") or "")[:300], name=p.get("name"))
        elif t == "event_msg" and p.get("type") == "item_completed":
            item = p.get("item") or {}
            kind = item.get("type")
            if kind == "UserMessage":
                add("user", html.unescape(codex_text(item))[:4000])
            elif kind == "AgentMessage":
                add("assistant", codex_text(item)[:6000])
            elif kind == "FileChange":
                add("tool", ", ".join(item.get("changes") or {}), name=kind)
            elif kind == "WebSearch":
                add("tool", item.get("query") or "", name=kind)
            elif kind == "McpToolCall":
                add("tool", f"{item.get('server')}/{item.get('tool')}", name=kind)
                if item.get("error"):
                    add("error", (item["error"].get("message") or "")[:600])
    return items


def codex_windows(limits):
    """The windows of rate-limit snapshots, from the app-server (camelCase) or the session logs (snake_case)."""
    out = []
    for lim in limits:
        for k in ("primary", "secondary"):
            w = lim.get(k)
            if not w:
                continue
            minutes, reset = w.get("windowDurationMins", w.get("window_minutes")), w.get("resetsAt", w.get("resets_at"))
            name = lim.get("limitName", lim.get("limit_name"))
            out.append({"kind": f"{lim.get('limitId', lim.get('limit_id'))}:{k}", "name": name, "minutes": minutes,
                        "pct": w.get("usedPercent", w.get("used_percent")), "resetsAt": reset and iso(reset)})
    return out


def percents(lim):
    return {w["kind"]: w["pct"] for w in lim["windows"]}


def cli(name):
    exe = shutil.which(name)
    if not exe:
        raise OSError(f"دستور {name} پیدا نشد")
    return exe


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def codex_limits():
    """The limits as `codex app-server` reports them: the Codex CLI asks with its own login, no model is called."""
    p = subprocess.Popen([cli("codex"), "-s", "read-only", "-a", "never", "app-server"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    timer = threading.Timer(CLI_TIMEOUT, p.kill)
    timer.start()
    try:
        def send(**d):
            p.stdin.write(json.dumps(d).encode() + b"\n")
            p.stdin.flush()
        send(id=0, method="initialize", params={"clientInfo": {"name": "aicodedash", "title": "AI Code Dash", "version": "1"}})
        for line in p.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("id") == 0:
                send(method="initialized", params={})
                send(id=1, method="account/rateLimits/read")
            elif d.get("id") == 1:
                if "error" in d:
                    raise ValueError(d["error"].get("message"))
                r = d["result"]
                limits = list((r.get("rateLimitsByLimitId") or {}).values()) or [r["rateLimits"]]
                return {"plan": r["rateLimits"].get("planType"), "windows": codex_windows(limits)}
        raise ValueError("codex پاسخی نداد")
    finally:
        timer.cancel()
        p.kill()
        p.wait()


# ---------------------------------------------------------------- Antigravity

def find_antigravity():
    """One file per conversation: the app and the IDE can both hold a copy of it, the newest one is read."""
    best = {}
    for p, key in listing(p for d in AGY_DIRS for p in (d / "conversations").glob("*.db")).items():
        key += stat_key(Path(f"{p}-wal")) or (0, 0)   # new steps wait there until SQLite merges them into the .db
        if p.stem not in best or key > best[p.stem][1]:
            best[p.stem] = (p, key)
    return dict(best.values())


def query(path, sql, *args):
    """Rows of a read-only query. Without a pending -wal the file is opened as immutable, so SQLite leaves no
    -wal / -shm files next to Antigravity's own."""
    wal = Path(f"{path}-wal")
    flag = "mode=ro" if wal.exists() and wal.stat().st_size else "immutable=1"
    db = sqlite3.connect(f"{Path(path).as_uri()}?{flag}", uri=True, timeout=1.5)
    try:
        return db.execute(sql, args).fetchall()
    finally:
        db.close()


def varint(b, i):
    r = s = 0
    while True:
        x = b[i]
        i += 1
        r |= (x & 127) << s
        s += 7
        if x < 128:
            return r, i


def message(b):
    """Fields of one protobuf message, number -> last value (int, or bytes for strings and sub-messages)."""
    i, out = 0, {}
    while i < len(b):
        key, i = varint(b, i)
        wire = key & 7
        if wire == 0:
            v, i = varint(b, i)
        else:
            n, i = varint(b, i) if wire == 2 else ({1: 8, 5: 4}[wire], i)
            v, i = b[i:i + n], i + n
        out[key >> 3] = v
    return out


_agy_summaries = {"key": None, "map": {}}
_agy_summaries_lock = threading.Lock()


def agy_summary(cid):
    """(title, first prompt, folder) of a conversation, cached across all AGY_DIRS by db/wal mtime."""
    files = [d / "conversation_summaries.db" for d in AGY_DIRS]
    key = tuple((stat_key(f), stat_key(Path(f"{f}-wal"))) for f in files)
    with _agy_summaries_lock:
        if key != _agy_summaries["key"]:
            out = {}
            for f in files:
                if not f.exists():
                    continue
                try:
                    rows = query(f, "select conversation_id, title, preview, workspace_uris from conversation_summaries")
                except sqlite3.Error:
                    continue
                for row_id, t, p, uris in rows:
                    prev_t, prev_p, prev_f = out.get(row_id, (None, None, None))
                    try:
                        uri = next(iter(json.loads(uris or "[]")), "")
                    except ValueError:
                        uri = ""
                    folder = drive(re.sub(r"^file:///(?=\w:)|^file://", "", unquote(uri))) if uri else None
                    out[row_id] = (prev_t or t, prev_p or p, prev_f or folder)
            _agy_summaries.update(key=key, map=out)
        return _agy_summaries["map"].get(cid, (None, None, None))


AGY_PROMPT, AGY_REPLY = 14, 15   # steps.step_type: a message the user typed, an answer of the model


def _agy_json(raw):
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def parse_antigravity(path):
    """A conversation's model calls, tools, MCP, skills, subagents and errors. The files have no published format;
    the field numbers below were worked out from real ones and checked against the totals Antigravity keeps per
    generation. None when nothing was said."""
    steps = query(path, "select step_type, metadata, error_details from steps order by idx")
    if not steps:
        return None
    labels = {}   # model number -> its name, e.g. "Gemini 3.8 Flash (High)"
    for (data,) in query(path, "select data from gen_metadata"):
        gen = message(message(data).get(1, b""))
        model = message(gen.get(4, b"")).get(1)
        if model and 21 in gen:
            labels[model] = gen[21].decode("utf-8", "replace")
    s = blank()
    s["session"], s["entry"] = path.stem, path.parent.parent.name
    s["title"], s["prompt"], s["cwd"] = agy_summary(path.stem)
    for kind, meta, err in steps:
        m = message(meta or b"")
        created = message(m.get(1, b"")).get(1)
        if not created:
            continue
        ts = iso(created)
        touch(s, ts)
        if kind == AGY_PROMPT:
            s["turns"] += 1
            s["turnTs"].append(ts)
        call = message(m.get(4, b""))   # 2 tool name, 3 its input as JSON
        tname, mcp_srv = None, None
        if 2 in call:
            tname = call[2].decode("utf-8", "replace")
            s["tools"][tname] += 1
            if tname == "call_mcp_tool" and 3 in call:
                mcp_srv = _agy_json(call[3]).get("ServerName")
                if mcp_srv:
                    s["mcp"][mcp_srv] += 1
            elif tname == "invoke_subagent":
                inp = _agy_json(call[3]) if 3 in call else {}
                s["agents"][inp.get("TypeName") or "subagent"] += 1
            elif tname == "read_file" and 3 in call and b"SKILL.md" in call[3]:
                inp = _agy_json(call[3])
                p = inp.get("Path") or inp.get("AbsolutePath") or ""
                if p.endswith("SKILL.md"):
                    s["skills"][Path(p).parent.name] += 1
        if err:
            s["errors"] += 1
            s["errTs"].append((ts, f"mcp: {mcp_srv}" if mcp_srv else (tname or "step")))
        u = message(m.get(9, b""))   # 1 model, 2 input, 3 output, 4 cache write, 5 cache read, 9 thinking, 11 response id
        if 11 in u:
            name, effort = re.fullmatch(r"(.*?)(?: \((.*)\))?", labels.get(u.get(1), f"model {u.get(1)}")).groups()
            model = re.sub(r"[ .]+", "-", name.lower())
            s["msgs"].append((u[11].decode("utf-8", "replace"), ts, model, u.get(2, 0), u.get(3, 0), u.get(4, 0), 0,
                              u.get(5, 0), u.get(9, 0), effort))
    return s


def agy_conversation(path, tail_bytes=0):
    """The conversation as server.conversation() lists one; with tail_bytes only its last steps."""
    steps = query(path, "select step_type, metadata, case when step_type in (14, 15) then step_payload end, error_details "
                        "from steps order by idx desc limit ?", 200 if tail_bytes else -1)
    items, text = [], lambda b: b.decode("utf-8", "replace").strip()
    for kind, meta, payload, err in reversed(steps):
        m, body = message(meta or b""), message(payload or b"")
        created = message(m.get(1, b"")).get(1)
        call = message(m.get(4, b""))   # 2 tool name, 3 its input as JSON; m[30] a short description of the call
        found = {"user": kind == AGY_PROMPT and text(message(body.get(19, b"")).get(2, b""))[:4000],
                 "assistant": kind == AGY_REPLY and text(message(body.get(20, b"")).get(1, b""))[:6000],
                 "tool": 2 in call and text(m.get(30) or call.get(3, b""))[:300],
                 "error": err and text(message(err).get(2, b""))[:600]}
        items += [{"k": k, "t": created and iso(created), "text": v, **({"name": text(call[2])} if k == "tool" else {})}
                  for k, v in found.items() if v]
    return items


class NoUsageCommand(ValueError):
    """This agy does not know /usage: it would send it to a model as a prompt, so it must not be asked again."""


AGY_MINUTES = {"weekly": 10080, "5h": 300, "five_hour": 300}


def agy_limits():
    """The limits as `agy -p /usage` reports them: answered by the CLI itself with its own login, no model is called."""
    exe = cli("agy")
    run = lambda *a: subprocess.run([exe, *a], stdin=subprocess.DEVNULL, capture_output=True, timeout=CLI_TIMEOUT,
                                    creationflags=NO_WINDOW)
    ver_out = run("--version").stdout.decode("utf-8", "replace")
    ver = re.search(r"(\d+)\.(\d+)\.(\d+)", ver_out)
    if not ver or tuple(map(int, ver.groups())) < (1, 1, 11):   # the first release with /usage in print mode
        raise NoUsageCommand("این نسخه agy دستور /usage ندارد؛ با agy update آن را به‌روز کنید")
    res = run("-p", "/usage", "--output-format", "json")
    out, err_txt = res.stdout.decode("utf-8", "replace").strip(), res.stderr.decode("utf-8", "replace").strip()
    start = out.find("{")
    try:
        j = json.loads(out[start:] if start >= 0 else out)
    except ValueError:
        why = (err_txt or out or f"exit {res.returncode}")[:180]
        raise ValueError(f"پاسخ agy قابل خواندن نبود: {why}")
    if (j.get("command") or {}).get("name") != "usage":
        raise NoUsageCommand("agy دستور /usage را نشناخت")
    groups = (j["command"].get("data") or {}).get("groups")
    if not groups:
        raise ValueError("agy لیمیتی برنگرداند (شبکه یا ورود به حساب)")
    return {"windows": [
        {"kind": b.get("id"), "name": g.get("name"), "minutes": AGY_MINUTES.get(b.get("window")),
         "pct": round(100 * (1 - b["remaining_fraction"]), 1), "resetsAt": b.get("reset_time")}
        for g in groups for b in g.get("buckets") or [] if b.get("remaining_fraction") is not None]}
