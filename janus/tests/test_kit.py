#!/usr/bin/env python3
"""Tests du kit v2, SANS LLM ni réseau. Usage (depuis la racine du dépôt) : python3 janus/tests/test_kit.py

1. Rejeu : apply_delta(rapport J-1, delta reconstruit) redonne exactement le rapport J publié à la main (4 jours).
2. Rejets : le delta est refusé quand il cite une source inconnue, un indicateur inexistant ou rouvre une hypothèse tranchée.
3. Chaîne complète simulée : generate.py avec JANUS_MOCK (extraction + delta simulés), y compris une correction.
4. Le schéma du delta accepte les deltas reconstruits.
Code de sortie 0 si tout passe.
"""
import copy, json, os, subprocess, sys, tempfile
from pathlib import Path

T = Path(__file__).resolve().parent
J = T.parent
sys.path.insert(0, str(J))
sys.path.insert(0, str(T))
import apply_delta as A   # noqa: E402
import derive_delta as D  # noqa: E402
import publish as P       # noqa: E402

FX = T / "fixtures"
SCHEMA = json.loads((J.parent / "schema.json").read_text(encoding="utf-8"))
DSCHEMA = json.loads((J / "delta.schema.json").read_text(encoding="utf-8"))
ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  ✔ {name}")
    else:
        fail += 1
        print(f"  ✖ {name} {detail}")


def load(d):
    return json.loads((FX / f"{d}.json").read_text(encoding="utf-8"))


print("1. Rejeu de l'historique")
days = ["2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16"]
for p, c in zip(days, days[1:]):
    prev, cur = load(p), load(c)
    d, f = D.derive(prev, cur)
    r, _ = A.apply(prev, d, {x["id"]: x for x in f}, cur["date"], cur["generator"])
    diff = [k for k in set(r) | set(cur) if r.get(k) != cur.get(k)]
    check(f"{p} → {c} identique au rapport publié", not diff, diff)
    errs, _ = P.validate(r, SCHEMA, prev)
    check(f"{c} valide (publish.validate avec continuité)", not errs, errs[:3])
    try:
        import jsonschema
        derr = [e.message for e in jsonschema.Draft7Validator(DSCHEMA).iter_errors(d)]
        check(f"delta {c} conforme à delta.schema.json", not derr, derr[:2])
    except ImportError:
        print("  (jsonschema absent : schéma du delta non vérifié)")

print("2. Rejets attendus")
prev, cur = load("2026-12-15"), load("2026-12-16")
d, f = D.derive(prev, cur)
fm = {x["id"]: x for x in f}
cases = {
    "source [n] inconnue": lambda x: x["top_changes"][0].update(fact=x["top_changes"][0]["fact"] + " [9999]"),
    "fait F inconnu": lambda x: x["top_changes"][0]["sources"].append("F99"),
    "indicateur inexistant": lambda x: x.setdefault("indicators", []).append({"name": "Indicateur imaginaire", "current": "1 $"}),
    "hypothèse tranchée rouverte": lambda x: x.setdefault("hypotheses_update", []).append(
        {"text": "La Pologne n'invoque pas l'article 4 de l'OTAN d'ici le 15/12", "verdict": "faux", "comment": "test"}),
    "hypothèse nouvelle déjà échue": lambda x: x.setdefault("hypotheses_new", []).append(
        {"text": "Test", "comment": "test", "eval_date": "2026-12-01"}),
}
for name, mutate in cases.items():
    x = copy.deepcopy(d)
    mutate(x)
    try:
        A.apply(prev, x, fm, cur["date"])
        check(f"refus : {name}", False, "(accepté à tort)")
    except A.DeltaError as e:
        check(f"refus : {name}", True)

print("3. Chaîne complète simulée (JANUS_MOCK)")
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    snap, mock, out = tmp / "snap", tmp / "mock", tmp / "out"
    for p in (snap, mock, out):
        p.mkdir()
    # Instantané : 1 source, 6 articles = les 6 sources ajoutées le 16/12
    new = [s for s in cur["sources"] if s["n"] > max(x["n"] for x in prev["sources"])]
    items = [{"id": f"1.{i}", "title": s["title"], "url": s["url"], "date": s["date"]} for i, s in enumerate(new, start=1)]
    (snap / "src.txt").write_text("\n".join(f'<item id="{it["id"]}">{it["title"]}</item>' for it in items), encoding="utf-8")
    manifest = {"date": "2026-12-16", "since": "2026-12-15", "docs": [
        {"n": 1, "id": "src", "title": "Test", "publisher": "", "url": "https://example.org", "ok": True, "file": "src.txt",
         "domains": ["geo", "energie", "supply", "cyber", "climat", "sante", "social", "prep"], "items": items}]}
    (snap / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    # Extraction simulée : un fait par article, même force et même date (ordre conservé → F1…F6)
    facts = {"facts": [{"item": it["id"], "date": "2026-12-15", "fact": f"Fait {it['title']}", "strength": "fort", "why": "test",
                        "theater": "", "channel": "", "quebec": False} for it in items]}
    (mock / "facts.json").write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    # Delta simulé : 1er essai fautif (indicateur inexistant), 2e essai correct → teste la boucle de correction
    bad = copy.deepcopy(d)
    bad.setdefault("indicators", []).append({"name": "Indicateur imaginaire", "current": "1 $"})
    (mock / "delta.1.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    (mock / "delta.2.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    env = {**os.environ, "JANUS_MOCK": str(mock), "JANUS_MODEL": "mock"}
    res = subprocess.run([sys.executable, str(J / "generate.py"), "--snapshot", str(snap), "--prev", str(FX / "2026-12-15.json"),
                          "--date", "2026-12-16", "--data-dir", str(FX), "--out", str(out / "2026-12-16.json")],
                         env=env, capture_output=True, text=True)
    check("generate.py se termine sans erreur", res.returncode == 0, res.stderr[-600:])
    if res.returncode == 0:
        r = json.loads((out / "2026-12-16.json").read_text(encoding="utf-8"))
        diff = [k for k in set(r) | set(cur) if k not in ("generator", "sources") and r.get(k) != cur.get(k)]
        check("rapport simulé identique au rapport publié (hors generator et éditeur des sources)", not diff, diff)
        key = lambda s: (s["n"], s.get("url"), s["title"])
        check("sources : mêmes numéros, liens et titres", [key(s) for s in r["sources"]] == [key(s) for s in cur["sources"]])
        check("la boucle de correction a servi (1 refus puis succès)", "delta refusé (essai 1)" in res.stderr)
        check("fichiers annexes écrits (facts, delta, stats)",
              all((out / f"2026-12-16.{k}.json").exists() for k in ("facts", "delta", "stats")))

print(f"\n{ok} test(s) réussi(s), {fail} échec(s).")
sys.exit(1 if fail else 0)
