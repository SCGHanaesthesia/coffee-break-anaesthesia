# Coffee Break · Anaesthesia

A weekly, coffee-break-length digest of anaesthesia research, safety and supply news, delivered to an Android app.

- **`issues/`** has one JSON file per weekly issue.
- **`feed.json`** holds the newest 12 issues. The app downloads it from
  `https://raw.githubusercontent.com/SCGHanaesthesia/coffee-break-anaesthesia/main/feed.json`.
- **`app/coffee-break.apk`** is the Android app. Install it by opening
  [this link](https://github.com/SCGHanaesthesia/coffee-break-anaesthesia/raw/main/app/coffee-break.apk) on the phone.
- **`docs/EDITORIAL.md`** is the guide the scheduled weekly run follows to research and write each issue.
- **`tools/build_feed.py`** validates the issues and rebuilds `feed.json`.
- **`tools/fetch_literature.py`** fetches and ranks each week's candidate papers and alerts into `literature/`
  (offline checks: `python3 tools/test_fetch_literature.py`).
- **`tools/build_backup_issue.py`** publishes a plain ranked issue if the written one hasn't arrived by Monday noon
  (offline checks: `python3 tools/test_backup_issue.py`).

## How it works

1. At 02:30 every Monday (Perth time), the **weekly literature fetch** GitHub Action
   (`.github/workflows/literature.yml`) runs `tools/fetch_literature.py`. It reads Crossref, PubMed, OpenAlex, Europe PMC,
   medRxiv and the TGA and FDA feeds in `literature/sources.json` (31 anaesthesia, intensive care, general and
   surgical journals), ranks the week's papers by study design, journal and size, and commits `literature/latest.json`.
   It needs no approvals, no keys and costs nothing. It can also be run by hand from the repo's Actions tab ("Run workflow").
2. At 05:45, a scheduled Claude task reads `literature/latest.json`, writes `issues/<date>.json` following
   `docs/EDITORIAL.md`, runs `tools/build_feed.py`, and pushes to `main`. It's told not to fetch web pages, which is
   what used to stop and wait for permission. This runs under the Claude plan, with no separate bill.
3. At 12:00, the **backup issue** Action (`.github/workflows/backup-issue.yml`) checks whether an issue went out.
   If not, `tools/build_backup_issue.py` publishes a plain ranked list (titles, short abstract excerpts, safety
   notices, no summaries), clearly labelled as a backup. If the issue already went out, it does nothing.
4. The app checks `feed.json` about every hour in the background. When a new issue appears, it saves it on the phone and
   posts a notification. Old issues stay on the phone, so the archive and search work offline.
5. If no new issue has arrived after 9 days, the app sends a low-priority "hasn't arrived" notification.

## Rebuilding the app

The app is plain Java plus a WebView UI (`app/assets/index.html`), built without Gradle:

```
ANDROID_JAR=/path/to/android-34.jar KEYSTORE=/path/to/coffee-break.keystore KS_PASS=... ./app/build.sh
```

This needs `aapt`, `dalvik-exchange`, `zipalign`, `apksigner` (Ubuntu packages) and a JDK. The signing keystore isn't in
this repo. Android only installs updates signed with the same key, so an update built with a new key means uninstalling
the old app first.

Summaries are machine-written from abstracts and public pages. Check the paper before changing practice.
