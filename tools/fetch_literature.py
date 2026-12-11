#!/usr/bin/env python3
"""Fetch this week's candidate papers and safety/supply notices for Coffee Break.

Runs unattended (GitHub Actions, weekly) using only open scholarly APIs and official RSS
feeds from the fixed list in literature/sources.json, so the weekly writing run never has
to browse the web:

  * Crossref    - newest DOIs per journal ISSN, dated by online-first registration
  * PubMed      - abstracts, publication types and MeSH via NCBI E-utilities
  * OpenAlex    - abstract fallback for papers PubMed hasn't indexed yet
  * Europe PMC  - second abstract fallback
  * medRxiv     - preprints in anaesthesia, intensive care and pain medicine (labelled as preprints)
  * RSS         - TGA and FDA alerts, recalls, shortages and news

Output: literature/<run date>.json and literature/latest.json (same content), with papers
ranked, tagged by topic and de-duplicated against earlier issues and earlier candidate files.

Usage (from the repo root):
  python3 tools/fetch_literature.py                 # window from feed.json, write files
  python3 tools/fetch_literature.py --dry-run       # fetch and report, write nothing
  python3 tools/fetch_literature.py --from 2026-12-01 --to 2026-12-07

Standard library only. Optional environment: NCBI_API_KEY (faster PubMed), CROSSREF_MAILTO
(Crossref polite pool). Neither is required.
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
LIT_DIR = os.path.join(ROOT, "literature")
PERTH = dt.timezone(dt.timedelta(hours=8))
UA = "coffee-break-digest/1.0 (+https://github.com/SCGHanaesthesia/coffee-break-anaesthesia)"
LATE_LOOKBACK_DAYS = 21   # how far back an online-first date may be for a newly indexed paper
FULL_DETAIL_LIMIT = 120   # papers kept with abstracts; the rest are listed briefly
KEEP_WEEKLY_FILES = 12
TIME_BUDGET_S = 8 * 60     # stop starting new requests after this, so the job always finishes and reports
EUROPEPMC_BUDGET_S = 90    # Europe PMC is often slow or down from GitHub; never let it eat the run
STARTED = time.monotonic()
PROGRESS_FILE = os.environ.get("LIT_PROGRESS_FILE")


def over_budget():
    return time.monotonic() - STARTED > TIME_BUDGET_S


def progress(msg):
    """Log a line with elapsed seconds to stderr (and to a file a later workflow step can show)."""
    line = f"[{time.monotonic() - STARTED:6.1f}s] {msg}"
    print(line, file=sys.stderr, flush=True)
    if PROGRESS_FILE:
        with open(PROGRESS_FILE, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

# --------------------------------------------------------------------------- HTTP


def http_get(url, accept="application/json", tries=3, timeout=25):
    last = None
    for attempt in range(tries):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt + 1)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            time.sleep(2 ** attempt + 1)
    raise last


def get_json(url):
    return json.loads(http_get(url).decode("utf-8"))


# --------------------------------------------------------------------------- text helpers

TAG = re.compile(r"<[^>]+>")
WS = re.compile(r"\s+")


def clean(text):
    if not text:
        return ""
    text = TAG.sub(" ", text)
    return WS.sub(" ", html.unescape(text)).strip()


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def norm_doi(d):
    d = (d or "").strip().lower()
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
    return d


def iso(d):
    return d.isoformat() if d else None


def date_from_parts(parts):
    """Crossref date-parts [[y, m, d]] -> date (missing month/day -> None for precision)."""
    try:
        p = parts["date-parts"][0]
        if len(p) < 3 or None in p[:3]:
            return None
        return dt.date(int(p[0]), int(p[1]), int(p[2]))
    except (KeyError, IndexError, TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- relevance rules

TOPIC_RULES = [
    ("Airway", r"\bairway|intubat|laryngoscop|tracheal tube|extubat|supraglottic|laryngeal mask|front[- ]of[- ]neck|tracheostom|videolaryngoscop|oxygenation during|apnoeic|apneic|high[- ]flow nasal"),
    ("Obstetric", r"obstetric|caesarean|cesarean|labou?r analgesia|labou?r epidural|parturient|pregnan|postpartum|peripartum|pre-?eclampsia"),
    ("Paediatric", r"paediatric|pediatric|child|infant|neonat|adolescen"),
    ("Regional", r"nerve block|regional an|plexus|epidural|spinal an|neuraxial|intrathecal|fascial plane|erector spinae|interscalene|local anaesthetic systemic|local anesthetic systemic|\bLAST\b"),
    ("Cardiac", r"cardiac surg|cardiopulmonary bypass|coronary|myocardial|cardiac arrest|heart failure|atrial fibrillation|valve|aortic|\bMINS\b|troponin"),
    ("Neuro", r"craniotomy|neurosurg|stroke|traumatic brain|intracranial|electroencephal|\bEEG\b|burst suppression"),
    ("Geriatric & cognition", r"delirium|postoperative cognitive|neurocognitive|dementia|frail|older adult|elderly|geriatric"),
    ("Pain", r"\bpain\b|analgesi|opioid|ketamine|lidocaine infusion|gabapentin|chronic postsurgical|morphine|fentanyl|buprenorphine|tapentadol"),
    ("Critical care", r"intensive care|critical(ly)? ill|\bICU\b|sepsis|septic|mechanical ventilation|\bARDS\b|vasopressor|resuscitat|ECMO"),
    ("Pharmacology", r"propofol|sevoflurane|desflurane|volatile|remimazolam|dexmedetomidine|sugammadex|neostigmine|rocuronium|neuromuscular block|anaphyla|\bPONV\b|nausea and vomiting|tranexamic|dexamethasone|glp-1|semaglutide|sglt2"),
    ("Transfusion & haematology", r"transfusion|haemorrhag|hemorrhag|anaemi|anemi|bleeding|coagul|anticoagul|fibrinogen|thromboembol"),
    ("Periop medicine", r"perioperative|preoperative|postoperative complication|prehabilitation|enhanced recovery|\bERAS\b|acute kidney injury|risk (score|prediction)|fasting|aspiration"),
    ("Safety & human factors", r"patient safety|adverse event|incident|medication error|human factors|simulation|teamwork|checklist|wrong[- ]site|drug error"),
    ("Education & workforce", r"\btrainee|residen(cy|ts)\b|education|curriculum|burnout|wellbeing|workforce|fatigue"),
    ("Sustainability", r"sustainab|carbon|greenhouse|environmental impact|nitrous oxide waste|climate"),
]
TOPIC_RE = [(t, re.compile(p, re.I)) for t, p in TOPIC_RULES]

# Used to keep general-journal papers only when they matter to anaesthetists. Matched against the
# title and MeSH terms only (abstracts mention surgery or pain in passing far too often).
RELEVANT_RE = re.compile(
    r"an(a)?esthe|perioperative|peri-operative|preoperative|pre-operative|intraoperative|intra-operative|"
    r"postoperative|post-operative|postsurgical|after (cardiac |major |noncardiac |non-cardiac )?surgery|"
    r"surgical patients|analgesi|opioid|sedation|sedative|delirium|intubat|airway|tracheostom|"
    r"critical(ly)? ill|critical care|intensive care|\bICU\b|sepsis|septic shock|mechanical(ly)? ventilat|"
    r"cardiac arrest|nerve block|epidural|spinal block|neuraxial|neuromuscular block|ketamine|propofol|"
    r"dexmedetomidine|transfusion|caesarean|cesarean|labou?r analgesia|resuscitation fluid|vasopressor|"
    r"ARDS|respiratory failure|ECMO|enhanced recovery|prehabilitation",
    re.I,
)
SURGICAL_ONLY_RE = re.compile(r"^(surgery|surgical procedures, operative|general surgery)$", re.I)

# For alert feeds: anaesthesia-relevant drugs and devices.
ALERT_RELEVANT_RE = re.compile(
    r"an(a)?esthe|propofol|ketamine|thiopent|etomidate|midazolam|remimazolam|dexmedetomidine|"
    r"sevoflurane|desflurane|isoflurane|nitrous|rocuronium|vecuronium|suxamethonium|succinylcholine|"
    r"atracurium|cisatracurium|sugammadex|neostigmine|glycopyrr|atropine|bupivacaine|levobupivacaine|"
    r"ropivacaine|lidocaine|lignocaine|prilocaine|chloroprocaine|fentanyl|remifentanil|alfentanil|"
    r"sufentanil|morphine|hydromorphone|oxycodone|tapentadol|paracetamol|acetaminophen|parecoxib|"
    r"ondansetron|droperidol|dexamethasone|metaraminol|phenylephrine|ephedrine|noradrenaline|"
    r"norepinephrine|adrenaline|epinephrine|vasopressin|amiodarone|esmolol|magnesium|heparin|"
    r"protamine|tranexamic|albumin|intravenous fluid|sodium chloride|hartmann|plasma-?lyte|"
    r"dantrolene|intralipid|lipid emulsion|ventilator|laryngoscop|endotracheal|tracheal tube|"
    r"laryngeal mask|airway|oxygen|infusion pump|syringe pump|epidural|spinal needle|nerve block|"
    r"patient monitor|pulse oximet|capnograph|defibrillat|bag[- ]valve|resuscitat|guidewire|"
    r"central venous|catheter|cannula|anaphyla",
    re.I,
)

EXCLUDE_TYPES = {
    "Letter", "Comment", "Published Erratum", "News", "Biography", "Portrait", "Interview",
    "Personal Narrative", "Newspaper Article", "Retraction of Publication",
}
NON_RESEARCH_TITLE = re.compile(
    r"^(re:|reply|response to|in reply|correspondence|comment on|erratum|correction|corrigendum|"
    r"author correction|retraction note|expression of concern|editorial|issue information|"
    r"table of contents|cover image|front matter|masthead|in this issue|obituary)\b",
    re.I,
)
RETRACTION_RE = re.compile(r"retraction|retracted|expression of concern", re.I)


def design_of(title, abstract, pub_types, mesh):
    """Return (label, score, reasons) from publication types, MeSH and text cues."""
    text = f"{title} {abstract}"
    pt = set(pub_types or [])
    reasons = []
    if pt & {"Practice Guideline", "Guideline", "Consensus Development Conference"} or re.search(
        r"\bguideline|consensus statement|recommendations? (from|of) the|practice advisory|position statement", title, re.I
    ):
        label, score = "Guideline/consensus", 40
    elif "Meta-Analysis" in pt or re.search(r"meta-?analys", title, re.I):
        label, score = "Meta-analysis", 30
    elif "Randomized Controlled Trial" in pt or re.search(r"randomi[sz]ed|randomi[sz]ation", title, re.I) or re.search(
        r"\b(were|was) randomi[sz]ed|randomly (assigned|allocated)", abstract, re.I
    ):
        label, score = "RCT", 30
    elif "Systematic Review" in pt or re.search(r"systematic review", title, re.I):
        label, score = "Systematic review", 22
    elif re.search(r"cohort|registry|population-based|retrospective|prospective|observational|database", text, re.I):
        label, score = "Observational", 15
    elif "Review" in pt or re.search(r"\breview\b|narrative review|state of the art", title, re.I):
        label, score = "Review", 8
    elif "Case Reports" in pt or re.search(r"case report|case series", title, re.I):
        label, score = "Case report", -15
    else:
        label, score = "Other", 5
    reasons.append(label)
    if "Multicenter Study" in pt or re.search(r"multi-?cent(re|er)|multinational|international,? multi", text, re.I):
        score += 10
        reasons.append("multicentre")
    if re.search(r"\bprotocol\b|study design and rationale|statistical analysis plan", title, re.I):
        score -= 12
        reasons.append("protocol")
    mesh_l = {m.lower() for m in (mesh or [])}
    if "animals" in mesh_l and "humans" not in mesh_l:
        score -= 25
        reasons.append("animal study")
    elif re.search(r"\b(rats?|mice|murine|porcine model|in vitro|cadaver)\b", title, re.I):
        score -= 20
        reasons.append("lab/cadaver study")
    return label, score, reasons


def sample_size(abstract):
    best = 0
    for m in re.finditer(r"(?:\bn\s*=\s*)(\d{1,3}(?:,\d{3})+|\d+)|(\d{1,3}(?:,\d{3})+|\d{3,7})\s+(?:patients|participants|adults|children|women|parturients|people|individuals|procedures|operations|surgeries|cases|admissions|infants|subjects)", abstract or "", re.I):
        raw = (m.group(1) or m.group(2) or "").replace(",", "")
        try:
            v = int(raw)
        except ValueError:
            continue
        if 1900 <= v <= 2100 and not m.group(1):
            continue  # likely a year
        best = max(best, v)
    return best or None


def topics_of(title, abstract, mesh, journal_name):
    text = f"{title} {abstract} {' '.join(mesh or [])}"
    out = [t for t, rx in TOPIC_RE if rx.search(text)]
    if not out and journal_name in ("Regional Anesthesia & Pain Medicine",):
        out = ["Regional"]
    return out[:3] or ["General"]


# --------------------------------------------------------------------------- window and history


def load_feed():
    with open(os.path.join(ROOT, "feed.json"), encoding="utf-8") as fh:
        return json.load(fh)


def default_window(today):
    feed = load_feed()
    issues = feed.get("issues") or []
    newest = max(issues, key=lambda i: i.get("id", "")) if issues else None
    if newest and newest.get("window", {}).get("to"):
        start = dt.date.fromisoformat(newest["window"]["to"]) + dt.timedelta(days=1)
    else:
        start = today - dt.timedelta(days=6)
    if start > today:
        start = today - dt.timedelta(days=6)
    return start, today


def featured_history():
    """DOIs and titles already featured in an issue, and DOIs offered in earlier candidate files."""
    featured_dois, featured_titles, offered = set(), set(), set()
    for path in glob.glob(os.path.join(ROOT, "issues", "*.json")):
        try:
            issue = json.load(open(path, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        items = [it for s in issue.get("sections") or [] for it in s.get("items") or []]
        items += issue.get("quickHits") or []
        for it in items:
            url = it.get("url") or ""
            m = re.search(r"doi\.org/(.+)$", url)
            if m:
                featured_dois.add(norm_doi(urllib.parse.unquote(m.group(1))))
            if it.get("title"):
                featured_titles.add(norm_title(it["title"]))
    for path in glob.glob(os.path.join(LIT_DIR, "20*.json")):
        try:
            data = json.load(open(path, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for p in (data.get("papers") or []) + (data.get("alsoSeen") or []):
            if p.get("doi"):
                offered.add(norm_doi(p["doi"]))
    return featured_dois, featured_titles, offered


# --------------------------------------------------------------------------- Crossref


def crossref_journal(j, since, until, status):
    """All journal-article DOIs registered in [since, until] for one journal."""
    params = {
        "filter": ",".join(f"issn:{i}" for i in j["issn"])
        + f",from-created-date:{since},until-created-date:{until},type:journal-article",
        "rows": "500",
        "select": "DOI,title,created,published-online,container-title,author,abstract",
        "cursor": "*",
    }
    if os.environ.get("CROSSREF_MAILTO"):
        params["mailto"] = os.environ["CROSSREF_MAILTO"]
    out = []
    for _page in range(10):
        data = get_json("https://api.crossref.org/works?" + urllib.parse.urlencode(params))
        msg = data.get("message", {})
        items = msg.get("items", [])
        for w in items:
            title = clean((w.get("title") or [""])[0])
            created = date_from_parts(w.get("created", {}))
            online = date_from_parts(w.get("published-online", {})) if w.get("published-online") else None
            # published-online is the true online-first date; DOI registration (created) is only a
            # fallback because some publishers register DOIs days before the paper goes live.
            first_online = online or created
            authors = w.get("author") or []
            first = authors[0].get("family", "") if authors else ""
            out.append({
                "doi": norm_doi(w.get("DOI")),
                "title": title,
                "journal": j["name"],
                "onlineDate": first_online,
                "authors": (first + (" et al." if len(authors) > 1 else "")) if first else "",
                "abstract": clean(w.get("abstract")),
                "abstractSource": "Crossref" if w.get("abstract") else None,
            })
        if not items or len(out) >= msg.get("total-results", 0) or not msg.get("next-cursor"):
            break
        params["cursor"] = msg["next-cursor"]
    status["count"] = len(out)
    return out


# --------------------------------------------------------------------------- PubMed

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"


def eutils(endpoint, params):
    params = dict(params, tool="coffee-break-digest")
    if os.environ.get("NCBI_API_KEY"):
        params["api_key"] = os.environ["NCBI_API_KEY"]
    data = urllib.parse.urlencode(params)
    time.sleep(0.12 if "api_key" in params else 0.4)
    return http_get(EUTILS + endpoint + "?" + data, accept="*/*", timeout=60)


TOPIC_QUERY = (
    '(anesthesia[mh] OR anaesthe*[tiab] OR anesthe*[tiab] OR perioperative[tiab] OR intraoperative[tiab] '
    'OR postoperative[tiab] OR preoperative[tiab] OR surgery[tiab] OR surgical[tiab] OR analgesi*[tiab] '
    'OR opioid*[tiab] OR sedation[tiab] OR delirium[tiab] OR intubation[tiab] OR airway[tiab] '
    'OR "critically ill"[tiab] OR "intensive care"[tiab] OR sepsis[tiab] OR "mechanical ventilation"[tiab] '
    'OR "cardiac arrest"[tiab] OR "nerve block"[tiab] OR epidural[tiab] OR transfusion[tiab])'
)


def pubmed_search(journals, since, until):
    """PMIDs whose PubMed entry date falls in [since, until]."""
    def q(js, topic):
        ta = " OR ".join(f'"{j["ta"]}"[ta]' for j in js)
        base = f"({ta}) AND (\"{since:%Y/%m/%d}\"[edat] : \"{until:%Y/%m/%d}\"[edat])"
        return f"{base} AND {TOPIC_QUERY}" if topic else base

    pmids = []
    for topic in (False, True):
        js = [j for j in journals if (j["filter"] == "topic") == topic]
        if not js:
            continue
        raw = eutils("esearch.fcgi", {"db": "pubmed", "term": q(js, topic), "retmax": "2000", "retmode": "json"})
        pmids += json.loads(raw.decode("utf-8"))["esearchresult"].get("idlist", [])
    return list(dict.fromkeys(pmids))


def _text(el):
    return clean(ET.tostring(el, encoding="unicode", method="text")) if el is not None else ""


def _pm_date(el):
    if el is None:
        return None
    try:
        y = int(el.findtext("Year"))
        m = el.findtext("Month") or "1"
        m = int(m) if m.isdigit() else dt.datetime.strptime(m[:3], "%b").month
        d = int(el.findtext("Day") or 1)
        return dt.date(y, m, d)
    except (TypeError, ValueError):
        return None


def parse_pubmed_xml(raw):
    out = []
    root = ET.fromstring(raw)
    for art in root.iter("PubmedArticle"):
        mc = art.find("MedlineCitation")
        a = mc.find("Article")
        pmid = mc.findtext("PMID")
        title = _text(a.find("ArticleTitle"))
        parts = []
        for ab in a.findall("Abstract/AbstractText"):
            label = ab.get("Label")
            txt = _text(ab)
            parts.append(f"{label}: {txt}" if label else txt)
        abstract = " ".join(p for p in parts if p)
        doi = None
        for aid in art.findall("PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "doi":
                doi = norm_doi(aid.text)
        if not doi:
            for eid in a.findall("ELocationID"):
                if eid.get("EIdType") == "doi":
                    doi = norm_doi(eid.text)
        epub = _pm_date(a.find("ArticleDate"))
        entrez = None
        for ppd in art.findall("PubmedData/History/PubMedPubDate"):
            if ppd.get("PubStatus") == "entrez":
                entrez = _pm_date(ppd)
        authors = a.findall("AuthorList/Author")
        first = (authors[0].findtext("LastName") or authors[0].findtext("CollectiveName") or "") if authors else ""
        out.append({
            "pmid": pmid,
            "doi": doi,
            "title": title,
            "journalAbbrev": mc.findtext("MedlineJournalInfo/MedlineTA") or a.findtext("Journal/ISOAbbreviation"),
            "abstract": abstract,
            "pubTypes": [pt.text for pt in a.findall("PublicationTypeList/PublicationType") if pt.text],
            "mesh": [mh.findtext("DescriptorName") for mh in mc.findall("MeshHeadingList/MeshHeading") if mh.findtext("DescriptorName")],
            "epubDate": epub,
            "entrezDate": entrez,
            "authors": (first + (" et al." if len(authors) > 1 else "")) if first else "",
        })
    return out


def pubmed_fetch(pmids):
    out = []
    for i in range(0, len(pmids), 200):
        raw = eutils("efetch.fcgi", {"db": "pubmed", "id": ",".join(pmids[i:i + 200]), "retmode": "xml"})
        out += parse_pubmed_xml(raw)
    return out


def pubmed_by_doi(dois):
    """Look up PubMed records for DOIs Crossref found but the date search missed."""
    pmids = []
    for i in range(0, len(dois), 40):
        term = " OR ".join(f'"{d}"[doi]' for d in dois[i:i + 40])
        raw = eutils("esearch.fcgi", {"db": "pubmed", "term": term, "retmax": "200", "retmode": "json"})
        pmids += json.loads(raw.decode("utf-8"))["esearchresult"].get("idlist", [])
    return pubmed_fetch(list(dict.fromkeys(pmids))) if pmids else []


# --------------------------------------------------------------------------- Europe PMC


def europepmc_abstract(doi):
    q = urllib.parse.urlencode({"query": f'DOI:"{doi}"', "resultType": "core", "format": "json", "pageSize": "1"})
    data = json.loads(http_get("https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + q,
                               tries=1, timeout=15).decode("utf-8"))
    res = data.get("resultList", {}).get("result", [])
    if res and res[0].get("abstractText"):
        r = res[0]
        pts = (r.get("pubTypeList") or {}).get("pubType") or []
        return clean(r["abstractText"]), pts
    return None, []


# --------------------------------------------------------------------------- OpenAlex


def openalex_abstracts(dois):
    """Abstracts for up to 50 DOIs per request, rebuilt from OpenAlex's inverted index."""
    out = {}
    for i in range(0, len(dois), 50):
        chunk = dois[i:i + 50]
        q = urllib.parse.urlencode({"filter": "doi:" + "|".join(chunk), "per-page": "50",
                                    "select": "doi,abstract_inverted_index"})
        data = get_json("https://api.openalex.org/works?" + q)
        for w in data.get("results", []):
            inv = w.get("abstract_inverted_index") or {}
            if not inv:
                continue
            pos = sorted((p, word) for word, ps in inv.items() for p in ps)
            out[norm_doi(w.get("doi"))] = clean(" ".join(word for _, word in pos))
        time.sleep(0.2)
    return out


# --------------------------------------------------------------------------- medRxiv

MEDRXIV_CATEGORY_RE = re.compile(r"an(a)?esthe|intensive care|critical care|pain medicine", re.I)
PREPRINT_PENALTY = 10


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def medrxiv_preprints(since, until, status):
    """medRxiv preprints posted in [since, until] in the anaesthesia, ICU and pain categories.

    Uses the public bioRxiv/medRxiv API (100 records a page). Keeps the newest version of each DOI.
    """
    out = {}
    cursor, total = 0, None
    for _page in range(40):
        if over_budget():
            status["note"] = "stopped early: time budget"
            break
        data = get_json(f"https://api.biorxiv.org/details/medrxiv/{since}/{until}/{cursor}")
        msg = (data.get("messages") or [{}])[0]
        coll = data.get("collection") or []
        if total is None:
            try:
                total = int(msg.get("total", 0))
            except (TypeError, ValueError):
                total = 0
        for r in coll:
            if not MEDRXIV_CATEGORY_RE.search(r.get("category") or ""):
                continue
            doi = norm_doi(r.get("doi"))
            if not doi:
                continue
            try:
                posted = dt.date.fromisoformat((r.get("date") or "")[:10])
            except ValueError:
                posted = None
            prev = out.get(doi)
            if prev and _int(prev["version"]) >= _int(r.get("version")):
                continue
            authors = (r.get("authors") or "").split(";")
            first = authors[0].split(",")[0].strip() if authors and authors[0].strip() else ""
            out[doi] = {
                "doi": doi,
                "title": clean(r.get("title")),
                "abstract": clean(r.get("abstract")),
                "postedDate": posted,
                "version": r.get("version"),
                "category": r.get("category"),
                "authors": (first + (" et al." if len(authors) > 1 else "")) if first else "",
            }
        cursor += len(coll)
        if not coll or cursor >= (total or 0):
            break
        time.sleep(0.3)
    status["count"] = len(out)
    status["scanned"] = cursor
    return list(out.values())


# --------------------------------------------------------------------------- RSS


def parse_feed(raw):
    root = ET.fromstring(raw)
    items = []
    for it in root.iter():
        tag = it.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        f = {c.tag.split("}")[-1]: c for c in it}
        title = clean(f["title"].text if "title" in f and f["title"].text else _text(f.get("title")))
        link = ""
        if "link" in f:
            link = (f["link"].text or f["link"].get("href") or "").strip()
        when = None
        for key in ("pubDate", "published", "updated", "date"):
            if key in f and f[key].text:
                when = parse_any_date(f[key].text)
                if when:
                    break
        desc_el = f.get("description") if "description" in f else f.get("summary")
        desc = clean(desc_el.text or "") if desc_el is not None else ""
        items.append({"title": title, "url": link, "date": when, "summary": desc[:600]})
    return items


def parse_any_date(s):
    s = s.strip()
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M %z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
        try:
            d = dt.datetime.strptime(s.replace("GMT", "+0000").replace("UTC", "+0000") if "%z" in fmt else s, fmt)
            if d.tzinfo:
                d = d.astimezone(PERTH)
            return d.date()
        except ValueError:
            continue
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    return dt.date.fromisoformat(m.group(1)) if m else None


# --------------------------------------------------------------------------- assemble


def build(window_from, window_to, sources, log):
    status = {}
    journals = sources["journals"]
    by_ta = {j["ta"].lower(): j for j in journals}
    since = window_from - dt.timedelta(days=LATE_LOOKBACK_DAYS)

    # 1. Crossref: newest DOIs per journal (dated by online-first registration)
    cross = {}
    for j in journals:
        st = status.setdefault(f"Crossref · {j['name']}", {})
        if over_budget():
            st.update(ok=False, error="skipped: time budget used up")
            continue
        t0 = time.monotonic()
        try:
            for rec in crossref_journal(j, since, window_to, st):
                if rec["doi"]:
                    rec["_journal"] = j
                    cross[rec["doi"]] = rec
            st["ok"] = True
        except Exception as e:  # noqa: BLE001
            st.update(ok=False, error=f"{type(e).__name__}: {e}"[:200])
        st["seconds"] = round(time.monotonic() - t0, 1)
        progress(f"Crossref {j['name']}: {st.get('count', 0)} DOIs, {st['seconds']}s, ok={st.get('ok')}")
        time.sleep(0.2)
    log(f"Crossref: {len(cross)} DOIs across {len(journals)} journals")

    # 2. PubMed: everything entered in the window, plus PubMed records for Crossref DOIs
    pm = {}
    st = status.setdefault("PubMed", {})
    t0 = time.monotonic()
    try:
        pmids = pubmed_search(journals, window_from, window_to)
        progress(f"PubMed search: {len(pmids)} PMIDs")
        recs = pubmed_fetch(pmids)
        progress(f"PubMed fetch: {len(recs)} records")
        found = {r["doi"] for r in recs if r["doi"]}
        # Only look up Crossref DOIs that could still count (online in the window); older ones are
        # covered by the entry-date search above.
        missing = [d for d, c in cross.items() if d not in found and c["onlineDate"] and c["onlineDate"] >= window_from]
        if not over_budget():
            recs += pubmed_by_doi(missing)
            progress(f"PubMed DOI lookups for {len(missing)} new Crossref DOIs done")
        for r in recs:
            key = r["doi"] or f"pmid:{r['pmid']}"
            pm[key] = r
        st.update(ok=True, count=len(pm))
    except Exception as e:  # noqa: BLE001
        st.update(ok=False, error=f"{type(e).__name__}: {e}"[:200])
    st["seconds"] = round(time.monotonic() - t0, 1)
    log(f"PubMed: {len(pm)} records")

    # 3. Merge on DOI
    papers = {}
    for key in set(cross) | set(pm):
        c, p = cross.get(key), pm.get(key)
        j = c["_journal"] if c else by_ta.get((p.get("journalAbbrev") or "").lower())
        if j is None and p:
            j = next((x for x in journals if x["ta"].lower() == (p.get("journalAbbrev") or "").lower().replace(".", "")), None)
        if j is None:
            continue
        title = (p or {}).get("title") or (c or {}).get("title") or ""
        abstract = (p or {}).get("abstract") or (c or {}).get("abstract") or ""
        dates = [d for d in ((c or {}).get("onlineDate"), (p or {}).get("epubDate")) if d]
        online = min(dates) if dates else None
        papers[key] = {
            "doi": (c or p).get("doi"),
            "pmid": (p or {}).get("pmid"),
            "title": title,
            "journal": j["name"],
            "journalTier": j["tier"],
            "group": j["group"],
            "filter": j["filter"],
            "onlineDate": online,
            "entrezDate": (p or {}).get("entrezDate"),
            "authors": (p or {}).get("authors") or (c or {}).get("authors") or "",
            "abstract": abstract,
            "abstractSource": "PubMed" if (p or {}).get("abstract") else ((c or {}).get("abstractSource")),
            "pubTypes": (p or {}).get("pubTypes") or [],
            "mesh": (p or {}).get("mesh") or [],
        }

    # 3b. medRxiv preprints (their own category filter; marked so they are never mistaken for papers)
    st = status.setdefault("medRxiv", {})
    t0 = time.monotonic()
    if sources.get("preprints", {}).get("medrxiv", True) and not over_budget():
        try:
            for r in medrxiv_preprints(window_from, window_to, st):
                if r["doi"] in papers:
                    continue
                papers[r["doi"]] = {
                    "doi": r["doi"], "pmid": None, "title": r["title"],
                    "journal": "medRxiv (preprint)", "journalTier": 3, "group": "preprint", "filter": "all",
                    "onlineDate": r["postedDate"], "entrezDate": None, "authors": r["authors"],
                    "abstract": r["abstract"], "abstractSource": "medRxiv" if r["abstract"] else None,
                    "pubTypes": ["Preprint"], "mesh": [], "preprintCategory": r["category"],
                }
            st["ok"] = True
        except Exception as e:  # noqa: BLE001
            st.update(ok=False, error=f"{type(e).__name__}: {e}"[:200])
    else:
        st.update(ok=True, note="skipped")
    st["seconds"] = round(time.monotonic() - t0, 1)
    progress(f"medRxiv: {st.get('count', 0)} preprints in scope, ok={st.get('ok')}")

    # 4. Keep papers new to the reader in this window
    featured_dois, featured_titles, offered = featured_history()
    kept, dropped = [], {"notInWindow": 0, "nonResearch": 0, "offTopic": 0, "alreadyFeatured": 0, "offeredBefore": 0}
    for p in papers.values():
        od, ed = p["onlineDate"], p["entrezDate"]
        if od and window_from <= od <= window_to:
            p["dateBasis"] = "online-first date in window"
        elif ed and window_from <= ed <= window_to and (od is None or od >= since):
            p["dateBasis"] = "newly indexed; online " + (od.isoformat() if od else "date unknown")
            p["lateIndexed"] = True
        else:
            dropped["notInWindow"] += 1
            continue
        if set(p["pubTypes"]) & EXCLUDE_TYPES and not RETRACTION_RE.search(p["title"]):
            dropped["nonResearch"] += 1
            continue
        if NON_RESEARCH_TITLE.search(p["title"]) or not p["title"]:
            dropped["nonResearch"] += 1
            continue
        mesh_text = " ".join(m for m in p["mesh"] if not SURGICAL_ONLY_RE.match(m))
        if p["filter"] == "topic" and not RELEVANT_RE.search(f"{p['title']} {mesh_text}"):
            dropped["offTopic"] += 1
            continue
        if (p["doi"] and norm_doi(p["doi"]) in featured_dois) or norm_title(p["title"]) in featured_titles:
            dropped["alreadyFeatured"] += 1
            continue
        if p.get("lateIndexed") and p["doi"] and norm_doi(p["doi"]) in offered:
            dropped["offeredBefore"] += 1
            continue
        kept.append(p)

    # 5. Europe PMC abstracts for anything still missing one (capped)
    st = status.setdefault("OpenAlex", {})
    need = [x["doi"] for x in kept if not x["abstract"] and x["doi"]]
    try:
        found = openalex_abstracts(need) if need and not over_budget() else {}
        for p in kept:
            if not p["abstract"] and p["doi"] and found.get(norm_doi(p["doi"])):
                p["abstract"], p["abstractSource"] = found[norm_doi(p["doi"])], "OpenAlex"
        st.update(ok=True, asked=len(need), count=len(found))
    except Exception as e:  # noqa: BLE001
        st.update(ok=False, error=f"{type(e).__name__}: {e}"[:200])
    progress(f"OpenAlex: {st.get('count', 0)} abstracts for {len(need)} papers without one")

    st = status.setdefault("Europe PMC", {"ok": True, "count": 0, "errors": 0})
    misses = 0
    epmc_t0 = time.monotonic()
    for p in [x for x in kept if not x["abstract"] and x["doi"]][:150]:
        if over_budget():
            st["note"] = "stopped early: time budget"
            break
        if time.monotonic() - epmc_t0 > EUROPEPMC_BUDGET_S:
            st["note"] = f"stopped after {EUROPEPMC_BUDGET_S}s"
            break
        if misses >= 2:
            st.update(ok=False, note="stopped after 2 errors in a row")
            break
        try:
            ab, pts = europepmc_abstract(p["doi"])
            misses = 0
            if ab:
                p["abstract"], p["abstractSource"] = ab, "Europe PMC"
                p["pubTypes"] = p["pubTypes"] or pts
                st["count"] += 1
        except Exception as e:  # noqa: BLE001
            misses += 1
            st["errors"] += 1
            st["lastError"] = f"{type(e).__name__}: {e}"[:200]
        time.sleep(0.25)
    progress(f"Europe PMC: {st.get('count', 0)} abstracts, {st.get('errors', 0)} errors, "
             f"{round(time.monotonic() - epmc_t0, 1)}s {st.get('note', '')}".rstrip())

    # 6. Score and tag
    for p in kept:
        label, score, why = design_of(p["title"], p["abstract"], p["pubTypes"], p["mesh"])
        n = sample_size(p["abstract"])
        if n and n >= 10000:
            score += 15
            why.append(f"n≈{n:,}")
        elif n and n >= 1000:
            score += 8
            why.append(f"n≈{n:,}")
        tier_pts = {1: 20, 2: 10, 3: 0}[p["journalTier"]]
        score += tier_pts
        why.append(f"tier {p['journalTier']} journal")
        if p["group"] == "general" and p["journalTier"] == 1:
            score += 10
            why.append("anaesthesia-relevant paper in a major general journal")
        if p["group"] == "preprint":
            score -= PREPRINT_PENALTY
            why.append("preprint, not peer reviewed")
            label = "Preprint · " + label
        if RETRACTION_RE.search(p["title"]):
            score += 25
            why.append("retraction/expression of concern")
        if not p["abstract"]:
            score -= 5
            why.append("no abstract yet")
        p.update(design=label, n=n, score=score, why=why, topics=topics_of(p["title"], p["abstract"], p["mesh"], p["journal"]))

    kept.sort(key=lambda x: (-x["score"], -(x["onlineDate"] or dt.date.min).toordinal()))
    return kept, dropped, status


def fetch_alerts(sources, window_from, window_to, status):
    since = window_from - dt.timedelta(days=3)
    out = []
    dead_hosts = set()  # a host that timed out once is skipped for the rest of the run
    for f in sources["feeds"]:
        st = status.setdefault(f"Feed · {f['name']}", {})
        t0 = time.monotonic()
        try:
            items, errs = None, []
            for url in [f["url"]] + f.get("fallbackUrls", []):
                host = urllib.parse.urlparse(url).netloc
                if host in dead_hosts:
                    errs.append(f"{host}: skipped after an earlier timeout")
                    continue
                try:
                    items = parse_feed(http_get(url, accept="application/rss+xml, application/xml, text/xml, */*", tries=2, timeout=30))
                    st["url"] = url
                    break
                except Exception as e:  # noqa: BLE001
                    if isinstance(e, (TimeoutError, urllib.error.URLError)) and not isinstance(e, urllib.error.HTTPError):
                        dead_hosts.add(host)
                    errs.append(f"{url}: {type(e).__name__}: {e}"[:160])
            if items is None:
                raise RuntimeError(" | ".join(errs))
            n = 0
            for it in items:
                if not it["date"] or not (since <= it["date"] <= window_to):
                    continue
                relevant = bool(ALERT_RELEVANT_RE.search(f"{it['title']} {it['summary']}"))
                if f["filter"] == "relevant" and not relevant:
                    continue
                out.append({"source": f["name"], "kind": f["kind"], "anaesthesiaRelevant": relevant, **it})
                n += 1
            st.update(ok=True, items=len(items), inWindow=n)
        except Exception as e:  # noqa: BLE001
            st.update(ok=False, error=f"{type(e).__name__}: {e}"[:200])
        st["seconds"] = round(time.monotonic() - t0, 1)
        progress(f"Feed {f['name']}: ok={st.get('ok')} {st['seconds']}s")
    out.sort(key=lambda a: (not a["anaesthesiaRelevant"], a["kind"], a["date"]), reverse=False)
    return out


def paper_out(p, full):
    d = {
        "title": p["title"],
        "journal": p["journal"],
        "journalTier": p["journalTier"],
        "onlineDate": iso(p["onlineDate"]),
        "pubmedEntryDate": iso(p["entrezDate"]),
        "dateBasis": p["dateBasis"],
        "doi": p["doi"],
        "url": f"https://doi.org/{p['doi']}" if p["doi"] else (f"https://pubmed.ncbi.nlm.nih.gov/{p['pmid']}/" if p["pmid"] else None),
        "pmid": p["pmid"],
        "design": p["design"],
        "score": p["score"],
        "why": p["why"],
        "topics": p["topics"],
    }
    if full:
        d.update(authors=p["authors"], n=p["n"], pubTypes=p["pubTypes"], abstract=p["abstract"], abstractSource=p["abstractSource"])
    return d


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="wfrom")
    ap.add_argument("--to", dest="wto")
    ap.add_argument("--dry-run", action="store_true", help="fetch and print a report; write nothing")
    ap.add_argument("--github-annotations", action="store_true", help="also print the report as GitHub notices")
    args = ap.parse_args()

    today = dt.datetime.now(PERTH).date()
    wfrom, wto = default_window(today)
    if args.wfrom:
        wfrom = dt.date.fromisoformat(args.wfrom)
    if args.wto:
        wto = dt.date.fromisoformat(args.wto)
    sources = json.load(open(os.path.join(LIT_DIR, "sources.json"), encoding="utf-8"))
    log = progress
    log(f"Window {wfrom} to {wto} (Perth)")

    papers, dropped, status = build(wfrom, wto, sources, log)
    alerts = fetch_alerts(sources, wfrom, wto, status)

    by_topic = {}
    for i, p in enumerate(papers[:FULL_DETAIL_LIMIT]):
        by_topic.setdefault(p["topics"][0], []).append(i)
    failed = [k for k, v in status.items() if not v.get("ok")]
    empty = [k for k, v in status.items() if v.get("ok") and k.startswith("Crossref") and not v.get("count")]
    out = {
        "generated": dt.datetime.now(PERTH).isoformat(timespec="seconds"),
        "window": {"from": wfrom.isoformat(), "to": wto.isoformat()},
        "howToUse": (
            "Papers are sorted by score (study design + journal tier + size), newest first within a score. "
            "'papers' have abstracts; 'alsoSeen' are lower-ranked titles only. 'byTopic' indexes 'papers' by "
            "primary topic. Dates: onlineDate is the earliest online-first date from Crossref/PubMed. "
            "Items marked newly indexed went online before the window but reached PubMed inside it. "
            "Every number in an issue must still come from the abstract text here, not from memory."
        ),
        "counts": {"papers": len(papers), "withAbstract": sum(1 for p in papers if p["abstract"]), "alerts": len(alerts), "dropped": dropped},
        "sourceStatus": status,
        "sourcesFailed": failed,
        "journalsWithNoNewDois": empty,
        "byTopic": by_topic,
        "papers": [paper_out(p, True) for p in papers[:FULL_DETAIL_LIMIT]],
        "alsoSeen": [paper_out(p, False) for p in papers[FULL_DETAIL_LIMIT:]],
        "alerts": [dict(a, date=iso(a["date"])) for a in alerts],
    }

    head = [
        f"Window {wfrom}..{wto}: {len(papers)} candidate papers ({out['counts']['withAbstract']} with abstracts), {len(alerts)} alerts.",
        f"Dropped: {json.dumps(dropped)}",
        f"Sources failed: {', '.join(failed) or 'none'}",
        f"Journals with no new DOIs: {', '.join(e.replace('Crossref · ', '') for e in empty) or 'none'}",
    ]
    top = [f"{p['score']:>3}  {iso(p['onlineDate'])}  {p['journal']}: {p['title'][:110]}" for p in papers[:15]] or ["none"]
    alert_lines = [f"{a['date']}  {a['source']}: {a['title'][:110]}" for a in alerts[:15]] or ["none"]
    print("\n".join(head + ["Top 15:"] + ["  " + t for t in top] + ["Alerts:"] + ["  " + a for a in alert_lines]))
    if args.github_annotations:
        def notice(title, lines):
            msg = "%0A".join(l.replace("%", "%25").replace("\r", "").replace("\n", " ") for l in lines)
            print(f"::notice title={title}::{msg}")
        notice("Literature fetch summary", head)
        notice("Source status", [f"{k}: {'ok' if v.get('ok') else 'FAILED'} {json.dumps({x: y for x, y in v.items() if x != 'ok'})}" for k, v in status.items()])
        notice("Top papers", top)
        notice("Alerts", alert_lines)

    if args.dry_run:
        return 0
    os.makedirs(LIT_DIR, exist_ok=True)
    body = json.dumps(out, ensure_ascii=False, indent=1) + "\n"
    for name in (f"{wto.isoformat()}.json", "latest.json"):
        with open(os.path.join(LIT_DIR, name), "w", encoding="utf-8") as fh:
            fh.write(body)
    weekly = sorted(glob.glob(os.path.join(LIT_DIR, "20*.json")))
    for old in weekly[:-KEEP_WEEKLY_FILES]:
        os.remove(old)
    # Fail loudly only if nothing usable came back at all.
    if not papers and len(failed) >= 2:
        print("No papers and several sources failed; see sourceStatus.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
