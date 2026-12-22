# State
Updated: 2026-12-22 · by: Antigravity (Gemini)

## Active task
Releasing `v0.6.0` on `master` with the 4-mode selectable dashboard design (`classic`, `telemetry`, `bento`, `obsidian`).

## Done recently
- Added `#stylePick` 4-theme selector in `index.html` (`classic`, `telemetry`, `bento`, `obsidian`), persisted in `localStorage.cd.style`, working across light and dark modes (`#theme`) and Telegram Mini App.
- Implemented themed multi-tool (`allToolsDeck`) and single-tool (`singleToolDeck`) quota decks: Arc Telemetry Gauges + pace pills (`telemetry`), Asymmetric Bento Hero + Comparison Stack + unified KPI & other-tools hairline strips (`bento`), Circular Ring Gauges + pill controls + frosted glass cards (`obsidian`), and exact classic layout (`classic`).
- Fixed percentage gauge geometry (`118×68` arc, `94×94` ring, wider Bento metric column), unified rounding (`pctNum`/`pctStr`) so used + free always sum to `100%`, and enforced consistent RTL `٪\u200f` placement.
- Verified across desktop (`1366×860`) and mobile (`375×812`) with 0 console errors and 0 horizontal overflow; unit tests pass (8/8).

## Next steps
1. Monitor `v0.6.0` release after publish and gather any feedback on the 4 themes.

## Untested / needs the user
- Telegram Mini App over external tunnel on a live phone after `v0.6.0`.

<!-- auto:begin (handoff.py sync) -->
**Open issues:** none
**Git:** master · bf4e722 2026-12-22 Add project handoff memory and AGENTS.md · 4 uncommitted
**Last log entry:** 2026-12-22 10:36 · master@bf4e722 · Fix percentage gauges, rounding, and RTL percent sign (Antigravity / Gemini)
<!-- auto:end -->
