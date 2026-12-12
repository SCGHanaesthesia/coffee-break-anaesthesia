#!/usr/bin/env python3
"""Check an issue's facts against its sources, and record those sources in sources/<id>.json.

Run from the repo root, after writing the issue and before building the feed:

    python3 tools/check_issue.py issues/2026-12-14.json

For every story and quick hit it finds the source record: the PubMed/Crossref record in
work/harvest.json (matched by the item's "pmid", or the DOI in its "url"; "morePmids" adds further
papers when one story covers several), or, for web pages such as a shortage notice, the text saved in
work/pages/<item-id>.txt (first line the URL, then the page text).
It then checks that

  * every story and quick hit has a source,
  * the item's "url" is the source's URL and, for papers, its "date" is the day the paper went online
    (or the day PubMed listed it),
  * every number written in the item appears in the source's title or text,
  * every number in the TL;DR lines appears in one of the issue's sources.

A number that is honestly not in the source (calculated, or taken from the full paper) must be listed in
the item's "unsourced" list with a reason; the app shows these to the reader. Words ("three") and signs
are not checked, and years are ignored, so this is a net for slips, not a substitute for reading.

    python3 tools/check_issue.py --verify     # re-check every issue that has a sources file (used by CI)

sources/<id>.json keeps each source's identifiers and the numbers found in it, not its text.
"""
import argparse
import datetime as dt
import glob
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERTH = dt.timezone(dt.timedelta(hours=8))
FIRST_CHECKED_ISSUE = 10  # issues 1-9 were written before sources were recorded
ITEM_TEXT_FIELDS = ("title", "design", "finding", "trust", "soWhat", "text")

# Thousands written with commas or thin/non-breaking spaces. Sources may also use a plain space (12 345).
_GROUPED = re.compile(r"(?<![\d.,])\d{1,3}(?:[,   ]\d{3})+(?![\d,])")
_GROUPED_SOURCE = re.compile(r"(?<![\d.,])\d{1,3}(?:[,    ]\d{3})+(?![\d,])")
_NUMBER = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?")


_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
          "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_WORDS = {w: i for i, w in enumerate(_UNITS)}
_WORDS.update({w: 20 + 10 * i for i, w in enumerate(_TENS)})
_WORD_NUMBER = re.compile(r"\b(%s)(?:[- ](%s))?\b" % ("|".join(_UNITS + _TENS), "|".join(_UNITS[1:10])), re.I)


def canonical(token):
    """'0.80' -> '0.8', '5.0' -> '5', '007' -> '7', so equal values compare equal."""
    whole, _, frac = token.partition(".")
    whole = whole.lstrip("0") or "0"
    frac = frac.rstrip("0")
    return f"{whole}.{frac}" if frac else whole


def _prepare(text):
    # The Lancet prints decimals with a raised dot (0·82); JAMA drops the leading zero (P<.001).
    text = re.sub(r"(?<=\d)·(?=\d)", ".", text or "")
    return re.sub(r"(?<![\d.])\.(?=\d)", "0.", text)


def numbers_written(text):
    """Numbers in text we wrote. '1,234' is read as 1234."""
    text = _prepare(text)
    text = _GROUPED.sub(lambda m: re.sub(r"\D", "", m.group(0)), text)
    return {canonical(t) for t in _NUMBER.findall(text)}


def numbers_in_source(text):
    """Numbers in a source: digits, grouped digits both joined (12345) and as printed, and number words."""
    text = _prepare(text)
    found = {canonical(t) for t in _NUMBER.findall(text)}
    for m in _GROUPED_SOURCE.finditer(text):
        found.add(canonical(re.sub(r"\D", "", m.group(0))))
    # Abstracts spell out small numbers ("Sixteen trials"); we may write them as digits.
    for m in _WORD_NUMBER.finditer(text):
        first = _WORDS[m.group(1).lower()]
        found.add(str(first))
        if m.group(2) and first >= 20:
            found.add(str(first + _WORDS[m.group(2).lower()]))
    return found


def is_year(token):
    return token.isdigit() and 1990 <= int(token) <= 2035


def entries(issue):
    """Every story and quick hit: (kind, entry)."""
    out = [("item", it) for s in issue.get("sections") or [] for it in s.get("items") or []]
    out += [("quick", q) for q in issue.get("quickHits") or []]
    return out


def doi_of(url):
    m = re.match(r"https://doi\.org/(.+)$", url or "")
    return m.group(1).lower() if m else None


def allowed_unsourced(entry, errors, where):
    allowed = set()
    for u in entry.get("unsourced") or []:
        if not isinstance(u, dict) or not u.get("value") or not u.get("why"):
            errors.append(f"{where}: each 'unsourced' entry needs a 'value' and a 'why'")
            continue
        allowed |= numbers_written(str(u["value"]))
    return allowed


def build_sources(issue, harvest, pages_dir):
    """Match each entry to its source. Returns (sources dict, errors)."""
    errors = []
    by_pmid = {r["pmid"]: r for r in harvest.get("records", []) if r.get("pmid")}
    by_doi = {r["doi"]: r for r in harvest.get("records", []) if r.get("doi")}
    items = {}
    for kind, e in entries(issue):
        eid = e.get("id")
        where = f"{kind} {eid!r}"
        if not eid:
            errors.append(f"{kind} without an id: {str(e.get('title') or e.get('text'))[:60]!r}")
            continue
        rec = None
        if e.get("pmid"):
            rec = by_pmid.get(str(e["pmid"]))
            if not rec:
                errors.append(f"{where}: pmid {e['pmid']} is not in the harvest")
                continue
        elif doi_of(e.get("url")):
            rec = by_doi.get(doi_of(e["url"]))
        page = os.path.join(pages_dir, eid + ".txt")
        more = []
        for extra in e.get("morePmids") or []:
            if str(extra) not in by_pmid:
                errors.append(f"{where}: morePmids has {extra}, which is not in the harvest")
            else:
                more.append(by_pmid[str(extra)])
        if rec:
            if not rec.get("abstract"):
                errors.append(f"{where}: the harvest has no abstract for this paper, so nothing can be checked. "
                              f"Save the text you read to {os.path.relpath(page, ROOT)} or drop the item.")
                continue
            text = "\n".join(r["title"] + "\n" + (r.get("abstract") or "") for r in [rec] + more)
            items[eid] = {
                "kind": rec.get("via", "pubmed"), "pmid": rec.get("pmid"), "doi": rec.get("doi"),
                "url": rec["url"], "title": rec["title"], "journal": rec.get("journal"),
                "firstOnline": rec.get("firstOnline"), "addedToPubMed": rec.get("addedToPubMed"),
            }
            if more:
                items[eid]["morePmids"] = [r["pmid"] for r in more]
        elif os.path.exists(page):
            with open(page, encoding="utf-8") as fh:
                url, _, text = fh.read().partition("\n")
            url = url.strip()
            if not url.startswith("https://") or len(text.strip()) < 40:
                errors.append(f"{where}: {os.path.relpath(page, ROOT)} must start with the page's https:// URL "
                              "on its own line, followed by the page text")
                continue
            items[eid] = {"kind": "page", "url": url}
        else:
            errors.append(f"{where}: no source. Give the item the 'pmid' of a harvested paper, or save the page "
                          f"text to {os.path.relpath(page, ROOT)}")
            continue
        items[eid]["numbers"] = sorted(numbers_in_source(text))
        items[eid]["sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return items, errors


def verify(issue, sources):
    """Check an issue against its recorded sources. Returns a list of problems."""
    errors = []
    items = sources.get("items", {})
    pool = set()
    for kind, e in entries(issue):
        eid = e.get("id")
        where = f"{kind} {eid!r}"
        src = items.get(eid)
        if not src:
            errors.append(f"{where}: no recorded source")
            continue
        allowed = allowed_unsourced(e, errors, where)
        have = set(src.get("numbers", []))
        pool |= have | allowed
        same_doi = doi_of(e.get("url")) and doi_of(e.get("url")) == doi_of(src.get("url"))
        if e.get("url") != src.get("url") and not same_doi:
            errors.append(f"{where}: url is {e.get('url')!r} but its source is {src.get('url')!r}")
        # The publisher's online date and the day PubMed listed the paper can differ; either is acceptable.
        dates = {d for d in (src.get("firstOnline"), src.get("addedToPubMed")) if d}
        if src.get("kind") != "page" and dates and e.get("date") not in dates:
            errors.append(f"{where}: date is {e.get('date')!r} but the source record says "
                          + " or ".join(sorted(dates)))
        for field in ITEM_TEXT_FIELDS:
            for n in sorted(numbers_written(e.get(field))):
                if n not in have and n not in allowed and not is_year(n):
                    errors.append(f"{where}: {field} has the number {n}, which is not in its source. "
                                  "Correct it, reword it, or list it under 'unsourced' with a reason.")
    for i, line in enumerate(issue.get("tldr") or [], 1):
        for n in sorted(numbers_written(line)):
            if n not in pool and not is_year(n):
                errors.append(f"tldr line {i}: the number {n} is not in any of this issue's sources")
    extra = set(items) - {e.get("id") for _, e in entries(issue)}
    if extra:
        errors.append(f"sources recorded for items that aren't in the issue: {sorted(extra)}")
    return errors


def sources_path(issue_id):
    return os.path.join(ROOT, "sources", issue_id + ".json")


def verify_all():
    """Problems across every issue that should have (or has) a sources file."""
    problems = []
    for path in sorted(glob.glob(os.path.join(ROOT, "issues", "*.json"))):
        with open(path, encoding="utf-8") as fh:
            issue = json.load(fh)
        sp = sources_path(issue.get("id", ""))
        if not os.path.exists(sp):
            if isinstance(issue.get("number"), int) and issue["number"] >= FIRST_CHECKED_ISSUE:
                problems.append(f"{os.path.basename(path)}: no sources/{issue.get('id')}.json. "
                                "Run tools/check_issue.py on it.")
            continue
        with open(sp, encoding="utf-8") as fh:
            sources = json.load(fh)
        problems += [f"{os.path.basename(path)}: {e}" for e in verify(issue, sources)]
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("issue", nargs="?", help="path to the issue JSON to check")
    ap.add_argument("--harvest", default=os.path.join(ROOT, "work", "harvest.json"))
    ap.add_argument("--pages", default=os.path.join(ROOT, "work", "pages"))
    ap.add_argument("--verify", action="store_true", help="re-check all issues against their sources files")
    args = ap.parse_args()

    if args.verify:
        problems = verify_all()
    else:
        if not args.issue:
            ap.error("give an issue file, or --verify")
        with open(args.issue, encoding="utf-8") as fh:
            issue = json.load(fh)
        if not os.path.exists(args.harvest):
            sys.exit(f"{args.harvest} not found. Run tools/harvest.py first.")
        with open(args.harvest, encoding="utf-8") as fh:
            harvest = json.load(fh)
        items, problems = build_sources(issue, harvest, args.pages)
        sources = {
            "issue": issue.get("id"),
            "checked": dt.datetime.now(PERTH).isoformat(timespec="seconds"),
            "harvestWindow": harvest.get("window"),
            "harvestedPmids": harvest.get("harvestedPmids", []),
            "harvestedDois": harvest.get("harvestedDois", []),
            "items": items,
        }
        if not problems:
            problems = verify(issue, sources)
        if not problems:
            os.makedirs(os.path.join(ROOT, "sources"), exist_ok=True)
            with open(sources_path(issue["id"]), "w", encoding="utf-8") as fh:
                json.dump(sources, fh, ensure_ascii=False, indent=1)
                fh.write("\n")
            print(f"OK: {len(items)} item(s) checked; sources/{issue['id']}.json written")

    if problems:
        print(f"{len(problems)} problem(s):")
        for p in problems:
            print("  -", p)
        sys.exit(1)
    if args.verify:
        print("OK: every issue with a sources file matches it")


if __name__ == "__main__":
    main()
