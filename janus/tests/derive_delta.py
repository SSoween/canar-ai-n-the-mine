#!/usr/bin/env python3
"""Reconstruit le delta qui fait passer d'un rapport publié au suivant (oracle de test).

Sert à rejouer l'historique : apply_delta(prev, derive(prev, cur)) doit redonner cur à l'identique.
Usage : python3 derive_delta.py ../../data/2026-12-15.json ../../data/2026-12-16.json --out d.json --facts f.json
"""
import argparse, json, re
from pathlib import Path


def derive(prev, cur):
    base = max(s["n"] for s in prev["sources"])
    new = [s for s in cur["sources"] if s["n"] > base]
    fid = {s["n"]: f"F{i}" for i, s in enumerate(new, start=1)}
    facts = [{"id": fid[s["n"]], "url": s.get("url", ""), "title": s["title"], "publisher": s.get("publisher", ""),
              "date": s.get("date", "")} for s in new]

    def T(text):
        return re.sub(r"\[(\d+)\]", lambda m: f"[{fid[int(m.group(1))]}]" if int(m.group(1)) in fid else m.group(0), text or "")

    def L(lst):
        return [fid.get(n, str(n)) for n in lst or []]

    d = {"period": cur["period"]}
    if cur["alert"] != prev["alert"]:
        d["alert"] = {"level": cur["alert"]["level"], "summary": T(cur["alert"]["summary"]),
                      "change_reason": T(cur["alert"]["change_reason"])}
    d["top_changes"] = [{**{k: T(c[k]) for k in ("fact", "mechanism", "effect")}, "title": c["title"],
                         "strength": c["strength"], "domain": c["domain"], "sources": L(c["sources"])}
                        for c in cur["top_changes"]]
    for key in ("domains", "theaters", "watch"):
        pv = {x["id"]: x for x in prev.get(key, [])}
        out = []
        for x in cur.get(key, []):
            p = pv.get(x["id"])
            if p != x:
                u = {"id": x["id"], "note": T(x["note"])}
                if p is None or p["level"] != x["level"]:
                    u["level"] = x["level"]
                if x.get("local") and (p is None or p.get("local") != x.get("local")):
                    u["local"] = T(x["local"])
                out.append(u)
        if out:
            d[key] = out
    pi = {x["name"]: x for x in prev["indicators"]}
    out = [{"name": x["name"], "current": T(x["current"]), "status": x["status"]}
           for x in cur["indicators"] if pi.get(x["name"]) != x]
    if out:
        d["indicators"] = out
    if cur.get("focus"):
        pm = {x["name"]: x for x in prev["focus"]["metrics"]}
        out = [{"name": x["name"], "value": T(x["value"]), "context": T(x["context"]), "status": x["status"]}
               for x in cur["focus"]["metrics"] if pm.get(x["name"]) != x]
        if out:
            d["focus_metrics"] = out
        pc = {x["stage"]: x for x in prev["focus"].get("cascade", [])}
        out = [{"stage": x["stage"], "status": x["status"], "effect": T(x.get("effect", ""))}
               for x in cur["focus"].get("cascade", []) if pc.get(x["stage"]) != x]
        if out:
            d["focus_cascade"] = out
    ps = {x["id"]: x for x in prev["scenarios"]}
    out = []
    for x in cur["scenarios"]:
        if ps.get(x["id"]) != x:
            out.append({"id": x["id"], "p30": x["p30"], "p90": x["p90"], "p1y": x["p1y"], "justification": T(x["justification"])})
    if out:
        d["scenarios"] = out
    ph = {x["text"]: x for x in prev["hypotheses"]}
    upd, new_h = [], []
    for x in cur["hypotheses"]:
        p = ph.get(x["text"])
        if p is None:
            new_h.append({"text": x["text"], "comment": T(x.get("comment", "")), "eval_date": x["eval_date"]})
        elif p != x:
            upd.append({"text": x["text"], "verdict": x["verdict"], "comment": T(x.get("comment", ""))})
    if upd:
        d["hypotheses_update"] = upd
    if new_h:
        d["hypotheses_new"] = new_h
    pc = [(c["date"], c["label"]) for c in prev.get("calendar", []) if c["date"] >= cur["date"]]
    cc = [(c["date"], c["label"]) for c in cur.get("calendar", [])]
    rem = [lab for (dt, lab) in pc if (dt, lab) not in cc]
    pcd = {(c["date"], c["label"]): c for c in prev.get("calendar", [])}
    add = [c for c in cur.get("calendar", []) if pcd.get((c["date"], c["label"])) != c]
    if rem:
        d["calendar_remove"] = rem
    if add:
        d["calendar_add"] = [{"date": c["date"], "label": c["label"], "why": T(c.get("why", "")),
                              **({"sources": L(c["sources"])} if c.get("sources") else {})} for c in add]
    prt = [x["title"] for x in prev.get("radar", [])]
    crt = [x["title"] for x in cur.get("radar", [])]
    if [t for t in prt if t not in crt]:
        d["radar_remove"] = [t for t in prt if t not in crt]
    if [x for x in cur.get("radar", []) if x["title"] not in prt]:
        d["radar_add"] = [{"title": x["title"], "why": T(x["why"]), "decision": x["decision"], "sources": L(x.get("sources"))}
                          for x in cur.get("radar", []) if x["title"] not in prt]
    pdt = [x["title"] for x in prev.get("drills", [])]
    add = [x for x in cur.get("drills", []) if x["title"] not in pdt]
    if add:
        d["drills_add"] = [{**{k: (T(v) if isinstance(v, str) else v) for k, v in x.items() if k != "sources"},
                            "sources": L(x.get("sources"))} for x in add]
    d["contradiction"] = T(cur["contradiction"])
    d["caveat"] = T(cur["caveat"])
    return d, facts


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("prev")
    ap.add_argument("cur")
    ap.add_argument("--out", required=True)
    ap.add_argument("--facts", required=True)
    a = ap.parse_args()
    d, f = derive(json.loads(Path(a.prev).read_text(encoding="utf-8")), json.loads(Path(a.cur).read_text(encoding="utf-8")))
    Path(a.out).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    Path(a.facts).write_text(json.dumps(f, ensure_ascii=False, indent=1), encoding="utf-8")
