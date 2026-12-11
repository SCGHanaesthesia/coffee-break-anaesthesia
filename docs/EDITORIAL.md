# Editorial guide for the weekly run

This file tells the scheduled weekly run how to write each issue of **Coffee Break · Anaesthesia**.
The reader is a consultant anaesthetist in Perth, Western Australia (ANZCA fellow, private and public practice,
teaches and examines). The issue should be a genuine 10-minute coffee-break read.

## 1. Before you start

1. Read `feed.json`. Take the newest issue's `published` date.
   **If it was published less than 5 days ago, stop: don't write, commit or push anything.**
2. The new issue's window runs from the day after the previous issue's `window.to` up to today (Perth time),
   normally 7 days. The issue `id` is today's Perth date (`YYYY-MM-DD`), and `number` is the previous number + 1.

## 2. Where to look

The weekly run has nobody there to approve website visits, so it doesn't browse. Everything it needs is fetched
beforehand by the **weekly literature fetch** (`.github/workflows/literature.yml`, Monday 02:30 Perth on GitHub's
servers), which reads Crossref, PubMed, OpenAlex, Europe PMC, medRxiv and the TGA and FDA feeds listed in
`literature/sources.json` (anaesthesia, intensive care and the main general and surgical journals).

1. Open `literature/latest.json`. Check that its `window` matches this issue's window and that `generated` is from
   today or yesterday. If it's missing or stale, carry on with what it has, and say plainly in `coverage` that this
   week's literature list wasn't refreshed.
2. Read `sourceStatus`, `sourcesFailed` and `journalsWithNoNewDois`, and name any gap in `coverage`.
3. **Research and Quick hits:** choose from `papers`. They're ranked by `score` (study design, journal tier and sample
   size; the reasons are in `why`), newest first within a score. Use `byTopic` to keep a spread across topics, so one
   busy area doesn't fill the issue. `alsoSeen` lists lower-ranked titles without abstracts; use one only if its title
   alone is clearly worth a quick hit. Papers marked "newly indexed" went online before the window but only reached
   PubMed in it: they can run once, with their real online date in `dateNote`. Items whose design starts with
   "Preprint" are medRxiv preprints: use one only if it is clearly important, put "Preprint, not peer reviewed" in
   `trust`, and never give it the verdict `change`.
4. **Safety & supply:** choose from `alerts` (TGA safety alerts, shortage alerts, recalls and news; FDA MedWatch and
   recalls). `anaesthesiaRelevant` is a keyword match, so judge each one yourself. TGA shortage alerts cover the
   notable shortages, not every entry in the TGA shortage database.
5. **Guidelines & news, Dates ahead:** guidelines that appear as papers are in `papers` (design
   "Guideline/consensus"). For college and society news (ANZCA, ASA, NZSA, RCoA, Association of Anaesthetists,
   ESAIC, DAS, OAA) and meeting dates, web search is fine, but **don't fetch web pages**: a page fetch can stop and
   wait for approval. If any tool asks for approval, skip it and note the gap in `coverage`.

If this run fails or doesn't publish, `tools/build_backup_issue.py` publishes a plain ranked list at midday
Monday Perth time (`.github/workflows/backup-issue.yml`), so the reader still gets something. It does nothing if
an issue went out in the last 5 days.

## 3. What makes the cut

- Only items first published online (or genuinely new) inside the window. A big older paper can appear once, clearly
  labelled as a catch-up with its real date, and never in a "this week" framing.
- Prioritise: multicentre RCTs, large cohorts, meta-analyses, guidelines, safety alerts, drug shortages that affect
  anaesthesia, and anything likely to be talked about in theatre.
- De-prioritise: small single-centre pilots, case reports, narrow lab work, correspondence.
- Aim for: 3 TL;DR lines, 5–8 **Research** items, 1–4 **Safety & supply** items, 1–4 **Guidelines & news** items,
  4–8 **Quick hits** (one line each), and **Dates ahead** for the next 6 weeks. If it was a quiet week, say so in the
  title or coverage note rather than padding.

## 4. How to write each item

- All text in your own words, in Australian/British spelling. No sentences copied from abstracts; any direct quote
  under 15 words. Prefer reported numbers (n, effect size, 95% CI) over adjectives.
- `finding`: what was done and found, in 2–3 sentences, with the headline numbers.
- `trust`: one or two sentences on how much weight it bears (design, size, bias, generalisability).
- `soWhat`: what a practising anaesthetist might do or think differently. Never claim more than the evidence supports.
- `verdict`, one of:
  - `act`: action needed (a safety alert, shortage or dose change)
  - `change`: could change practice (strong new evidence)
  - `consider`: worth considering
  - `reassure`: supports current practice
  - `know`: good to know
- `tags`: 1–3 short topic tags, such as Airway, Regional, Obstetric, Paediatric, Cardiac, Periop medicine, Pain, Safety,
  Supply, Pharmacology, Education, Critical care, Catch-up.
- `url`: use the paper's or alert's `url` from `literature/latest.json` (a `https://doi.org/<DOI>` link where there is one).

## 5. Verify before publishing

Check every item against its source before committing (ideally with a separate subagent that didn't write it). For
papers, the source is the `abstract` in `literature/latest.json`: the date, every number, the design and the URL must
match it, and the `soWhat` mustn't overreach. A paper with no abstract can only be a quick hit, worded from its title.
For alerts, the source is the alert's `title` and `summary`. Take extra care with drug doses, supply dates and
safety-alert wording. Fix or drop anything you can't verify, and note gaps in `coverage`.

## 6. Publish

1. Write `issues/<id>.json` following the schema below, which is exactly the shape of `issues/2026-09-27.json`.
2. Run `python3 tools/build_feed.py`. It validates every issue and rebuilds `feed.json`; fix anything it reports.
3. Commit only `issues/<id>.json` and `feed.json` (never the files in `literature/`), with the message `Issue <number>: <title>`, and push to `main`.
   The Android app picks the new issue up within about an hour and notifies the reader.
4. Don't modify the app, tools or earlier issues unless correcting a factual error; if you do correct one, keep its
   `id` and `number` and say what changed in the commit message.

## Schema

```json
{
  "id": "YYYY-MM-DD", "number": 2, "title": "Short headline for the week",
  "published": "YYYY-MM-DDTHH:MM:SS+08:00",
  "window": { "from": "YYYY-MM-DD", "to": "YYYY-MM-DD" },
  "readMinutes": 10,
  "tldr": ["line 1", "line 2", "line 3"],
  "sections": [
    { "id": "research", "title": "Research", "items": [
      { "id": "kebab-case-id", "title": "...", "source": "BJA", "date": "YYYY-MM-DD", "dateNote": "optional",
        "tags": ["Airway"], "design": "RCT · n=…", "finding": "...", "trust": "...", "soWhat": "...",
        "verdict": "consider", "url": "https://doi.org/..." } ] },
    { "id": "safety", "title": "Safety & supply", "items": [] },
    { "id": "news", "title": "Guidelines & news", "items": [] }
  ],
  "quickHits": [ { "text": "...", "source": "...", "date": "YYYY-MM-DD", "url": "https://..." } ],
  "dates": [ { "date": "YYYY-MM-DD", "label": "..." } ],
  "coverage": "What couldn't be checked this week, if anything."
}
```
