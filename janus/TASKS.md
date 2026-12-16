# TASKS — canar-ai-n-the-mine (local AI side) — pipeline v2 « delta »

Read `AGENTS.md` first. Two kinds of tasks:
- **H tasks — HOST, done by the OWNER** in a terminal on the AI server (GPUs, docker, `~/ai-server`).
- **A tasks — AGENT**, done by the AI agent in its container (git, repository, sources, tests, reviews).

The agent works only on the **first A task with status `ready`**.
Statuses: `todo` (not yet allowed) · `ready` (do it now) · `done` · `blocked` · `recurring` (only when the owner asks).
Only the owner changes a status from `todo` to `ready`. The agent may propose `ready` → `done`/`blocked` as a diff.

## Goal
Move the daily report from Claude to the local LLM, safely:
kit check (A5) → host setup (H1) → 5-day shadow run, nothing published (H2) → review against Claude's reports (A2)
→ daily publication by cron (H3). Claude keeps publishing until H3 is done.

| ID | Who | Task | Status |
|---|---|---|---|
| A1 | agent | Repository hygiene | done (2026-11-04, commit `ad0995c`) |
| A5 | agent | Check kit v2 in the container: tests + live source check | ready |
| H1 | owner | Host setup with `janus/setup_host.sh` (+ 4 settings for v2) | ready |
| H2 | owner | Shadow run: 5 days with `NO_PUBLISH=1`, nothing published | todo |
| A2 | agent | Review the shadow run against Claude's published reports | todo |
| H3 | owner | Daily publication by cron | todo |
| A3 | agent | Diagnose a failed or odd run (from `run.log` pasted by the owner) | recurring |
| A4 | agent | Monthly review | recurring |
| B1–B4 | — | Backlog | todo |

---

## A5 — Check kit v2 in the container · agent · ready
1. `git pull`, then `python3 janus/tests/test_kit.py`. **Expected:** the last line says `0 échec(s)` (19 tests:
   replay of 3 hand-written days, 5 expected rejections, one simulated full run with a repair).
2. Live source check (network, no LLM):
   `cd janus && python3 fetch_sources.py --sources sources.json --out /tmp/snap --since <2 days ago>`.
   Report: sources OK / total, articles kept, and the list of failing sources with their error.
   The 6 sources appended on 2026-12-16 have `"verifie": false`: say for each whether it works.
3. For a failing source, propose a replacement from the same institution, test it, and show the `sources.json` change
   (append at the end only; to retire a source, propose it — do not delete).
4. Look at 3 random snapshot files: do items have a real `date` and an article `url` (not the feed URL)?
**Done when:** tests pass and the source report is delivered. Change nothing else.

## H1 — Host setup · owner · ready
In a terminal on the AI server (not in the agent's chat):
```bash
curl -fsSLO https://raw.githubusercontent.com/SSoween/canar-ai-n-the-mine/main/janus/setup_host.sh
bash setup_host.sh
```
Then add these lines to `~/.config/canar/env` (v2 settings):
```bash
export JANUS_MAX_FACTS=90      # facts sent to the delta step (lower to 60 if the 32K context overflows)
export JANUS_MAX_TOKENS=6000   # max answer per call
export JANUS_REPAIRS=2         # corrections allowed when the delta is rejected
export JANUS_CTX_CHARS=24000   # text per extraction call
```
**Done when:** the script ends with "Sortie JSON structurée : OK", the previous mode is restored, and
`python3 janus/tests/test_kit.py` ends with `0 échec(s)` on the host too.

## H2 — Shadow run, 5 days, NOT published · owner · todo
Each morning for 5 working days (or with cron, see H3, adding `NO_PUBLISH=1`):
```bash
source ~/.config/canar/env && cd ~/canar-ai-n-the-mine/janus
NO_PUBLISH=1 PATH=$HOME/canar-ai-n-the-mine/.venv/bin:$PATH ./run_canari.sh 2>&1 | tee -a h2.log
```
Each run leaves in `janus/out/`: `<date>.json` (report), `.delta.json`, `.facts.json`, `.stats.json` (tokens, minutes).
Commit them to a `review/` folder (`review/<date>/…`) so the agent can read them, or paste them.
**Done when:** 5 runs exist. Note any run that failed and its last 50 log lines.

## A2 — Review the shadow run · agent · todo
For each day of H2, with Claude's published report of the same day in `data/`:
1. `python3 janus/compare.py review/<date>/<date>.json data/<date>.json` and `publish.py --check-only --prev`.
2. Check by hand, with numbers: every `[n]` added that day points to an article whose content supports the sentence
   (open 5 at random); no invented figure; hypotheses due that day were resolved; notes within limits;
   theaters/channels without new facts left unchanged; at least one non-energy change when geopolitics had news.
3. Durations and tokens from `.stats.json` (median and max).
4. Verdict: **ready for H3**, or the 3 most important fixes (prompt wording, sources, limits). Change nothing.

## H3 — Daily publication · owner · todo
Only after A2 says "ready". `crontab -e`, then add (daily at 05:40):
```
40 5 * * * . $HOME/.config/canar/env && cd $HOME/canar-ai-n-the-mine && git pull -q && cd janus && PATH=$HOME/canar-ai-n-the-mine/.venv/bin:$PATH ./run_canari.sh >> run.log 2>&1
```
`touch ~/.canari-pause` skips a day; `rm ~/.canari-pause` resumes. From this point, Claude stops publishing
and is only used for reviews (A2/A4) or as a fallback if a run fails.
**Done when:** the next morning, a new `data/<date>.json` from `janus/…` appears on GitHub and in the PWA.

---

## A3 — Diagnose a failed or odd run · agent · recurring
Input: the last 200 lines of `janus/run.log` and, if present, `out/<date>.delta.json`. Report: failing step
(fetch / extract / delta / apply / validate / git push), cause, smallest fix. Typical causes and fixes:
- "delta refusé … introuvable": the model did not copy a name exactly → strengthen the wording in `prompts/delta.txt`.
- "réponse tronquée": raise `JANUS_MAX_TOKENS` or lower `JANUS_MAX_FACTS`.
- context overflow from the server: lower `JANUS_MAX_FACTS` (90 → 60) or `JANUS_CTX_CHARS`.
Never bypass validation, never hand-edit a report or a delta.

## A4 — Monthly review · agent · recurring
Over the last 30 reports in `data/`: changes per domain/theater, days where a level changed without a top change
(drift), share of juste / faux / indetermine for hypotheses whose `eval_date` has passed, sources never cited,
sources that keep failing, median run time. Suggest at most 3 changes. Apply nothing.

---

## Backlog · todo (the owner decides what becomes `ready`)
- **B1** Faster model for extraction, keep the large model for the delta (two endpoints).
- **B2** Weekly "Claude check": Claude reviews one Janus report per week (A2 format) during the first month.
- **B3** Find the INSPQ RSS feed and replace `inspq-presse`.
- **B4** Remove `prompts/synthesize.txt` (v1) once v2 has published 30 days without incident.
