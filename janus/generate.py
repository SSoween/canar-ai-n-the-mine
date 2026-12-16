#!/usr/bin/env python3
"""Génère le rapport du jour avec le LLM local, en 3 étapes :
  1. EXTRACTION  : faits par domaine, à partir des articles de l'instantané (prompts/extract.txt)
  2. DELTA       : ce qui change par rapport au rapport d'hier (prompts/delta.txt, delta.schema.json)
  3. APPLICATION : apply_delta.py recopie tout le reste, numérote les sources, puis publish.validate contrôle.
                   En cas d'erreur, les erreurs sont renvoyées au modèle (JANUS_REPAIRS essais au plus).

Usage :
  python3 generate.py --snapshot snapshots/2026-12-17 --prev ../data/2026-12-16.json --date 2026-12-17 --out out/2026-12-17.json
Variables d'environnement :
  JANUS_ENDPOINT   (défaut http://127.0.0.1:8080/v1) · JANUS_MODEL (défaut local) · JANUS_API_KEY (optionnel, jamais commité)
  JANUS_CTX_CHARS  (défaut 24000 : texte max par appel d'extraction)
  JANUS_MAX_FACTS  (défaut 90 : faits max envoyés à l'étape delta)
  JANUS_MAX_TOKENS (défaut 6000 : réponse max par appel)
  JANUS_REPAIRS    (défaut 2 : corrections max du delta)
  JANUS_MOCK       (dossier de réponses simulées, pour les tests sans LLM)
Bibliothèque standard uniquement (+ jsonschema si présent, via publish.py).
"""
import argparse, datetime as dt, json, os, re, sys, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import apply_delta  # noqa: E402
import publish      # noqa: E402

SCHEMA = json.loads((HERE.parent / "schema.json").read_text(encoding="utf-8"))
DELTA_SCHEMA = json.loads((HERE / "delta.schema.json").read_text(encoding="utf-8"))
DOMAINS = [("geo", "Géopolitique"), ("energie", "Énergie"), ("supply", "Chaînes d'appro."), ("cyber", "Cyber"),
           ("climat", "Climat"), ("sante", "Santé"), ("social", "Social & instit."), ("prep", "Préparation officielle")]
FACTS_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["facts"],
    "properties": {"facts": {"type": "array", "maxItems": 12, "items": {
        "type": "object", "additionalProperties": False,
        "required": ["item", "date", "fact", "strength", "why", "theater", "channel", "quebec"],
        "properties": {"item": {"type": "string", "pattern": "^[0-9]+\\.[0-9]+$"}, "date": {"type": "string", "maxLength": 10},
                       "fact": {"type": "string", "maxLength": 240},
                       "strength": {"type": "string", "enum": ["fort", "faible", "bruit"]},
                       "why": {"type": "string", "maxLength": 160},
                       "theater": {"type": "string", "enum": ["", "mo", "ru", "ap", "eu", "am"]},
                       "channel": {"type": "string", "enum": ["", "pan", "gaz", "eng", "sab", "h5n", "res", "tau"]},
                       "quebec": {"type": "boolean"}}}}}}

ENDPOINT = os.environ.get("JANUS_ENDPOINT", "http://127.0.0.1:8080/v1").rstrip("/")
MODEL = os.environ.get("JANUS_MODEL", "local")
API_KEY = os.environ.get("JANUS_API_KEY", "")
CTX = int(os.environ.get("JANUS_CTX_CHARS", "24000"))
MAX_FACTS = int(os.environ.get("JANUS_MAX_FACTS", "90"))
MAX_TOKENS = int(os.environ.get("JANUS_MAX_TOKENS", "6000"))
REPAIRS = int(os.environ.get("JANUS_REPAIRS", "2"))
MOCK = os.environ.get("JANUS_MOCK", "")
STATS = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "steps": {}}


def log(msg):
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", file=sys.stderr, flush=True)


def strip_json(text):
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.I).strip()
    a, b = t.find("{"), t.rfind("}")
    return json.loads(t[a:b + 1])


def llm(messages, schema, name):
    """Un appel au serveur local (API compatible OpenAI), sortie contrainte par JSON Schema."""
    STATS["calls"] += 1
    STATS.setdefault("by_name", {})[name] = STATS.get("by_name", {}).get(name, 0) + 1
    if MOCK:  # tests : réponse lue dans JANUS_MOCK/<name>.json (ou <name>.<n>.json pour le n-ième appel de ce nom)
        d = Path(MOCK)
        seq = d / f"{name}.{STATS['by_name'][name]}.json"
        f = seq if seq.exists() else d / f"{name}.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"facts": []}
    body = {"model": MODEL, "temperature": 0.2, "max_tokens": MAX_TOKENS, "messages": messages,
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}}
    headers = {"Content-Type": "application/json"}
    if API_KEY:
        headers["Authorization"] = "Bearer " + API_KEY
    for attempt in range(2):
        req = urllib.request.Request(ENDPOINT + "/chat/completions", data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=3600) as r:
            resp = json.loads(r.read())
        u = resp.get("usage") or {}
        STATS["prompt_tokens"] += u.get("prompt_tokens", 0)
        STATS["completion_tokens"] += u.get("completion_tokens", 0)
        content = resp["choices"][0]["message"]["content"]
        if resp["choices"][0].get("finish_reason") == "length":
            log(f"{name} : réponse tronquée (JANUS_MAX_TOKENS={MAX_TOKENS})")
        try:
            return strip_json(content)
        except ValueError as e:
            body["messages"] = messages + [{"role": "assistant", "content": content[:2000]},
                                           {"role": "user", "content": f"JSON invalide ({e}). Renvoie uniquement l'objet JSON."}]
    raise RuntimeError(f"{name} : JSON illisible après 2 essais")


# ---------------------------------------------------------------- étape 1 : extraction
def batches(docs, root, limit):
    cur, size = [], 0
    for d in docs:
        text = (root / d["file"]).read_text(encoding="utf-8")
        block = f'<source n="{d["n"]}" publisher="{d["publisher"]}">\n{text}\n</source>\n'
        if cur and size + len(block) > limit:
            yield "".join(cur)
            cur, size = [], 0
        cur.append(block[:limit])
        size += min(len(block), limit)
    if cur:
        yield "".join(cur)


def extract(snap, manifest, date):
    tpl = (HERE / "prompts" / "extract.txt").read_text(encoding="utf-8")
    docs = [d for d in manifest["docs"] if d.get("ok")]
    items = {it["id"]: {**it, "publisher": d["publisher"] or d["title"], "doc": d["n"]} for d in docs for it in d["items"]}
    raw = []
    for dom_id, dom_name in DOMAINS:
        dom_docs = [d for d in docs if dom_id in d.get("domains", [])]
        allowed = {it["id"] for d in dom_docs for it in d["items"]}
        for chunk in batches(dom_docs, snap, CTX):
            p = (tpl.replace("{{DOMAIN}}", f"{dom_name} ({dom_id})").replace("{{SINCE}}", manifest.get("since", ""))
                 .replace("{{DATE}}", date).replace("{{DOCS}}", chunk))
            for f in llm([{"role": "user", "content": p}], FACTS_SCHEMA, "facts").get("facts", []):
                if f.get("item") in allowed:          # on écarte tout renvoi à un article absent du lot
                    raw.append({**f, "domain": dom_id})
        log(f"[1/3] {dom_id} : {sum(1 for f in raw if f['domain'] == dom_id)} faits")
    # Dédoublonnage, tri (fort d'abord, Québec ensuite, plus récent), plafond, numérotation F1…
    seen, kept = set(), []
    for f in raw:
        key = (f["item"], re.sub(r"\W+", "", f["fact"].casefold())[:60])
        if f["strength"] == "bruit" or key in seen:
            continue
        seen.add(key)
        kept.append(f)
    kept.sort(key=lambda f: f["date"] or "", reverse=True)                  # plus récent d'abord…
    kept.sort(key=lambda f: (f["strength"] != "fort", not f["quebec"]))      # …dans chaque groupe (tri stable)
    kept = kept[:MAX_FACTS]
    facts = []
    for i, f in enumerate(kept, start=1):
        it = items[f["item"]]
        facts.append({"id": f"F{i}", "fact": f["fact"], "strength": f["strength"], "domain": f["domain"],
                      "theater": f["theater"], "channel": f["channel"], "quebec": f["quebec"],
                      "date": f["date"] or it.get("date") or "", "title": it["title"], "publisher": it["publisher"],
                      "url": it["url"], "item": f["item"]})
    return facts, len(raw)


# ---------------------------------------------------------------- étape 2 : delta
def digest(prev, date):
    """Résumé compact du rapport d'hier : ce dont le modèle a besoin, sans la liste des sources."""
    L = [f"Rapport du {prev['date']} · alerte N{prev['alert']['level']} {prev['alert']['label']} : {prev['alert']['summary']}", "",
         "DOMAINES (id · niveau · note)"]
    L += [f"- {d['id']} · {d['level']} · {d['note']}" for d in prev["domains"]]
    L += ["", "RÉGIONS (id · nom · niveau · note)"]
    L += [f"- {t['id']} · {t['name']} · {t['level']} · {t['note']}" for t in prev.get("theaters", [])]
    L += ["", "CANAUX (id · nom · niveau · note · effet local)"]
    L += [f"- {w['id']} · {w['name']} · {w['level']} · {w['note']} · local : {w.get('local', '')}" for w in prev.get("watch", [])]
    L += ["", "INDICATEURS (nom exact · valeur · seuil haut · seuil bas · statut)"]
    L += [f"- {i['name']} · {i['current']} · {i['up']} · {i['down']} · {i['status']}" for i in prev["indicators"]]
    if prev.get("focus"):
        L += ["", f"DOSSIER {prev['focus']['title'].upper()} (nom exact · valeur · contexte · statut)"]
        L += [f"- {m['name']} · {m['value']} · {m['context']} · {m.get('status', '')}" for m in prev["focus"]["metrics"]]
        L += [f"- étape « {c['stage']} » · {c.get('status', '')}" for c in prev["focus"].get("cascade", [])]
    L += ["", "SCÉNARIOS (id · nom · p30/p90/p1y · déclencheur)"]
    L += [f"- {s['id']} · {s['name']} · {s['p30']['v']}/{s['p90']['v']}/{s['p1y']['v']} % · {s['trigger']}" for s in prev["scenarios"]]
    L += ["", "HYPOTHÈSES OUVERTES (texte exact · verdict · échéance)"]
    for h in prev["hypotheses"]:
        if h["verdict"] in ("indetermine", "nouveau"):
            due = " · ⚠ À TRANCHER AUJOURD'HUI" if h.get("eval_date") and h["eval_date"] <= date else ""
            L.append(f"- {h['text']} · {h['verdict']} · {h.get('eval_date', '')}{due} · {h.get('comment', '')}")
    L += ["", "CALENDRIER (date · libellé exact)"]
    L += [f"- {c['date']} · {c['label']}" for c in prev.get("calendar", [])]
    L += ["", "RADAR (titre exact · décision)"]
    L += [f"- {x['title']} · {x['decision']}" for x in prev.get("radar", [])]
    L += ["", "EXERCICES ET TESTS RÉCENTS"]
    L += [f"- {x['date']} · {x['zone']} · {x['title']}" for x in prev.get("drills", [])]
    L += ["", f"CONTRE-LECTURE D'HIER : {prev.get('contradiction', '')}"]
    return "\n".join(L)


def history(data_dir, prev):
    files = sorted(Path(data_dir).glob("20*.json"))[-3:] if data_dir and Path(data_dir).exists() else []
    reps = [json.loads(f.read_text(encoding="utf-8")) for f in files] or [prev]
    return "\n".join(f"- {r['date']} : {c['title']}" for r in reps for c in r.get("top_changes", [])) or "aucun"


def facts_text(facts):
    return "\n".join(f"[{f['id']}] ({f['strength']} · {f['domain']} · région {f['theater'] or '-'} · canal {f['channel'] or '-'}"
                     f"{' · Québec' if f['quebec'] else ''} · {f['date'] or 'date ?'} · {f['publisher']}) {f['fact']}"
                     for f in facts) or "aucun fait retenu aujourd'hui"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--prev", required=True, help="rapport précédent publié (data/AAAA-MM-JJ.json)")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--data-dir", default=str(HERE.parent / "data"))
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    t0 = time.time()
    snap = Path(a.snapshot)
    manifest = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
    prev = json.loads(Path(a.prev).read_text(encoding="utf-8"))
    out = Path(a.out)
    stem = out.with_suffix("")

    t = time.time()
    facts, n_raw = extract(snap, manifest, a.date)
    STATS["steps"]["extraction_s"] = round(time.time() - t)
    Path(f"{stem}.facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"[1/3] {n_raw} faits bruts → {len(facts)} retenus (max {MAX_FACTS})")

    t = time.time()
    tpl = (HERE / "prompts" / "delta.txt").read_text(encoding="utf-8")
    prompt = (tpl.replace("{{DATE}}", a.date).replace("{{DIGEST}}", digest(prev, a.date))
              .replace("{{HISTORY}}", history(a.data_dir, prev)).replace("{{FACTS}}", facts_text(facts)))
    messages = [{"role": "user", "content": prompt}]
    fmap = {f["id"]: f for f in facts}
    report, problems = None, []
    for attempt in range(REPAIRS + 1):
        delta = llm(messages, DELTA_SCHEMA, "delta")
        Path(f"{stem}.delta.json").write_text(json.dumps(delta, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            report, changes = apply_delta.apply(prev, delta, fmap, a.date, f"janus/{MODEL}")
            errors, warns = publish.validate(report, SCHEMA, prev)
        except apply_delta.DeltaError as e:
            errors, warns = [str(e)], []
        if not errors:
            problems = warns
            break
        log(f"[2/3] delta refusé (essai {attempt + 1}) : {errors}")
        report = None
        messages = messages + [{"role": "assistant", "content": json.dumps(delta, ensure_ascii=False)},
                               {"role": "user", "content": "Ton delta a été refusé pour ces raisons :\n- " + "\n- ".join(errors)
                                + "\nCorrige uniquement ces points et renvoie le delta complet."}]
    STATS["steps"]["delta_s"] = round(time.time() - t)
    if report is None:
        sys.exit("Échec : aucun delta valide. Rien n'est écrit (voir out/*.delta.json).")
    for c in changes:
        log(f"[3/3] {c}")
    for w in problems:
        log(f"[avertissement] {w}")
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    STATS["steps"]["total_s"] = round(time.time() - t0)
    STATS.update(date=a.date, model=MODEL, facts=len(facts), top_changes=len(report["top_changes"]))
    Path(f"{stem}.stats.json").write_text(json.dumps(STATS, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"Rapport écrit : {out} · N{report['alert']['level']} · {STATS['calls']} appels · "
        f"{STATS['prompt_tokens']}+{STATS['completion_tokens']} jetons · {STATS['steps']['total_s'] // 60} min")


if __name__ == "__main__":
    main()
