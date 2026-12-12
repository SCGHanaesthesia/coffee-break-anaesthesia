"""Tests for the issue pipeline. Run from the repo root:  python3 -m unittest discover tests"""
import copy
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build_feed  # noqa: E402
import check_issue  # noqa: E402
import harvest  # noqa: E402
import save_page  # noqa: E402

ARTICLE_XML = b"""<?xml version="1.0"?>
<PubmedArticleSet>
<PubmedArticle><MedlineCitation><PMID Version="1">111</PMID><Article>
 <Journal><ISOAbbreviation>Br J Anaesth</ISOAbbreviation></Journal>
 <ArticleTitle>Ketamine and <i>chronic</i> pain: the TEST trial.</ArticleTitle>
 <ELocationID EIdType="doi">10.1016/J.BJA.2026.01.001</ELocationID>
 <Abstract>
  <AbstractText Label="BACKGROUND">Pain is common.</AbstractText>
  <AbstractText Label="RESULTS">We enrolled 1,544 patients; risk was 12.4% vs 13.0% (HR 0.95, 95% CI 0.80-1.12).</AbstractText>
 </Abstract>
 <AuthorList>
  <Author><CollectiveName>TEST Investigators</CollectiveName></Author>
  <Author><LastName>Smith</LastName><Initials>AB</Initials></Author>
 </AuthorList>
 <PublicationTypeList><PublicationType>Randomized Controlled Trial</PublicationType></PublicationTypeList>
 <ArticleDate DateType="Electronic"><Year>2026</Year><Month>12</Month><Day>03</Day></ArticleDate>
</Article><MedlineJournalInfo><MedlineTA>Br J Anaesth</MedlineTA></MedlineJournalInfo></MedlineCitation>
<PubmedData><History>
 <PubMedPubDate PubStatus="entrez"><Year>2026</Year><Month>12</Month><Day>5</Day></PubMedPubDate>
</History><ArticleIdList><ArticleId IdType="pubmed">111</ArticleId></ArticleIdList></PubmedData></PubmedArticle>
<PubmedArticle><MedlineCitation><PMID Version="1">222</PMID><Article>
 <Journal><ISOAbbreviation>Anaesthesia</ISOAbbreviation></Journal>
 <ArticleTitle>A letter.</ArticleTitle>
 <PublicationTypeList><PublicationType>Letter</PublicationType></PublicationTypeList>
</Article><MedlineJournalInfo><MedlineTA>Anaesthesia</MedlineTA></MedlineJournalInfo></MedlineCitation>
<PubmedData><History>
 <PubMedPubDate PubStatus="entrez"><Year>2026</Year><Month>Dec</Month><Day>6</Day></PubMedPubDate>
</History><ArticleIdList><ArticleId IdType="pubmed">222</ArticleId>
 <ArticleId IdType="doi">10.1111/anae.99999</ArticleId></ArticleIdList></PubmedData></PubmedArticle>
</PubmedArticleSet>"""


class Numbers(unittest.TestCase):
    def test_canonical(self):
        self.assertEqual(check_issue.canonical("0.80"), "0.8")
        self.assertEqual(check_issue.canonical("5.0"), "5")
        self.assertEqual(check_issue.canonical("007"), "7")
        self.assertEqual(check_issue.canonical("0"), "0")
        self.assertEqual(check_issue.canonical("10"), "10")

    def test_written(self):
        got = check_issue.numbers_written("n=1,544; HR 0·82 (95% CI 0.70–0.96); P<.001; 5.0 mg")
        self.assertEqual(got, {"1544", "0.82", "95", "0.7", "0.96", "0.001", "5"})

    def test_written_ignores_digits_inside_names(self):
        self.assertEqual(check_issue.numbers_written("SGLT2 inhibitors and the MR730.4 form"), set())

    def test_written_does_not_join_across_plain_spaces(self):
        self.assertEqual(check_issue.numbers_written("in 2026 120 patients"), {"2026", "120"})

    def test_lists_are_not_thousands(self):
        self.assertEqual(check_issue.numbers_written("doses of 5,10 and 20"), {"5", "10", "20"})

    def test_source_grouping_and_words(self):
        got = check_issue.numbers_in_source("12 345 patients; Sixteen trials at twenty-one sites; p<.05")
        for n in ("12345", "16", "21", "0.05"):
            self.assertIn(n, got)

    def test_source_does_not_invent(self):
        self.assertNotIn("15", check_issue.numbers_in_source("1,544 patients and 0.5 mg"))


class Harvest(unittest.TestCase):
    def test_parse(self):
        recs = harvest.parse_articles(ARTICLE_XML)
        self.assertEqual(len(recs), 2)
        a, b = recs
        self.assertEqual(a["pmid"], "111")
        self.assertEqual(a["doi"], "10.1016/j.bja.2026.01.001")
        self.assertEqual(a["url"], "https://doi.org/10.1016/j.bja.2026.01.001")
        self.assertEqual(a["title"], "Ketamine and chronic pain: the TEST trial.")
        self.assertTrue(a["abstract"].startswith("BACKGROUND: Pain is common.\nRESULTS: We enrolled 1,544"))
        self.assertEqual(a["firstOnline"], "2026-12-03")
        self.assertEqual(a["addedToPubMed"], "2026-12-05")
        self.assertEqual(a["group"], "TEST Investigators")
        self.assertEqual(a["firstAuthor"], "Smith AB")
        self.assertEqual(a["types"], ["Randomized Controlled Trial"])
        self.assertIsNone(b["abstract"])
        self.assertEqual(b["firstOnline"], "2026-12-06")
        self.assertEqual(b["doi"], "10.1111/anae.99999")

    def test_queries(self):
        import datetime as dt
        q = harvest.build_queries(dt.date(2026, 12, 1), dt.date(2026, 12, 8))
        self.assertIn('"Br J Anaesth"[ta]', q["core"])
        self.assertIn('("2026/12/01"[edat] : "2026/12/08"[edat])', q["core"])
        self.assertIn('"N Engl J Med"[ta]', q["general"])
        self.assertIn('"intensive care"[tiab]', q["general"])
        self.assertIn("anaesthetic*[tiab]", q["general"])

    def test_covered_dois(self):
        issues = [{"number": 4, "sections": [{"items": [{"url": "https://doi.org/10.1016/S0140-6736(26)1"}]}],
                   "quickHits": [{"url": "https://example.org/x"}]}]
        self.assertEqual(harvest.covered_dois(issues), {"10.1016/s0140-6736(26)1": 4})


def sample():
    issue = {
        "id": "2026-12-14", "number": 10, "title": "T", "published": "2026-12-14T06:00:00+08:00",
        "window": {"from": "2026-12-08", "to": "2026-12-14"},
        "tldr": ["Ketamine did not help in 1,544 patients."],
        "sections": [{"id": "research", "title": "Research", "items": [{
            "id": "test-trial", "pmid": "111", "title": "Ketamine didn't prevent chronic pain", "source": "BJA",
            "date": "2026-12-03", "tags": ["Pain"], "design": "RCT · n=1,544",
            "finding": "Chronic pain in 12.4% vs 13.0% (HR 0.95, 95% CI 0.80–1.12).",
            "trust": "Large trial.", "soWhat": "No reason to add it.", "verdict": "reassure",
            "url": "https://doi.org/10.1016/j.bja.2026.01.001"}]}],
        "quickHits": [],
    }
    hv = {"window": {"from": "2026-12-08", "to": "2026-12-14"}, "harvestedPmids": ["111", "222"],
          "records": harvest.parse_articles(ARTICLE_XML)}
    return issue, hv


class Check(unittest.TestCase):
    def build(self, issue, hv, pages=None):
        items, errors = check_issue.build_sources(issue, hv, pages or "/nonexistent")
        return items, errors

    def test_clean_issue_passes(self):
        issue, hv = sample()
        items, errors = self.build(issue, hv)
        self.assertEqual(errors, [])
        self.assertEqual(check_issue.verify(issue, {"items": items}), [])
        self.assertNotIn("abstract", json.dumps(items))  # identifiers and numbers only, never the text

    def test_wrong_number_is_caught(self):
        issue, hv = sample()
        issue["sections"][0]["items"][0]["finding"] = "Chronic pain in 12.4% vs 15.0%."
        items, _ = self.build(issue, hv)
        problems = check_issue.verify(issue, {"items": items})
        self.assertEqual(len(problems), 1)
        self.assertIn("number 15", problems[0])

    def test_unsourced_number_must_be_declared(self):
        issue, hv = sample()
        item = issue["sections"][0]["items"][0]
        item["soWhat"] = "That is an absolute difference of 0.6 points."
        items, _ = self.build(issue, hv)
        self.assertEqual(len(check_issue.verify(issue, {"items": items})), 1)
        item["unsourced"] = [{"value": "0.6", "why": "13.0 minus 12.4"}]
        self.assertEqual(check_issue.verify(issue, {"items": items}), [])
        item["unsourced"] = [{"value": "0.6"}]
        self.assertTrue(any("'why'" in p for p in check_issue.verify(issue, {"items": items})))

    def test_wrong_date_and_url(self):
        issue, hv = sample()
        item = issue["sections"][0]["items"][0]
        item["date"] = "2026-12-04"
        item["url"] = "https://doi.org/10.1016/j.bja.2026.01.002"
        items, _ = self.build(issue, hv)
        problems = check_issue.verify(issue, {"items": items})
        self.assertTrue(any("date is" in p for p in problems))
        self.assertTrue(any("url is" in p for p in problems))

    def test_pubmed_listing_date_and_doi_case_accepted(self):
        issue, hv = sample()
        item = issue["sections"][0]["items"][0]
        item["date"] = "2026-12-05"
        item["url"] = "https://doi.org/10.1016/J.BJA.2026.01.001"
        items, _ = self.build(issue, hv)
        self.assertEqual(check_issue.verify(issue, {"items": items}), [])

    def test_tldr_number_must_be_sourced(self):
        issue, hv = sample()
        issue["tldr"] = ["Ketamine did not help in 1,455 patients."]
        items, _ = self.build(issue, hv)
        self.assertTrue(any("tldr line 1" in p for p in check_issue.verify(issue, {"items": items})))

    def test_no_abstract_or_no_source_blocks(self):
        issue, hv = sample()
        item = issue["sections"][0]["items"][0]
        item["pmid"] = "222"
        _, errors = self.build(issue, hv)
        self.assertTrue(any("no abstract" in e for e in errors))
        del item["pmid"]
        item["url"] = "https://www.tga.gov.au/x"
        _, errors = self.build(issue, hv)
        self.assertTrue(any("no source" in e for e in errors))
        item["pmid"] = "999"
        _, errors = self.build(issue, hv)
        self.assertTrue(any("not in the harvest" in e for e in errors))

    def test_page_source(self):
        issue, hv = sample()
        issue["quickHits"] = [{"id": "amiodarone-short", "text": "Amiodarone 150 mg limited until 4 January.",
                               "source": "TGA", "date": "2026-12-09", "url": "https://www.tga.gov.au/x"}]
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "amiodarone-short.txt"), "w", encoding="utf-8") as fh:
                fh.write("https://www.tga.gov.au/x\nAmiodarone hydrochloride 150 mg/3 mL. Limited availability "
                         "until 4 Jan 2027.\n")
            items, errors = self.build(issue, hv, d)
            self.assertEqual(errors, [])
            self.assertEqual(items["amiodarone-short"]["kind"], "page")
            self.assertEqual(check_issue.verify(issue, {"items": items}), [])
            issue["quickHits"][0]["text"] = "Amiodarone 150 mg limited until 14 January."
            self.assertEqual(len(check_issue.verify(issue, {"items": items})), 1)

    def test_more_pmids(self):
        issue, hv = sample()
        hv["records"][1]["abstract"] = "Thirty-one incidents; high block in 17."
        item = issue["sections"][0]["items"][0]
        item["finding"] += " A second report had 31 incidents, 17 with high block."
        items, _ = self.build(issue, hv)
        self.assertEqual(len(check_issue.verify(issue, {"items": items})), 2)
        item["morePmids"] = ["222"]
        items, errors = self.build(issue, hv)
        self.assertEqual(errors, [])
        self.assertEqual(check_issue.verify(issue, {"items": items}), [])


class Validator(unittest.TestCase):
    def problems(self, issue):
        errors = []
        build_feed.check_issue(f"/x/{issue['id']}.json", issue, errors)
        return errors

    def test_sample_is_valid(self):
        self.assertEqual(self.problems(sample()[0]), [])

    def test_strict_rules(self):
        issue = sample()[0]
        bad = copy.deepcopy(issue)
        bad["published"] = "2026-12-14"
        del bad["sections"][0]["items"][0]["trust"]
        bad["sections"][0]["items"][0]["tags"] = []
        bad["sections"][0]["items"][0]["date"] = "2026-13-40"
        bad["quickHits"] = [{"text": "No id or link."}]
        text = "\n".join(self.problems(bad))
        for expected in ("published must look like", "'design' and 'trust'", "1-3 tags", "real YYYY-MM-DD",
                         "needs a lowercase-kebab-case id"):
            self.assertIn(expected, text)

    def test_future_item_date(self):
        issue = sample()[0]
        issue["sections"][0]["items"][0]["date"] = "2026-12-20"
        self.assertTrue(any("after the issue was published" in p for p in self.problems(issue)))

    def test_published_issues_still_valid(self):
        import glob
        for path in glob.glob(os.path.join(ROOT, "issues", "*.json")):
            with open(path, encoding="utf-8") as fh:
                issue = json.load(fh)
            self.assertEqual(self.problems(issue), [], path)


class Pages(unittest.TestCase):
    def test_html_to_text(self):
        text = save_page.html_to_text(
            "<html><head><title>x</title><style>p{}</style></head><body><script>var a=1;</script>"
            "<h1>Shortage</h1><p>Limited until&nbsp;4 January &amp; beyond</p><ul><li>150 mg</li></ul></body></html>")
        self.assertEqual(text, "Shortage\nLimited until 4 January & beyond\n150 mg")


if __name__ == "__main__":
    unittest.main()
