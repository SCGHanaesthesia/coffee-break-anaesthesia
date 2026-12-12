#!/usr/bin/env python3
"""Validate every issue in issues/, then rebuild feed.json (newest 12 issues) and index.json (all issues).

Run from the repo root:  python3 tools/build_feed.py
                         python3 tools/build_feed.py --check    # validate only, write nothing
Exits non-zero, printing every problem, if any issue file is invalid or fails its source check.
"""
import datetime as dt
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_issue as sources_check  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEED_ISSUES = 12
APP = {
    "latestVersion": 1,
    "apkUrl": "https://github.com/SCGHanaesthesia/coffee-break-anaesthesia/raw/main/app/coffee-break.apk",
}
VERDICTS = {"act", "change", "consider", "reassure", "know"}
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PUBLISHED = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00$")
ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# Rules added with the sourced pipeline apply from this issue on; earlier issues stay as published.
STRICT_FROM = sources_check.FIRST_CHECKED_ISSUE


def real_date(s):
    try:
        dt.date.fromisoformat(s)
        return True
    except (TypeError, ValueError):
        return False


def check_issue(path, issue, errors):
    def err(msg):
        errors.append(f"{os.path.basename(path)}: {msg}")

    stem = os.path.splitext(os.path.basename(path))[0]
    if issue.get("id") != stem:
        err(f"id {issue.get('id')!r} must match the file name {stem!r}")
    if not DATE.match(str(issue.get("id", ""))):
        err("id must be YYYY-MM-DD")
    for f in ("number", "title", "published", "window", "tldr", "sections"):
        if f not in issue:
            err(f"missing '{f}'")
    if not isinstance(issue.get("number"), int):
        err("number must be an integer")
    w = issue.get("window") or {}
    if not (real_date(w.get("from")) and real_date(w.get("to"))):
        err("window.from and window.to must be real YYYY-MM-DD dates")
    elif w["from"] > w["to"]:
        err("window.from is after window.to")
    strict = isinstance(issue.get("number"), int) and issue["number"] >= STRICT_FROM
    published = str(issue.get("published", ""))
    if strict:
        if not PUBLISHED.match(published) or not real_date(published[:10]):
            err("published must look like 2026-12-14T06:15:00+08:00 (Perth time)")
        elif published[:10] != issue.get("id"):
            err("published must be on the date in the issue id")
    if not (1 <= len(issue.get("tldr") or []) <= 4):
        err("tldr needs 1–4 lines")
    seen = set()
    for s in issue.get("sections") or []:
        if not s.get("title"):
            err(f"section {s.get('id')!r} has no title")
        for it in s.get("items") or []:
            iid = it.get("id", "")
            where = f"item {iid!r}"
            if not ID.match(iid):
                err(f"{where}: id must be lowercase-kebab-case")
            if iid in seen:
                err(f"{where}: duplicate id")
            seen.add(iid)
            for f in ("title", "source", "date", "finding", "soWhat", "verdict", "url"):
                if not it.get(f):
                    err(f"{where}: missing '{f}'")
            if it.get("verdict") and it["verdict"] not in VERDICTS:
                err(f"{where}: verdict must be one of {sorted(VERDICTS)}")
            if it.get("date") and not real_date(it["date"]):
                err(f"{where}: date must be a real YYYY-MM-DD date")
            if it.get("url") and not it["url"].startswith("https://"):
                err(f"{where}: url must start with https://")
            if strict:
                if real_date(it.get("date")) and it["date"] > published[:10]:
                    err(f"{where}: date {it['date']} is after the issue was published")
                if not it.get("tags") or not isinstance(it["tags"], list) or len(it["tags"]) > 3:
                    err(f"{where}: needs 1-3 tags")
                if s.get("id") == "research" and not (it.get("design") and it.get("trust")):
                    err(f"{where}: research items need 'design' and 'trust'")
    for q in issue.get("quickHits") or []:
        if not q.get("text"):
            err("quick hit with no text")
        if q.get("url") and not q["url"].startswith("https://"):
            err(f"quick hit url must start with https:// ({q.get('url')})")
        if strict:
            qid = q.get("id", "")
            where = f"quick hit {qid!r}"
            if not ID.match(qid):
                err(f"{where}: needs a lowercase-kebab-case id ({str(q.get('text'))[:40]!r})")
            if qid in seen:
                err(f"{where}: duplicate id")
            seen.add(qid)
            for f in ("source", "date", "url"):
                if not q.get(f):
                    err(f"{where}: missing '{f}'")
            if q.get("date") and not real_date(q["date"]):
                err(f"{where}: date must be a real YYYY-MM-DD date")
    for d in issue.get("dates") or []:
        if not DATE.match(str(d.get("date", ""))) or not d.get("label"):
            err(f"bad date entry {d!r}")


def main():
    errors = []
    issues = []
    for path in sorted(glob.glob(os.path.join(ROOT, "issues", "*.json"))):
        try:
            with open(path, encoding="utf-8") as fh:
                issue = json.load(fh)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{os.path.basename(path)}: not valid JSON ({e})")
            continue
        check_issue(path, issue, errors)
        issues.append(issue)

    ordered = sorted(issues, key=lambda i: i.get("id", ""))
    numbers = [i.get("number") for i in ordered]
    if numbers and numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        errors.append(f"issue numbers should run consecutively by date, got {numbers}")
    for prev, cur in zip(ordered, ordered[1:]):
        if not (isinstance(cur.get("number"), int) and cur["number"] >= STRICT_FROM):
            continue
        try:
            expected = (dt.date.fromisoformat(prev["window"]["to"]) + dt.timedelta(days=1)).isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        if (cur.get("window") or {}).get("from") != expected:
            errors.append(f"{cur.get('id')}.json: window.from should be {expected}, the day after the "
                          "previous issue's window ended")

    if not errors:
        errors += sources_check.verify_all()

    if errors:
        print("Feed NOT rebuilt. Problems:")
        for e in errors:
            print("  -", e)
        sys.exit(1)

    issues.sort(key=lambda i: i["id"], reverse=True)
    if "--check" in sys.argv[1:]:
        print(f"OK: {len(issues)} issue(s) valid")
        return
    feed = {
        "schema": 1,
        "updated": issues[0]["published"] if issues else None,
        "app": APP,
        "issues": issues[:FEED_ISSUES],
    }
    with open(os.path.join(ROOT, "feed.json"), "w", encoding="utf-8") as fh:
        json.dump(feed, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    # Every issue ever published, newest first, so an app can fetch issues/<id>.json for the full archive.
    index = {
        "schema": 1,
        "updated": feed["updated"],
        "app": APP,
        "issues": [{
            "id": i["id"], "number": i["number"], "title": i["title"], "published": i["published"],
            "window": i["window"], "readMinutes": i.get("readMinutes"), "lead": (i.get("tldr") or [""])[0],
        } for i in issues],
    }
    with open(os.path.join(ROOT, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print(f"feed.json rebuilt: {len(feed['issues'])} issue(s), latest #{issues[0]['number']} ({issues[0]['id']})")


if __name__ == "__main__":
    main()
