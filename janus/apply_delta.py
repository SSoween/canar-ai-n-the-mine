#!/usr/bin/env python3
"""Applique le delta du jour (sortie du LLM) au rapport précédent. 100 % déterministe.

Principe : le LLM n'écrit QUE ce qui change. Tout le reste est recopié du rapport précédent.
C'est la version automatisée de la méthode suivie à la main jusqu'au 16/12/2026.

Références de sources dans le delta :
  [F12]  = fait n° 12 du jour (url, titre, éditeur, date connus par generate.py, jamais écrits par le LLM)
  [181]  = source déjà présente dans le rapport précédent
Les faits cités reçoivent les numéros suivants, dans l'ordre croissant des F (ajout en fin de liste uniquement).

Usage autonome :
  python3 apply_delta.py --prev ../data/2026-12-15.json --delta out/2026-12-16.delta.json \
      --facts out/2026-12-16.facts.json --date 2026-12-16 --out out/2026-12-16.json
Bibliothèque standard uniquement.
"""
import argparse, copy, json, re, sys
from pathlib import Path

LABELS = ["VERT", "JAUNE", "ORANGE", "ROUGE", "NOIR"]
CAL_MAX, RADAR_MAX, DRILLS_MAX = 8, 3, 6
REF_RE = re.compile(r"\[(F?)(\d+)\]")


class DeltaError(ValueError):
    """Delta inapplicable : le message est renvoyé au LLM pour correction."""


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().casefold())


def _find(items, key, value, what):
    """Retrouve un élément par clé exacte, puis par clé normalisée, puis par début de texte (≥ 30 car.)."""
    for it in items:
        if it.get(key) == value:
            return it
    nv = _norm(value)
    for it in items:
        if _norm(it.get(key)) == nv:
            return it
    if len(nv) >= 30:
        hits = [it for it in items if _norm(it.get(key)).startswith(nv[:30])]
        if len(hits) == 1:
            return hits[0]
    raise DeltaError(f"{what} introuvable dans le rapport précédent : « {value} ». Recopie le nom exact.")


def _walk_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, list):
        for x in obj:
            yield from _walk_strings(x)
    elif isinstance(obj, dict):
        for x in obj.values():
            yield from _walk_strings(x)


def _source_lists(obj):
    if isinstance(obj, list):
        for x in obj:
            yield from _source_lists(x)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k == "sources" and isinstance(v, list):
                yield v
            else:
                yield from _source_lists(v)


def apply(prev, delta, facts, date, generator="janus"):
    """prev : rapport précédent (dict) · delta : sortie du LLM (dict) · facts : {"F12": {url,title,publisher,date}}.
    Renvoie (rapport, journal des changements). Lève DeltaError si le delta est incohérent."""
    r = copy.deepcopy(prev)
    log = []
    prev_n = {s["n"] for s in prev["sources"]}
    by_url = {s.get("url"): s["n"] for s in prev["sources"] if s.get("url")}

    # 1. Références : collecte des F cités (texte + listes "sources")
    cited_f, cited_old = set(), set()
    for s in _walk_strings(delta):
        for f, n in REF_RE.findall(s):
            (cited_f if f else cited_old).add(int(n))
    for lst in _source_lists(delta):  # listes "sources" : éléments "F12" ou "181"
        for x in lst:
            m = re.fullmatch(r"(F?)(\d+)", str(x))
            if not m:
                raise DeltaError(f"référence de source illisible : {x!r} (attendu F12 ou 181)")
            (cited_f if m.group(1) else cited_old).add(int(m.group(2)))
    unknown_old = sorted(n for n in cited_old if n not in prev_n)
    if unknown_old:
        raise DeltaError(f"sources [n] inconnues du rapport précédent : {unknown_old}. Cite les faits du jour avec [F..].")
    unknown_f = sorted(n for n in cited_f if f"F{n}" not in facts)
    if unknown_f:
        raise DeltaError(f"faits inconnus : {['F%d' % n for n in unknown_f]}. N'utilise que les F de la liste FAITS.")
    fmap, new_sources, nxt = {}, [], max(prev_n) + 1 if prev_n else 1
    for n in sorted(cited_f):
        f = facts[f"F{n}"]
        if f.get("url") and f["url"] in by_url:          # même article déjà cité : on réutilise son numéro
            fmap[n] = by_url[f["url"]]
            continue
        src = {k: v for k, v in {"n": nxt, "title": f.get("title") or f.get("publisher") or "Source",
                                 "publisher": f.get("publisher", ""), "date": f.get("date", ""),
                                 "url": f.get("url", "")}.items() if v != ""}
        new_sources.append(src)
        if f.get("url"):
            by_url[f["url"]] = nxt
        fmap[n] = nxt
        nxt += 1

    def R(text):
        return REF_RE.sub(lambda m: f"[{fmap[int(m.group(2))]}]" if m.group(1) else m.group(0), text or "")

    def SRC(lst):
        out = []
        for x in lst or []:
            m = re.fullmatch(r"(F?)(\d+)", str(x))
            n = fmap[int(m.group(2))] if m.group(1) else int(m.group(2))
            if n not in out:
                out.append(n)
        return out

    # 2. En-tête
    r["date"] = date
    r["period"] = delta.get("period") or f"{prev['date']} → {date}"
    r["generator"] = generator
    if delta.get("alert"):
        a = delta["alert"]
        old = r["alert"]["level"]
        r["alert"] = {"level": a["level"], "label": LABELS[a["level"]], "summary": R(a["summary"]),
                      "change_reason": R(a["change_reason"]) if a["level"] != old else ""}
        if a["level"] != old:
            log.append(f"alerte N{old} → N{a['level']}")

    # 3. Ce qui change aujourd'hui
    r["top_changes"] = [{"title": c["title"], "strength": c["strength"], "domain": c["domain"], "fact": R(c["fact"]),
                         "mechanism": R(c["mechanism"]), "effect": R(c["effect"]), "sources": SRC(c["sources"])}
                        for c in delta.get("top_changes", [])]

    # 4. Mises à jour par identifiant
    for key, block in (("domains", "domains"), ("theaters", "theaters"), ("watch", "watch")):
        for u in delta.get(key, []):
            it = _find(r.get(block, []), "id", u["id"], f"{block} id")
            if "level" in u and u["level"] != it["level"]:
                log.append(f"{block}/{u['id']} : niveau {it['level']} → {u['level']}")
                it["level"] = u["level"]
            it["note"] = R(u["note"])
            if u.get("local"):
                it["local"] = R(u["local"])
    for u in delta.get("indicators", []):
        it = _find(r["indicators"], "name", u["name"], "indicateur")
        it["current"] = R(u["current"])
        if u.get("status"):
            it["status"] = u["status"]
    if r.get("focus"):
        for u in delta.get("focus_metrics", []):
            it = _find(r["focus"]["metrics"], "name", u["name"], "métrique du focus")
            it["value"], it["context"] = R(u["value"]), R(u["context"])
            if u.get("status"):
                it["status"] = u["status"]
        for u in delta.get("focus_cascade", []):
            it = _find(r["focus"].get("cascade", []), "stage", u["stage"], "étape de la cascade")
            it["status"] = u["status"]
            if u.get("effect"):
                it["effect"] = R(u["effect"])
    for u in delta.get("scenarios", []):
        it = _find(r["scenarios"], "id", u["id"], "scénario")
        for h in ("p30", "p90", "p1y"):
            if u.get(h):
                it[h] = u[h]
        it["justification"] = R(u["justification"])

    # 5. Hypothèses : on ne supprime jamais, on tranche ou on ajoute
    for u in delta.get("hypotheses_update", []):
        it = _find(r["hypotheses"], "text", u["text"], "hypothèse")
        if u["verdict"] == "nouveau" and it["verdict"] != "nouveau":
            raise DeltaError(f"une hypothèse existante ne peut pas redevenir « nouveau » : « {it['text']} »")
        if it["verdict"] in ("juste", "faux") and u["verdict"] != it["verdict"]:
            raise DeltaError(f"hypothèse déjà tranchée ({it['verdict']}), on n'y touche plus : « {it['text']} »")
        it["verdict"], it["comment"] = u["verdict"], R(u["comment"])
    for u in delta.get("hypotheses_new", []):
        if u["eval_date"] <= date:
            raise DeltaError(f"hypothèse nouvelle avec une échéance passée : {u['eval_date']}")
        r["hypotheses"].append({"text": u["text"], "verdict": "nouveau", "comment": R(u["comment"]), "eval_date": u["eval_date"]})

    # 6. Listes bornées : calendrier, radar, exercices
    rm = {_norm(x) for x in delta.get("calendar_remove", [])}
    cal = [c for c in r.get("calendar", []) if c["date"] >= date and _norm(c["label"]) not in rm]
    for c in delta.get("calendar_add", []):
        e = {"date": c["date"], "label": c["label"], "why": R(c["why"])}
        if c.get("sources"):
            e["sources"] = SRC(c["sources"])
        same = [i for i, x in enumerate(cal) if x["date"] == e["date"] and _norm(x["label"]) == _norm(e["label"])]
        if same:                       # même échéance : on met à jour son explication et ses sources
            cal[same[0]] = e
        elif c["date"] >= date:
            cal.append(e)
    cal.sort(key=lambda c: c["date"])
    if len(cal) > CAL_MAX:
        log.append(f"calendrier : {len(cal) - CAL_MAX} échéance(s) lointaine(s) retirée(s) (max {CAL_MAX})")
    r["calendar"] = cal[:CAL_MAX]

    rm = {_norm(x) for x in delta.get("radar_remove", [])}
    radar = [x for x in r.get("radar", []) if _norm(x["title"]) not in rm]
    for x in delta.get("radar_add", []):
        radar.append({"title": x["title"], "why": R(x["why"]), "decision": x["decision"], "sources": SRC(x.get("sources"))})
    r["radar"] = radar[-RADAR_MAX:]

    drills = list(r.get("drills", []))
    for x in delta.get("drills_add", []):
        e = {k: (R(v) if isinstance(v, str) else v) for k, v in x.items() if k != "sources"}
        e["sources"] = SRC(x.get("sources"))
        drills.append(e)
    r["drills"] = drills[-DRILLS_MAX:]

    # 7. Analyse et réserves (obligatoires chaque jour)
    r["contradiction"] = R(delta["contradiction"])
    r["caveat"] = R(delta["caveat"])

    # 8. Sources : ajout en fin de liste uniquement
    r["sources"] = r["sources"] + new_sources
    log.append(f"{len(new_sources)} source(s) ajoutée(s) : n° {new_sources[0]['n']}–{new_sources[-1]['n']}" if new_sources
               else "aucune nouvelle source")
    leftover = [s for s in _walk_strings(r) if re.search(r"\[F\d+\]", s)]
    if leftover:
        raise DeltaError(f"références [F..] non résolues : {leftover[:2]}")
    return r, log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prev", required=True)
    ap.add_argument("--delta", required=True)
    ap.add_argument("--facts", required=True, help="faits du jour (liste écrite par generate.py)")
    ap.add_argument("--date", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--generator", default="janus")
    a = ap.parse_args()
    prev = json.loads(Path(a.prev).read_text(encoding="utf-8"))
    delta = json.loads(Path(a.delta).read_text(encoding="utf-8"))
    facts = {f["id"]: f for f in json.loads(Path(a.facts).read_text(encoding="utf-8"))}
    try:
        rep, log = apply(prev, delta, facts, a.date, a.generator)
    except DeltaError as e:
        sys.exit(f"Delta refusé : {e}")
    Path(a.out).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n".join(log))
    print(f"Rapport écrit : {a.out}")


if __name__ == "__main__":
    main()
