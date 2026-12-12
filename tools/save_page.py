#!/usr/bin/env python3
"""Save the text of a web page as the source for a non-journal item (a shortage notice, an alert, news).

    python3 tools/save_page.py <item-id> <https://url>

Writes work/pages/<item-id>.txt: the URL on the first line, then the page's visible text.
tools/check_issue.py checks the item's numbers against this text.

Some sites (the TGA among them) refuse automated downloads. If this fails, open the page another way and
write the file yourself in the same shape, pasting the page text exactly as you read it.
"""
import html.parser
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {"script", "style", "noscript", "svg", "head", "template"}
BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "td", "th",
         "table", "ul", "ol", "dd", "dt", "header", "footer", "main"}


class _Text(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skipping = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skipping += 1
        elif tag in BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP and self.skipping:
            self.skipping -= 1
        elif tag in BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(data)


def html_to_text(markup):
    parser = _Text()
    parser.feed(markup)
    text = "".join(parser.parts).replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def main():
    if len(sys.argv) != 3 or not re.match(r"^[a-z0-9][a-z0-9-]*$", sys.argv[1]) \
            or not sys.argv[2].startswith("https://"):
        sys.exit(__doc__)
    item_id, url = sys.argv[1], sys.argv[2]
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; coffee-break/1.0)"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            raw = r.read()
            charset = r.headers.get_content_charset() or "utf-8"
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Could not download {url}: {e}\nWrite work/pages/{item_id}.txt by hand (see --help).")
    text = html_to_text(raw.decode(charset, errors="replace"))
    if len(text) < 200:
        sys.exit(f"{url} returned almost no text ({len(text)} characters); it may need a browser. "
                 f"Write work/pages/{item_id}.txt by hand.")
    out = os.path.join(ROOT, "work", "pages", item_id + ".txt")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(url + "\n" + text + "\n")
    print(f"{os.path.relpath(out, ROOT)}: {len(text)} characters")


if __name__ == "__main__":
    main()
