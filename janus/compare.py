#!/usr/bin/env python3
"""Compare deux rapports du même jour (ex. Janus vs Claude pendant la période d'essai) ou deux jours de suite.

Usage : python3 compare.py out/2026-12-17.json ../data/2026-12-17.json
Affiche : niveaux qui diffèrent, changements du jour de chacun, sources ajoutées, longueurs hors limite,
hypothèses tranchées, et un score simple de recouvrement des sujets. Ne modifie rien.
"""
import json, re, sys
from pathlib import Path

LIM = {"domains": 120, "theaters": 260, "watch": 260}


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def words(s):
    return {w for w in re.findall(r"[a-zà-ÿ]{5,}", (s or "").casefold())}


def main(a, b):
    A, B = load(a), load(b)
    print(f"A = {a} ({A.get('generator')}) · B = {b} ({B.get('generator')})")
    print(f"Alerte : A N{A['alert']['level']} · B N{B['alert']['level']}")
    for key in ("domains", "theaters", "watch"):
        bl = {x["id"]: x["level"] for x in B.get(key, [])}
        diff = [f"{x['id']} {x['level']}≠{bl.get(x['id'])}" for x in A.get(key, []) if bl.get(x["id"]) != x["level"]]
        print(f"Niveaux {key} différents : {diff or 'aucun'}")
    for name, R in (("A", A), ("B", B)):
        print(f"\nChangements du jour {name} :")
        for c in R["top_changes"]:
            print(f"  - [{c['strength']}] {c['title']}  (sources {c['sources']})")
        over = [f"{k}/{x['id']} {len(x['note'])}" for k, m in LIM.items() for x in R.get(k, []) if len(x["note"]) > m]
        print(f"  Notes trop longues : {over or 'aucune'}")
        print(f"  Sources : {len(R['sources'])} (dernière n° {max(s['n'] for s in R['sources'])})")
        print(f"  Hypothèses tranchées ce jour : {[h['text'][:50] for h in R['hypotheses'] if h['verdict'] in ('juste', 'faux') and h.get('eval_date') == R['date']]}")
    wa = words(" ".join(c["title"] + " " + c["fact"] for c in A["top_changes"]))
    wb = words(" ".join(c["title"] + " " + c["fact"] for c in B["top_changes"]))
    j = len(wa & wb) / max(1, len(wa | wb))
    print(f"\nRecouvrement des sujets (Jaccard sur les mots des changements) : {j:.0%}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
