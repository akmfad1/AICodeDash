#!/usr/bin/env python3
"""AI Code Dash - a lightweight local dashboard for Claude Code usage.

Reads Claude Code's files under ~/.claude (stdlib only) and serves a Persian RTL page
plus a small JSON API on 127.0.0.1. Its outside requests: plan limits from
api.anthropic.com with Claude Code's login token, and the latest release number
from api.github.com (nothing is sent with it). Codex and Antigravity are read from
their own local files; their limits come from running their CLIs (providers.py).

    python server.py [--port 4848] [--open]
"""
import calendar
import ctypes
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.request
import webbrowser
import zlib
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import providers
from providers import iter_json, norm_model, touch

# The folder holding index.html, pricing.json and the local files; next to AICodeDash.exe in the packaged build.
HERE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
PROJECTS = CLAUDE / "projects"
CLAUDE_JSON = Path.home() / ".claude.json"
CREDS = CLAUDE / ".credentials.json"
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
TOKEN_URL = "https://platform.claude.com/v1/oauth/token"   # Claude Code's own OAuth refresh endpoint and client
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
VERSION = "0.6.0"   # release.bat refuses to publish any other number
REPO = "akmfad1/AICodeDash"
PRICING = {k: v for k, v in json.loads((HERE / "pricing.json").read_text("utf-8")).items() if not k.startswith("_")}
COMMAND_RE = re.compile(r"<command-name>/?([^<\s]+)</command-name>")
BLOCK = timedelta(hours=5)

# ---------------------------------------------------------------- parsing

def parse_ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone()
    except (AttributeError, ValueError):
        return None


def price_of(model):
    p = PRICING.get(model)
    if p or not model:
        return p
    # longest matching prefix handles dated or suffixed variants (e.g. gemini-4-neon-001)
    hit = max((k for k in PRICING if model.startswith(k + "-")), key=len, default=None)
    return PRICING.get(hit)


def cost_of(model, i, o, w5, w1, r):
    p = price_of(model)
    if not p:
        return 0.0
    pin, pout, pread = p
    return (i * pin + o * pout + w5 * pin * 1.25 + w1 * pin * 2 + r * pread) / 1e6


def tool_label(name, inp):
    """Short human summary of a tool call input."""
    inp = inp if isinstance(inp, dict) else {}
    for k in ("command", "file_path", "pattern", "skill", "url", "query", "description", "prompt"):
        v = inp.get(k)
        if isinstance(v, str) and v:
            return v[:300]
    return ""


def user_text(content):
    """Return (text, is_tool_result_only, error_count) for a user message."""
    if isinstance(content, str):
        return content, False, 0
    texts, results, errors = [], 0, 0
    for c in content or []:
        if c.get("type") == "text":
            texts.append(c.get("text", ""))
        elif c.get("type") == "tool_result":
            results += 1
            errors += 1 if c.get("is_error") else 0
    return "\n".join(texts), results > 0 and not texts, errors


def parse_file(path):
    s = providers.blank()
    s["sub"] = "subagents" in path.parts
    for d in iter_json(path):
        t = d.get("type")
        if t == "custom-title":
            s["title"] = d.get("customTitle") or s["title"]
            continue
        if t == "cost-state":   # Claude Code's own running totals, one set per process run
            s["costs"][d.get("startTime")] = d
            continue
        if d.get("subtype") == "api_error":   # one record per failed attempt
            s["apiErrors"].append((d.get("error") or {}).get("formatted") or "?")
        elif d.get("subtype") == "compact_boundary":
            meta = d.get("compactMetadata") or {}
            s["compactions"].append({"t": d.get("timestamp"), **{k: meta.get(k) for k in ("trigger", "preTokens", "postTokens")}})
        ts = d.get("timestamp")
        if ts:
            touch(s, ts)
        if d.get("cwd") and not s["cwd"]:
            s.update(cwd=d["cwd"], branch=d.get("gitBranch"), entry=d.get("entrypoint"))
        if d.get("sessionId") and not s["session"]:
            s["session"] = d["sessionId"]
        msg = d.get("message") or {}
        if t == "user" and not d.get("isMeta"):
            text, only_results, errs = user_text(msg.get("content"))
            s["errors"] += errs
            for c in msg.get("content") if errs else []:
                if c.get("type") == "tool_result" and c.get("is_error"):
                    s["errTs"].append((ts, s["toolIds"].get(c.get("tool_use_id"), "?")))
            for cmd in COMMAND_RE.findall(text):
                s["skills"][cmd] += 1
            if text and not only_results:
                s["turns"] += 1
                s["turnTs"].append(ts)
                if not s["prompt"] and not text.startswith("<"):
                    s["prompt"] = text[:200]
        elif t == "assistant":
            for c in msg.get("content") or []:
                if c.get("type") != "tool_use":
                    continue
                name, inp = c.get("name", ""), c.get("input") or {}
                s["tools"][name] += 1
                s["toolIds"][c.get("id")] = "mcp: " + name.split("__")[1] if name.startswith("mcp__") else name
                if name == "Skill" and inp.get("skill"):
                    s["skills"][inp["skill"]] += 1
                elif name.startswith("mcp__"):
                    s["mcp"][name.split("__")[1]] += 1
                elif name in ("Agent", "Task"):
                    s["agents"][inp.get("subagent_type") or "general-purpose"] += 1
            u, mid, model = msg.get("usage"), msg.get("id"), norm_model(msg.get("model"))
            if u and mid and model != "<synthetic>":
                cc = u.get("cache_creation") or {}
                w1 = cc.get("ephemeral_1h_input_tokens", 0)
                w5 = cc.get("ephemeral_5m_input_tokens", u.get("cache_creation_input_tokens", 0) - w1)
                s["msgs"].append((mid, ts, model, u.get("input_tokens", 0), u.get("output_tokens", 0),
                                  w5, w1, u.get("cache_read_input_tokens", 0),
                                  (u.get("output_tokens_details") or {}).get("thinking_tokens", 0),   # part of output
                                  d.get("effort") or d.get("perTurnEffort")))
                # advisor calls are billed apart: they appear only in usage.iterations, not in the totals above
                for n, it in enumerate(u.get("iterations") or []):
                    if it.get("type") == "advisor_message":
                        ac = it.get("cache_creation") or {}
                        a1 = ac.get("ephemeral_1h_input_tokens", 0)
                        a5 = ac.get("ephemeral_5m_input_tokens", it.get("cache_creation_input_tokens", 0) - a1)
                        s["msgs"].append((f"{mid}:adv{n}", ts, norm_model(it.get("model")), it.get("input_tokens", 0),
                                          it.get("output_tokens", 0), a5, a1, it.get("cache_read_input_tokens", 0), 0, None))
    return s


# ---------------------------------------------------------------- index

def find_claude_logs():
    return providers.listing(PROJECTS.glob("**/*.jsonl"))


CACHE = HERE / "index.cache.db"
CACHE_VER = 2   # bump whenever parsed record shape changes
_COUNTER_KEYS = ("tools", "skills", "mcp", "agents")
_cache_lock = threading.Lock()


def _cache_db():
    db = sqlite3.connect(str(CACHE), timeout=3)
    ver = db.execute("pragma user_version").fetchone()[0]
    if ver != CACHE_VER:
        db.execute("drop table if exists parsed")
        db.execute("create table parsed (src text, path text, key text, data blob, primary key (src, path))")
        db.execute(f"pragma user_version = {CACHE_VER}")
        db.commit()
    return db


def _pack(rec):
    if rec is None:
        return b""
    out = {k: dict(v) if k in _COUNTER_KEYS else v for k, v in rec.items()}
    return zlib.compress(json.dumps(out, ensure_ascii=False).encode("utf-8"), 1)


def _unpack(blob):
    if not blob:
        return None
    d = json.loads(zlib.decompress(blob).decode("utf-8"))
    for k in _COUNTER_KEYS:
        d[k] = Counter(d.get(k) or {})
    if "msgs" in d:
        d["msgs"] = [tuple(m) for m in d["msgs"]]
    if "errTs" in d:
        d["errTs"] = [tuple(e) for e in d["errTs"]]
    if "limitLog" in d:
        d["limitLog"] = [tuple(x) for x in d["limitLog"]]
    return d


class Index:
    def __init__(self, find=find_claude_logs, parse=parse_file, src="claude"):
        self.find, self.parse, self.src = find, parse, src   # find() -> {path: change key}; parse(path) -> record, None = nothing in it
        self.lock = threading.Lock()
        self.files = {}          # path -> (change key, parsed)
        self.loaded = False
        self.checked = 0
        self.sessions = {}
        self.msgs = []           # deduped, sorted: dict rows

    def _load_cache(self):
        self.loaded = True
        try:
            with _cache_lock:
                db = _cache_db()
                try:
                    rows = db.execute("select path, key, data from parsed where src = ?", (self.src,)).fetchall()
                finally:
                    db.close()
            for p_str, k_str, blob in rows:
                self.files[Path(p_str)] = (tuple(json.loads(k_str)), _unpack(blob))
        except Exception:
            pass

    def _save_cache(self, upserts, deleted):
        if not upserts and not deleted:
            return
        try:
            with _cache_lock:
                db = _cache_db()
                try:
                    if upserts:
                        db.executemany("insert or replace into parsed (src, path, key, data) values (?, ?, ?, ?)", upserts)
                    if deleted:
                        db.executemany("delete from parsed where src = ? and path = ?", [(self.src, str(p)) for p in deleted])
                    db.commit()
                finally:
                    db.close()
        except Exception:
            pass

    def refresh(self):
        with self.lock:
            if time.time() - self.checked < 3:
                return
            self.checked = time.time()
            if not self.loaded:
                self._load_cache()
            changed, upserts = False, []
            found = self.find()
            for p, key in found.items():
                if self.files.get(p, (None,))[0] != key:
                    try:
                        rec = self.parse(p)
                        self.files[p] = (key, rec)
                        upserts.append((self.src, str(p), json.dumps(list(key)), _pack(rec)))
                    except Exception as e:   # one unreadable file must not hide the rest; it is tried again when it changes
                        print(f"{p}: {e!r}", file=sys.stderr)
                        self.files[p] = (key, None)
                    changed = True
            gone = set(self.files) - set(found)
            for p in gone:
                del self.files[p]
                changed = True
            self._save_cache(upserts, gone)
            if changed or not self.sessions:
                self._rebuild()

    def _rebuild(self):
        sessions, msgs, seen = {}, [], set()
        for path, (_, f) in sorted(((p, x) for p, x in self.files.items() if x[1]), key=lambda kv: kv[1][1]["sub"]):
            sid = f["session"] or path.stem
            s = sessions.get(sid)
            if s is None:
                cwd = f["cwd"] or ""
                pk, pname = project_of(cwd)
                s = sessions[sid] = {
                    "id": sid, "src": self.src, "path": str(path), "cwd": cwd, "project": pk, "projectName": pname,
                    "title": f["title"], "prompt": f["prompt"], "branch": f["branch"], "entry": f["entry"],
                    "first": f["first"], "last": f["last"], "turns": 0, "errors": 0, "subagents": 0,
                    "files": [], "tools": Counter(), "skills": Counter(), "mcp": Counter(), "agents": Counter(),
                    "cost": 0.0, "tokens": 0, "calls": 0, "models": Counter(), "turnTs": [], "errTs": [],
                }
            s["files"].append(str(path))
            s["subagents"] += 1 if f["sub"] else 0
            s["title"] = s["title"] or f["title"]
            s["first"] = min(filter(None, [s["first"], f["first"]]), default=None)
            s["last"] = max(filter(None, [s["last"], f["last"]]), default=None)
            for k in ("turns", "errors"):
                s[k] += f[k] if not f["sub"] else 0
            s["turnTs"] += [] if f["sub"] else f["turnTs"]
            s["errTs"] += f["errTs"]
            for k in ("tools", "skills", "mcp", "agents"):
                s[k].update(f[k])
            for mid, ts, model, i, o, w5, w1, r, th, effort in f["msgs"]:
                if mid in seen:
                    continue
                seen.add(mid)
                c = cost_of(model, i, o, w5, w1, r)
                tok = i + o + w5 + w1 + r
                s["cost"] += c
                s["tokens"] += tok
                s["calls"] += 1
                s["models"][model] += tok
                dt = parse_ts(ts)
                if dt:
                    msgs.append({"t": dt, "s": sid, "m": model, "i": i, "o": o, "w": w5 + w1, "r": r,
                                 "tok": tok, "c": c, "sub": f["sub"], "adv": ":adv" in mid,
                                 "w1": w1, "th": th, "e": effort})
        msgs.sort(key=lambda m: m["t"])
        self.sessions, self.msgs = sessions, msgs


def project_of(cwd):
    p = cwd.replace("/", "\\").rstrip("\\")
    if "scratch-workspaces" in p.lower() or "\\appdata\\local\\temp" in p.lower():
        return "scratch", "بدون پوشه / موقت"
    if not p:
        return "unknown", "نامعلوم"
    return p.lower(), p


INDEX = Index(src="claude")   # Claude Code
SOURCES = {"claude": INDEX, "codex": Index(providers.find_codex, providers.parse_codex, "codex"),
           "antigravity": Index(providers.find_antigravity, providers.parse_antigravity, "antigravity")}


class AllTools:
    """Every tool's sessions and calls read as one Index ("all")."""
    def refresh(self):
        for ix in SOURCES.values():
            ix.refresh()
        self.sessions = {k: s for ix in SOURCES.values() for k, s in ix.sessions.items()}
        self.msgs = sorted((m for ix in SOURCES.values() for m in ix.msgs), key=lambda m: m["t"])


ALL = AllTools()

# ---------------------------------------------------------------- aggregates

def window(q):
    """(start, end) from ?days=N, ?from=YYYY-MM-DD&to=YYYY-MM-DD (local days, end inclusive)
    or ?period=plan (since the last plan renewal)."""
    if q.get("period") == "plan":
        renewal = parse_ts(read_local().get("renewal"))
        if not renewal:
            raise ValueError("تاریخ تمدید پلن ثبت نشده است (README، بخش تمدید پلن)")
        return period_start(renewal.astimezone(timezone.utc), datetime.now(timezone.utc)), None
    if q.get("from") and q.get("to"):
        day = lambda s: datetime.strptime(s, "%Y-%m-%d").astimezone()
        return day(q["from"]), day(q["to"]) + timedelta(days=1)
    days = int(q.get("days") or 0)
    return (datetime.now().astimezone() - timedelta(days=days) if days else None), None


def in_window(t, w):
    return (not w[0] or t >= w[0]) and (not w[1] or t < w[1])


def tok_sum(rows):
    out = {"input": 0, "output": 0, "cacheWrite": 0, "cacheRead": 0, "total": 0, "cost": 0.0, "calls": 0}
    for m in rows:
        out["input"] += m["i"]; out["output"] += m["o"]; out["cacheWrite"] += m["w"]
        out["cacheRead"] += m["r"]; out["total"] += m["tok"]; out["cost"] += m["c"]; out["calls"] += 1
    return out


def by_model(rows):
    models = defaultdict(list)
    for m in rows:
        models[(m["m"], m["adv"])].append(m)
    return sorted(({"model": k, "advisor": a, "known": bool(price_of(k)), **tok_sum(v)} for (k, a), v in models.items()),
                  key=lambda x: -x["total"])


def blocks_now(msgs):
    """ccusage-style 5-hour blocks: a block opens at the hour of its first message."""
    start, rows = None, []
    for m in msgs:
        if start is None or m["t"] >= start + BLOCK:
            start, rows = m["t"].replace(minute=0, second=0, microsecond=0), []
        rows.append(m)
    now = datetime.now().astimezone()
    if start is None or now >= start + BLOCK:
        return {"active": False}
    elapsed = max((now - start).total_seconds() / 60, 1)
    s = tok_sum(rows)
    return {"active": True, "start": start.isoformat(), "end": (start + BLOCK).isoformat(),
            "minutesLeft": int((start + BLOCK - now).total_seconds() // 60), "burnPerMin": s["total"] / elapsed, **s}


def overview(w, src="claude"):
    ix = ALL if src == "all" else SOURCES[src]
    rows = [m for m in ix.msgs if in_window(m["t"], w)]
    now = datetime.now().astimezone()
    today0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    daily, heat = defaultdict(lambda: [0.0, 0]), [[0] * 24 for _ in range(7)]
    for m in rows:
        d = daily[m["t"].strftime("%Y-%m-%d")]
        d[0] += m["c"]; d[1] += m["tok"]
        heat[(m["t"].weekday() + 2) % 7][m["t"].hour] += 1   # 0 = Saturday (Persian week)
    active = {m["s"] for m in rows}
    sess = [ix.sessions[s] for s in active]
    tools, skills, mcp, agents = Counter(), Counter(), Counter(), Counter()
    for s in sess:
        tools.update(s["tools"]); skills.update(s["skills"]); mcp.update(s["mcp"]); agents.update(s["agents"])
    own = {"bySource": {k: tok_sum(m for m in x.msgs if in_window(m["t"], w)) for k, x in SOURCES.items()}} if src == "all" else {
        "usage": limit_history(src, w)} if src != "claude" else {
        "usage": [[x["t"], (x.get("u") or {}).get("fh"), (x.get("u") or {}).get("sd")] for x in app_samples()
                  if in_window(datetime.fromtimestamp(x["t"] / 1000).astimezone(), w)],
        "defaults": {k: read_json(CLAUDE / "settings.json").get(k) for k in ("model", "advisorModel")},
    }
    return own | {
        "range": tok_sum(rows),
        "today": tok_sum(m for m in ix.msgs if m["t"] >= today0),
        "week": tok_sum(m for m in ix.msgs if m["t"] >= now - timedelta(days=7)),
        "month": tok_sum(m for m in ix.msgs if m["t"] >= now - timedelta(days=30)),
        "sessions": len(active), "projects": len({s["project"] for s in sess}),
        "turns": sum(s["turns"] for s in sess), "errors": sum(s["errors"] for s in sess),
        "daily": [{"day": k, "cost": v[0], "tokens": v[1]} for k, v in sorted(daily.items())],
        "heat": heat,
        "models": by_model(rows),
        "tools": tools.most_common(15), "skills": skills.most_common(),
        "mcp": mcp.most_common(15), "agents": agents.most_common(10),
        "firstDate": ix.msgs[0]["t"].isoformat() if ix.msgs else None,
    }


def session_row(s):
    return {k: s[k] for k in ("id", "src", "project", "projectName", "title", "prompt", "branch", "entry", "first",
                              "last", "turns", "errors", "subagents", "cost", "tokens", "calls")} | {
        "models": s["models"].most_common(), "topTools": s["tools"].most_common(5)}


def projects(w, ix=INDEX):
    out = {}
    for s in ix.sessions.values():
        if (w[0] and (not s["last"] or parse_ts(s["last"]) < w[0])) or (w[1] and (not s["first"] or parse_ts(s["first"]) >= w[1])):
            continue
        p = out.setdefault(s["project"], {"key": s["project"], "name": s["projectName"], "sessions": 0,
                                          "cost": 0.0, "tokens": 0, "calls": 0, "turns": 0, "last": None,
                                          "tools": Counter(), "skills": Counter(), "sources": set()})
        p["sessions"] += 1; p["cost"] += s["cost"]; p["tokens"] += s["tokens"]; p["calls"] += s["calls"]
        p["turns"] += s["turns"]; p["last"] = max(filter(None, [p["last"], s["last"]]), default=None)
        p["tools"].update(s["tools"]); p["skills"].update(s["skills"]); p["sources"].add(s["src"])
    rows = sorted(out.values(), key=lambda p: -p["cost"])
    for p in rows:
        p["tools"] = p["tools"].most_common(5); p["skills"] = p["skills"].most_common(5)
        p["sources"] = [k for k in SOURCES if k in p["sources"]]
    return rows


FA_LETTERS = "آابپتثجچحخدذرزژسشصضطظعغفقکگلمنوهی"   # plain code-point order puts پ چ ژ ک گ out of place
FA_ORDER = str.maketrans(FA_LETTERS, "".join(chr(0xE000 + n) for n in range(len(FA_LETTERS))))
SESSION_SORTS = {
    "title": lambda s: (s["title"] or s["prompt"] or s["id"]).strip().lower().translate(FA_ORDER),
    "project": lambda s: s["projectName"].lower(),
    "last": lambda s: s["last"] or "", "turns": lambda s: s["turns"], "cost": lambda s: s["cost"],
    "subagents": lambda s: s["subagents"],
}


def sessions(q, project, limit, sort="last", direction="desc", ix=INDEX):
    q = (q or "").lower()
    rows = [s for s in ix.sessions.values()
            if (not project or s["project"] == project)
            and (not q or q in " ".join(filter(None, [s["title"], s["prompt"], s["projectName"], s["id"]])).lower())]
    rows.sort(key=SESSION_SORTS["last"], reverse=True)   # newest first among equal values
    rows.sort(key=SESSION_SORTS.get(sort, SESSION_SORTS["last"]), reverse=direction != "asc")   # before the limit
    return {"total": len(rows), "rows": [session_row(s) for s in rows[:limit]]}


def conversation(path, tail_bytes=0):
    items = []
    for d in iter_json(path, tail_bytes):
        t, msg, ts = d.get("type"), d.get("message") or {}, d.get("timestamp")
        if t == "user" and not d.get("isMeta"):
            content = msg.get("content")
            text, only_results, _ = user_text(content)
            if isinstance(content, list):
                for c in content:
                    if c.get("type") == "tool_result" and c.get("is_error"):
                        body = c.get("content")
                        body = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
                        items.append({"k": "error", "t": ts, "text": body[:600]})
            if text and not only_results:
                items.append({"k": "user", "t": ts, "text": text[:4000]})
        elif t == "assistant":
            for c in msg.get("content") or []:
                if c.get("type") == "text" and c.get("text", "").strip():
                    items.append({"k": "assistant", "t": ts, "text": c["text"][:6000]})
                elif c.get("type") == "tool_use":
                    items.append({"k": "tool", "t": ts, "name": c.get("name"),
                                  "text": tool_label(c.get("name"), c.get("input"))})
    return items


TALK = {"claude": conversation, "codex": providers.codex_conversation, "antigravity": providers.agy_conversation}


def session_extra(ix, files, rows):
    """What only the session page shows: per-call details and what Claude Code itself logged."""
    parsed = [ix.files[Path(f)][1] for f in files]
    runs = {start: d for p in parsed for start, d in p["costs"].items()}   # last totals of each run; runs add up
    return {
        "cacheWrite1h": sum(m["w1"] for m in rows),
        "thinking": sum(m["th"] for m in rows),
        "peakContext": max((m["i"] + m["w"] + m["r"] for m in rows if not m["adv"]), default=0),
        "effort": Counter(m["e"] for m in rows if m["e"]).most_common(),
        "apiErrors": Counter(e for p in parsed for e in p["apiErrors"]).most_common(),
        "compactions": [c for p in parsed for c in p["compactions"]],
        "claude": {k: sum(d.get(k) or 0 for d in runs.values()) for k in (
            "totalCostUSD", "totalAPIDuration", "totalAPIDurationWithoutRetries", "totalToolDuration",
            "totalLinesAdded", "totalLinesRemoved")},
    }


def sub_entry(path):
    meta = read_json(Path(path).with_suffix(".meta.json"))
    return {"name": Path(path).stem, "items": len(conversation(path)),
            **{k: meta.get(k) for k in ("agentType", "description", "model")}}


def sub_detail(sid, name):
    """Conversation items of one subagent file belonging to session sid."""
    src, ix = next(((k, x) for k, x in SOURCES.items() if sid in x.sessions), (None, None))
    if not src:
        return None
    s = ix.sessions[sid]
    path = next((f for f in s["files"] if "subagents" in Path(f).parts and Path(f).stem == name), None)
    if not path:
        return None
    return {"src": src, "name": name, "items": TALK[src](path)}


def session_detail(sid):
    src, ix = next(((k, x) for k, x in SOURCES.items() if sid in x.sessions), (None, None))
    if not src:
        return None
    s = ix.sessions[sid]
    main = [f for f in s["files"] if "subagents" not in Path(f).parts]
    subs = [f for f in s["files"] if f not in main]
    rows = [m for m in ix.msgs if m["s"] == sid]
    return session_row(s) | {
        "src": src,
        "cwd": s["cwd"], "usage": tok_sum(rows), "modelUse": by_model(rows), "tools": s["tools"].most_common(), "skills": s["skills"].most_common(),
        "mcp": s["mcp"].most_common(), "agents": s["agents"].most_common(),
        "items": TALK[src](main[0]) if main else [],
        "subFiles": [sub_entry(f) for f in subs], "extra": session_extra(ix, s["files"], rows),
    }


# ---------------------------------------------------------------- config

def read_json(p):
    try:
        return json.loads(Path(p).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def frontmatter(p):
    meta = {}
    try:
        text = Path(p).read_text("utf-8", errors="replace")
    except OSError:
        return meta
    if text.startswith("---"):
        for line in text.split("---", 2)[1].splitlines():
            if ":" in line and not line.startswith(" "):
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip().strip("\"'")
    return meta


def skill_entry(p, source):
    m = frontmatter(p)
    return {"name": m.get("name") or Path(p).parent.name, "description": m.get("description", "")[:400],
            "source": source, "path": str(Path(p).parent)}


def mcp_entry(name, cfg, scope):
    # never expose env/headers: they may hold secrets
    return {"name": name, "scope": scope, "type": cfg.get("type", "stdio"),
            "target": cfg.get("url") or " ".join([cfg.get("command", "")] + [str(a) for a in cfg.get("args", [])])[:200]}


EFFORTS, BOOL = ("low", "medium", "high", "xhigh"), (True, False)
# What the dashboard may write to ~/.claude/settings.json: dotted path -> allowed values. Effort is saved per
# model because newer models ignore a top-level effortLevel in the user file. The bypassPermissions and dontAsk
# modes are left out on purpose: a web page should not be able to switch permission checks off.
CHOICES = {"model": ("opus", "sonnet", "haiku", "fable", "opusplan"), "advisorModel": ("opus", "sonnet", "fable"),
           **{f"modelSettings.{m}.effortLevel": EFFORTS for m in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2")},
           "permissions.defaultMode": ("default", "acceptEdits", "plan", "auto"), "switchModelsOnFlag": BOOL,
           "remoteControlAtStartup": BOOL, "autoUpdatesChannel": ("latest", "stable")}
OVERRIDES = ("ANTHROPIC_MODEL", "CLAUDE_CODE_EFFORT_LEVEL", "CLAUDE_CODE_DISABLE_ADVISOR_TOOL")


def installed_plugins():
    return read_json(CLAUDE / "plugins" / "installed_plugins.json").get("plugins", {})


def set_codex_setting(key, value):
    """Update one whitelisted top-level key in ~/.codex/config.toml, preserving comments and sections."""
    models = codex_models()
    allowed = {"model": tuple(models), "model_reasoning_effort": ("minimal", "low", "medium", "high", "xhigh")}.get(key, ())
    if not allowed or value is not None and (value not in allowed or not isinstance(value, str)):
        return {"error": "مقدار نامعتبر"}
    path = providers.CODEX / "config.toml"
    if not path.exists():
        return {"error": "فایل config.toml پیدا نشد"}
    lines = path.read_text("utf-8").splitlines(keepends=True)
    sec = next((i for i, l in enumerate(lines) if l.lstrip().startswith("[")), len(lines))
    pat = re.compile(rf"^\s*{re.escape(key)}\s*=")
    idx = next((i for i in range(sec) if pat.match(lines[i])), None)
    if value is None:
        if idx is not None:
            del lines[idx]
    else:
        entry = f'{key} = {json.dumps(value)}\n'
        if idx is not None:
            lines[idx] = entry
        else:
            lines.insert(sec, entry)
    tmp = path.with_name("config.toml.tmp")
    tmp.write_bytes("".join(lines).encode("utf-8"))
    os.replace(tmp, path)
    return {"ok": True}


def set_setting(d):
    """Set one whitelisted setting; value None removes it (tool's default).
    Supports Claude Code (~/.claude/settings.json) and Codex (~/.codex/config.toml)."""
    if d.get("src") == "codex":
        return set_codex_setting(d.get("key"), d.get("value"))
    key, value = d.get("key"), d.get("value")
    if key == "enabledPlugins":
        where, allowed = (key, d.get("plugin")), BOOL if d.get("plugin") in installed_plugins() else ()
    else:
        where, allowed = str(key).split("."), CHOICES.get(key, ())
    # the type check keeps 1 from passing as True
    if not allowed or value is not None and (value not in allowed or type(value) is not type(allowed[0])):
        return {"error": "مقدار نامعتبر"}
    path = CLAUDE / "settings.json"
    settings = node = json.loads(path.read_text("utf-8"))   # not read_json: writing back its {} would wipe the file
    *parents, name = where
    for part in parents:
        node = node.setdefault(part, {})
    if value is None:
        node.pop(name, None)
    else:
        node[name] = value
    tmp = path.with_name("settings.json.tmp")
    tmp.write_bytes((json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    os.replace(tmp, path)   # atomic: Claude Code watches this file
    return {"ok": True}


def saved_value(settings, key):
    for part in key.split("."):
        settings = (settings or {}).get(part)
    return settings


def read_toml(p):
    try:
        return tomllib.loads(Path(p).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def codex_models():
    d = read_json(providers.CODEX / "models_cache.json")
    ms = d.get("models") if isinstance(d, dict) else d
    return [m["slug"] for m in (ms or []) if isinstance(m, dict) and m.get("slug")]


def hook_status(hooks, want):
    cmds = "\n".join(h.get("command") or "" for h in hooks)
    return {name: needle in cmds for name, needle in want.items()}


def config_codex():
    cfg = read_toml(providers.CODEX / "config.toml")
    mcps = [mcp_entry(n, c, "global") for n, c in (cfg.get("mcp_servers") or {}).items() if isinstance(c, dict)]
    hooks = []
    for event, groups in (read_json(providers.CODEX / "hooks.json").get("hooks") or {}).items():
        for g in groups if isinstance(groups, list) else []:
            for h in g.get("hooks", []):
                hooks.append({"event": event, "matcher": g.get("matcher", ""), "type": h.get("type"),
                              "command": (h.get("command") or h.get("prompt") or "")[:300]})
    skills = [skill_entry(p, "codex") for p in sorted((providers.CODEX / "skills").glob("**/SKILL.md"))]
    shared = Path.home() / ".agents" / "skills"
    if shared.is_dir():
        skills += [skill_entry(p, "agents") for p in sorted(shared.glob("*/SKILL.md"))]
    agents_md = providers.CODEX / "AGENTS.md"
    models = codex_models()
    choices = {"model": models, "model_reasoning_effort": ["minimal", "low", "medium", "high", "xhigh"]}
    return {
        "src": "codex", "home": str(providers.CODEX), "choices": choices,
        "settings": {
            "values": {"model": cfg.get("model"), "model_reasoning_effort": cfg.get("model_reasoning_effort")},
            "sandbox": (cfg.get("windows") or {}).get("sandbox") or cfg.get("sandbox_mode"),
            "memories": (cfg.get("features") or {}).get("memories"),
            "trusted": len(cfg.get("projects") or {}),
        },
        "skills": skills, "plugins": [], "mcp": mcps, "hooks": hooks,
        "hookStatus": hook_status(hooks, {"PermissionRequest": "/api/hook/codex/permission", "Stop": "/api/hook/codex/stop"}),
        "memory": [], "agents": [], "commands": [],
        "docName": "AGENTS.md سراسری",
        "claudeMd": agents_md.read_text("utf-8", errors="replace") if agents_md.exists() else "",
    }


def config_antigravity():
    cfg_dir = providers.GEMINI / "config"
    cfg = read_json(cfg_dir / "config.json")
    skills, seen_s = [], set()
    def add_skills(root, source):
        if not root.is_dir():
            return
        for p in sorted(root.glob("*/SKILL.md")):
            ent = skill_entry(p, source)
            key = (source, ent["name"].lower()) if source == "builtin" else str(p.resolve()).lower()
            if key not in seen_s:
                seen_s.add(key)
                skills.append(ent)
    for e in read_json(cfg_dir / "skills.json").get("entries") or []:
        if isinstance(e, dict) and e.get("path"):
            add_skills(Path(e["path"]), "user")
    add_skills(Path.home() / ".agents" / "skills", "agents")
    for d in providers.AGY_DIRS:
        add_skills(d / "builtin" / "skills", "builtin")

    mcps, seen_m = [], set()
    for p in (cfg_dir / "mcp_config.json", providers.GEMINI / "antigravity" / "mcp_config.json"):
        for n, c in (read_json(p).get("mcpServers") or {}).items():
            if n not in seen_m and isinstance(c, dict):
                seen_m.add(n)
                mcps.append(mcp_entry(n, c, "global"))
    for d in providers.AGY_DIRS:
        mp = d / "mcp"
        if mp.is_dir():
            for sub in sorted(mp.iterdir()):
                if sub.is_dir() and sub.name not in seen_m:
                    seen_m.add(sub.name)
                    mcps.append({"name": sub.name, "scope": d.name, "type": "plugin/mcp", "target": str(sub)})

    hooks = []
    for group, events in (read_json(cfg_dir / "hooks.json") or {}).items():
        if not isinstance(events, dict):
            continue
        for event, items in events.items():
            for h in items if isinstance(items, list) else []:
                if isinstance(h, dict):
                    hooks.append({"event": event, "matcher": group, "type": h.get("type"),
                                  "command": (h.get("command") or h.get("prompt") or "")[:300]})

    plugins = [{"id": name, "enabled": bool((v or {}).get("enabled")), "skills": 0, "commands": 0, "agents": 0}
               for name, v in (cfg.get("plugins") or {}).items() if isinstance(v, dict)]
    for e in read_json(cfg_dir / "plugins.json").get("entries") or []:
        if isinstance(e, dict) and e.get("path"):
            plugins.append({"id": Path(e["path"]).name, "enabled": True, "skills": 0, "commands": 0, "agents": 0,
                            "updatedAt": None, "path": e["path"]})

    gemini_md = providers.GEMINI / "GEMINI.md"
    us = cfg.get("userSettings") or {}
    return {
        "src": "antigravity", "home": str(providers.GEMINI), "choices": {},
        "settings": {"readonly": {k: v for k, v in us.items() if isinstance(v, (str, int, float, bool))}},
        "skills": skills, "plugins": plugins, "mcp": mcps, "hooks": hooks,
        "hookStatus": hook_status(hooks, {"Stop": "/api/hook/antigravity/stop"}),
        "memory": [], "agents": [], "commands": [],
        "docName": "GEMINI.md سراسری",
        "claudeMd": gemini_md.read_text("utf-8", errors="replace") if gemini_md.exists() else "",
    }


def config(src="claude"):
    if src == "codex":
        return config_codex()
    if src == "antigravity":
        return config_antigravity()
    settings = read_json(CLAUDE / "settings.json")
    cj = read_json(CLAUDE_JSON)
    installed = installed_plugins()
    enabled = settings.get("enabledPlugins", {})

    skills = [skill_entry(p, "user") for p in sorted((CLAUDE / "skills").glob("*/SKILL.md"))]
    plugins = []
    for pid, versions in installed.items():
        v = versions[-1] if versions else {}
        root = Path(v.get("installPath", ""))
        pskills = [skill_entry(p, pid) for p in sorted(root.glob("skills/*/SKILL.md"))] if root.is_dir() else []
        skills += pskills
        plugins.append({"id": pid, "version": v.get("version"), "enabled": bool(enabled.get(pid)),
                        "installedAt": v.get("installedAt"), "updatedAt": v.get("lastUpdated"),
                        "skills": len(pskills),
                        "commands": len(list(root.glob("commands/*.md"))) if root.is_dir() else 0,
                        "agents": len(list(root.glob("agents/*.md"))) if root.is_dir() else 0})

    mcps = [mcp_entry(n, c, "global") for n, c in (cj.get("mcpServers") or {}).items()]
    for proj, pc in (cj.get("projects") or {}).items():
        mcps += [mcp_entry(n, c, proj) for n, c in (pc.get("mcpServers") or {}).items()]

    hooks = []
    for event, groups in (settings.get("hooks") or {}).items():
        for g in groups:
            for h in g.get("hooks", []):
                hooks.append({"event": event, "matcher": g.get("matcher", ""), "type": h.get("type"),
                              "command": (h.get("command") or h.get("prompt") or "")[:300]})

    memory = []
    for p in sorted(PROJECTS.glob("*/memory/*.md")):
        if p.name != "MEMORY.md":
            memory.append({"project": p.parent.parent.name, "name": p.stem, "description": frontmatter(p).get("description", "")})

    claude_md = CLAUDE / "CLAUDE.md"
    perms = settings.get("permissions") or {}
    return {
        "src": "claude", "home": str(CLAUDE),
        "choices": CHOICES,
        "settings": {"values": {k: saved_value(settings, k) for k in CHOICES}, "effort": settings.get("effortLevel"),
                     "overrides": [k for k in OVERRIDES if os.environ.get(k) or k in (settings.get("env") or {})],
                     "allow": len(perms.get("allow", [])), "deny": len(perms.get("deny", []))},
        "skills": skills, "plugins": plugins, "mcp": mcps, "hooks": hooks,
        "hookStatus": hook_status(hooks, {"PermissionRequest": "/api/hook/permission", "Stop": "/api/hook/stop"}),
        "memory": memory,
        "agents": [skill_entry(p, "user") for p in sorted((CLAUDE / "agents").glob("*.md"))],
        "commands": [p.stem for p in sorted((CLAUDE / "commands").glob("*.md"))],
        "docName": "CLAUDE.md سراسری",
        "claudeMd": claude_md.read_text("utf-8", errors="replace") if claude_md.exists() else "",
    }


def run_dirs(ix=INDEX):
    """Folders the selected tool has worked in, most recently used first (where the dashboard can start a run)."""
    seen = {}
    for x in sorted(ix.sessions.values(), key=lambda x: x["last"] or "", reverse=True):
        if x["cwd"] and x["cwd"].lower() not in seen and Path(x["cwd"]).is_dir():
            seen[x["cwd"].lower()] = x["cwd"]
    return list(seen.values())


def run_tool(d):
    """Open interactive Claude Code, Codex or Antigravity in a new console window in d["cwd"], with d["prompt"]."""
    from bot import NO_CLAUDE, find_claude   # bot imports this module; import late
    src = d.get("src") or "claude"
    if src not in SOURCES:
        return {"error": "ابزار نامعتبر"}
    cwd, prompt = str(d.get("cwd") or ""), str(d.get("prompt") or "").strip()
    if not Path(cwd).is_dir():
        return {"error": "پوشه پیدا نشد"}
    try:
        exe = find_claude() if src == "claude" else providers.cli("codex" if src == "codex" else "agy")
    except OSError as e:
        return {"error": str(e)}
    # A batch file (npm's .cmd) goes through cmd.exe, where quoting does not stop these from running commands.
    if exe.lower().endswith((".cmd", ".bat")) and set(prompt) & set('"&|<>^%!\r\n'):
        return {"error": 'با فایل .cmd این نویسه‌ها در دستور مجاز نیست: " & | < > ^ % ! و خط تازه'}
    args = [exe] + ((["--", prompt] if src == "claude" else [prompt]) if prompt else [])
    try:
        subprocess.Popen(args, cwd=cwd, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    except FileNotFoundError:
        return {"error": NO_CLAUDE if src == "claude" else f"دستور {exe} پیدا نشد"}
    return {"ok": True}


# ---------------------------------------------------------------- plan limits

LOCAL = HERE / "local.json"     # machine-local state (not in git): last good plan reading, bot alert switch


_local_lock = threading.Lock()


def read_local():
    with _local_lock:
        return read_json(LOCAL)


def save_local(**kv):
    with _local_lock:   # a read during another thread's write sees an empty file and would drop its keys
        tmp = LOCAL.with_name(LOCAL.name + ".tmp")
        tmp.write_text(json.dumps({**read_json(LOCAL), **kv}, ensure_ascii=False), "utf-8")
        os.replace(tmp, LOCAL)


_limits = {"until": 0, "v": None, "ok": None, "fails": 0, "read": 0, "seen": 0}
_limits_lock = threading.Lock()
SNAPSHOT = HERE / "statusline.json"   # written by statusline.py with the limits Claude Code itself last received
APP_USAGE = Path(os.environ.get("APPDATA") or Path.home()) / "Claude" / "plan-usage-history.json"   # the Claude app's own samples
IDLE_MAX = 1800   # read the server at least this often even with no local use: claude.ai and other machines count too


def plan_limits(force=False):
    """5-hour / weekly plan usage as the Claude app shows it. First choice is what Claude Code passed its status
    line (statusline.py) in the last 5 minutes, or what the Claude desktop app last sampled, if newer than the
    last reading: no request at all. Otherwise the local OAuth token is sent only to
    api.anthropic.com (read-only); it is never returned to the page. The server is asked again only after 5
    minutes and only if the local logs have a new message or a window has reset since the last reading (at
    least every 30 minutes). When a read fails the last good reading is kept (with "stale", also across
    restarts via local.json). The endpoint is rate-limited per account and Claude Code / the Claude app poll it
    too, so each 429 in a row doubles the wait (Retry-After, at least 5 minutes, at most 1 hour)."""
    with _limits_lock:
        if _limits["ok"] is None:   # after a restart: the saved reading, and its time so an older sample can't replace it
            _limits["ok"] = read_local().get("limits")
            at = parse_ts((_limits["ok"] or {}).get("at"))
            _limits["read"] = at.timestamp() if at else 0
        if force:
            _limits["until"] = 0
        return _plan_limits(force)


def app_samples():
    """The Claude desktop app's plan usage samples for this account, oldest first: {t (ms), u: {fh, sd}}."""
    org = (read_json(CLAUDE_JSON).get("oauthAccount") or {}).get("organizationUuid")
    return sorted((x for x in read_json(APP_USAGE).get("samples") or [] if x.get("t") and (not org or x.get("org") in (org, None))),
                  key=lambda x: x["t"])


def from_app(ok):
    """The newest 5-hour / weekly percentages the Claude desktop app sampled (about every 15 minutes while it is
    open), as (time, windows). The file has no reset times: they come from the last reading while still ahead;
    a passed weekly reset moves on by whole weeks, a passed 5-hour one is unknown until the next reading."""
    samples = app_samples()
    if not samples:
        return None
    at, u = samples[-1]["t"] / 1000, samples[-1].get("u") or {}
    old = {w["kind"]: w.get("resetsAt") for w in ok.get("windows", [])}
    wins = []
    for k, kind, group in (("fh", "session", "session"), ("sd", "weekly_all", "weekly")):
        if u.get(k) is None:
            continue
        reset = old.get(kind) and parse_ts(old[kind])
        if reset and reset.timestamp() <= at:
            reset = reset + timedelta(weeks=(at - reset.timestamp()) // 604800 + 1) if group == "weekly" else None
        wins.append({"kind": kind, "group": group, "pct": u[k], "resetsAt": reset and reset.isoformat()})
    return wins and (at, wins)


def from_statusline():
    """The 5-hour / weekly windows from statusline.json if under 5 minutes old, as (time, windows)."""
    j, now = read_json(SNAPSHOT), time.time()
    if now - (j.get("at") or 0) > 300:
        return None
    wins = []
    for k, kind, group in (("five_hour", "session", "session"), ("seven_day", "weekly_all", "weekly")):
        x = (j.get("rate_limits") or {}).get(k) or {}
        if x.get("used_percentage") is not None and (x.get("resets_at") or 0) > now:
            wins.append({"kind": kind, "group": group, "pct": x["used_percentage"],
                         "resetsAt": datetime.fromtimestamp(x["resets_at"]).astimezone().isoformat()})
    return wins and (j["at"], wins)


def last_msg(ix=INDEX):
    ix.refresh()
    return ix.msgs[-1]["t"].timestamp() if ix.msgs else 0


def _plan_limits(force=False):
    ok = _limits["ok"] or {}
    snaps = [(*x, src) for x, src in ((from_statusline(), "statusline"), (from_app(ok), "app")) if x]
    snap = max(snaps, key=lambda x: x[0], default=None)
    if snap and snap[0] > _limits["read"]:   # newer than any reading: it becomes the reading
        at, wins, src = snap
        kinds = {w["kind"] for w in wins}   # the server's other windows (Opus, Sonnet) and plan are kept
        v = {**ok, "plan": ok.get("plan") or (read_json(CREDS).get("claudeAiOauth") or {}).get("subscriptionType"),
             "windows": wins + [w for w in ok.get("windows", []) if w["kind"] not in kinds],
             "at": datetime.fromtimestamp(at).astimezone().isoformat(), "source": src}
        _limits.update(until=time.time() + 300, v=v, ok=v, read=at, seen=last_msg())
        save_local(limits=v)
        return v
    if not force and time.time() < _limits["until"]:
        return _limits["v"]
    seen = last_msg()
    if (not force and ok and time.time() - _limits["read"] < IDLE_MAX and seen <= _limits["seen"]
            and not any(w.get("resetsAt") and parse_ts(w["resetsAt"]).timestamp() <= time.time() for w in ok.get("windows", []))):
        _limits.update(until=time.time() + 300, v=ok)   # nothing used since the last reading: it still holds
        return ok
    ttl, oauth, err = 300, read_json(CREDS).get("claudeAiOauth") or {}, None
    if not oauth.get("accessToken"):
        err = "توکن ورود Claude Code پیدا نشد"
    elif oauth.get("expiresAt", 0) / 1000 < time.time() + 60:
        oauth, err = refresh_token(oauth)
    if not err:
        req = urllib.request.Request(USAGE_URL, headers={
            "Authorization": "Bearer " + oauth["accessToken"], "anthropic-beta": "oauth-2025-04-20",
            "User-Agent": "aicodedash"})
        try:
            j = json.loads(urllib.request.urlopen(req, timeout=10).read())
            wins = [{"kind": x.get("kind"), "group": x.get("group"), "pct": x.get("percent"),
                     "resetsAt": x.get("resets_at"), "severity": x.get("severity")} for x in j.get("limits") or []]
            for k, kind, group in (("five_hour", "session", "session"), ("seven_day", "weekly_all", "weekly")) * (not wins):
                if j.get(k):
                    wins.append({"kind": kind, "group": group, "pct": j[k].get("utilization"),
                                 "resetsAt": j[k].get("resets_at")})
            v = {"plan": oauth.get("subscriptionType"), "windows": wins, "at": datetime.now().astimezone().isoformat(),
                 "extra": bool((j.get("extra_usage") or {}).get("is_enabled")), "source": "api"}
            _limits.update(until=time.time() + ttl, v=v, ok=v, fails=0, read=time.time(), seen=seen)
            save_local(limits=v)
            return v
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait, _limits["fails"] = e.headers.get("Retry-After") or "", _limits["fails"] + 1
                ttl = min(max(int(wait) if wait.isdigit() else 0, 300 * 2 ** (_limits["fails"] - 1)), 3600)
                err = "سرور Anthropic موقتاً درخواست‌ها را محدود کرده (429)"
            else:
                err = f"خواندن از سرور Anthropic ممکن نشد ({e})"
        except (OSError, ValueError) as e:
            err = f"خواندن از سرور Anthropic ممکن نشد ({e})"
    retry = datetime.now().astimezone() + timedelta(seconds=ttl)
    v = {**(_limits["ok"] or {}), ("stale" if _limits["ok"] else "error"): err, "retryAt": retry.isoformat()}
    _limits.update(until=time.time() + ttl, v=v)
    return v


def refresh_token(oauth):
    """Renew an expired Claude Code login the way Claude Code does, and save it back to .credentials.json (the
    Claude desktop app keeps its own login and never refreshes this file). The refresh token is single-use, so
    the new one is written at once, atomically, keeping every other field. Returns (oauth, error)."""
    if not oauth.get("refreshToken"):
        return oauth, "توکن ورود منقضی شده؛ claude را یک بار در ترمینال باز کنید تا تازه شود"
    req = urllib.request.Request(TOKEN_URL, method="POST", headers={"Content-Type": "application/json",
                                 "User-Agent": "aicodedash"}, data=json.dumps({
        "grant_type": "refresh_token", "refresh_token": oauth["refreshToken"], "client_id": CLIENT_ID}).encode())
    try:
        j = json.loads(urllib.request.urlopen(req, timeout=15).read())
    except urllib.error.HTTPError as e:
        return oauth, ("ورود Claude Code باطل شده؛ یک بار claude را در ترمینال باز کنید و /login بزنید"
                       if e.code in (400, 401) else f"تازه کردن توکن ورود ممکن نشد ({e})")
    except (OSError, ValueError) as e:
        return oauth, f"تازه کردن توکن ورود ممکن نشد ({e})"
    if not j.get("access_token"):
        return oauth, "پاسخ تازه‌سازی توکن ناقص بود"
    oauth = {**oauth, "accessToken": j["access_token"], "refreshToken": j.get("refresh_token") or oauth["refreshToken"],
             "expiresAt": int((time.time() + int(j.get("expires_in") or 3600)) * 1000)}
    if j.get("scope"):
        oauth["scopes"] = j["scope"].split()
    creds = read_json(CREDS)
    creds["claudeAiOauth"] = oauth
    tmp = CREDS.with_name(".credentials.json.tmp")
    try:
        tmp.write_text(json.dumps(creds), "utf-8")
        os.replace(tmp, CREDS)   # Claude Code in the terminal picks the rotated token up from this file
    except OSError:
        pass   # this reading still works with the new token in memory
    return oauth, None


_newer = {"until": 0, "v": None}


def version():
    """This version and, when GitHub has a newer release, its number and page. Asked at most once a day;
    a failure (offline, rate limit, no published release) just means nothing newer."""
    if time.time() >= _newer["until"]:
        _newer.update(until=time.time() + 86400, v=None)
        req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                     headers={"User-Agent": "aicodedash"})
        try:
            tag = json.loads(urllib.request.urlopen(req, timeout=5).read())["tag_name"].removeprefix("v")
            if tuple(map(int, tag.split("."))) > tuple(map(int, VERSION.split("."))):
                _newer["v"] = tag
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    return {"version": VERSION, "latest": _newer["v"], "url": f"https://github.com/{REPO}/releases/latest"}


def month_shift(anchor, n):
    """anchor moved by n months; the day is clamped in shorter months."""
    y, m = divmod(anchor.year * 12 + anchor.month - 1 + n, 12)
    return anchor.replace(year=y, month=m + 1, day=min(anchor.day, calendar.monthrange(y, m + 1)[1]))


def next_renewal(anchor, now):
    """First monthly repeat of anchor after now."""
    for n in range((now.year - anchor.year) * 12 + now.month - anchor.month, 10 ** 6):
        d = month_shift(anchor, max(n, 0))
        if d > now:
            return d


def period_start(anchor, now):
    """Last monthly repeat of anchor up to now; anchor itself may lie ahead."""
    n = (now.year - anchor.year) * 12 + now.month - anchor.month
    d = month_shift(anchor, n)
    return d if d <= now else month_shift(anchor, n - 1)


def near(snaps, b):
    """The saved reading whose window resets within an hour of b: the API's reset time wobbles between reads."""
    return next(((t, x) for t, x in snaps.items() if abs(parse_ts(t) - b) < timedelta(hours=1)), (None, None))


SNAP_SPAN = {"weeks": (timedelta(weeks=1), timedelta(weeks=10)), "blocks": (BLOCK, timedelta(weeks=2))}
HEAVY_RE = {"claude": "opus|fable|mythos", "codex": "astra|gpt-5-6-sol", "antigravity": "neon|opus|fable|astra"}


def snap_key(name, src):
    return name if src == "claude" else f"{name}_{src}"


def window_msgs(ix, src, kind, start, end=None):
    rows = [m for m in ix.msgs if m["t"] >= start and (not end or m["t"] < end)]
    if src == "antigravity" and (kind or "").startswith("gemini"):
        return [m for m in rows if m["m"].startswith("gemini")]
    if src == "antigravity" and (kind or "").startswith("3p"):
        return [m for m in rows if not m["m"].startswith("gemini")]
    return rows


def pick_windows(v, src):
    """Return (long_window, block_window) for recording limit capacity snapshots."""
    wins = v.get("windows") or []
    if src == "claude":
        return (next((w for w in wins if w["kind"] == "weekly_all"), None),
                next((w for w in wins if w["kind"] == "session"), None))
    if src == "antigravity":
        return (next((w for w in wins if w.get("kind") == "gemini-weekly"), None)
                or next((w for w in wins if (w.get("minutes") or 0) >= 10080), None),
                next((w for w in wins if w.get("kind") == "gemini-5h"), None)
                or next((w for w in wins if w.get("minutes") == 300), None))
    longs = [w for w in wins if (w.get("minutes") or 0) >= 10080]
    long_w = max(longs, key=lambda w: w["minutes"]) if longs else None
    short_w = next((w for w in wins if w.get("minutes") == 300), None)
    return long_w, short_w


def record_limits(v, src="claude"):
    """Save each limit window's percent with the local tokens and cost counted at that moment, so tokens / pct
    is what a full window holds. Called on every plan reading, the bot's included.
    Usage from web apps or other machines counts toward the percent but isn't in these logs: a lower bound."""
    if v.get("stale") or src not in SOURCES:   # an old reading may belong to a window that has already reset
        return
    ix = SOURCES[src]
    ix.refresh()
    local = read_local()
    long_w, short_w = pick_windows(v, src)
    for name, w in (("weeks", long_w), ("blocks", short_w)):
        reset, pct = w and parse_ts(w.get("resetsAt")), w and w.get("pct")
        if not reset or not pct:
            continue
        span = timedelta(minutes=w["minutes"]) if name == "weeks" and w.get("minutes") else SNAP_SPAN[name][0]
        keep_for = max(SNAP_SPAN[name][1], span * 6)
        skey = snap_key(name, src)
        snaps = local.get(skey, {})
        key, old = near(snaps, reset)
        if old and old["pct"] == pct:
            continue
        rows = window_msgs(ix, src, w.get("kind"), reset - span)
        snaps = {k: x for k, x in snaps.items() if k != key and parse_ts(k) > reset - keep_for}
        snaps[key or reset.isoformat()] = {"pct": pct, "tok": sum(m["tok"] for m in rows), "cost": sum(m["c"] for m in rows)}
        save_local(**{skey: snaps})


def limit_weeks(reset, src="claude", span_min=10080, kind=None, n=8):
    """Local tokens and cost of each of the last n long-limit windows, with the percent last seen in it."""
    snaps = read_local().get(snap_key("weeks", src), {})
    anchor = reset or max(map(parse_ts, snaps), default=None)
    if not anchor:
        return []
    ix, span = SOURCES[src], timedelta(minutes=span_min or 10080)
    out = []
    for k in range(n):
        b = anchor - span * k
        s = tok_sum(window_msgs(ix, src, kind, b - span, b))
        if not s["calls"] and k:
            continue
        out.append({"end": b.isoformat(), "minutes": span_min or 10080, "tokens": s["total"], "cost": s["cost"],
                    "calls": s["calls"], "seen": near(snaps, b)[1]})
    return out


def usage_signals(ix, cut, src):
    rows = [m for m in ix.msgs if m["t"] >= cut]
    tot, cost, per = sum(m["tok"] for m in rows) or 1, sum(m["c"] for m in rows) or 1, Counter()
    for m in rows:
        per[m["s"]] += m["tok"]
    top = per.most_common(1)
    s = top and ix.sessions.get(top[0][0])
    heavy = HEAVY_RE.get(src, "opus|fable|mythos|astra|neon")
    return {
        "since": cut.isoformat(),
        "bigCtx": sum(m["tok"] for m in rows if m["i"] + m["w"] + m["r"] > 150_000) / tot,
        "heavy": sum(m["c"] for m in rows if re.search(heavy, m["m"])) / cost,
        "sub": sum(m["tok"] for m in rows if m["sub"]) / tot,
        "top": s and {"id": s["id"], "title": s["title"] or s["prompt"] or s["id"], "share": top[0][1] / tot},
    }


def renewal_info(src="claude"):
    key = "renewal" if src == "claude" else f"renewal_{src}"
    renewal = parse_ts(read_local().get(key))
    if not renewal:
        return {}
    anchor, now = renewal.astimezone(timezone.utc), datetime.now(timezone.utc)
    return {"periodStart": period_start(anchor, now).isoformat(), "renewsAt": next_renewal(anchor, now).isoformat()}


PROMO_KINDS = ("reset", "boost", "discount", "credit")   # a limit reset to use, extra usage, a price cut, gift credit


def live_promos():
    """The offers the user wrote down ("promos" in local.json) that have not expired, the nearest deadline first."""
    now = datetime.now().astimezone()
    return sorted((p for p in read_local().get("promos", []) if (parse_ts(p.get("until")) or now) > now),
                  key=lambda p: parse_ts(p["until"]))


def set_promo(d):
    """Add an offer, or with "id": change it, mark it used ("used") or remove it ("delete"). Expired ones are dropped."""
    promos, pid = live_promos(), d.get("id")
    old = next((p for p in promos if p["id"] == pid), None)
    if not old and (pid or d.get("delete") or "used" in d):
        return {"error": "این مورد پیدا نشد؛ شاید مهلتش گذشته باشد"}
    if d.get("delete"):
        new = None
    elif "used" in d:
        new = {**old, "used": bool(d["used"])}
    else:
        title, until = str(d.get("title") or "").strip()[:80], parse_ts(d.get("until"))
        if not title or d.get("src") not in SOURCES or d.get("kind") not in PROMO_KINDS:
            return {"error": "عنوان، ابزار یا نوع نامعتبر است"}
        if not until or not timedelta(0) < until - datetime.now().astimezone() < timedelta(days=400):
            return {"error": "مهلت باید در آینده باشد (حداکثر ۴۰۰ روز)"}
        new = {"id": pid or str(time.time_ns()), "src": d["src"], "kind": d["kind"], "title": title,
               "note": str(d.get("note") or "").strip()[:300], "until": until.isoformat(), "used": bool(old and old.get("used"))}
    save_local(promos=[p for p in promos if p is not old] + ([new] if new else []))
    return {"ok": True}


def limits(force=False):
    v = dict(plan_limits(force))
    v["windows"] = [{**w, "minutes": 300 if w["group"] == "session" else 10080} for w in v.get("windows", [])]
    week = next((w for w in v.get("windows", []) if w["kind"] == "weekly_all"), None)
    reset = week and parse_ts(week["resetsAt"])
    cut = reset - timedelta(days=7) if reset else datetime.now().astimezone() - timedelta(days=7)
    v["signals"] = usage_signals(INDEX, cut, "claude")
    v["block"] = blocks_now(INDEX.msgs)
    record_limits(v, "claude")
    v["weeks"] = limit_weeks(reset, "claude")
    v.update(renewal_info("claude"))
    return v


CLI_TTL = 300   # ask a CLI at most this often (cli_due says when), and only while the dashboard is being looked at or bot reports are on
HISTORY = HERE / "limits.jsonl"   # one line for each CLI answer: the percentages of that moment
CLI_LIMITS = {"codex": providers.codex_limits, "antigravity": providers.agy_limits}
_cli = {src: {"next": 0, "busy": False, "err": None, "read": 0, "seen": 0} for src in CLI_LIMITS}
_cli_lock = threading.Lock()


def ask_cli(src):
    state, err, wait = _cli[src], None, CLI_TTL
    try:
        seen = last_msg(SOURCES[src])   # before asking: a call made meanwhile may not be in the answer
        v, now = CLI_LIMITS[src](), datetime.now().astimezone()
        save_local(**{"limits_" + src: v | {"at": now.isoformat()}})
        with open(HISTORY, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"src": src, "t": now.timestamp(), "pct": providers.percents(v)}) + "\n")
        state.update(read=now.timestamp(), seen=seen)
    except providers.NoUsageCommand as e:
        err, wait = str(e), float("inf")
    except subprocess.TimeoutExpired:
        err = "پاسخ CLI دیر شد (شبکه؟)"
    except Exception as e:
        err = f"خواندن لیمیت ممکن نشد ({e})"
    state.update(err=err, next=time.time() + wait, busy=False)


def cli_due(src, v):
    """As for Claude, the local logs are looked at first: the CLI is asked again only when they have a new message or a
    window of the last reading v has reset, and at least every 30 minutes. Antigravity's files hold no percentages."""
    state, now = _cli[src], time.time()
    return now >= state["next"] and bool(
        state["err"] or now - state["read"] >= IDLE_MAX or last_msg(SOURCES[src]) > state["seen"]
        or any(w.get("resetsAt") and parse_ts(w["resetsAt"]).timestamp() <= now for w in v.get("windows", [])))


def cli_limits(src, force=False):
    """Codex / Antigravity limits: at once the last reading, while the tool's CLI is asked in the background when that
    is due ("busy"). Codex also logs the limits with every response; whichever is newer counts."""
    state, v = _cli[src], read_local().get("limits_" + src) or {}
    with _cli_lock:
        if not state["busy"] and (force or cli_due(src, v)):
            state["busy"] = True
            threading.Thread(target=ask_cli, args=(src,), daemon=True).start()
    logged = max((f["limits"] for _, f in list(SOURCES[src].files.values()) if f and f.get("limits")), key=lambda x: x["at"], default=None)
    if logged and (not v or parse_ts(logged["at"]) > parse_ts(v["at"])):
        v = logged
    if state["err"]:
        v = {**v, ("stale" if v else "error"): state["err"]}
    out = {"windows": [], **v, "busy": state["busy"]}
    ix = SOURCES[src]
    long_w, _ = pick_windows(out, src)
    _, cut = main_window(out)
    out["signals"] = usage_signals(ix, cut, src)
    out["block"] = blocks_now(ix.msgs)
    record_limits(out, src)
    reset = long_w and parse_ts(long_w.get("resetsAt"))
    out["weeks"] = limit_weeks(reset, src, (long_w or {}).get("minutes") or 10080, (long_w or {}).get("kind"))
    out.update(renewal_info(src))
    return out


def limit_history(src, w):
    """[time (ms), {window: percent}] of Codex / Antigravity: the CLI's answers and what Codex logged itself."""
    rows = [(d["t"], d["pct"]) for d in (iter_json(HISTORY) if HISTORY.exists() else ()) if d["src"] == src]
    rows += [x for _, f in list(SOURCES[src].files.values()) if f for x in f.get("limitLog", ())]
    return [[t * 1000, pct] for t, pct in sorted(rows, key=lambda x: x[0]) if in_window(datetime.fromtimestamp(t).astimezone(), w)]


def main_window(lim):
    """(window, start) of the longest limit window of a CLI reading; no window when several share that length (each
    covers its own models) or it has reset since: then simply the last 7 days."""
    now, wins = datetime.now().astimezone(), [w for w in lim["windows"] if w["minutes"] and parse_ts(w["resetsAt"])]
    longest = max((w["minutes"] for w in wins), default=0)
    wins = [w for w in wins if w["minutes"] == longest]
    if len(wins) == 1 and parse_ts(wins[0]["resetsAt"]) > now:
        return wins[0], parse_ts(wins[0]["resetsAt"]) - timedelta(minutes=longest)
    return None, now - timedelta(days=7)


PLAN_PRICE = {"pro": 20, "plus": 20, "max": 100, "team": 25, "free": 0}   # USD a month; "planPrice" / "planPrice_<src>" in local.json overrides it


def plan_price(src, plan, local):
    key = "planPrice" if src == "claude" else f"planPrice_{src}"
    if key in local:
        return local[key]
    if src == "codex" and plan == "pro":
        return 200
    return PLAN_PRICE.get((plan or "").lower())


def analysis(src="claude"):
    """Everything the Analysis tab shows: where the weekly quota went, what the limits hold, when and how the
    work is spent. The quota-share figures split by API-price cost, the best local stand-in for how it counts."""
    ix, claude = ALL if src == "all" else SOURCES[src], src == "claude"
    lim = limits() if claude else {"windows": []} if src == "all" else cli_limits(src)
    now, local = datetime.now().astimezone(), read_local()
    if claude:
        win, week = next((w for w in lim.get("windows", []) if w["kind"] == "weekly_all"), None), parse_ts(lim["signals"]["since"])
    else:
        win, week = main_window(lim)
    rows = [m for m in ix.msgs if m["t"] >= week]
    cost = sum(m["c"] for m in rows) or 1
    proj, model, sess = Counter(), Counter(), defaultdict(lambda: {"cost": 0.0, "tok": 0, "calls": 0, "big": 0.0, "sub": 0.0})
    for m in rows:
        s = ix.sessions.get(m["s"]) or {}
        proj[s.get("project", "?")] += m["c"]
        model[m["m"]] += m["c"]
        x = sess[m["s"]]
        x["cost"] += m["c"]; x["tok"] += m["tok"]; x["calls"] += 1
        x["big"] += m["c"] if m["i"] + m["w"] + m["r"] > 150_000 else 0
        x["sub"] += m["c"] if m["sub"] else 0
    top = []
    for sid, x in sorted(sess.items(), key=lambda kv: -kv[1]["cost"])[:10]:
        s = ix.sessions.get(sid) or {}
        top.append({"id": sid, "title": s.get("title") or s.get("prompt") or sid, "project": s.get("projectName"),
                    **x, "big": x["big"] / (x["cost"] or 1), "sub": x["sub"] / (x["cost"] or 1)})

    month = now - timedelta(days=30)
    recent = [m for m in ix.msgs if m["t"] >= month]
    hours, wdays, days = [0.0] * 24, [0.0] * 7, defaultdict(lambda: [0, 0])
    pcost, pturns = Counter(), Counter()
    for m in recent:
        hours[m["t"].hour] += m["c"]
        wdays[(m["t"].weekday() + 2) % 7] += m["c"]   # 0 = Saturday
        d = days[m["t"].strftime("%Y-%m-%d")]
        d[0] += m["r"]; d[1] += m["i"] + m["w"] + m["r"]
        pcost[(ix.sessions.get(m["s"]) or {}).get("project", "?")] += m["c"]
    tools, errs, names = Counter(), defaultdict(int), {}   # projects are keyed case-blind, shown as first seen
    for s in ix.sessions.values():
        names[s["project"]] = s["projectName"]
        pturns[s["project"]] += sum(1 for t in s["turnTs"] if (parse_ts(t) or month) > month)
        for t, tool in s["errTs"]:
            t = parse_ts(t)
            if t and t > month:
                tools[tool] += 1
                errs[t.strftime("%Y-%m-%d")] += 1

    out = {
        "share": {"pct": (win or {}).get("pct"), "minutes": (win or {}).get("minutes"), "since": week.isoformat(), "cost": sum(m["c"] for m in rows),
                  "projects": [(names.get(k, k), c) for k, c in proj.most_common(8)], "models": model.most_common(),
                  "sub": sum(m["c"] for m in rows if m["sub"]) / cost},
        "top": top, "hours": hours, "wdays": wdays,
        "cache": [{"day": k, "rate": v[0] / v[1] if v[1] else 0} for k, v in sorted(days.items())],
        "perPrompt": sorted(({"project": names.get(k, k), "cost": c, "turns": pturns[k]} for k, c in pcost.items() if pturns[k] >= 5),
                            key=lambda p: -p["cost"] / p["turns"])[:12],
        "errTools": tools.most_common(10), "errDays": sorted(errs.items()),
    }
    if src == "all":
        return out

    # cards built on each tool's own plan windows and prices
    cycles, rkey = [], "renewal" if claude else f"renewal_{src}"
    renewal = parse_ts(local.get(rkey))
    if renewal:
        anchor = renewal.astimezone(timezone.utc)
        start = period_start(anchor, datetime.now(timezone.utc))
        for k in range(6):
            a = month_shift(start, -k)
            b = month_shift(a, 1)
            c = sum(m["c"] for m in ix.msgs if a <= m["t"] < b)
            if c or not k:
                cycles.append({"start": a.isoformat(), "end": b.isoformat(), "cost": c})
    blocks = sorted(local.get(snap_key("blocks", src), {}).items(), reverse=True)[:12]
    return out | {
        "weeks": lim.get("weeks", []), "plan": lim.get("plan"),
        "price": plan_price(src, lim.get("plan"), local), "cycles": cycles,
        "blocks": [{"end": k, **x} for k, x in blocks],
    }


# ---------------------------------------------------------------- live

def live(minutes=30, src="claude"):
    cut = time.time() - minutes * 60
    events, active = [], {}
    for k, ix in SOURCES.items():
        if src not in (k, "all"):
            continue
        for p, (_, f) in list(ix.files.items()):
            at = f and parse_ts(f["last"])
            sid = f and (f["session"] or p.stem)
            s = ix.sessions.get(sid)
            if not at or not s or at.timestamp() < cut:
                continue
            at = at.timestamp()
            base = {"session": sid, "src": k, "title": s["title"] or s["prompt"] or sid, "project": s["projectName"]}
            if not f["sub"] and (sid not in active or active[sid]["at"] < at):   # a resumed session can span several files
                active[sid] = base | {"at": at, "idleSec": int(time.time() - at)}
            events += [base | i | {"sub": f["sub"], "text": i["text"][:240]} for i in TALK[k](p, 200_000) if i["t"]]
    events.sort(key=lambda e: parse_ts(e["t"]), reverse=True)
    since = datetime.now().astimezone() - timedelta(minutes=minutes)
    models = sorted(by_model(m for m in (ALL if src == "all" else SOURCES[src]).msgs if m["t"] >= since), key=lambda x: -x["cost"])
    return {"active": sorted(active.values(), key=lambda a: -a["at"]), "events": events[:80], "models": models}


def proc_started(pid):
    """Creation time (FILETIME) of a running process on Windows, or None when it has exited or is unknown."""
    try:
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = ctypes.c_void_p
        h = k32.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
    except (AttributeError, OSError, ValueError):
        return None
    if not h:
        return None
    try:
        t, code = [ctypes.c_ulonglong() for _ in range(4)], ctypes.c_ulong()
        ok = k32.GetProcessTimes(ctypes.c_void_p(h), *map(ctypes.byref, t)) and \
            k32.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
        return t[0].value if ok and code.value == 259 else None   # 259 = STILL_ACTIVE
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


def open_sessions():
    """Sessions whose Claude Code process is running, from the record each one keeps in ~/.claude/sessions/<pid>.json:
    id -> {cwd, name (as in the app), status ("busy" / "idle"), since (epoch s of the last status change)}."""
    out = {}
    for f in (CLAUDE / "sessions").glob("*.json"):
        d = read_json(f)
        if d.get("sessionId") and d.get("pid") and str(proc_started(d["pid"])) == str(d.get("procStart")):
            out[d["sessionId"]] = {"cwd": d.get("cwd") or "", "name": d.get("name") or "", "status": d.get("status"),
                                   "since": (d.get("statusUpdatedAt") or d.get("startedAt") or 0) / 1000}
    return out


# ---------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def local_host(self):
        """Addressed by a local name. Any other Host is the Telegram mini app through the tunnel (or DNS rebinding)."""
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def remote_ok(self, path):
        """Through the tunnel: the page itself, and read-only data for a request Telegram signed for the bot's chat."""
        if path in ("/", "/index.html", "/icon.ico"):
            return True
        return path not in REMOTE_DENY and bool(REMOTE_AUTH and REMOTE_AUTH(self.headers.get("X-Telegram-Init", "")))

    def do_GET(self):
        u = urlparse(self.path)
        if not self.local_host() and not self.remote_ok(u.path):
            return self.send(403, {"error": "forbidden"})
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ("/", "/index.html"):
            return self.send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        if u.path == "/icon.ico":
            return self.send(200, (HERE / "icon.ico").read_bytes(), "image/x-icon")
        src = q.get("src") or "claude"   # which tool, or "all"; the routes without it are about Claude Code only
        if src != "all" and src not in SOURCES:
            return self.send(404, {"error": "not found"})
        ix = ALL if src == "all" else SOURCES[src]
        routes = {
            "/api/sources": lambda: [k for k, x in SOURCES.items() if k == "claude" or x.find()],
            "/api/overview": lambda: overview(window(q), src),
            "/api/projects": lambda: projects(window(q), ix),
            "/api/limits": lambda: limits(q.get("refresh") == "1") if src == "claude" else cli_limits(src, q.get("refresh") == "1"),
            "/api/analysis": lambda: analysis(src),
            "/api/promos": live_promos,
            "/api/version": version,
            "/api/sessions": lambda: sessions(q.get("q"), q.get("project"), int(q.get("limit") or 200),
                                              q.get("sort"), q.get("dir"), ix),
            "/api/session": lambda: session_detail(q.get("id", "")),
            "/api/subsession": lambda: sub_detail(q.get("id", ""), q.get("name", "")),
            "/api/config": lambda: config("claude" if src == "all" else src),
            "/api/live": lambda: live(int(q.get("minutes") or 30), src),
            "/api/dirs": lambda: run_dirs(ix),
        }
        fn = routes.get(u.path)
        if not fn:
            return self.send(404, {"error": "not found"})
        try:
            ix.refresh()
            res = fn()
        except Exception as e:  # keep the dashboard alive on one bad file
            return self.send(500, {"error": str(e)})
        return self.send(200 if res is not None else 404, res if res is not None else {"error": "not found"})

    def page_post(self, fn):
        # Starts programs or edits settings: only the dashboard page itself may call it. A custom header can't be sent
        # cross-site without a CORS preflight (never granted).
        if self.headers.get("X-AICodeDash") != "1":
            return self.send(403, {"error": "forbidden"})
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            res = fn(d)
        except Exception as e:
            return self.send(500, {"error": str(e)})
        return self.send(400 if "error" in res else 200, res)

    def renewal_post(self):
        # From extension/ only: a web page can't forge a chrome-extension:// Origin.
        if not (self.headers.get("Origin") or "").startswith("chrome-extension://"):
            return self.send(403, {"error": "forbidden"})
        try:
            value = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))["renewal"]
        except (ValueError, KeyError, TypeError):
            return self.send(400, {"error": "bad request"})
        when = parse_ts(value)
        if value is not None and not (when and -40 < (when - datetime.now().astimezone()).days < 400):
            return self.send(400, {"error": "bad date"})
        save_local(renewal=value)   # null: the plan no longer renews
        return self.send(200, {"renewal": value})

    def do_POST(self):
        """Claude Code hooks (curl from settings.json); refused for browser pages, which send Origin."""
        if not self.local_host():   # nothing is started or changed through the tunnel
            return self.send(403, {"error": "forbidden"})
        page = {"/api/run": run_tool, "/api/settings": set_setting, "/api/promos": set_promo}.get(urlparse(self.path).path)
        if page:
            return self.page_post(page)
        if urlparse(self.path).path == "/api/renewal":
            return self.renewal_post()
        fn = HOOKS.get(urlparse(self.path).path)
        if not fn or self.headers.get("Origin"):
            return self.send(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            res = fn(body)
        except Exception as e:
            return self.send(500, {"error": str(e)})
        return self.send(200, res if res is not None else b"")   # empty body = no decision


HOOKS = {}   # path -> fn(hook input) -> hook output or None; bot.py registers its handlers here
REMOTE_AUTH = None          # bot.py sets fn(Telegram initData) -> bool; without the bot the tunnel gets no data
REMOTE_DENY = {"/api/dirs"}  # only feeds "run a command", which the mini app does not offer


PORT = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else int(os.environ.get("PORT", 4848))
URL = f"http://127.0.0.1:{PORT}/"


def bind():
    """The HTTP server on 127.0.0.1:PORT, or None when another copy already holds the port."""
    ThreadingHTTPServer.allow_reuse_address = sys.platform != "win32"   # Windows would let a 2nd copy share the port
    try:
        return ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        return None


def main():
    t0 = time.time()
    INDEX.refresh()
    print(f"Indexed {len(INDEX.sessions)} sessions / {len(INDEX.msgs)} API calls in {time.time() - t0:.1f}s")
    print(f"AI Code Dash: {URL}")
    srv = bind()
    if "--open" in sys.argv:
        webbrowser.open(URL)
    if not srv:
        sys.exit(f"AI Code Dash is already running on port {PORT}: {URL}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
