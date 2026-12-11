#!/usr/bin/env python3
"""Offline checks for fetch_literature.py: parsing, windowing, filtering and ranking.

Uses small hand-written API responses (no network). Run:  python3 tools/test_fetch_literature.py
This proves the logic, not that the live APIs answer; the GitHub workflow's run does that.
"""
import datetime as dt
import json
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_literature as fl  # noqa: E402

D = dt.date

PUBMED_XML = """<?xml version="1.0"?><PubmedArticleSet>
<PubmedArticle><MedlineCitation><PMID>111</PMID><Article>
 <Journal><ISOAbbreviation>Br J Anaesth</ISOAbbreviation></Journal>
 <ArticleTitle>Videolaryngoscopy versus direct laryngoscopy for tracheal intubation: a multicentre randomised trial</ArticleTitle>
 <Abstract><AbstractText Label="METHODS">We randomised 4,884 adults across 20 centres.</AbstractText>
 <AbstractText Label="RESULTS">First-pass success was higher.</AbstractText></Abstract>
 <AuthorList><Author><LastName>Smith</LastName></Author><Author><LastName>Jones</LastName></Author></AuthorList>
 <PublicationTypeList><PublicationType>Randomized Controlled Trial</PublicationType><PublicationType>Multicenter Study</PublicationType></PublicationTypeList>
 <ArticleDate DateType="Electronic"><Year>2026</Year><Month>12</Month><Day>09</Day></ArticleDate>
</Article><MedlineJournalInfo><MedlineTA>Br J Anaesth</MedlineTA></MedlineJournalInfo></MedlineCitation>
<PubmedData><History><PubMedPubDate PubStatus="entrez"><Year>2026</Year><Month>12</Month><Day>10</Day></PubMedPubDate></History>
<ArticleIdList><ArticleId IdType="pubmed">111</ArticleId><ArticleId IdType="doi">10.1016/j.bja.2026.12.001</ArticleId></ArticleIdList></PubmedData></PubmedArticle>
<PubmedArticle><MedlineCitation><PMID>222</PMID><Article>
 <Journal><ISOAbbreviation>N Engl J Med</ISOAbbreviation></Journal>
 <ArticleTitle>Semaglutide and kidney outcomes in diabetes</ArticleTitle>
 <Abstract><AbstractText>Outpatients were followed for 3 years.</AbstractText></Abstract>
 <AuthorList><Author><LastName>Lee</LastName></Author></AuthorList>
 <PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList>
 <ArticleDate DateType="Electronic"><Year>2026</Year><Month>12</Month><Day>09</Day></ArticleDate>
</Article><MedlineJournalInfo><MedlineTA>N Engl J Med</MedlineTA></MedlineJournalInfo></MedlineCitation>
<PubmedData><History><PubMedPubDate PubStatus="entrez"><Year>2026</Year><Month>12</Month><Day>10</Day></PubMedPubDate></History>
<ArticleIdList><ArticleId IdType="doi">10.1056/nejmoa2600001</ArticleId></ArticleIdList></PubmedData></PubmedArticle>
<PubmedArticle><MedlineCitation><PMID>333</PMID><Article>
 <Journal><ISOAbbreviation>Anaesthesia</ISOAbbreviation></Journal>
 <ArticleTitle>Spinal anaesthesia for hip fracture: reply</ArticleTitle>
 <PublicationTypeList><PublicationType>Letter</PublicationType></PublicationTypeList>
</Article><MedlineJournalInfo><MedlineTA>Anaesthesia</MedlineTA></MedlineJournalInfo></MedlineCitation>
<PubmedData><History><PubMedPubDate PubStatus="entrez"><Year>2026</Year><Month>12</Month><Day>10</Day></PubMedPubDate></History>
<ArticleIdList><ArticleId IdType="doi">10.1111/anae.99999</ArticleId></ArticleIdList></PubmedData></PubmedArticle>
<PubmedArticle><MedlineCitation><PMID>444</PMID><Article>
 <Journal><ISOAbbreviation>Anesth Analg</ISOAbbreviation></Journal>
 <ArticleTitle>Postoperative delirium after remimazolam: a retrospective cohort of 12,000 older adults</ArticleTitle>
 <Abstract><AbstractText>In a registry of 12,000 patients aged 65 or over...</AbstractText></Abstract>
 <AuthorList><Author><LastName>Wu</LastName></Author></AuthorList>
 <PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList>
 <ArticleDate DateType="Electronic"><Year>2026</Year><Month>11</Month><Day>24</Day></ArticleDate>
</Article><MedlineJournalInfo><MedlineTA>Anesth Analg</MedlineTA></MedlineJournalInfo></MedlineCitation>
<PubmedData><History><PubMedPubDate PubStatus="entrez"><Year>2026</Year><Month>12</Month><Day>11</Day></PubMedPubDate></History>
<ArticleIdList><ArticleId IdType="doi">10.1213/ANE.0000000000009999</ArticleId></ArticleIdList></PubmedData></PubmedArticle>
</PubmedArticleSet>"""

CROSSREF = {
    "0007-0912": [  # BJA: one already in PubMed, one brand new (not indexed yet), one old
        {"DOI": "10.1016/j.bja.2026.12.001", "title": ["Videolaryngoscopy..."], "created": {"date-parts": [[2026, 12, 9]]}},
        {"DOI": "10.1016/j.bja.2026.12.002", "title": ["Guideline for the management of local anaesthetic systemic toxicity"],
         "created": {"date-parts": [[2026, 12, 12]]}, "author": [{"family": "Patel"}],
         "abstract": "<jats:p>Updated <jats:italic>consensus</jats:italic> recommendations.</jats:p>"},
        {"DOI": "10.1016/j.bja.2026.11.050", "title": ["Older paper"], "created": {"date-parts": [[2026, 11, 20]]}},
        {"DOI": "10.1016/j.bja.2026.12.003", "title": ["Correspondence: on fasting"], "created": {"date-parts": [[2026, 12, 9]]}},
    ],
    "0028-4793": [
        {"DOI": "10.1056/NEJMoa2600001", "title": ["Semaglutide and kidney outcomes"], "created": {"date-parts": [[2026, 12, 9]]}},
        {"DOI": "10.1056/NEJMoa2600002", "title": ["Restrictive versus liberal transfusion in cardiac surgery"],
         "published-online": {"date-parts": [[2026, 12, 10]]}, "created": {"date-parts": [[2026, 12, 3]]}},
    ],
}

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Remifentanil 1 mg shortage</title><link>https://www.tga.gov.au/x</link>
<pubDate>Wed, 09 Dec 2026 10:00:00 +1100</pubDate><description>Supply of remifentanil is limited.</description></item>
<item><title>Old alert</title><link>https://www.tga.gov.au/y</link><pubDate>Mon, 02 Nov 2026 10:00:00 +1100</pubDate></item>
<item><title>Vitamin gummies recall</title><link>https://www.tga.gov.au/z</link><pubDate>Thu, 10 Dec 2026 10:00:00 +1100</pubDate></item>
</channel></rss>"""


MEDRXIV = {"messages": [{"status": "ok", "count": 3, "total": 3}], "collection": [
    {"doi": "10.1101/2026.12.09.26300001", "title": "Haloperidol for delirium in critically ill adults: a multicentre randomised trial",
     "authors": "Nguyen, A.; Brown, B.", "date": "2026-12-09", "version": "1", "category": "intensive care and critical care medicine",
     "abstract": "We randomised 1,200 patients across 15 ICUs."},
    {"doi": "10.1101/2026.12.09.26300001", "title": "Haloperidol for delirium in critically ill adults: a multicentre randomised trial (v2)",
     "authors": "Nguyen, A.; Brown, B.", "date": "2026-12-10", "version": "2", "category": "intensive care and critical care medicine",
     "abstract": "We randomised 1,200 patients across 15 ICUs. Updated."},
    {"doi": "10.1101/2026.12.10.26300002", "title": "Gut microbiome and dementia", "authors": "Doe, J.",
     "date": "2026-12-10", "version": "1", "category": "neurology", "abstract": "..."}]}


def fake_http_get(url, accept="application/json", tries=4, timeout=40):
    u = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(u.query)
    if "crossref" in u.netloc:
        issns = [p.split(":")[1] for p in q["filter"][0].split(",") if p.startswith("issn:")]
        items = []
        for i in issns:
            items += CROSSREF.get(i, [])
        return json.dumps({"message": {"items": items, "total-results": len(items)}}).encode()
    if "esearch" in u.path:
        term = q["term"][0]
        ids = ["111", "222", "333", "444"] if "[edat]" in term else []
        return json.dumps({"esearchresult": {"idlist": ids}}).encode()
    if "efetch" in u.path:
        return PUBMED_XML.encode()
    if "openalex" in u.netloc:
        dois = q["filter"][0][4:].split("|")
        res = [{"doi": "https://doi.org/" + d, "abstract_inverted_index": {"Rebuilt": [0], "abstract.": [1]}}
               for d in dois if d == "10.1056/nejmoa2600002"]
        return json.dumps({"results": res}).encode()
    if "europepmc" in u.netloc or "ebi.ac.uk" in u.netloc:
        return json.dumps({"resultList": {"result": []}}).encode()
    if u.netloc == "api.biorxiv.org":
        return json.dumps(MEDRXIV if u.path.endswith("/0") else {"messages": [{}], "collection": []}).encode()
    if u.netloc.endswith("tga.gov.au") or u.netloc.endswith("fda.gov"):
        return RSS.encode()
    raise AssertionError("unexpected URL " + url)


def main():
    fl.http_get = fake_http_get
    fl.time.sleep = lambda s: None
    fl.featured_history = lambda: ({"10.1016/j.bja.2026.11.050"}, set(), set())
    sources = json.load(open(os.path.join(fl.LIT_DIR, "sources.json")))
    papers, dropped, status = fl.build(D(2026, 12, 8), D(2026, 12, 14), sources, lambda m: None)
    titles = [p["title"] for p in papers]
    by = {p["doi"]: p for p in papers}
    checks = []

    def check(name, cond):
        checks.append((name, bool(cond)))

    check("RCT in window kept, with PubMed abstract", "10.1016/j.bja.2026.12.001" in by and by["10.1016/j.bja.2026.12.001"]["abstractSource"] == "PubMed")
    check("brand-new Crossref-only guideline kept with Crossref abstract", by.get("10.1016/j.bja.2026.12.002", {}).get("abstractSource") == "Crossref")
    check("JATS tags stripped", by.get("10.1016/j.bja.2026.12.002", {}).get("abstract") == "Updated consensus recommendations.")
    check("multicentre RCT and guideline ranked top two", {p["doi"] for p in papers[:2]} == {"10.1016/j.bja.2026.12.001", "10.1016/j.bja.2026.12.002"})
    check("letter dropped", not any("reply" in t.lower() for t in titles))
    check("correspondence title dropped", not any(t.startswith("Correspondence") for t in titles))
    check("off-topic general-journal paper dropped", "10.1056/nejmoa2600001" not in by)
    check("on-topic NEJM transfusion trial kept via online date", "10.1056/nejmoa2600002" in by)
    check("published-online preferred over DOI registration date", by.get("10.1056/nejmoa2600002", {}).get("onlineDate") == D(2026, 12, 10))
    check("newly indexed older paper flagged", by.get("10.1213/ane.0000000000009999", {}).get("lateIndexed") is True)
    check("sample size parsed", by.get("10.1213/ane.0000000000009999", {}).get("n") == 12000)
    check("topics tagged", "Geriatric & cognition" in by.get("10.1213/ane.0000000000009999", {}).get("topics", []))
    check("RCT airway topic", by.get("10.1016/j.bja.2026.12.001", {}).get("topics", [""])[0] == "Airway")
    check("OpenAlex abstract rebuilt for a paper with none", by.get("10.1056/nejmoa2600002", {}).get("abstract") == "Rebuilt abstract.")
    pre = by.get("10.1101/2026.12.09.26300001", {})
    check("medRxiv ICU preprint kept, newest version", pre.get("title", "").endswith("(v2)"))
    check("medRxiv preprint labelled and penalised", pre.get("design", "").startswith("Preprint · RCT") and "preprint, not peer reviewed" in pre.get("why", []))
    check("medRxiv preprint ranked below the matching peer-reviewed RCT", pre.get("score", 99) < by["10.1016/j.bja.2026.12.001"]["score"])
    check("medRxiv out-of-scope category dropped", "10.1101/2026.12.10.26300002" not in by)
    check("drop counts recorded", dropped["nonResearch"] >= 2 and dropped["offTopic"] >= 1)

    # General-journal titles seen in the first live run: off-topic ones must not pass the title filter.
    off = ["Umbilical Cord Milking vs Early Cord Clamping in Nonvigorous Late Preterm and Term Infants",
           "Prospective Validation of the Brain Injury Guidelines for Kids (kBIG) in a Regional Trauma Network",
           "Quality of Life With Ribociclib Among Patients With Advanced Breast Cancer"]
    on = ["Restrictive or Liberal Transfusion Strategy in Cardiac Surgery",
          "Postoperative Delirium After Noncardiac Surgery in Older Adults",
          "Balanced Crystalloids in Critically Ill Adults"]
    check("title filter rejects off-topic general-journal papers", not any(fl.RELEVANT_RE.search(x) for x in off))
    check("title filter keeps on-topic general-journal papers", all(fl.RELEVANT_RE.search(x) for x in on))

    st = {}
    alerts = fl.fetch_alerts(sources, D(2026, 12, 8), D(2026, 12, 14), st)
    tga = [a for a in alerts if a["source"] == "TGA medicine shortage alerts"]
    check("shortage feed: in-window item kept, old item dropped", [a["title"] for a in tga] == ["Remifentanil 1 mg shortage", "Vitamin gummies recall"])
    check("relevance filter drops vitamin recall from 'relevant' feeds", not any(a["title"].startswith("Vitamin") for a in alerts if a["source"] == "FDA recalls"))
    check("remifentanil flagged anaesthesia-relevant", tga and tga[0]["anaesthesiaRelevant"])
    check("RSS date converted to Perth", tga and tga[0]["date"] == D(2026, 12, 9))

    for n, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {n}")
    failed = [n for n, ok in checks if not ok]
    print(f"\n{len(checks) - len(failed)}/{len(checks)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
