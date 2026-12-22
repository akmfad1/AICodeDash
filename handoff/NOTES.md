# Notes (gotchas, lessons)
Format: `### N-NNN · date · title`, then the fact and how to apply it.

### N-001 · 2026-12-22 · Public repo and packaging hygiene
- origin is public GitHub (akmfad1/AICodeDash). Keep secrets, tokens, personal paths, private tunnel domains, and bot.json/local.json values out of git and handoff/. build.bat copies files individually on purpose so user config files are never bundled into dist\AICodeDash.zip.
- tags: security, build

### N-002 · 2026-12-22 · Known runtime and provider gotchas
- pricing.json and CHOICES in server.py are manual lists and go stale when new models ship.
- Avoid global JS name near() in index.html: browser wallet extensions inject window.near (renamed to resetWhen() in 83eb866).
- Keep agy background updater disabled when spawning Antigravity runs (otherwise a console window pops up every 15 min, 7b83a76).
- Ignore Codex log snapshots without rate-limit windows so they do not wipe a valid 100% reading (82d688c).
- tags: ui, codex, antigravity, pricing
