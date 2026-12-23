#!/usr/bin/env python3
"""AI Code Dash Telegram bot: dashboard reports, start/continue Claude Code, Codex and Antigravity runs, approve tools.

    python bot.py            (settings in bot.json next to this file; see bot.example.json)

Only the private chat named by chat_id in bot.json is served. Runs use `claude -p` with the stream-json SDK protocol,
`codex app-server` and `agy acp`, so every permission prompt of a run arrives here and is answered with Telegram buttons.
Stdlib only; reuses the dashboard's parsing from server.py.
"""
import atexit
import ctypes
import hashlib
import hmac
import itertools
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl

import providers
import server as dash

CFG = dash.read_json(dash.HERE / "bot.json")
TOKEN = CFG.get("token")
# Private chats only (group ids are negative): in a group every member could run Claude Code and read the reports.
CHAT = max(int(CFG.get("chat_id") or 0), 0)
IDLE_CLOSE = 30 * 60      # close a finished run's process after this long without a message
ASK_TIMEOUT = 15 * 60     # unanswered permission prompts are denied after this long (hook: left to the app)
BACK_AFTER = 120   # a waiting Stop hook ends when the PC has had input for this long in a row
AWAY_AFTER = float(CFG.get("away_minutes", 3)) * 60   # hooks use Telegram only after this long without keyboard/mouse
DENY = {"behavior": "deny", "message": "The user denied this from Telegram."}
TOOLS = {"claude": "Claude", "codex": "Codex", "antigravity": "Antigravity"}
MARKS = {"claude": "🟧", "codex": "⬛", "antigravity": "🟦"}
NO_CLAUDE = 'Claude Code پیدا نشد؛ مسیر کامل آن را در کلید "claude" فایل bot.json بنویسید.'
# Dashboard as a Telegram mini app: frpc (next to this file) tunnels it to https://<name>.<domain>/ on an frps server
TUNNEL = CFG.get("tunnel") or {}
DASH_URL = f"https://{TUNNEL['name']}.{TUNNEL['domain']}/" if TUNNEL.get("name") and TUNNEL.get("domain") else None
INIT_MAX_AGE = 24 * 3600   # a mini app left open longer has to be opened again from the bot

FA = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")
WEEKDAYS = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه"]
LIMIT_NAMES = {"session": "۵ ساعته", "weekly_all": "هفتگی", "weekly_opus": "هفتگی Opus", "weekly_sonnet": "هفتگی Sonnet"}

state = {"runs": {}, "sessions": [], "projects": [], "own": set(),  # runs: tool -> Run; own: sessions the bot ran
         "alerts": dash.read_local().get("alerts", True),   # unprompted reports (on while away)
         "target": None,   # ("new", cwd, tool) or ("sid", session id): where the next plain message goes
         "draft": None,    # a task typed before a project was chosen
         "held": None,     # (session id, text) waiting for "run it separately" on a session open idle in the app
         "last": None}     # the bot's last session, continued by a plain message when nothing else is open
msg_session = {}          # telegram message_id -> session id (reply to continue it)
pending = {}              # key -> open permission prompt
inbox = {}                # app session id -> Telegram messages its Stop hook hands over
inbox_cv = threading.Condition()
listening = set()         # app sessions whose Stop hook is waiting for a Telegram message
relayed = set()           # app sessions working on a Telegram message: their next reply goes to Telegram
keys = itertools.count(1)


def log(s):
    print(datetime.now().strftime("%m-%d %H:%M:%S"), s, flush=True)


# ---------------------------------------------------------------- telegram

def tg(method, **params):
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=json.dumps(params).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=params.get("timeout", 0) + 20) as r:
            return json.loads(r.read()).get("result")
    except urllib.error.HTTPError as e:
        log(f"telegram {method}: {e.code} {e.read()[:200]!r}")
    except (OSError, ValueError) as e:
        log(f"telegram {method}: {e}")
    return None


def send(text, session=None, **kw):
    """Send (in 4000-char pieces); remember which session the message belongs to."""
    mid = None
    for i in range(0, max(len(text), 1), 4000):
        m = tg("sendMessage", chat_id=CHAT, text=text[i:i + 4000], disable_web_page_preview=True, **kw)
        mid = m and m["message_id"] or mid
    if mid and session:
        msg_session[mid] = session
    return mid


def kb(rows):
    """Inline buttons from rows of (text, callback_data); {} when there are none."""
    return {"reply_markup": {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in r] for r in rows]}} if rows else {}


# ---------------------------------------------------------------- mini app

def mini_app_ok(init):
    """initData that Telegram signed for this bot, opened from the bot's own chat in the last day
    (core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app)."""
    fields = dict(parse_qsl(init, keep_blank_values=True))
    got = fields.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    if not (got and hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got)):
        return False
    try:
        user, age = json.loads(fields.get("user") or "{}"), time.time() - int(fields.get("auth_date") or 0)
    except ValueError:
        return False
    return bool(CHAT) and user.get("id") == CHAT and age < INIT_MAX_AGE


def start_tunnel():
    """Run frpc so the mini app reaches this dashboard; frpc reconnects by itself and stops with AI Code Dash."""
    exe = Path(TUNNEL.get("frpc") or dash.HERE / "frpc.exe")
    if not (DASH_URL and TUNNEL.get("token")):
        return
    if not exe.exists():
        return log(f"tunnel: {exe} پیدا نشد؛ داشبورد در تلگرام باز نمی‌شود")
    # wss on 443 through the server's HTTPS proxy: no extra port, any network; frps checks user + token per user
    host, _, port = (TUNNEL.get("server") or f"tun.{TUNNEL['domain']}:443").rpartition(":")
    conf = dash.HERE / "frpc.toml"
    conf.write_text("\n".join([
        f"serverAddr = {json.dumps(host)}", f"serverPort = {int(port)}", "loginFailExit = false",
        'transport.protocol = "wss"', f"user = {json.dumps(TUNNEL['name'])}",
        'metadatas.token = "{{ .Envs.FRP_TOKEN }}"',   # the token stays in bot.json only
        f"log.to = {json.dumps((dash.HERE / 'frpc.log').as_posix())}", "log.maxDays = 3", "",
        "[[proxies]]", f"name = {json.dumps(TUNNEL['name'])}", 'type = "http"', 'localIP = "127.0.0.1"',
        f"localPort = {dash.PORT}", f"subdomain = {json.dumps(TUNNEL['name'])}", ""]), "utf-8")
    proc = subprocess.Popen([str(exe), "-c", str(conf)], env=dict(os.environ, FRP_TOKEN=TUNNEL["token"]),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    atexit.register(proc.terminate)
    log(f"tunnel: {DASH_URL}")


# ---------------------------------------------------------------- format

def fa(n, d=0):
    return f"{n:,.{d}f}".replace(",", "٬").translate(FA)


def tok(n):
    return (fa(n / 1e9, 2) + " میلیارد" if n >= 1e9 else fa(n / 1e6, 1) + " میلیون" if n >= 1e6
            else fa(n / 1e3, 1) + " هزار" if n >= 1e3 else fa(n))


def usd(c):
    return fa(c, 2 if c < 10 else 0) + " دلار"


def dur(sec):
    m = max(0, int(sec // 60))
    d, h = m // 1440, m % 1440 // 60
    return f"{fa(d)} روز و {fa(h)} ساعت" if d else f"{fa(h)} ساعت و {fa(m % 60)} دقیقه" if h else f"{fa(m)} دقیقه"


def when(iso):
    dt, now = dash.parse_ts(iso), datetime.now().astimezone()
    if not dt:   # a window that has not started has no reset time
        return "—"
    dt += timedelta(seconds=30)   # to the nearest minute: the API's 19:29:59 and 19:30:00 are one time
    day = {0: "امروز", 1: "فردا"}.get((dt.date() - now.date()).days, WEEKDAYS[dt.weekday()])
    return f"{day} {dt.strftime('%H:%M').translate(FA)} ({dur((dt - now).total_seconds())} دیگر)"


def ago(iso):
    dt = dash.parse_ts(iso or "")
    return dur(time.time() - dt.timestamp()) + " پیش" if dt else "—"


def bar(pct):
    n = round(min(100, pct) / 10)
    return "▰" * n + "▱" * (10 - n)


def proj(path):
    return Path(path).name.strip() or path


def banner(src, cwd=""):
    """First line of every message about a tool: which app it is from (and the project)."""
    name = proj(cwd or "")
    return f"{MARKS[src]} {TOOLS[src]}" + (f" · {name}" if name else "")


def short(s, n=60):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n] + "…"


def describe(tool, inp):
    if tool in ("Bash", "apply_patch"):   # apply_patch: Codex editing files
        return inp.get("command", "")[:1500]
    if tool == "Write":
        return f"{inp.get('file_path')}\n---\n{inp.get('content', '')[:500]}"
    if tool == "Edit":
        return f"{inp.get('file_path')}\n- {short(inp.get('old_string'), 300)}\n+ {short(inp.get('new_string'), 300)}"
    return json.dumps(inp, ensure_ascii=False)[:800]


# ---------------------------------------------------------------- runs

def find_claude():
    """The "claude" key of bot.json, else the newest claude.exe of the native installer and the desktop app,
    else whatever is on PATH (winget, or npm's claude.cmd)."""
    if CFG.get("claude"):
        return CFG["claude"]
    local, roaming = (Path(os.environ.get(k, "")) for k in ("LOCALAPPDATA", "APPDATA"))
    exes = [Path.home() / ".local" / "bin" / "claude.exe",
            *(local / "Claude-3p" / "claude-code").glob("*/*/claude.exe"),
            *(roaming / "Claude" / "claude-code").glob("*/*/claude.exe")]
    exes = [p for p in exes if p.is_file()]
    return str(max(exes, key=lambda p: p.stat().st_mtime)) if exes else shutil.which("claude") or "claude"


class Run:
    """One agent process kept open for follow-up messages. The Telegram side is here; a subclass per tool speaks its
    protocol: args(), hello(), on(message), say(), decide() and interrupt()."""
    src = None

    def __init__(self, cwd, prompt, resume=None):
        self.proc = subprocess.Popen(self.args(resume), cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.cwd, self.sid, self.announced, self.stopped = cwd, resume, False, False
        self.last_tool, self.tools, self.err, self.lock = "", [], deque(maxlen=10), threading.Lock()
        self.begin()
        self.hello(prompt)
        threading.Thread(target=self.read, daemon=True).start()
        threading.Thread(target=lambda: self.err.extend(self.proc.stderr), daemon=True).start()

    def begin(self):
        self.busy, self.last, self.started, self.ntools = True, time.time(), time.time(), 0

    def write(self, obj):
        try:
            with self.lock:
                self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass

    def interrupt(self):
        """Ask the tool to end the turn; False = it has no such request, kill it right away."""
        return False

    def stop(self):
        self.stopped, self.busy = True, False
        self.forget()
        if self.interrupt():   # gives it a moment to end the command it is running
            threading.Timer(3, self.proc.kill).start()
        else:
            self.proc.kill()

    def forget(self):
        if state["runs"].get(self.src) is self:
            del state["runs"][self.src]

    def send(self, text):
        """Each message says which app (and project) it is from."""
        send(f"{banner(self.src, self.cwd)}\n{text}", self.sid)

    def announce(self, sid):
        verb = "↪️ ادامه" if self.sid == sid else "▶️ شروع"
        self.sid, state["last"], self.announced = sid, sid, True
        state["own"].add(sid)
        send(f"{banner(self.src)}\n{verb} در {self.cwd}\nنشست {sid[:8]}", sid)

    def tool(self, name, label):
        self.ntools += 1
        self.last_tool = f"{name} {short(label, 110)}"
        with self.lock:
            self.tools.append("⚙ " + self.last_tool)

    def text(self, text):
        if text.strip():
            self.flush()
            self.send(text.strip())

    def done(self, ok, info):
        self.flush()
        self.busy, self.last = False, time.time()
        if not self.stopped:
            self.send(f"{'✅ تمام شد' if ok else '❌ با خطا تمام شد'} · {info} · نشست {str(self.sid)[:8]}\n"
                      "برای ادامه همین‌جا بنویسید یا به پیام‌های این نشست پاسخ دهید.")

    def flush(self):
        with self.lock:
            lines, self.tools = self.tools, []
        if lines:
            more = f"\n… و {fa(len(lines) - 15)} مورد دیگر" if len(lines) > 15 else ""
            self.send("\n".join(lines[-15:]) + more)

    def read(self):
        for line in self.proc.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            try:
                self.on(d)
            except Exception as e:   # one message in an unknown shape must not end the run
                log(f"{self.src}: {e!r} {line[:300]}")
        self.proc.wait()
        self.flush()
        if self.busy:
            self.send(f"⏹ اجرای {TOOLS[self.src]} بسته شد." + ("\n" + "".join(self.err)[-800:] if self.err else ""))
        for k in [k for k, p in pending.items() if p["run"] is self]:
            pending.pop(k, None)
        self.forget()


class ClaudeRun(Run):
    """`claude -p` with the stream-json SDK protocol."""
    src = "claude"

    def args(self, resume):
        return ([find_claude(), "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                 "--verbose", "--permission-prompt-tool", "stdio"]
                + (["--resume", resume] if resume else []) + (["--model", CFG["model"]] if CFG.get("model") else []))

    def hello(self, prompt):
        self.write({"type": "control_request", "request_id": "init", "request": {"subtype": "initialize", "hooks": None}})
        self.say(prompt)

    def say(self, text):
        self.begin()
        return self.write({"type": "user", "message": {"role": "user", "content": text},
                           "parent_tool_use_id": None, "session_id": self.sid or "default"})

    def decide(self, req, resp):
        self.write({"type": "control_response", "response": {"subtype": "success", "request_id": req, "response": resp}})

    def on(self, d):
        t, sub = d.get("type"), d.get("parent_tool_use_id")
        if t == "system" and d.get("subtype") == "init" and (not self.announced or self.sid != d.get("session_id")):
            self.announce(d.get("session_id"))
        elif t == "assistant" and not sub:
            for c in d["message"].get("content") or []:
                if c.get("type") == "tool_use":
                    self.tool(c.get("name"), dash.tool_label(c.get("name"), c.get("input")))
                elif c.get("type") == "text":
                    self.text(c.get("text", ""))
        elif t == "control_request" and d["request"].get("subtype") == "can_use_tool":
            self.flush()
            ask(self, d["request_id"], d["request"])
        elif t == "result":
            self.done(d.get("subtype") == "success" and not d.get("is_error"),
                      f"{fa(d.get('num_turns') or 0)} نوبت · {usd(d.get('total_cost_usd') or 0)}")


class RpcRun(Run):
    """Codex and Antigravity: JSON-RPC over stdio, one message per line. A subclass gives CLIENT (the initialize
    parameters), prompt(text), result(method, result), event(method, params), asked(method, id, params), verdict()."""

    def hello(self, prompt):
        self.ids, self.calls, self.asks = itertools.count(1), {}, {}   # calls: our requests, asks: the agent's
        self.ready, self.queue = False, [prompt]   # queue: messages sent before the session is open
        self.call("initialize", **self.CLIENT)

    def call(self, method, **params):
        i = next(self.ids)
        self.calls[i] = method
        return self.write({"jsonrpc": "2.0", "id": i, "method": method, "params": params})

    def say(self, text):
        if not self.busy:   # else it joins the turn that is running
            self.begin()
        with self.lock:
            if not self.ready:
                return self.queue.append(text)
        self.prompt(text)

    def opened(self, sid):
        self.announce(sid)
        with self.lock:
            self.ready = True
        self.prompt("\n\n".join(self.queue))

    def on(self, d):
        m, params = d.get("method"), d.get("params") or {}
        if m and "id" in d:
            self.flush()
            self.asks[d["id"]] = m, params
            if not self.asked(m, d["id"], params):
                del self.asks[d["id"]]
                self.write({"jsonrpc": "2.0", "id": d["id"], "error": {"code": -32601, "message": "not supported"}})
        elif m:
            self.event(m, params)
        elif "error" in d:
            self.failed(self.calls.pop(d.get("id"), None), str(d["error"].get("message")))
        else:
            self.result(self.calls.pop(d.get("id"), None), d.get("result") or {})

    def failed(self, method, why):
        if "active writer" in why:   # Codex lets only one program write a session
            why = "این نشست در برنامه Codex (یا VS Code) باز است؛ تا آن‌جا بسته نشود از ربات ادامه نمی‌یابد."
        if self.ready:
            return self.done(False, short(why, 500))
        self.busy = False
        send(f"{banner(self.src, self.cwd)}\n❌ شروع نشد: {why}\nپیام شما:\n" + "\n\n".join(self.queue))
        self.close()

    def decide(self, req, resp):
        m, params = self.asks.pop(req)
        self.write({"jsonrpc": "2.0", "id": req, "result": self.verdict(m, params, resp, resp["behavior"] == "allow")})

    def finished(self, ok, why=None):
        self.done(ok, short(why, 500) if why else f"{fa(self.ntools)} ابزار · {dur(time.time() - self.started)}")


class CodexRun(RpcRun):
    """`codex app-server`; approvals and the sandbox follow the user's own Codex settings."""
    src = "codex"
    CLIENT = {"clientInfo": {"name": "aicodedash", "title": "AI Code Dash", "version": "1"}}
    turn = None

    def args(self, resume):
        return [providers.cli("codex"), "app-server"]

    def prompt(self, text):   # during a turn this adds to it
        self.call("turn/start", threadId=self.sid, input=[{"type": "text", "text": text, "text_elements": []}])

    def interrupt(self):
        return self.turn and self.call("turn/interrupt", threadId=self.sid, turnId=self.turn)

    def result(self, method, r):
        if method == "initialize":
            self.write({"jsonrpc": "2.0", "method": "initialized", "params": {}})
            if self.sid:
                self.call("thread/resume", threadId=self.sid, excludeTurns=True)
            else:
                opts = {k: v for k, v in (("model", CFG.get("codex_model")), ("effort", CFG.get("codex_effort"))) if v}
                self.call("thread/start", cwd=self.cwd, **opts)
        elif method in ("thread/start", "thread/resume"):
            self.opened(r["thread"]["id"])
        elif method == "turn/start":
            self.turn = r["turn"]["id"]

    def event(self, method, p):
        if p.get("threadId") != self.sid:   # a subagent's thread
            return
        item = p.get("item") or {}
        kind = item.get("type")
        if method == "item/started" and kind == "commandExecution":
            self.tool("Command", " ; ".join(a.get("command") or "" for a in item.get("commandActions") or []) or item["command"])
        elif method == "item/started" and kind == "fileChange":
            self.changes = item.get("changes") or []   # its approval request does not repeat them
            self.tool("FileChange", ", ".join(c["path"] for c in self.changes))
        elif method == "item/started" and kind == "mcpToolCall":
            self.tool("MCP", f"{item.get('server')}/{item.get('tool')}")
        elif method == "item/completed" and kind == "webSearch":   # its query is known only at the end
            self.tool("WebSearch", item.get("query"))
        elif method == "item/completed" and kind == "agentMessage":
            self.text(item.get("text") or "")
        elif method == "turn/completed":
            t, self.turn = p["turn"], None
            self.finished(t["status"] == "completed", (t.get("error") or {}).get("message"))

    def asked(self, method, i, p):
        kind, why = method.split("/", 1)[-1], p.get("reason")
        if kind == "tool/requestUserInput":
            return ask(self, i, {"tool_name": "AskUserQuestion", "input": {"questions": p["questions"]}})
        if kind == "commandExecution/requestApproval":
            name, body = "اجرای دستور", p.get("command") or json.dumps(p.get("networkApprovalContext"))
        elif kind == "fileChange/requestApproval":
            name, body = "تغییر فایل", "\n\n".join(f"{c['path']}\n{c.get('diff', '')[:500]}" for c in getattr(self, "changes", []))
        elif kind == "permissions/requestApproval":
            name, body = "دسترسی بیشتر", json.dumps(p["permissions"], ensure_ascii=False)
        elif kind == "elicitation/request" and not p.get("requestedSchema", {"properties": 1}).get("properties"):   # yes / no
            name, body = f"MCP {p.get('serverName')}", p.get("message")
        else:
            return False
        # a truthy permission_suggestions adds the "always in this session" button
        keep = "acceptForSession" in (p.get("availableDecisions") or []) or kind[:4] in ("file", "perm")
        return ask(self, i, {"tool_name": name, "text": "\n".join(filter(None, (why, body)))[:1500],
                             "permission_suggestions": [{}] if keep else None})

    def verdict(self, method, p, resp, ok):
        kind, keep = method.split("/", 1)[-1], "updatedPermissions" in resp
        if kind == "tool/requestUserInput":
            got = resp.get("updatedInput", {}).get("answers", {})
            return {"answers": {q["id"]: {"answers": [got[q["question"]]]} for q in p["questions"] if q["question"] in got}}
        if kind == "elicitation/request":
            return {"action": "accept" if ok else "decline", "content": {} if ok else None, "_meta": None}
        if kind == "permissions/requestApproval":
            return {"permissions": {k: v for k, v in p["permissions"].items() if v} if ok else {}, "scope": "session" if keep else "turn"}
        return {"decision": "acceptForSession" if keep else "accept" if ok else "decline"}


class AntigravityRun(RpcRun):
    """`agy acp` (Agent Client Protocol). Questions of the agent arrive as plain text, answered with the next message."""
    src = "antigravity"
    CLIENT = {"protocolVersion": 1, "clientCapabilities": {}}
    buf, mid, prompts = "", None, 0   # the answer so far, its message id; prompts not answered yet

    def args(self, resume):
        # the app, the IDE and the CLI each keep their own conversations
        where = (find(resume)[1] or {}).get("entry") or "antigravity-cli"
        return [providers.cli("agy"), "acp", "--app-data-dir", where]

    def prompt(self, text):   # during a turn this steers it
        self.prompts += 1
        self.call("session/prompt", sessionId=self.sid, prompt=[{"type": "text", "text": text}])

    def interrupt(self):
        return self.ready and self.write({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": self.sid}})

    def result(self, method, r):
        if method == "initialize":
            where = {"cwd": self.cwd, "mcpServers": []}
            self.call("session/resume", sessionId=self.sid, **where) if self.sid else self.call("session/new", **where)
        elif method in ("session/new", "session/resume"):
            self.opened(r.get("sessionId") or self.sid)
        elif method == "session/prompt":
            self.say_buf()
            self.prompts -= 1
            if not self.prompts:
                why = r.get("stopReason")
                self.finished(why == "end_turn", None if why == "end_turn" else why)

    def failed(self, method, why):
        self.say_buf()
        self.prompts = 0
        super().failed(method, why)

    def say_buf(self):
        text, self.buf = self.buf, ""
        self.text(text)

    def event(self, method, p):
        u = p.get("update") or {}
        kind = u.get("sessionUpdate")
        if kind == "agent_message_chunk":
            if u.get("messageId") != self.mid:
                self.say_buf()
                self.mid = u.get("messageId")
            self.buf += (u.get("content") or {}).get("text") or ""
        elif kind == "tool_call":
            self.say_buf()
            self.tool(u.get("name") or u.get("kind"), u.get("title"))

    def asked(self, method, i, p):
        if method != "session/request_permission":
            return False
        self.say_buf()
        c = p["toolCall"]
        raw = "" if c.get("name") == "run_command" else json.dumps(c.get("rawInput"), ensure_ascii=False)[:800]
        keep = any(o.get("kind") == "allow_always" for o in p.get("options") or [])
        return ask(self, i, {"tool_name": c.get("name") or c.get("kind"), "text": f"{c.get('title') or ''}\n{raw}".strip(),
                             "permission_suggestions": [{}] if keep else None})

    def verdict(self, method, p, resp, ok):
        want = "allow_always" if ok and "updatedPermissions" in resp else "allow_once" if ok else "reject_once"
        opt = next((o["optionId"] for o in p["options"] if o["kind"] == want), None)
        if not opt and want == "allow_always":
            opt = next((o["optionId"] for o in p["options"] if o["kind"] == "allow_once"), None)
        return {"outcome": {"outcome": "selected", "optionId": opt} if opt else {"outcome": "cancelled"}}


RUNS = {r.src: r for r in (ClaudeRun, CodexRun, AntigravityRun)}


def agents():
    """The tools this PC can run."""
    return ["claude"] + [src for src, exe in (("codex", "codex"), ("antigravity", "agy")) if shutil.which(exe)]


def alive(run):
    return bool(run) and run.proc.poll() is None


def live_runs():
    """The bot's open runs, the one used last first."""
    return sorted((r for r in list(state["runs"].values()) if alive(r)), key=lambda r: -r.last)


def find(sid):
    """(tool, session) of a session id, or (None, None)."""
    return next(((src, ix.sessions[sid]) for src, ix in dash.SOURCES.items() if sid in ix.sessions), (None, None))


def ask(run, request_id, r, sid=None, head=""):
    """Show a permission prompt or AskUserQuestion in Telegram: from a bot run, or (run=None) from the hook."""
    key = str(next(keys))
    head = head or banner(run.src, run.cwd)
    name, inp, sid = r.get("display_name") or r.get("tool_name"), r.get("input") or {}, sid or run.sid
    p = pending[key] = {"run": run, "req": request_id, "input": inp, "sugg": r.get("permission_suggestions"),
                        "msgs": {}, "t": time.time(), "done": threading.Event(), "out": None, "key": key, "sid": sid}
    if r.get("tool_name") == "AskUserQuestion" and inp.get("questions"):
        p.update(qs=inp["questions"], ans={}, picked={})
        for i, q in enumerate(p["qs"]):
            opts = "\n".join(f"{fa(j)}. {o.get('label')}" + (f" — {o['description']}" if o.get("description") else "")
                             for j, o in enumerate(q.get("options") or [], 1))
            text = (f"{head}\n❓ {q.get('header') or 'پرسش'}\n{q.get('question')}\n\n{opts}\n\n"
                    + ("چند گزینه را بزنید و بعد «تایید»، " if q.get("multiSelect") else "")
                    + "یا جواب خود را بنویسید.")
            p["msgs"][i] = (send(text, sid, reply_markup=question_kb(key, i)), text)
        return p
    text = f"{head}\n🔐 اجازه برای {name}\n{r.get('text') or describe(r.get('tool_name'), inp)}"
    row = [{"text": "✅ اجازه", "callback_data": f"p:{key}:a"}, {"text": "❌ رد", "callback_data": f"p:{key}:d"}]
    if r.get("permission_suggestions"):
        row.insert(1, {"text": "✅ همیشه در این نشست", "callback_data": f"p:{key}:s"})
    p["msgs"][0] = (send(text, sid, reply_markup={"inline_keyboard": [row]}), text)
    return p


def question_kb(key, i):
    p = pending[key]
    q, picked = p["qs"][i], p["picked"].get(i, set())
    rows = [[{"text": ("☑ " if j in picked else "") + o.get("label", ""), "callback_data": f"q:{key}:{i}:{j}"}]
            for j, o in enumerate(q.get("options") or [])]
    rows.append(([{"text": "✔ تایید", "callback_data": f"q:{key}:{i}:ok"}] if q.get("multiSelect") else [])
                + [{"text": "❌ نپرس", "callback_data": f"p:{key}:d"}])
    return {"inline_keyboard": rows}


def respond(p, resp):
    """Send the decision to the bot run, or hand it to the waiting hook request (None = no decision)."""
    if p["run"]:
        p["run"].decide(p["req"], resp or DENY)
    else:
        p["out"] = resp and {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": resp}}
    p["done"].set()


def answer(key, choice, note=None):
    """choice: a = allow, s = allow and keep for this session, d = deny, t = timed out (hook: no decision)."""
    p = pending.pop(key, None)
    if not p:
        return False
    if choice in ("a", "s"):
        resp = {"behavior": "allow", "updatedInput": p["input"]}
        if choice == "s":
            resp["updatedPermissions"] = [{**u, "destination": "session"} for u in p["sugg"]]
    else:
        resp = None if choice == "t" else DENY
    respond(p, resp)
    verdict = note or {"a": "✅ اجازه داده شد", "s": "✅ اجازه داده شد (همیشه در این نشست)", "d": "❌ رد شد"}[choice]
    for i, (mid, text) in p["msgs"].items():
        if mid and i not in p.get("ans", {}):
            tg("editMessageText", chat_id=CHAT, message_id=mid, text=text[:3900] + "\n\n" + verdict)
    return True


def choose(key, i, pick=None, typed=None):
    """An option button (pick = index or "ok") or a typed answer for question i of an AskUserQuestion prompt."""
    p = pending.get(key)
    if not p or "qs" not in p or i in p["ans"]:
        return False
    q, picked = p["qs"][i], p["picked"].setdefault(i, set())
    labels = [o.get("label", "") for o in q.get("options") or []]
    if typed is None and q.get("multiSelect") and pick != "ok":
        picked ^= {pick}
        tg("editMessageReplyMarkup", chat_id=CHAT, message_id=p["msgs"][i][0], reply_markup=question_kb(key, i))
        return True
    if typed is None and pick == "ok" and not picked:
        return False
    p["ans"][i] = typed or (", ".join(labels[j] for j in sorted(picked)) if pick == "ok" else labels[pick])
    mid, text = p["msgs"][i]
    tg("editMessageText", chat_id=CHAT, message_id=mid, text=text[:3900] + "\n\n✅ جواب: " + p["ans"][i])
    if len(p["ans"]) == len(p["qs"]):
        pending.pop(key, None)
        answers = {p["qs"][k]["question"]: v for k, v in p["ans"].items()}
        respond(p, {"behavior": "allow", "updatedInput": {**p["input"], "answers": answers}})
    return True


def open_question():
    """(key, index) of the first unanswered AskUserQuestion question, for a typed answer."""
    return next(((k, i) for k, p in pending.items() if "qs" in p for i in range(len(p["qs"])) if i not in p["ans"]), None)


def idle_input():
    """Seconds since the last keyboard or mouse input on this PC (0 when unknown: assume the user is there)."""
    try:
        li = (ctypes.c_uint32 * 2)(8, 0)   # LASTINPUTINFO {cbSize, dwTime}
        if not ctypes.windll.user32.GetLastInputInfo(li):
            return 0
        return ((ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF) - li[1] & 0xFFFFFFFF) / 1000
    except (AttributeError, OSError):
        return 0


def away():
    """Reports are on and nobody has touched the PC for AWAY_AFTER: only then do the hooks wait on Telegram."""
    return bool(CHAT) and state["alerts"] and idle_input() >= AWAY_AFTER


def hook_request(d, src="claude"):
    """PermissionRequest hook of any Claude Code or Codex session (POST /api/hook/permission, /api/hook/codex/permission):
    ask in Telegram while the user is away (see away()). None = no decision, so the app asks as usual."""
    sid = d.get("session_id")
    if not away() or sid in state["own"] or d.get("hook_event_name") != "PermissionRequest":
        return None   # the bot's own runs already ask over stdio
    s = find(sid)[1] or {}
    head = f"{banner(src, d.get('cwd') or s.get('cwd') or '')} · {short(s.get('title') or s.get('prompt') or str(sid)[:8], 50)}"
    p = ask(None, None, {"tool_name": d.get("tool_name"), "input": d.get("tool_input"),
                         "permission_suggestions": d.get("permission_suggestions")}, sid, head)
    if not p["done"].wait(ASK_TIMEOUT):
        answer(p["key"], "t", f"⌛ بی‌پاسخ ماند؛ در برنامه {TOOLS[src]} بپرسید")
    if p["out"] and src == "codex":   # it refuses a decision with updatedInput
        p["out"]["hookSpecificOutput"]["decision"].pop("updatedInput", None)
    return p["out"]


def back_in_app(path, pos):
    """While a Stop hook waits, the app writes a queue entry when the user types there and hook_cancelled
    when they stop the turn: either way the user is back, so the wait ends."""
    if pos is None:
        return False
    with open(path, "rb") as fh:
        fh.seek(pos)
        return any(b'"type":"queue-operation"' in raw or b'"type":"hook_cancelled"' in raw for raw in fh)


def stop_hook(d, src="claude"):
    """Stop hook of any session of the three tools (POST /api/hook/stop, /api/hook/<tool>/stop): hand the open session
    the Telegram messages queued for it, and while the user is away wait for one, so it goes on in the app.
    None = stop as usual."""
    ask_text = d.get("lastUserInput")   # Antigravity: a new conversation has no title yet
    if src == "antigravity":   # other field names; not the end of the work for a subagent, background tasks or a cancel
        if (not d.get("fullyIdle") or d.get("terminationReason") in ("USER_CANCELED", "ERROR")
                or d.get("rootConversationId", d.get("conversationId")) != d.get("conversationId")):
            return None
        d = {"session_id": d.get("conversationId"), "transcript_path": d.get("transcriptPath"),
             "cwd": d.get("cwd") or next(iter(d.get("workspacePaths") or []), "")}
    sid, path = d.get("session_id"), d.get("transcript_path")
    # No transcript file: a throwaway run (`claude -p --no-session-persistence` from a script), nobody to wait for.
    if not CHAT or sid in state["own"] or not Path(path or "").is_file():
        return None
    app = f"برنامه {TOOLS[src]}"
    was = sid in relayed   # was: this turn answered a Telegram message
    relayed.discard(sid)
    wait = not inbox.get(sid) and away()
    reply, name = "", ""
    if was or wait:
        dash.SOURCES[src].refresh()
        s = find(sid)[1]
        called = title(str(sid), dash.open_sessions()) if src != "antigravity" or s and s["title"] else ask_text or sid[:8]
        hd, name = banner(src, d.get('cwd') or (s or {}).get('cwd') or ''), f"«{short(called, 60)}»"
        items = dash.conversation(path) if src == "claude" else talk(src, s) if s else []
        reply = d.get("last_assistant_message") or next((i["text"] for i in reversed(items) if i["k"] == "assistant"), "")
    with inbox_cv:
        if was and not (wait and not inbox.get(sid)):
            send(f"{hd}\n✅ {name}:\n{reply or 'کار تمام شد.'}", sid)
        if wait and not inbox.get(sid):
            listening.add(sid)
            cut = reply if len(reply) <= 3000 else reply[:3000] + "…"   # keeps the line breaks (a table, a list)
            body = f"{hd}\n{'✅' if was else '⏸'} {name}:\n{cut or 'کار تمام شد.'}"
            mid = send(f"{body}\n\n⏸ منتظر شماست: تا {dur(ASK_TIMEOUT)} به این پیام پاسخ دهید تا همان نشست ادامه دهد."
                       f" اگر {dur(BACK_AFTER)} پشت سیستم کار کنید، زودتر تمام می‌شود.", sid)
            end = time.time() + ASK_TIMEOUT
            pos = Path(path).stat().st_size if src == "claude" else None   # the others log no typed-ahead message
            back = last = 0   # when the PC's input run began / last seen: a glance over a remote connection is not "back"
            while not inbox.get(sid) and state["alerts"] and time.time() < end and not back_in_app(path, pos):
                now = time.time()
                if idle_input() < 6:
                    back, last = back or now, now
                elif now - last > 30:
                    back = 0
                if back and now - back >= BACK_AFTER:
                    break
                inbox_cv.wait(3)
            listening.discard(sid)
            if mid and not inbox.get(sid):   # the waiting line is replaced, so the message does not contradict itself
                why = (f"در {app} ادامه دادید یا متوقفش کردید" if back_in_app(path, pos)
                       else "گزارش‌ها خاموش شد" if not state["alerts"]
                       else f"{dur(ASK_TIMEOUT)} گذشت" if time.time() >= end else "پشت سیستم برگشتید")
                tg("editMessageText", chat_id=CHAT, message_id=mid, text=f"{body}\n\n⏹ دیگر منتظر نیست: {why}.")
            if back_in_app(path, pos):
                return None   # leave Telegram messages queued for the end of the turn the user started there
        texts = inbox.pop(sid, [])
    if not texts:
        return None
    relayed.add(sid)
    return {"decision": "continue" if src == "antigravity" else "block",
            "reason": "The user sent this from Telegram; treat it as their next message:\n\n" + "\n\n".join(texts)}


def start(src, cwd, prompt, resume=None):
    old = state["runs"].get(src)
    if old and old.busy:
        return send(f"{banner(src)}\nیک اجرا هنوز در جریان است؛ اول /stop یا صبر کنید تا تمام شود.")
    if old:
        old.close()
    if not cwd or not Path(cwd).is_dir():
        return send(f"{banner(src)}\nپوشه پیدا نشد: {cwd or 'این نشست پوشه ندارد'}")
    try:
        state["runs"][src] = RUNS[src](cwd, prompt, resume)
    except OSError as e:
        send(f"{banner(src, cwd)}\n" + (NO_CLAUDE if src == "claude" else f"❌ {e}"))


# ---------------------------------------------------------------- commands

def cmd_help(_=""):
    send("کار با نشست‌ها:\n"
         "• کار تازه: دستور را بنویسید، پروژه و ابزار (Claude، Codex، Antigravity) را انتخاب کنید (یا اول 📁 پروژه‌ها).\n"
         "• هر ابزار یک اجرای جدا دارد و هم‌زمان کار می‌کنند؛ برای پیام دادن به هر کدام، به پیام همان نشست پاسخ دهید.\n"
         "• ادامه: 💬 نشست‌ها، یک نشست را بزنید و پیامتان را بنویسید؛ یا به هر پیام آن نشست پاسخ دهید.\n"
         "• پیام ساده به آخرین اجرای باز، یا اگر بسته است به آخرین نشست ربات می‌رود.\n"
         "• 📊 وضعیت: کار فعلی، اجازه‌های منتظر و نشست‌های فعال دیگر.\n"
         "• 🔔 گزارش: محدودیت‌ها و ریست؛ و وقتی چند دقیقه با سیستم کار نکنید، اجازه‌ها، پرسش‌ها و پایان کار نشست‌های"
         " برنامه‌ها هم این‌جا می‌آید. از آیکون کنار ساعت هم روشن و خاموش می‌شود.\n\n"
         "دستورها: /dash /status /sessions /projects /usage /today /stop /alerts\n"
         "/new <شماره پروژه یا مسیر> [codex یا antigravity] <دستور> · /continue <شماره یا شناسه نشست> <پیام>", reply_markup=MAIN_KB)


def cmd_usage(_=""):
    l = dash.limits()
    lines = ["⚠️ " + l["error"]] if l.get("error") else []
    if l.get("stale"):
        lines.append(f"⚠️ {l['stale']}؛ آخرین داده خوانده‌شده ({ago(l['at'])}):")
    for w in l.get("windows", []):
        lines.append(f"{LIMIT_NAMES.get(w['kind'], w['kind'])}: {fa(w['pct'])}٪  {bar(w['pct'])}\n   ریست {when(w['resetsAt'])}")
    s, b = l["signals"], l["block"]
    if b.get("active"):
        lines.append(f"پنجره فعلی (برآورد محلی): {tok(b['total'])} توکن · {usd(b['cost'])}")
    lines.append(f"این هفته: زمینه بالای ۱۵۰ هزار {fa(s['bigCtx'] * 100)}٪ · مدل سنگین {fa(s['heavy'] * 100)}٪ هزینه"
                 f" · زیرعامل {fa(s['sub'] * 100)}٪")
    if s.get("top"):
        lines.append(f"پرمصرف‌ترین نشست: {short(s['top']['title'], 50)} ({fa(s['top']['share'] * 100)}٪)")
    for src in used()[1:]:
        v = dash.cli_limits(src)
        lines.append(f"\n{MARKS[src]} {TOOLS[src]}" + (f" ({ago(v['at'])})" if v.get("at") else ""))
        why = v.get("error") or v.get("stale")
        lines += [f"⚠️ {why}"] if why else []
        wins = [w for w in v["windows"] if w["pct"] is not None]
        lines += [f"{window_name(w)}: {fa(w['pct'])}٪  {bar(w['pct'])}\n   ریست {when(w['resetsAt'])}" for w in wins]
        if not wins and v.get("busy"):
            lines.append("⏳ در حال خواندن لیمیت…")
        b, s = v.get("block") or {}, v.get("signals") or {}
        if b.get("active"):
            lines.append(f"پنجره فعلی (برآورد محلی): {tok(b['total'])} توکن · {usd(b['cost'])}")
        if s.get("top"):
            lines.append(f"زمینه بالای ۱۵۰ هزار {fa(s['bigCtx'] * 100)}٪ · مدل سنگین {fa(s['heavy'] * 100)}٪"
                         f" · پرمصرف‌ترین: {short(s['top']['title'], 35)} ({fa(s['top']['share'] * 100)}٪)")
    send("\n".join(lines))


def used():
    """The tools with sessions on this PC, Claude first."""
    return ["claude"] + [k for k in dash.SOURCES if k != "claude" and dash.SOURCES[k].sessions]


def mark(src):
    """The tool's colour in lists; nothing while only Claude Code is used here."""
    return MARKS[src] + " " if len(used()) > 1 else ""


def legend():
    return "\n" + " · ".join(f"{MARKS[k]} {TOOLS[k]}" for k in used()) if len(used()) > 1 else ""


def cmd_today(_=""):
    lines, tools = [], used()
    for src in tools:
        o = dash.overview(dash.window({"days": "30"}), src)
        lines += [f"\n{MARKS[src]} {TOOLS[src]}"] if len(tools) > 1 else []
        lines += [f"{n}: {usd(x['cost'])} · {tok(x['total'])} توکن · {fa(x['calls'])} فراخوانی"
                  for n, x in (("امروز", o["today"]), ("۷ روز", o["week"]), ("۳۰ روز", o["month"]))]
    if len(tools) > 1:
        o = dash.overview(dash.window({"days": "30"}), "all")
        lines.append("\n📊 مجموع")
        lines += [f"{n}: {usd(x['cost'])} · {tok(x['total'])} توکن · {fa(x['calls'])} فراخوانی"
                  for n, x in (("امروز", o["today"]), ("۷ روز", o["week"]), ("۳۰ روز", o["month"]))]
    send("\n".join(lines).strip())


def cmd_sessions(_=""):
    rows = dash.sessions(None, None, 10, ix=dash.ALL)["rows"]
    state["sessions"] = [s["id"] for s in rows]
    if not rows:
        return send("نشستی نیست")
    opened = dash.open_sessions()
    send("نشست‌های اخیر (🟢 در کار، ⚪ باز و بی‌کار در برنامه Claude)؛ یکی را بزنید تا وضعیتش را ببینید و ادامه دهید:" + legend(),
         **kb([[(f"{fa(i)}. {mark(find(s['id'])[0])}{icon(s['id'], opened.get(s['id']))} {short(title(s['id'], opened), 38)} · {proj(s['projectName'])}"
                 f" · {ago(s['last'])}", "c:" + s["id"])] for i, s in enumerate(rows, 1)]))


def title(sid, opened=None):
    """The session's name in the app when it is open there, else its title or first prompt."""
    s = find(sid)[1] or {}
    return ((opened or {}).get(sid) or {}).get("name") or s.get("title") or s.get("prompt") or sid[:8]


def project_list():
    rows = [p for p in dash.projects(dash.window({"days": "90"}), dash.ALL) if p["key"] not in ("scratch", "unknown")]
    state["projects"] = [p["name"] for p in rows]
    return state["projects"]


def cmd_projects(_=""):
    names = project_list()
    if not names:
        return send("پروژه‌ای نیست")
    btns = [(f"{fa(i)}. {proj(p)}", f"n:{i}") for i, p in enumerate(names, 1)]
    send("کار تازه در کدام پروژه؟" if state["draft"] else "یک پروژه را بزنید، بعد دستور را بنویسید:",
         **kb([btns[i:i + 2] for i in range(0, len(btns), 2)]))


def waiting_on(waits):
    if waits:
        return "❓ منتظر جواب پرسش (پیام بالا)" if any("qs" in p for p in waits) else "🔐 منتظر اجازه شما (پیام بالا)"


def run_state(run):
    w = waiting_on([p for p in pending.values() if p["run"] is run])
    if w:
        return w
    if run.busy:
        return (f"🟢 در حال کار · {dur(time.time() - run.started)} · {fa(run.ntools)} ابزار"
                + (f"\n   آخرین: {short(run.last_tool, 90)}" if run.last_tool else ""))
    return f"⏸ منتظر پیام شما · {dur(time.time() - run.last)}"


def idle_sec(s):
    return time.time() - max((Path(f).stat().st_mtime for f in s["files"] if Path(f).exists()), default=0)


def icon(sid, o):
    """One mark for a session open in the app (o from dash.open_sessions()); "" when it is closed."""
    if sid in listening or any(p["sid"] == sid for p in pending.values()):
        return "⏸" if sid in listening else "🔐"
    return "" if not o else "⚪" if o["status"] == "idle" else "🟢"


def app_state(sid, o):
    """Status line of a session that is not the bot's run: waiting on Telegram, working or idle in the app, or closed."""
    w = waiting_on([p for p in pending.values() if not p["run"] and p["sid"] == sid])
    if w or sid in listening:
        return w or f"⏸ در برنامه {TOOLS.get(find(sid)[0], '')} منتظر پیام تلگرام شماست"
    if not o:
        return None
    since = dur(time.time() - o["since"])
    return (f"⚪ در برنامه Claude باز و بی‌کار · {since}" if o["status"] == "idle"
            else f"🟢 در برنامه Claude در حال کار · {since}؛ پیامتان در پایان این نوبت به آن داده می‌شود")


def run_of(sid):
    """The bot's open run of a session."""
    return next((r for r in live_runs() if r.sid == sid), None)


def talk(src, s):
    """The conversation of a session, without its subagents."""
    main = [f for f in s["files"] if "subagents" not in Path(f).parts]
    return dash.TALK[src](Path(main[0])) if main else []


def session_card(sid):
    src, s = find(sid)
    if not s:
        return "این نشست پیدا نشد"
    items = talk(src, s)
    run, o = run_of(sid), dash.open_sessions().get(sid)
    st = (run_state(run) if run else app_state(sid, o) or f"⚫ بسته · آخرین فعالیت {dur(idle_sec(s))} پیش" if src == "claude"
          else app_state(sid, None) or f"🕘 آخرین فعالیت {ago(s['last'])}")   # the others do not tell whether their app has the session open
    tool = next((i for i in reversed(items) if i["k"] == "tool"), None)
    text = next((i for i in reversed(items) if i["k"] == "assistant"), None)
    lines = [banner(src), f"💬 {short((o or {}).get('name') or s['title'] or s['prompt'] or sid, 70)}",
             f"📁 {proj(s['projectName'])} · {sid[:8]} · {usd(s['cost'])}",
             f"🧠 {'، '.join(m for m, _ in s['models'].most_common(2)) or '—'} · {tok(s['tokens'])} توکن · {fa(s['turns'])} نوبت",
             st]
    if tool:
        lines.append(f"⚙ آخرین ابزار: {short(tool['name'] + ' ' + tool['text'], 100)}")
    if text:
        lines.append(f"🗨 آخرین پاسخ: {short(text['text'], 400)}")
    return "\n".join(lines)


def cmd_status(_=""):
    runs, lines, rows = live_runs(), [], []
    for run in runs:
        lines.append(f"🤖 اجرای ربات: {TOOLS[run.src]} · {proj(run.cwd)} · {run.sid[:8] if run.sid else 'در حال شروع'}\n{run_state(run)}")
        rows.append([(f"⏹ توقف {TOOLS[run.src]}", "x:" + run.src)] + ([("ℹ️ جزئیات", "c:" + run.sid)] if run.sid else []))
    if not runs:
        lines.append("🤖 اجرای بازی در ربات نیست")
    t = state["target"]
    if t:
        lines.append("✍️ پیام بعدی: " + (f"کار تازه {TOOLS[t[2]]} در {proj(t[1])}" if t[0] == "new" else f"ادامه نشست {t[1][:8]}"))
    elif len(runs) > 1:
        lines.append(f"✍️ پیام بعدی: {TOOLS[runs[0].src]} (برای بقیه به پیام خودشان پاسخ دهید)")
    elif not runs and state["last"]:
        lines.append(f"✍️ پیام بعدی: ادامه آخرین نشست ربات ({state['last'][:8]})")
    opened = dash.open_sessions()
    act = sorted(((k, o) for k, o in opened.items() if not run_of(k)), key=lambda x: -x[1]["since"])[:8]
    if act:
        lines.append("\nنشست‌های باز در برنامه Claude (🟢 در کار، ⚪ بی‌کار، 🔐 منتظر اجازه، ⏸ منتظر پیام؛ بزنید):")
        rows += [[(f"{icon(k, o)} {short(title(k, opened), 36)} · {proj(o['cwd'])} · {dur(time.time() - o['since'])}",
                   "c:" + k)] for k, o in act]
    send("\n".join(lines), **kb(rows))


def on_session(sid):
    state["target"] = ("sid", sid)
    send(session_card(sid) + "\n\n✍️ پیام بعدی شما این نشست را ادامه می‌دهد.", sid,
         **kb([[("🔄 به‌روز کن", "c:" + sid), ("📜 پیام‌های اخیر", f"m:{sid}:0")]]))


def on_history(ref, per=6):
    """The session's recent messages, `per` at a time from the end (page 0 = newest); runs of tools fold into one line."""
    sid, _, page = ref.rpartition(":")
    page, (src, s) = int(page or 0), find(sid)
    if not s:
        return send("این نشست پیدا نشد")
    rows = []
    for i in talk(src, s):
        if i["k"] == "tool":
            if rows and rows[-1][0] == "tool":
                rows[-1][1].append(i["name"])
            else:
                rows.append(("tool", [i["name"]]))
        elif i["k"] in ("user", "assistant"):
            rows.append((i["k"], i["text"]))
    end = len(rows) - page * per
    shown = rows[max(0, end - per):max(0, end)]
    if not shown:
        return send("پیام دیگری نیست")
    lines = [f"⚙ {fa(len(v))} ابزار: {short('، '.join(dict.fromkeys(v)), 120)}" if k == "tool"
             else ("👤 " + short(v, 300) if k == "user" else "🤖 " + short(v, 500)) for k, v in shown]
    nav = ([("⬅️ قدیمی‌تر", f"m:{sid}:{page + 1}")] if end > per else []) + \
          ([("➡️ تازه‌تر", f"m:{sid}:{page - 1}")] if page else []) + [("ℹ️ کارت نشست", "c:" + sid)]
    send(f"📜 {short(title(sid), 50)} · {fa(max(0, end - per) + 1)} تا {fa(end)} از {fa(len(rows))}\n\n"
         + "\n\n".join(lines), sid, **kb([nav]))


def on_project(ref):
    i, _, src = ref.partition(":")
    cwd = pick(i, state["projects"])
    if not cwd:
        return send("فهرست پروژه‌ها کهنه شده؛ دوباره 📁 پروژه‌ها را بزنید.")
    if not src and len(agents()) > 1:
        return send(f"📁 {proj(cwd)}\nبا کدام ابزار؟", **kb([[(f"{MARKS[k]} {TOOLS[k]}", f"n:{i}:{k}") for k in agents()]]))
    src, draft, state["draft"] = src or "claude", state["draft"], None
    if draft:
        return start(src, cwd, draft)
    state["target"] = ("new", cwd, src)
    send(f"{banner(src, cwd)}\n✍️ دستور را بنویسید تا کار تازه در این پروژه شروع شود.")


def pick(ref, items):
    ref = ref.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    return items[int(ref) - 1] if ref.isdigit() and 0 < int(ref) <= len(items) else None


def cmd_new(args):
    ref, _, prompt = args.partition(" ")
    cwd = pick(ref, state["projects"] or project_list()) or ref
    if not ref:
        return cmd_projects()
    word, _, rest = prompt.strip().partition(" ")
    src, prompt = (word.lower(), rest) if word.lower() in RUNS else ("claude", prompt)
    if not prompt.strip():
        return send("نمونه: /new 2 تست‌ها را اجرا کن و خطاها را رفع کن\n(شماره از /projects، یا مسیر کامل پوشه؛"
                    " برای ابزار دیگر: /new 2 codex …)")
    start(src, cwd, prompt.strip())


def cmd_continue(args):
    ref, _, text = args.partition(" ")
    sid = pick(ref, state["sessions"]) or next((k for k in dash.ALL.sessions if ref and k.startswith(ref)), None)
    if not ref:
        return cmd_sessions()
    if not sid or not text.strip():
        return send("نمونه: /continue 1 ادامه بده\n(شماره از /sessions یا چند حرف اول شناسه نشست)")
    continue_session(sid, text.strip())


def continue_session(sid, text, force=False):
    run = run_of(sid)
    if run:
        return run.say(text)
    src, s = find(sid)
    if not s:
        return send("این نشست پیدا نشد")
    b = banner(src, s["cwd"])
    o = None if sid in state["own"] else dash.open_sessions().get(sid)
    with inbox_cv:
        waiting = sid in listening
        if waiting or (o and o["status"] != "idle"):   # open in the app and working: its Stop hook takes it
            inbox.setdefault(sid, []).append(text)
            inbox_cv.notify_all()
            return send(f"{b}\n" + ("📨 به نشست باز داده شد." if waiting else
                                "📥 نشست در کار است؛ پیام در پایان همین نوبت به آن داده می‌شود."), sid)
    if src == "antigravity" and s["entry"] != "antigravity-cli" and sid not in state["own"] and not force:
        state["held"] = (sid, text)
        return send(f"{b}\nاین نشست مال برنامه Antigravity است. اگر الان در برنامه باز است، اول آن را ببندید؛ وگرنه دو برنامه در یک"
                    " نشست می‌نویسند. از ربات ادامه بدهم؟", sid, **kb([[("▶️ ادامه", "h:y"), ("✖️ نه", "h:n")]]))
    if o and not force:
        state["held"] = (sid, text)
        return send(f"{b}\n⚪ این نشست باز و بی‌کار است؛ پیام تلگرام فقط به نشستی می‌رسد که در کار است یا منتظر"
                    " تلگرام مانده. در یک اجرای جدا (--resume) ادامه بدهم؟ آن‌وقت دو برنامه در یک نشست می‌نویسند.", sid,
                    **kb([[("▶️ اجرای جدا", "h:y"), ("✖️ نه", "h:n")]]))
    start(src, s["cwd"], text, resume=sid)


def on_held(choice):
    held, state["held"] = state["held"], None
    if not held:
        return send("پیامی منتظر نیست")
    if choice == "y":
        return continue_session(*held, force=True)
    send("ادامه داده نشد. پیام شما:\n" + held[1])


def cmd_stop(src=""):
    runs = [r for r in live_runs() if src not in RUNS or r.src == src]
    runs = [r for r in runs if r.busy] or runs
    if not runs:
        return send("اجرایی در جریان نیست")
    if len(runs) > 1:
        return send("کدام اجرا متوقف شود؟", **kb([[(f"⏹ {TOOLS[r.src]} · {proj(r.cwd)}", "x:" + r.src)] for r in runs]))
    runs[0].stop()
    send(f"{banner(runs[0].src, runs[0].cwd)}\n⏹ متوقف شد")


def set_alerts(on, where=""):
    state["alerts"] = on
    dash.save_local(alerts=on)
    with inbox_cv:
        inbox_cv.notify_all()   # reports off = back at the PC: let waiting Stop hooks end their sessions' turns
    send((f"🔔 گزارش‌ها روشن شد: محدودیت‌ها و ریست؛ و وقتی {fa(AWAY_AFTER / 60)} دقیقه با سیستم کار نکنید، اجازه‌ها،"
          " پرسش‌ها و پایان کار نشست‌های برنامه‌ها." if on
          else "🔕 گزارش‌ها خاموش شد؛ فقط جواب کارهایی که از ربات می‌دهید می‌آید.") + where)


def cmd_alerts(_=""):
    set_alerts(not state["alerts"])


def cmd_dash(_=""):
    if not DASH_URL:
        return send('داشبورد در تلگرام تنظیم نشده؛ بخش "tunnel" در bot.json (راهنما در README).')
    send("📊 داشبورد AI Code Dash (فقط دیدن؛ تا وقتی این سیستم روشن است)",
         reply_markup={"inline_keyboard": [[{"text": "باز کردن داشبورد", "web_app": {"url": DASH_URL}}]]})


COMMANDS = {"start": cmd_help, "help": cmd_help, "usage": cmd_usage, "today": cmd_today, "sessions": cmd_sessions,
            "projects": cmd_projects, "status": cmd_status, "live": cmd_status, "new": cmd_new,
            "continue": cmd_continue, "stop": cmd_stop, "alerts": cmd_alerts, "dash": cmd_dash}
MENU = [("dash", "داشبورد در تلگرام"), ("status", "وضعیت اجرا و نشست‌های فعال"), ("sessions", "نشست‌های اخیر"), ("projects", "پروژه‌ها و کار تازه"),
        ("usage", "محدودیت‌ها و ریست"), ("today", "مصرف امروز"), ("new", "شروع کار تازه"),
        ("continue", "ادامه نشست"), ("stop", "توقف اجرا"), ("alerts", "گزارش‌ها روشن/خاموش"), ("help", "راهنما")]
BUTTONS = {"📊 وضعیت": cmd_status, "💬 نشست‌ها": cmd_sessions, "📁 پروژه‌ها": cmd_projects,
           "⏹ توقف": cmd_stop, "📈 مصرف": cmd_usage, "🔔 گزارش": cmd_alerts, "❓ راهنما": cmd_help}
MAIN_KB = {"keyboard": [[{"text": b} for b in list(BUTTONS)[:3]], [{"text": b} for b in list(BUTTONS)[3:]]],
           "resize_keyboard": True, "is_persistent": True}
CALLBACKS = {"c": on_session, "n": on_project, "x": cmd_stop, "h": on_held, "m": on_history}


def handle(u):
    q = u.get("callback_query")
    if q:
        if q.get("message", {}).get("chat", {}).get("id") != CHAT:
            return
        kind, _, rest = (q.get("data") or ":").partition(":")
        if kind == "p":
            key, _, choice = rest.partition(":")
            return tg("answerCallbackQuery", callback_query_id=q["id"],
                      text="" if answer(key, choice) else "این درخواست دیگر باز نیست")
        if kind == "q":
            key, i, pick = rest.split(":")
            ok = choose(key, int(i), pick if pick == "ok" else int(pick))
            return tg("answerCallbackQuery", callback_query_id=q["id"],
                      text="" if ok else "اول یک گزینه را بزنید" if pick == "ok" and key in pending else "این پرسش دیگر باز نیست")
        tg("answerCallbackQuery", callback_query_id=q["id"])
        dash.ALL.refresh()
        return CALLBACKS[kind](rest) if kind in CALLBACKS else None
    m = u.get("message") or {}
    chat, text = m.get("chat", {}).get("id"), (m.get("text") or "").strip()
    if not CHAT:
        if m.get("chat", {}).get("type") != "private":
            return
        log(f"chat_id پیام‌دهنده: {chat}")
        return tg("sendMessage", chat_id=chat, text=f"شناسه گفت‌وگوی شما: {chat}\nآن را به‌عنوان chat_id در bot.json بگذارید و ربات را دوباره اجرا کنید.")
    if chat != CHAT or not text:
        return
    dash.ALL.refresh()
    if text in BUTTONS:
        return BUTTONS[text]()
    if text.startswith("/"):
        cmd, _, args = text.partition(" ")
        fn = COMMANDS.get(cmd[1:].split("@")[0].lower())
        return fn(args.strip()) if fn else cmd_help()
    reply = (m.get("reply_to_message") or {}).get("message_id")
    runs, target, oq = live_runs(), state["target"], open_question()
    if oq:
        choose(*oq, typed=text)
    elif reply in msg_session:
        continue_session(msg_session[reply], text)
    elif target:
        state["target"] = None
        start(target[2], target[1], text) if target[0] == "new" else continue_session(target[1], text)
    elif runs:
        run = runs[0]
        if run.busy and run.src == "claude":
            send(f"{banner('claude', run.cwd)}\nهنوز مشغول است؛ پیام بعد از پایان کار فرستاده می‌شود.")
        elif run.busy or len(runs) > 1:
            send(f"{banner(run.src, run.cwd)}\n↪️ پیام شما داده شد.")
        run.say(text)
    elif state["last"]:
        send(f"{banner(find(state['last'])[0] or 'claude')}\n↩️ ادامه آخرین نشست ربات ({state['last'][:8]})")
        continue_session(state["last"], text)
    else:
        state["draft"] = text
        cmd_projects()


# ---------------------------------------------------------------- background checks

def finished(last):
    """Tell the user, while away, about app sessions that just went from working to idle."""
    opened = dash.open_sessions()
    for k, o in opened.items():
        was, last[k] = last.get(k), o["status"]
        if was and was != "idle" and o["status"] == "idle" and k not in state["own"] and k not in listening and away():
            send(f"{banner('claude', o['cwd'])}\n✅ نشست «{short(title(k, opened), 60)}» کارش تمام شد و منتظر شماست.", k)


def window_name(w):
    m = w.get("minutes") or 0
    length = "هفتگی" if m == 10080 else f"{fa(m / 1440)} روزه" if m >= 1440 else f"{fa(m / 60)} ساعته" if m else ""
    return " · ".join(filter(None, (length, w.get("name"))))


def tool_windows():
    """(key, tool, name, window) of each fresh limit window of Claude Code, Codex and Antigravity."""
    v = dash.plan_limits()
    dash.record_limits(v)   # feeds the Analysis tab's limit estimates even while the dashboard is closed
    if not v.get("stale"):   # an old reading may belong to a window that has already reset
        yield from ((w["kind"], "claude", LIMIT_NAMES.get(w["kind"], w["kind"]), w) for w in v.get("windows", []))
    now = datetime.now().astimezone()
    for src in dash.CLI_LIMITS:
        ix = dash.SOURCES[src]
        ix.refresh()
        if not ix.files:   # not used on this PC
            continue
        v = dash.cli_limits(src)
        dash.record_limits(v, src)
        for w in [] if v.get("stale") else v["windows"]:
            reset = dash.parse_ts(w.get("resetsAt"))
            if w["pct"] is None or reset and reset <= now:
                continue
            yield f"{src}:{w['kind']}", src, window_name(w), w


def alerts():
    """Report limits passing 80% / 95% / 100% and their reset. What was reported is kept in local.json, so a restart does
    not repeat it; a message that could not be sent is not recorded and is tried again at the next check."""
    old = dash.read_local().get("alerted", {})   # key -> window's reset time, last pct, highest reported
    kept = dict(old)
    for kind, src, name, w in tool_windows():
        pct, prev, reset = w["pct"] or 0, old.get(kind), dash.parse_ts(w.get("resetsAt"))
        since = prev and dash.parse_ts(prev["reset"])
        # the API's reset time wobbles by a second (19:29:59 / 19:30:00): only a big jump is a new window
        new = prev and (abs(reset - since) > timedelta(hours=1) if reset and since else reset != since)
        done = prev["done"] if prev and not new else 0
        if new and prev["pct"] >= 80:
            nxt = f" · ریست بعدی {when(w['resetsAt'])}" if reset else ""
            if not send(f"{banner(src)}\n🔄 محدودیت {name} ریست شد · مصرف فعلی {fa(pct)}٪{nxt}"):
                continue
        top = max((th for th in (80, 95, 100) if pct >= th), default=0)   # one message however many were passed at once
        if top > done:
            head = f"⛔ محدودیت {name} تمام شد (۱۰۰٪)" if pct >= 100 else f"⚠️ محدودیت {name} به {fa(pct)}٪ رسید"
            if send(f"{banner(src)}\n{head} · ریست {when(w['resetsAt'])}"):
                done = top
        kept[kind] = {"reset": w.get("resetsAt") if new or not prev else prev["reset"], "pct": pct, "done": done}
    if kept != old:
        dash.save_local(alerted=kept)


def promo_alerts():
    """Remind of an unused offer 3 days and 24 hours before its deadline, once each (kept in local.json like alerts())."""
    old, told = dash.read_local().get("promoTold", {}), {}
    for p in dash.live_promos():
        left = dash.parse_ts(p["until"]) - datetime.now().astimezone()
        step = 0 if p.get("used") else 2 if left <= timedelta(days=1) else 1 if left <= timedelta(days=3) else 0
        key = f"{p['id']}@{p['until']}"   # a changed deadline is reminded of again
        done = old.get(key, 0)
        if step > done and send(f"{banner(p['src'])}\n⏳ {p['title']} · مهلت تا {when(p['until'])}"):
            done = step
        if done:
            told[key] = done
    if told != old:
        dash.save_local(promoTold=told)


def ticker():
    last, n = {}, 0
    while True:
        time.sleep(5)
        try:
            for run in live_runs():
                run.flush()
                if run.busy and not any(p["run"] is run for p in pending.values()):
                    tg("sendChatAction", chat_id=CHAT, action="typing")
                if not run.busy and time.time() - run.last > IDLE_CLOSE:
                    run.close()
            for k, p in list(pending.items()):
                if p["run"] and time.time() - p["t"] > ASK_TIMEOUT:   # hook prompts time out in hook_request
                    answer(k, "d", "⌛ بی‌پاسخ ماند؛ رد شد")
            if state["alerts"]:
                finished(last)
                if n % 12 == 0:
                    dash.INDEX.refresh()
                    promo_alerts()
                    alerts()
            n += 1
        except Exception as e:  # keep the bot alive
            log(f"ticker: {e}")


def main():
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows consoles default to a legacy codepage
    if not TOKEN:
        sys.exit("bot.json پیدا نشد یا token ندارد (نمونه: bot.example.json)")
    dash.ALL.refresh()
    dash.HOOKS["/api/hook/permission"] = hook_request
    dash.HOOKS["/api/hook/stop"] = stop_hook
    dash.HOOKS["/api/hook/codex/permission"] = lambda d: hook_request(d, "codex")
    for src in ("codex", "antigravity"):
        dash.HOOKS[f"/api/hook/{src}/stop"] = lambda d, src=src: stop_hook(d, src)
    dash.REMOTE_AUTH = mini_app_ok
    start_tunnel()
    tg("setMyCommands", commands=[{"command": c, "description": d} for c, d in MENU])
    if DASH_URL and CHAT:   # the button beside the message box opens the dashboard
        tg("setChatMenuButton", chat_id=CHAT, menu_button={"type": "web_app", "text": "داشبورد", "web_app": {"url": DASH_URL}})
    threading.Thread(target=ticker, daemon=True).start()
    if not CHAT:
        log("chat_id در bot.json نیست (یا گروه است)؛ در گفت‌وگوی خصوصی به ربات پیام بدهید تا شناسه‌تان را بگوید.")
    log("bot running")
    offset, greeted = 0, not CHAT
    while True:
        # right after Windows starts the network may not be up yet: greet again until it gets through
        greeted = greeted or send("🤖 ربات AI Code Dash روشن شد. ❓ راهنما", reply_markup=MAIN_KB) is not None
        ups = tg("getUpdates", offset=offset, timeout=50, allowed_updates=["message", "callback_query"])
        if ups is None:
            time.sleep(5)
            continue
        for u in ups:
            offset = u["update_id"] + 1
            try:
                handle(u)
            except Exception as e:
                log(f"handle: {e}")
                if CHAT:
                    send(f"خطا: {e}")


if __name__ == "__main__":
    main()
