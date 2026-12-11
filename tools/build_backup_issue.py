#!/usr/bin/env python3
"""Publish a plain backup issue from literature/latest.json when the written issue hasn't arrived.

Runs on GitHub's servers at Monday noon Perth (.github/workflows/backup-issue.yml), after the
Monday writing run should have published. If an issue was published in the last 5 days it does
nothing. Otherwise it builds an issue with no AI step at all: the top papers by the fetcher's
rule-based score (study design, journal tier, size), a short excerpt from each abstract, safety
alerts from the official feeds, and a clear note that this week's summaries weren't written.

Usage (from the repo root):
  python3 tools/build_backup_issue.py              # write issues/<id>.json and rebuild feed.json if needed
  python3 tools/build_backup_issue.py --dry-run    # build and validate, print a summary, write nothing
  python3 tools/build_backup_issue.py --force      # build even if an issue was published recently (testing)

Standard library only. Exits 0 when nothing is needed, 1 if the issue fails validation.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_feed  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERTH = dt.timezone(dt.timedelta(hours=8))
SKIP_IF_PUBLISHED_WITHIN_DAYS = 5
RESEARCH_ITEMS = 8
MAX_PER_TOPIC = 2
QUICK_HITS = 8
SAFETY_ITEMS = 4
EXCERPT_CHARS = 320


def load(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return json.load(fh)


def slug(text, used):
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-") or "item"
    s, n = base, 2
    while s in used:
        s, n = f"{base}-{n}", n + 1
    used.add(s)
    return s


def excerpt(abstract):
    """A short excerpt: the conclusion if the abstract labels one, else its opening sentences."""
    a = re.sub(r"\s+", " ", abstract or "").strip()
    if not a:
        return ""
    m = re.search(r"\b(conclusions?|interpretation|in conclusion)\s*[:.]?\s*(.+)$", a, re.I)
    text = m.group(2) if m and len(m.group(2)) > 40 else a
    if len(text) > EXCERPT_CHARS:
        cut = text[:EXCERPT_CHARS]
        end = cut.rfind(". ")
        text = cut[:end + 1] if end > 120 else cut.rsplit(" ", 1)[0] + "…"
    return text


def short_date(d):
    return d.strftime("%-d %b")


def pick_research(papers):
    """Top papers with abstracts, keeping a spread of topics; guidelines go to the news section."""
    research, news, used_topics = [], [], {}
    for p in papers:
        if not p.get("abstract") or not p.get("url"):
            continue
        if p.get("design", "").endswith("Guideline/consensus"):
            if len(news) < 4:
                news.append(p)
            continue
        topic = (p.get("topics") or ["General"])[0]
        if used_topics.get(topic, 0) >= MAX_PER_TOPIC:
            continue
        research.append(p)
        used_topics[topic] = used_topics.get(topic, 0) + 1
        if len(research) >= RESEARCH_ITEMS:
            break
    return research, news


def paper_item(p, used):
    design = p.get("design") or "Paper"
    if p.get("n"):
        design += f" · n≈{p['n']:,}"
    date = p.get("onlineDate") or p.get("pubmedEntryDate")
    item = {
        "id": slug(p["title"], used),
        "title": p["title"],
        "source": p["journal"],
        "date": date,
        "tags": (p.get("topics") or ["General"])[:3],
        "design": design,
        "finding": "From the abstract: “" + excerpt(p["abstract"]) + "”",
        "trust": "Picked automatically on study design, journal and size (" + ", ".join(p.get("why") or []) + "). Not checked by a reader.",
        "soWhat": "No summary was written this week. Open the paper to judge whether it applies to you.",
        "verdict": "know",
        "url": p["url"],
    }
    if p.get("dateBasis", "").startswith("newly indexed"):
        item["dateNote"] = p["dateBasis"]
    return item


def alert_item(a, used):
    summary = re.sub(r"\s+", " ", a.get("summary") or "").strip()
    if len(summary) > EXCERPT_CHARS:
        summary = summary[:EXCERPT_CHARS].rsplit(" ", 1)[0] + "…"
    return {
        "id": slug(a["title"], used),
        "title": a["title"],
        "source": a["source"],
        "date": a["date"],
        "tags": ["Safety"] if a.get("kind") != "supply" else ["Supply"],
        "finding": summary or "See the alert for details.",
        "soWhat": "Automatic copy of the official notice. Open it for the full wording and dates.",
        "verdict": "know",
        "url": a["url"],
    }


def quick_hit(p):
    q = {"text": p["title"], "source": p["journal"], "url": p["url"]}
    d = p.get("onlineDate") or p.get("pubmedEntryDate")
    if d:
        q["date"] = d
    return q


def build_issue(feed, lit, now):
    prev = max(feed["issues"], key=lambda i: i["id"])
    win = lit["window"]
    papers = lit.get("papers") or []
    alerts = [a for a in (lit.get("alerts") or []) if a.get("anaesthesiaRelevant") and (a.get("url") or "").startswith("https://")]
    used = set()
    research, news = pick_research(papers)
    chosen = {p["url"] for p in research + news}
    quick = [p for p in papers + (lit.get("alsoSeen") or []) if p.get("url") and p["url"] not in chosen][:QUICK_HITS]
    wf, wt = dt.date.fromisoformat(win["from"]), dt.date.fromisoformat(win["to"])

    failed = lit.get("sourcesFailed") or []
    gaps = []
    if failed:
        gaps.append("Sources that didn't answer this week: " + ", ".join(f.replace("Feed · ", "").replace("Crossref · ", "Crossref ") for f in failed) + ".")
    try:
        generated = dt.datetime.fromisoformat(lit["generated"])
        if (now - generated).days > 2:
            gaps.append(f"The literature list is from {generated.date().isoformat()}, so it may be out of date.")
    except (KeyError, ValueError):
        pass
    coverage = (
        "Automatic backup issue: the written digest for this week didn't arrive by midday Monday, so this list was "
        "published without summaries. Papers are ranked by rules (study design, journal and size), and each finding "
        "is a short excerpt from the abstract, not checked by a reader. " + " ".join(gaps)
    ).strip()

    n_papers = lit.get("counts", {}).get("papers", len(papers))
    tldr = [
        "Backup issue: this week's written digest didn't arrive, so here is the ranked list without summaries.",
        f"{n_papers} new papers found for {short_date(wf)} to {short_date(wt)}; the top {len(research)} with abstracts are below.",
        (f"{len(alerts)} anaesthesia-related safety or supply notice(s) from the TGA and FDA feeds."
         if alerts else "No anaesthesia-related safety notices in the feeds that answered."),
    ]
    issue = {
        "id": now.date().isoformat(),
        "number": prev["number"] + 1,
        "title": f"Backup list: top papers for {short_date(wf)} to {short_date(wt)}",
        "published": now.isoformat(timespec="seconds"),
        "window": {"from": win["from"], "to": win["to"]},
        "readMinutes": 5,
        "tldr": tldr,
        "sections": [
            {"id": "research", "title": "Research", "items": [paper_item(p, used) for p in research]},
            {"id": "safety", "title": "Safety & supply", "items": [alert_item(a, used) for a in alerts[:SAFETY_ITEMS]]},
            {"id": "news", "title": "Guidelines & news", "items": [paper_item(p, used) for p in news]},
        ],
        "quickHits": [quick_hit(p) for p in quick],
        "dates": [],
        "coverage": coverage,
        "backup": True,
    }
    return issue


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--github-annotations", action="store_true")
    args = ap.parse_args()
    now = dt.datetime.now(PERTH).replace(microsecond=0)

    feed = load("feed.json")
    prev = max(feed["issues"], key=lambda i: i["id"])
    age = now - dt.datetime.fromisoformat(prev["published"])
    if age < dt.timedelta(days=SKIP_IF_PUBLISHED_WITHIN_DAYS) and not args.force:
        print(f"Issue {prev['number']} was published {age.days} day(s) ago; no backup needed.")
        return 0
    try:
        lit = load("literature/latest.json")
    except FileNotFoundError:
        print("literature/latest.json is missing; can't build a backup issue.", file=sys.stderr)
        return 1

    if lit["window"]["to"] <= prev["window"]["to"]:
        print(f"literature/latest.json covers {lit['window']['from']} to {lit['window']['to']}, which the last issue "
              "already covered; the weekly fetch probably didn't run. No backup issue.", file=sys.stderr)
        return 1
    issue = build_issue(feed, lit, now)
    path = os.path.join(ROOT, "issues", issue["id"] + ".json")
    errors = []
    build_feed.check_issue(path, issue, errors)
    lines = [f"Backup issue {issue['number']} ({issue['id']}): {issue['title']}",
             f"{len(issue['sections'][0]['items'])} research, {len(issue['sections'][1]['items'])} safety, "
             f"{len(issue['sections'][2]['items'])} guidelines, {len(issue['quickHits'])} quick hits",
             "Validation: " + ("passed" if not errors else "FAILED: " + "; ".join(errors))]
    lines += [f"  {it['source']}: {it['title'][:100]}" for s in issue["sections"] for it in s["items"]]
    print("\n".join(lines))
    if args.github_annotations:
        msg = "%0A".join(l.replace("%", "%25") for l in lines)
        print(f"::notice title=Backup issue preview::{msg}")
    if errors:
        return 1
    if args.dry_run:
        return 0
    if os.path.exists(path):
        print(f"{path} already exists; not overwriting.", file=sys.stderr)
        return 1
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(issue, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_feed.py")])
    if r.returncode != 0:
        os.remove(path)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
