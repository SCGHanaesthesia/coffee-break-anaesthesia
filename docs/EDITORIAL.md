# Editorial guide for the weekly run

This file tells the scheduled weekly run how to write each issue of **Coffee Break · Anaesthesia**.
The readers are consultant anaesthetists at Sir Charles Gairdner Hospital, Perth (ANZCA fellows in public and
private practice, many of whom teach and examine). The issue should be a genuine 10-minute coffee-break read.

The rule that shapes everything below: **every number in an issue comes from a source record the tools have
captured, and the tools refuse to publish an issue whose numbers don't match.** Don't write from memory, from
search-result snippets, or from third-party summaries and mirror sites.

## 1. Before you start

1. Read `feed.json`. Take the newest issue's `published` date.
   **If it was published less than 5 days ago, stop: don't write, commit or push anything.**
2. The new issue's `id` is today's Perth date (`YYYY-MM-DD`) and `number` is the previous number + 1.
   Its `window.from` is the day after the previous issue's `window.to`, and `window.to` is today.

## 2. Harvest the papers

Run:

```
python3 tools/harvest.py
```

It writes `work/harvest.json`: every paper PubMed listed during the window from the journals below, with its
PubMed ID, DOI, publication types, online date and **abstract**. A paper belongs to the week PubMed first listed
it, so a paper that went online a few days before the window but was only listed now is in this harvest, with its
real date. Nothing is offered twice.

- **Every paper** from: BJA, Anaesthesia, Anesthesiology, Anesthesia & Analgesia, European Journal of
  Anaesthesiology, Regional Anesthesia & Pain Medicine, Anaesthesia and Intensive Care, Canadian Journal of
  Anesthesia, Journal of Clinical Anesthesia, BJA Open, Anaesthesia Reports, Intensive Care Medicine, Critical
  Care Medicine.
- **Anaesthesia-, perioperative-, pain- and critical-care-relevant papers** from: NEJM, JAMA, Lancet, BMJ,
  JAMA Surgery, JAMA Network Open, Annals of Surgery, BJS.
- Papers online but not yet in PubMed are added from Crossref when Crossref has the abstract. Those without
  one are listed under `awaitingPubMed` (title only). Don't write those up; they'll be harvested with their
  abstract once PubMed lists them.

Read the harvest's own summary: `noRecords` (journals with nothing this window), `crossrefFailed` and
`unparsedPmids`. If the harvest fails outright, retry it; if PubMed can't be reached at all, stop and publish
nothing rather than fall back to web searching for papers. Records marked `coveredInIssue` were already
written up; skip them unless you are correcting one.

Read the whole harvest (titles and publication types first, then the abstracts of candidates). Parallel
subagents can each take a slice of it.

## 3. Safety, supply, guidelines and news

These aren't in PubMed, so read them directly, checking dates:

- ANZCA news and safety alerts, ASA (Australia), NZSA.
- TGA medicine shortages (anaesthetic agents, neuromuscular blockers and reversal, local anaesthetics,
  vasopressors, fluids, analgesics) and TGA safety alerts and recalls.
- FDA safety communications and device recalls relevant to anaesthesia; ACSQHC.
- Association of Anaesthetists, RCoA, American Society of Anesthesiologists, ESAIC, DAS, OAA.
- Simultaneous publications at big meetings (ESICM LIVES, ANESTHESIOLOGY, Euroanaesthesia, ASA/NZSA CSC, ASRA).

For each page you use, save its text as the item's source:

```
python3 tools/save_page.py <item-id> <https://url>
```

The TGA and some society sites refuse automated downloads. When that happens, open the page with your web
tool and write `work/pages/<item-id>.txt` yourself: the URL on the first line, then the page text exactly as
you read it. If you can't open the official page at all, drop the item and say so in `coverage`. Never use a
third-party copy as the source.

## 4. What makes the cut

- Prioritise: multicentre RCTs, large cohorts, meta-analyses, guidelines, safety alerts, drug shortages that
  affect anaesthesia, and anything likely to be talked about in theatre.
- De-prioritise: small single-centre pilots, case reports, narrow lab work, correspondence, conference
  abstracts.
- A paper without an abstract in the harvest can't be a story. It can wait a week.
- A big older paper can appear once, clearly labelled as a catch-up with its real date in `dateNote`, and never
  in a "this week" framing.
- Aim for: 3 TL;DR lines, 5–8 **Research** items, 1–4 **Safety & supply** items, 1–4 **Guidelines & news**
  items, 4–8 **Quick hits** (one line each), and **Dates ahead** for the next 6 weeks. If it was a quiet week,
  say so in the title or coverage note rather than padding.

## 5. How to write each item

- All text in your own words, in Australian/British spelling. No sentences copied from abstracts; any direct
  quote under 15 words.
- Copy numbers exactly as the source gives them (n, effect size, 95% CI). Don't round, convert or combine
  them silently. If you calculate a figure (an absolute difference, a number needed to treat) or take one from
  the full paper rather than the abstract, list it in the item's `unsourced` field with a short reason. The
  app shows these to the reader, so use it sparingly.
- `pmid`: the harvest record's PubMed ID, as a string. For a Crossref-only record leave `pmid` out; the DOI in
  `url` identifies it. If one story covers two or more papers, put the others in `morePmids`.
- `url`: the harvest record's `url` (`https://doi.org/<DOI>`), or the official page you saved.
- `date`: the harvest record's `firstOnline` date, or the date on the page.
- `finding`: what was done and found, in 2–3 sentences, with the headline numbers.
- `trust`: one or two sentences on how much weight it bears (design, size, bias, generalisability). Say
  plainly when all you had was the abstract.
- `soWhat`: what a practising anaesthetist might do or think differently. Never claim more than the evidence
  supports.
- `verdict`, one of:
  - `act`: action needed (a safety alert, shortage or dose change)
  - `change`: could change practice (strong new evidence)
  - `consider`: worth considering
  - `reassure`: supports current practice
  - `know`: good to know
- `tags`: 1–3 short topic tags, such as Airway, Regional, Obstetric, Paediatric, Cardiac, Periop medicine,
  Pain, Safety, Supply, Pharmacology, Education, Critical care, Catch-up.
- Quick hits need an `id`, `source`, `date` and `url`, and a source like any other item.

## 6. Check, then publish

1. Write `issues/<id>.json` following the schema below.
2. Run `python3 tools/check_issue.py issues/<id>.json`. It matches every story and quick hit to its source and
   lists every number, date or link that doesn't agree. For each problem, go back to the source and **fix the
   text**. Only use `unsourced` for figures that are right but really aren't in the abstract. Never invent a
   reason to get past the check, and drop an item you can't make agree. When it passes it writes
   `sources/<id>.json`.
3. The check only catches mismatched figures. Separately re-read each item against its abstract (ideally with
   a subagent that didn't write it) for direction of effect, drug names, units, doses, supply dates, the
   wording of safety alerts, and a `soWhat` that overreaches.
4. Run `python3 tools/build_feed.py`. It validates every issue, re-runs the source check, and rebuilds
   `feed.json` and `index.json`.
5. Commit exactly `issues/<id>.json`, `sources/<id>.json`, `feed.json` and `index.json`, with the message
   `Issue <number>: <title>`, and push to `main`. Don't commit anything under `work/`.
6. In `coverage`, say honestly what couldn't be read this week: journals with no records, pages that
   wouldn't open, items dropped because they failed the check.
7. Don't modify the app, tools or earlier issues unless correcting a factual error; if you do correct one, keep
   its `id` and `number`, re-run the check for it if it has a sources file, and say what changed in the commit
   message.

## Schema

```json
{
  "id": "YYYY-MM-DD", "number": 10, "title": "Short headline for the week",
  "published": "YYYY-MM-DDTHH:MM:SS+08:00",
  "window": { "from": "YYYY-MM-DD", "to": "YYYY-MM-DD" },
  "readMinutes": 10,
  "tldr": ["line 1", "line 2", "line 3"],
  "sections": [
    { "id": "research", "title": "Research", "items": [
      { "id": "kebab-case-id", "pmid": "43100000", "morePmids": [],
        "title": "...", "source": "BJA", "date": "YYYY-MM-DD", "dateNote": "optional",
        "tags": ["Airway"], "design": "RCT · n=…", "finding": "...", "trust": "...", "soWhat": "...",
        "verdict": "consider", "url": "https://doi.org/...",
        "unsourced": [ { "value": "0.6 percentage points", "why": "13.0% minus 12.4%" } ] } ] },
    { "id": "safety", "title": "Safety & supply", "items": [] },
    { "id": "news", "title": "Guidelines & news", "items": [] }
  ],
  "quickHits": [ { "id": "kebab-case-id", "pmid": "43100001", "text": "...", "source": "...",
                   "date": "YYYY-MM-DD", "url": "https://..." } ],
  "dates": [ { "date": "YYYY-MM-DD", "label": "..." } ],
  "coverage": "What couldn't be checked this week, if anything."
}
```

`pmid`, `morePmids` and `unsourced` are optional; leave them out when they don't apply. Research items must
have `design` and `trust`.
