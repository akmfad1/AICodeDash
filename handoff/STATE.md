# State
Updated: 2026-12-22 · by: Antigravity (Gemini)

## Active task
Committed and pushed quota-reset separation, Antigravity secondary (`3p` Claude/GPT) quota split, and integer-rounded percentages in `index.html`.

## Done recently
- Fixed `freest()` in `index.html` to evaluate only primary quota windows (`splitWins()`), so Antigravity's unused `3p` (`Claude and GPT models`) bucket no longer overrides `Gemini Models` or produces `ریست بعدی: نامشخص` / false `100% آزاد`.
- Separated 5-hour and weekly reset times (`resetEntries()` / `resetBlockHtml()`) across all 4 dashboard styles (`telemetry`, `bento`, `obsidian`, `classic`) and in `freeCard` / `otherTools`, with idle 0% windows labeled `شروع نشده` instead of `نامشخص`.
- Moved secondary model buckets (Antigravity `3p-5h` / `3p-weekly` and Claude model-specific weekly buckets) into dedicated visually subordinate sections: compact `.sub-quota` strip inside all-tools cards/rows and `.sub-deck` panel below primary cards in single-tool views.
- Rounded all displayed percentages in `index.html` to whole integers (`pctNum`/`pctStr` default `d=0`, plus `shareCard`, `cacheCard`, overview/session cache and model shares) while preserving `used + free === 100%`.
- Verified live on `http://127.0.0.1:4848/` (synced to local installed `AICodeDash`) and verified 8/8 unit tests pass.

## Next steps
1. Build/release next version (`build.bat` / `release.bat`) when the user is ready.

## Untested / needs the user
- Telegram Mini App over external tunnel on a live phone after `v0.6.0` / next release.

<!-- auto:begin (handoff.py sync) -->
**Open issues:** none
**Git:** master · 0a690ce 2026-12-22 Version 0.6.0 · 3 uncommitted
**Last log entry:** 2026-12-22 11:32 · master@0a690ce · Round displayed percentages to integers (Antigravity / Gemini)
<!-- auto:end -->
