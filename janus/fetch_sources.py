#!/usr/bin/env python3
"""Étape 0 : fige les sources de sources.json dans un instantané daté, découpé en ARTICLES.

v2 : chaque fil RSS/Atom est découpé en articles (titre, lien, date). Seuls les articles publiés depuis
--since sont gardés : le modèle lit moins de texte et chaque fait garde le lien de SON article.
Une page HTML (non-fil) = un seul article, dont le lien est l'URL de la page.

Usage : python3 fetch_sources.py --sources sources.json --out snapshots --date 2026-12-17 --since 2026-12-16
Crée snapshots/AAAA-MM-JJ/ : un fichier texte par source + manifest.json (avec la liste des articles).
Bibliothèque standard uniquement.
"""
import argparse, datetime as dt, email.utils, html, json, re, sys, urllib.request
from html.parser import HTMLParser
from pathlib import Path

MAX_PAGE_CHARS = 20000   # page HTML (non-fil)
MAX_ITEM_CHARS = 900     # résumé d'un article de fil
MAX_ITEMS = 25           # articles gardés par fil, les plus récents d'abord


class TextExtractor(HTMLParser):
    SKIP = {"script", "style", "nav", "footer", "header", "noscript", "svg", "form", "aside"}

    def __init__(self):
        super().__init__()
        self.parts, self.depth = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth += 1
        elif tag in {"p", "br", "li", "h1", "h2", "h3", "h4", "tr", "div"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)


def html_to_text(raw):
    p = TextExtractor()
    p.feed(raw)
    txt = "".join(p.parts)
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", txt)).strip()


def clean(s):
    return html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", s or "")).strip()


def parse_date(s):
    s = clean(s)
    if not s:
        return None
    try:
        return email.utils.parsedate_to_datetime(s).date()
    except (TypeError, ValueError):
        pass
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
        return dt.date(*map(int, m.groups())) if m else None


def feed_items(raw):
    items = []
    for m in re.finditer(r"<(item|entry)\b(.*?)</\1>", raw, flags=re.S | re.I):
        block = m.group(2)
        get = lambda t: (re.search(rf"<{t}\b[^>]*>(.*?)</{t}>", block, re.S | re.I) or [None, ""])[1]
        link = clean(get("link"))
        if not link.startswith("http"):
            lm = re.search(r"<link\b[^>]*href=\"([^\"]+)\"", block, re.I)
            link = lm.group(1) if lm else ""
        if not link.startswith("http"):
            link = clean(get("guid"))
        date = parse_date(get("pubDate") or get("updated") or get("published") or get("dc:date"))
        desc = html_to_text(clean(get("description") or get("summary") or get("content:encoded") or get("content")))
        items.append({"title": clean(get("title")), "url": link if link.startswith("https://") else "",
                      "date": date.isoformat() if date else "", "text": desc[:MAX_ITEM_CHARS]})
    return items


def fetch(url):
    if not url.startswith("https://"):
        raise ValueError("https uniquement")
    req = urllib.request.Request(url, headers={"User-Agent": "canar-ai-n-the-mine/2.0 (veille personnelle)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        ctype = r.headers.get("Content-Type", "")
        raw = r.read(5_000_000).decode(r.headers.get_content_charset() or "utf-8", errors="replace")
    is_feed = "xml" in ctype or raw.lstrip().startswith("<?xml") or "<rss" in raw[:500] or "<feed" in raw[:500]
    return raw, is_feed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default="sources.json")
    ap.add_argument("--out", default="snapshots")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--since", help="garde les articles datés de ce jour ou après (défaut : date - 3 jours)")
    a = ap.parse_args()
    since = a.since or (dt.date.fromisoformat(a.date) - dt.timedelta(days=3)).isoformat()

    cfg = json.loads(Path(a.sources).read_text(encoding="utf-8"))
    snap = Path(a.out) / a.date
    snap.mkdir(parents=True, exist_ok=True)
    docs, ok, n_items = [], 0, 0
    for n, s in enumerate(cfg["sources"], start=1):
        entry = {"n": n, "id": s["id"], "title": s.get("title", s["id"]), "publisher": s.get("publisher", ""),
                 "url": s["url"], "domains": s.get("domains", []), "file": f"{s['id']}.txt", "ok": False, "items": []}
        try:
            raw, is_feed = fetch(s["url"])
            now = dt.datetime.now().isoformat(timespec="seconds")
            if is_feed:
                items = [it for it in feed_items(raw) if not it["date"] or it["date"] >= since]
                items.sort(key=lambda it: it["date"], reverse=True)
                items = items[:MAX_ITEMS]
            else:
                items = [{"title": entry["title"], "url": s["url"], "date": "", "text": html_to_text(raw)[:MAX_PAGE_CHARS]}]
            blocks = []
            for i, it in enumerate(items, start=1):
                iid = f"{n}.{i}"
                entry["items"].append({"id": iid, "title": it["title"] or entry["title"], "url": it["url"] or s["url"],
                                       "date": it["date"]})
                blocks.append(f'<item id="{iid}" date="{it["date"] or "inconnue"}" title="{(it["title"] or "").replace(chr(34), "")}">\n'
                              f'{it["text"]}\n</item>')
            (snap / entry["file"]).write_text("\n".join(blocks), encoding="utf-8")
            entry.update(ok=bool(items), fetched=now, feed=is_feed, chars=sum(len(b) for b in blocks))
            if items:
                ok += 1
                n_items += len(items)
            else:
                entry["error"] = f"aucun article depuis {since}"
        except Exception as e:  # une source en échec ne bloque pas les autres
            entry["error"] = str(e)[:200]
            print(f"[warn] {s['id']} : {e}", file=sys.stderr)
        docs.append(entry)
    (snap / "manifest.json").write_text(json.dumps({"date": a.date, "since": since, "docs": docs}, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
    print(f"Instantané {snap} : {ok}/{len(docs)} sources utiles, {n_items} articles depuis {since}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
