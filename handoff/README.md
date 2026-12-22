<!-- handoff: lang=en format=1 -->
# ClaudeDash (AI Code Dash) — handoff

Shared, model-neutral memory of the work on this project. Any AI agent or person continuing the work starts here.

## Read order (keep it cheap)
1. This file, then `STATE.md` (current state). That is enough to start.
2. Look up details only when needed: `python ~/.claude/skills/handoff/handoff.py find <term>` or `show I-012`, or grep `handoff/` for an ID.
   Do not read ISSUES/DECISIONS/NOTES/log whole.
3. Project rules: `AGENTS.md` and docs listed below.

## Project
AI Code Dash (formerly ClaudeDash; local repo folder `ClaudeDash`, public GitHub repo `akmfad1/AICodeDash`) is a lightweight Windows-only local dashboard (Persian RTL single-file UI in `index.html`) plus optional Telegram bot (`bot.py`) and Windows tray app (`app.py`). It monitors plan limits, estimated API-equivalent cost, tokens, projects, sessions, conversations, skills/MCP, and live activity for Claude Code, OpenAI Codex, and Google Antigravity (`providers.py`). Core modules (`server.py`, `bot.py`, `providers.py`, `statusline.py`) use Python 3.12 stdlib only; `app.py` uses `pystray` + `Pillow`. Serves on `127.0.0.1:4848` only, with an optional read-only Telegram Mini App via an external `frpc` tunnel authenticated by Telegram `initData` HMAC, and an optional Chrome extension (`extension/`) for reading the Claude plan renewal date.

## Build / test / run
- Install tray deps: `python -m pip install -r requirements.txt` (`pystray`, `Pillow`)
- Run unit tests: `python -m unittest discover -s tests -v`
- Run full app (tray + dashboard + bot): `start.bat` (runs `pythonw app.py --open`)
- Run dashboard only: `python server.py --open` (or `--port 5000`)
- Run Telegram bot only: `python bot.py`
- Build standalone exe + zip (`dist\AICodeDash.zip`): `build.bat` (needs `pyinstaller`, `pystray`, `pillow`)
- Publish GitHub release: set `VERSION` in `server.py`, commit cleanly on `master`, then `release.bat <X.Y.Z>` (requires logged-in `gh`)

## Key docs
- `README.md` — full user/install/hooks/mini-app guide (Persian + English summary)
- `SECURITY.md` — threat model, known limits, vulnerability reporting
- `START-HERE.html` — end-user guide bundled in `dist\AICodeDash.zip`
- `.claude/skills/release/SKILL.md` — release workflow
- Core source: `server.py`, `providers.py`, `bot.py`, `app.py`, `statusline.py`, `index.html`, `pricing.json`, `extension/`, `tests/test_aicodedash.py`

## How to update (every session that changes something)
- Bug found → `add issue`; fixed → `fix I-xxx --how ... --commit ...` (record failed attempts too).
- Decision taken with the user → `add decision` (why + rejected options).
- Gotcha that cost time → `add note`.
- End of work: rewrite `STATE.md` (state, not history), `log --title ...`, `sync`, `check`.
- **Public repo:** never store secrets, tokens, private domains/hosts, personal paths, or `bot.json`/`local.json` values here.
