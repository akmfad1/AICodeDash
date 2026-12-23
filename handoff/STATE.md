# State
Updated: 2026-12-23 · by: Claude (Opus 5.6)

## Active task
"Offers" (فرصت‌ها): the user writes down limit resets, extra usage, discounts and credits with a deadline. Released as 0.7.0, together with the reset/quota separation of 26d0c11.

## Done recently
- `server.py`: `live_promos()` / `set_promo()`, GET+POST `/api/promos`, stored as `promos` in `local.json` (expired ones dropped on the next save).
- `index.html`: "+ فرصت" button and `#promoDlg` form (this PC only), `promoStrip()` above the overview in every style, `resetAdvice()` (use now / wait / hold, from the weekly window). `post()` now serves all page POSTs.
- `bot.py`: `promo_alerts()` reminds 3 days and 24 hours before the deadline, once each (`promoTold` in `local.json`), only while bot reports are on.
- The holiday 2026 offer (free reset, up to 2x usage) is recorded in the installed app.

## Next steps
1. None planned; possible later: read offers automatically (D-002).

## Untested / needs the user
- How the Telegram reminder reads on the phone (one was really sent on 2026-12-23).
- During a "2x usage" period the Analysis tab's estimate of tokens per limit reads higher, since usage counts half.
- Telegram Mini App over external tunnel on a live phone after `v0.7.0`.

<!-- auto:begin (handoff.py sync) -->
**Open issues:** none
**Git:** master · 26d0c11 2026-12-22 Separate 5h/weekly resets, split Antigravity 3p quota, and round perc… · 8 uncommitted
**Last log entry:** 2026-12-23 08:34 · master@26d0c11 · Offers with a deadline: strip, form, reset advice, Telegram reminders
<!-- auto:end -->
