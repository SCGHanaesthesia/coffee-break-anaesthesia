#!/usr/bin/env python3
"""Harvest the week's papers from PubMed, with abstracts, so issues are written from real records.

Run from the repo root:

    python3 tools/harvest.py                 # window worked out from the newest issue
    python3 tools/harvest.py --from 2026-12-08 --to 2026-12-14

It writes work/harvest.json (not committed). Every record carries the PubMed ID, DOI, title, journal,
publication types, the date it first went online, and the abstract exactly as PubMed holds it.

What counts as "this week": a paper belongs to the week in which PubMed first listed it. The search
reaches back a few days before the window and drops anything an earlier harvest already saw, so a
paper listed late on the day of a run is picked up by the next run instead of being lost.

Set NCBI_API_KEY (free from an NCBI account) to be rate-limited less; the script works without it.
"""
import argparse
import datetime as dt
import glob
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
PERTH = dt.timezone(dt.timedelta(hours=8))
LOOKBACK_DAYS = 3

# PubMed title abbreviation -> print ISSN (checked against Crossref). Every paper in these is harvested.
CORE_ISSN = {
    "Br J Anaesth": "0007-0912", "Anaesthesia": "0003-2409", "Anesthesiology": "0003-3022",
    "Anesth Analg": "0003-2999", "Eur J Anaesthesiol": "0265-0215", "Reg Anesth Pain Med": "1098-7339",
    "Anaesth Intensive Care": "0310-057X", "Can J Anaesth": "0832-610X", "J Clin Anesth": "0952-8180",
    "BJA Open": "2772-6096", "Anaesth Rep": "2637-3726", "Intensive Care Med": "0342-4642",
    "Crit Care Med": "0090-3493",
}
CORE_JOURNALS = list(CORE_ISSN)
CROSSREF = "https://api.crossref.org/journals/"
# Only papers matching TOPIC_FILTER are harvested from these.
GENERAL_JOURNALS = [
    "N Engl J Med", "JAMA", "Lancet", "BMJ", "JAMA Surg", "JAMA Netw Open", "Ann Surg", "Br J Surg",
]
TOPIC_TERMS = [
    "anesthesia", "anaesthesia", "anesthetic*", "anaesthetic*", "anesthesiolog*", "anaesthesiolog*",
    "perioperative", "peri-operative", "postoperative", "post-operative", "intraoperative",
    "preoperative", "surgery", "surgical", "intensive care", "critical care", "critically ill",
    "sepsis", "septic", "analgesi*", "opioid*", "pain", "mechanical ventilation", "intubation",
    "airway", "transfusion", "resuscitation", "cardiac arrest", "extracorporeal", "sedation",
    "delirium", "vasopressor*", "nerve block", "epidural", "spinal", "caesarean", "cesarean",
]
MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def eutils(endpoint, params, attempts=8):
    """POST to an E-utilities endpoint, backing off on rate limits and network errors."""
    params = dict(params)
    key = os.environ.get("NCBI_API_KEY")
    if key:
        params["api_key"] = key
    params.setdefault("tool", "coffee-break-harvest")
    data = urllib.parse.urlencode(params).encode()
    last = None
    for attempt in range(attempts):
        time.sleep(0.5 if attempt == 0 else min(60, 3 * 2 ** (attempt - 1)))
        try:
            with urllib.request.urlopen(urllib.request.Request(EUTILS + endpoint, data=data), timeout=60) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            log(f"  {endpoint}: {e}; retrying")
    raise RuntimeError(f"PubMed did not answer after {attempts} attempts: {last}")


def journal_clause(names):
    return "(" + " OR ".join(f'"{n}"[ta]' for n in names) + ")"


def topic_clause():
    return "(" + " OR ".join(
        (f"{t}[tiab]" if t.endswith("*") else f'"{t}"[tiab]') for t in TOPIC_TERMS) + ")"


def date_clause(start, end):
    a, b = start.strftime("%Y/%m/%d"), end.strftime("%Y/%m/%d")
    return f'("{a}"[edat] : "{b}"[edat])'


def build_queries(start, end):
    when = date_clause(start, end)
    return {
        "core": f"{journal_clause(CORE_JOURNALS)} AND {when}",
        "general": f"{journal_clause(GENERAL_JOURNALS)} AND {topic_clause()} AND {when}",
    }


def search(term):
    ids, start, total = [], 0, None
    while total is None or start < total:
        raw = eutils("esearch.fcgi", {"db": "pubmed", "term": term, "retmode": "json",
                                      "retmax": 500, "retstart": start})
        res = json.loads(raw)["esearchresult"]
        if "ERROR" in res:
            raise RuntimeError(f"PubMed search error: {res['ERROR']}")
        total = int(res["count"])
        batch = res.get("idlist", [])
        if not batch:
            break
        ids.extend(batch)
        start += len(batch)
    if total is not None and len(ids) != total:
        raise RuntimeError(f"PubMed said {total} results but returned {len(ids)}")
    return ids


def _text(el):
    """All text inside an element, with inline markup (<i>, <sub>, ...) flattened."""
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""


def _date(el):
    """YYYY-MM-DD from a PubMed date element, or None if it has no full day."""
    if el is None:
        return None
    y, m, d = el.findtext("Year"), el.findtext("Month"), el.findtext("Day")
    if not (y and m and d):
        return None
    month = int(m) if m.isdigit() else MONTHS.get(m[:3].lower())
    if not month:
        return None
    try:
        return dt.date(int(y), month, int(d)).isoformat()
    except ValueError:
        return None


def parse_articles(xml_bytes):
    """Turn an efetch PubmedArticleSet into a list of plain records."""
    out = []
    for art in ET.fromstring(xml_bytes).findall("PubmedArticle"):
        cit = art.find("MedlineCitation")
        article = cit.find("Article")
        pmid = cit.findtext("PMID")

        doi = None
        for aid in art.findall("PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "doi" and aid.text:
                doi = aid.text.strip().lower()
        if not doi:
            for loc in article.findall("ELocationID"):
                if loc.get("EIdType") == "doi" and loc.text:
                    doi = loc.text.strip().lower()

        parts = []
        for ab in article.findall("Abstract/AbstractText"):
            body = _text(ab)
            if not body:
                continue
            label = ab.get("Label")
            parts.append(f"{label}: {body}" if label else body)
        abstract = "\n".join(parts) or None

        added = None
        for d in art.findall("PubmedData/History/PubMedPubDate"):
            if d.get("PubStatus") == "entrez":
                added = _date(d)
        electronic = None
        for d in article.findall("ArticleDate"):
            if d.get("DateType") == "Electronic":
                electronic = _date(d)
        first_online = min(x for x in (electronic, added) if x) if (electronic or added) else None

        authors = article.findall("AuthorList/Author")
        first_author = None
        group = None
        for a in authors:
            if a.findtext("CollectiveName") and not group:
                group = a.findtext("CollectiveName").strip()
            elif a.findtext("LastName") and not first_author:
                first_author = (a.findtext("LastName") + " " + (a.findtext("Initials") or "")).strip()

        out.append({
            "pmid": pmid,
            "doi": doi,
            "url": f"https://doi.org/{doi}" if doi else f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            "title": _text(article.find("ArticleTitle")),
            "journal": cit.findtext("MedlineJournalInfo/MedlineTA") or article.findtext("Journal/ISOAbbreviation"),
            "types": [t.text for t in article.findall("PublicationTypeList/PublicationType") if t.text],
            "firstOnline": first_online,
            "addedToPubMed": added,
            "firstAuthor": first_author,
            "group": group,
            "authorCount": len(authors),
            "abstract": abstract,
        })
    return out


def fetch(pmids):
    records = []
    for i in range(0, len(pmids), 100):
        chunk = pmids[i:i + 100]
        got = parse_articles(eutils("efetch.fcgi", {"db": "pubmed", "id": ",".join(chunk), "retmode": "xml"}))
        records.extend(got)
        log(f"  fetched {len(records)}/{len(pmids)}")
    missing = set(pmids) - {r["pmid"] for r in records}
    if missing:
        # Books and deleted records come back in other shapes; say so rather than drop them silently.
        log(f"  note: {len(missing)} PubMed ID(s) returned no article record: {sorted(missing)}")
    return records, sorted(missing)


def crossref_journal(issn, start, end, attempts=5):
    """DOIs Crossref registered for one journal in the window: [{doi, title, registered, abstract}]."""
    query = urllib.parse.urlencode({
        "filter": f"from-created-date:{start.isoformat()},until-created-date:{end.isoformat()},type:journal-article",
        "rows": 500, "select": "DOI,title,created,abstract",
    })
    req = urllib.request.Request(f"{CROSSREF}{issn}/works?{query}",
                                 headers={"User-Agent": "coffee-break-harvest/1.0"})
    last = None
    for attempt in range(attempts):
        time.sleep(1.5 if attempt == 0 else min(60, 4 * 2 ** (attempt - 1)))
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                msg = json.loads(r.read())["message"]
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
    else:
        raise RuntimeError(f"Crossref did not answer for {issn}: {last}")
    if msg["total-results"] > len(msg["items"]):
        raise RuntimeError(f"Crossref has {msg['total-results']} results for {issn}, more than one page")
    out = []
    for it in msg["items"]:
        abstract = it.get("abstract")
        if abstract:
            abstract = html.unescape(re.sub(r"<[^>]+>", " ", abstract))
            abstract = re.sub(r"\s+", " ", abstract).strip() or None
        title = html.unescape(re.sub(r"<[^>]+>", "", (it.get("title") or [""])[0])).strip()
        out.append({"doi": it["DOI"].lower(), "title": title,
                    "registered": it["created"]["date-time"][:10], "abstract": abstract})
    return out


NOT_A_PAPER = re.compile(r"^(table of contents|editorial board|issue information|on the cover|"
                         r"masthead|contents|cover|instructions (for|to) authors)\b", re.I)


def dois_in_pubmed(dois):
    """For those of these DOIs PubMed already holds: {doi: date PubMed listed it}."""
    present = {}
    dois = sorted(dois)
    for i in range(0, len(dois), 80):
        chunk = dois[i:i + 80]
        ids = search(" OR ".join(f'"{d}"[doi]' for d in chunk))
        if ids:
            got, _ = fetch(ids)
            present.update({r["doi"]: r["addedToPubMed"] for r in got if r["doi"] in chunk})
    return present


def crossref_supplement(start, end, known_dois):
    """Core-journal papers Crossref knows about that PubMed hasn't listed yet.

    Returns (records with an abstract, title-only entries still waiting on PubMed, journals that failed).
    """
    with_abstract, waiting, failed = [], [], []
    candidates = []
    for journal, issn in CORE_ISSN.items():
        try:
            found = crossref_journal(issn, start, end)
        except RuntimeError as e:
            log(f"  {e}")
            failed.append(journal)
            continue
        for f in found:
            if f["doi"] not in known_dois and f["title"] and not NOT_A_PAPER.match(f["title"]):
                candidates.append((journal, f))
    # Anything PubMed listed before this search's dates belonged to an earlier week, so it isn't new now.
    listed = dois_in_pubmed({f["doi"] for _, f in candidates}) if candidates else {}
    for journal, f in candidates:
        when = listed.get(f["doi"])
        if when and when < start.isoformat():
            continue
        if f["abstract"]:
            with_abstract.append({
                "pmid": None, "doi": f["doi"], "url": f"https://doi.org/{f['doi']}", "title": f["title"],
                "journal": journal, "types": [], "firstOnline": f["registered"], "addedToPubMed": None,
                "firstAuthor": None, "group": None, "authorCount": None, "abstract": f["abstract"],
                "via": "crossref",
            })
        else:
            waiting.append({"doi": f["doi"], "title": f["title"], "journal": journal,
                            "registered": f["registered"]})
    return with_abstract, waiting, failed


def load_issues():
    issues = []
    for path in sorted(glob.glob(os.path.join(ROOT, "issues", "*.json"))):
        with open(path, encoding="utf-8") as fh:
            issues.append(json.load(fh))
    return issues


def previously_seen():
    """PubMed IDs and DOIs earlier harvests already offered, read from the committed sources files."""
    pmids, dois = set(), set()
    for path in glob.glob(os.path.join(ROOT, "sources", "*.json")):
        with open(path, encoding="utf-8") as fh:
            src = json.load(fh)
        pmids.update(src.get("harvestedPmids", []))
        dois.update(src.get("harvestedDois", []))
    return pmids, dois


def covered_dois(issues):
    """DOIs already written up in an earlier issue, so the writer doesn't repeat them."""
    found = {}
    for issue in issues:
        entries = [it for s in issue.get("sections", []) for it in s.get("items", [])]
        entries += issue.get("quickHits", [])
        for e in entries:
            m = re.match(r"https://doi\.org/(.+)$", e.get("url") or "")
            if m:
                found[urllib.parse.unquote(m.group(1)).lower()] = issue.get("number")
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="start", help="window start, YYYY-MM-DD (default: day after the newest issue's window)")
    ap.add_argument("--to", dest="end", help="window end, YYYY-MM-DD (default: today in Perth)")
    ap.add_argument("--out", default=os.path.join(ROOT, "work", "harvest.json"))
    args = ap.parse_args()

    issues = load_issues()
    today = dt.datetime.now(PERTH).date()
    end = dt.date.fromisoformat(args.end) if args.end else today
    if args.start:
        start = dt.date.fromisoformat(args.start)
    elif issues:
        start = dt.date.fromisoformat(issues[-1]["window"]["to"]) + dt.timedelta(days=1)
    else:
        start = end - dt.timedelta(days=6)
    if start > end:
        sys.exit(f"Window start {start} is after its end {end}.")

    seen, seen_dois = previously_seen()
    # Without earlier harvests there is nothing to de-duplicate against, so don't reach back.
    search_from = start - dt.timedelta(days=LOOKBACK_DAYS) if seen else start
    search_to = end + dt.timedelta(days=1)  # PubMed's day can run ahead of or behind Perth's
    log(f"Window {start} to {end}; searching PubMed entry dates {search_from} to {search_to}")

    queries = build_queries(search_from, search_to)
    pmids, group_of = [], {}
    for name, term in queries.items():
        ids = search(term)
        log(f"  {name}: {len(ids)} record(s)")
        for i in ids:
            if i not in group_of:
                group_of[i] = name
                pmids.append(i)

    fresh = [p for p in pmids if p not in seen]
    log(f"{len(pmids)} found, {len(pmids) - len(fresh)} already offered by an earlier harvest")
    records, missing = fetch(fresh)
    # A paper offered last time from Crossref turns up in PubMed later under a new ID; don't offer it twice.
    records = [r for r in records if not (r["doi"] and r["doi"] in seen_dois)]
    for r in records:
        r["via"] = "pubmed"

    log("Checking Crossref for papers PubMed hasn't listed yet")
    known = {r["doi"] for r in records if r["doi"]} | seen_dois
    extra, waiting, crossref_failed = crossref_supplement(search_from, end, known)
    log(f"  {len(extra)} with an abstract, {len(waiting)} title-only")
    records.extend(extra)

    covered = covered_dois(issues)
    for r in records:
        r["journalSet"] = group_of.get(r["pmid"], "core")
        r["coveredInIssue"] = covered.get(r["doi"]) if r["doi"] else None
    records.sort(key=lambda r: (r["journal"] or "", r["firstOnline"] or "", r["pmid"]))

    by_journal = {}
    for r in records:
        by_journal[r["journal"]] = by_journal.get(r["journal"], 0) + 1
    wanted = CORE_JOURNALS + GENERAL_JOURNALS
    out = {
        "harvested": dt.datetime.now(PERTH).isoformat(timespec="seconds"),
        "window": {"from": start.isoformat(), "to": end.isoformat()},
        "searched": {"from": search_from.isoformat(), "to": search_to.isoformat()},
        "queries": queries,
        "counts": {j: by_journal.get(j, 0) for j in wanted},
        "noRecords": [j for j in wanted if not by_journal.get(j)],
        "unparsedPmids": missing,
        "crossrefFailed": crossref_failed,
        "awaitingPubMed": waiting,
        "harvestedPmids": sorted((r["pmid"] for r in records if r["pmid"]), key=int),
        "harvestedDois": sorted(r["doi"] for r in extra),
        "records": records,
    }
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
        fh.write("\n")

    with_abstract = sum(1 for r in records if r["abstract"])
    print(f"{args.out}: {len(records)} record(s), {with_abstract} with an abstract")
    for j in wanted:
        print(f"  {by_journal.get(j, 0):4d}  {j}")
    if out["noRecords"]:
        print("No records this window from: " + ", ".join(out["noRecords"]))
    if waiting:
        print(f"{len(waiting)} paper(s) are online but not yet in PubMed and have no abstract on Crossref; "
              "they are listed under awaitingPubMed and will be harvested once PubMed lists them.")
    if crossref_failed:
        print("Crossref could not be read for: " + ", ".join(crossref_failed))


if __name__ == "__main__":
    main()
