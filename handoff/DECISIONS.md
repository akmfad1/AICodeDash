# Decisions
Format: `### D-NNN · date · title`, then decision / why / rejected.

### D-001 · 2026-12-22 · 4-style selectable dashboard UI in single-file index.html
- decision: Support 4 user-selectable design styles (classic, telemetry, bento, obsidian) via data-style on html and #stylePick persisted in localStorage, keeping zero build step and zero external JS libraries.
- why: Lets users adopt modern per-tool color grammar and telemetry/bento/obsidian layouts while preserving the original classic layout one click away, in both dark/light modes and Telegram Mini App.
- rejected: Replacing the classic UI with a single locked theme; introducing Tailwind/React build tooling.
- tags: ui, design, themes

### D-002 · 2026-12-23 · Offers are entered by hand, not read from Claude
- Why: it is not known whether claude.ai exposes resets/promotions; the Chrome extension reads only the renewal date.
- Rejected for now: automatic reading through the extension (check while an offer is active).
- tags: promos
