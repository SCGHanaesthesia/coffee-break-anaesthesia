#!/usr/bin/env python3
"""Offline checks for build_backup_issue.py, using the fetcher's own offline fixtures (no network).

Run:  python3 tools/test_backup_issue.py
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_backup_issue as bb  # noqa: E402
import build_feed  # noqa: E402
import fetch_literature as fl  # noqa: E402
import test_fetch_literature as tf  # noqa: E402

D = dt.date


def main():
    fl.http_get = tf.fake_http_get
    fl.time.sleep = lambda s: None
    fl.featured_history = lambda: (set(), set(), set())
    sources = json.load(open(os.path.join(fl.LIT_DIR, "sources.json")))
    papers, dropped, status = fl.build(D(2026, 12, 8), D(2026, 12, 14), sources, lambda m: None)
    alerts = fl.fetch_alerts(sources, D(2026, 12, 8), D(2026, 12, 14), status)
    lit = {
        "generated": "2026-12-14T02:31:00+08:00",
        "window": {"from": "2026-12-08", "to": "2026-12-14"},
        "counts": {"papers": len(papers)},
        "sourcesFailed": ["Feed · TGA safety alerts"],
        "papers": [fl.paper_out(p, True) for p in papers],
        "alsoSeen": [],
        "alerts": [dict(a, date=fl.iso(a["date"])) for a in alerts],
    }
    feed = {"issues": [{"id": "2026-12-07", "number": 9, "published": "2026-12-07T06:20:00+08:00",
                        "window": {"from": "2026-12-01", "to": "2026-12-07"}}]}
    now = dt.datetime(2026, 12, 14, 12, 0, tzinfo=bb.PERTH)
    issue = bb.build_issue(feed, lit, now)

    checks = []

    def check(name, cond):
        checks.append((name, bool(cond)))

    errors = []
    build_feed.check_issue(os.path.join(bb.ROOT, "issues", issue["id"] + ".json"), issue, errors)
    check("backup issue passes the feed validator", not errors)
    check("id is today's Perth date and number follows on", issue["id"] == "2026-12-14" and issue["number"] == 10)
    check("window copied from the literature list", issue["window"] == lit["window"])
    research = issue["sections"][0]["items"]
    news = issue["sections"][2]["items"]
    check("top-ranked RCT leads the research section", research and research[0]["url"] == "https://doi.org/10.1016/j.bja.2026.12.001")
    check("guideline goes to Guidelines & news", any("local anaesthetic systemic toxicity" in i["title"].lower() for i in news))
    check("preprint stays labelled", all(i["design"].startswith("Preprint") for i in research if i["source"].startswith("medRxiv")))
    check("excerpt is marked as coming from the abstract", all(i["finding"].startswith("From the abstract:") for i in research))
    check("no paper appears twice", len({i["url"] for i in research + news} | {q["url"] for q in issue["quickHits"]}) ==
          len(research) + len(news) + len(issue["quickHits"]))
    safety = issue["sections"][1]["items"]
    check("relevant remifentanil shortage kept as a safety item", any("Remifentanil" in i["title"] for i in safety))
    check("irrelevant vitamin recall left out", not any("Vitamin" in i["title"] for i in safety))
    check("coverage says it is a backup and names the failed source", "backup" in issue["coverage"].lower() and "TGA safety alerts" in issue["coverage"])
    check("excerpt trimmed", bb.excerpt("Background. " + "Long sentence here. " * 40).__len__() <= bb.EXCERPT_CHARS + 1)
    check("conclusion preferred", bb.excerpt("Methods: we did a trial of many things. Conclusions: Sugammadex reduced PONV in this large trial.") ==
          "Sugammadex reduced PONV in this large trial.")

    # Skip rule: a recent issue means nothing is built.
    feed_recent = {"issues": [dict(feed["issues"][0], published=(now - dt.timedelta(hours=6)).isoformat())]}
    age = now - dt.datetime.fromisoformat(feed_recent["issues"][0]["published"])
    check("skip rule: issue published 6 hours ago counts as recent", age < dt.timedelta(days=bb.SKIP_IF_PUBLISHED_WITHIN_DAYS))

    for n, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {n}")
    if errors:
        print("Validator said:", errors)
    failed = [n for n, ok in checks if not ok]
    print(f"\n{len(checks) - len(failed)}/{len(checks)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
