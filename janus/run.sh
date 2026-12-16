#!/usr/bin/env bash
# Chaîne complète v2 : instantané des articles → extraction → delta → application → validation → publication.
# Lancé par run_canari.sh (qui bascule le serveur IA en mode canari puis restaure le mode précédent).
#   NO_PUBLISH=1  : essai à blanc (le rapport est validé et gardé dans out/, rien n'est écrit dans data/ ni poussé)
#   REPORT_DATE   : date forcée (défaut : aujourd'hui)
set -euo pipefail
cd "$(dirname "$0")"
TODAY="${REPORT_DATE:-$(date +%F)}"
KEEP_DAYS="${KEEP_DAYS:-30}"
mkdir -p out snapshots

# Rapport précédent = le plus récent STRICTEMENT antérieur à aujourd'hui (une relance le même jour ne se compare pas à elle-même)
PREV=""
for f in $(ls ../data/[0-9]*.json 2>/dev/null | sort); do
  [[ "$(basename "$f" .json)" < "$TODAY" ]] && PREV="$f"
done
if [ -z "$PREV" ]; then echo "Aucun rapport précédent dans data/ : la v2 a besoin d'une base. Arrêt."; exit 1; fi
SINCE="$(basename "$PREV" .json)"   # articles publiés depuis le jour du rapport précédent (week-end compris)
echo "[$(date '+%F %T')] Rapport du $TODAY · base : $SINCE"

python3 fetch_sources.py --sources sources.json --out snapshots --date "$TODAY" --since "$SINCE"
python3 generate.py --snapshot "snapshots/$TODAY" --prev "$PREV" --date "$TODAY" --out "out/$TODAY.json"
if [ "${NO_PUBLISH:-0}" = "1" ]; then
  python3 publish.py "out/$TODAY.json" --repo .. --prev "$PREV" --check-only
  echo "Essai à blanc : rapport gardé dans janus/out/$TODAY.json (non publié)."
else
  python3 publish.py "out/$TODAY.json" --repo .. --prev "$PREV" --git
fi

# Rétention locale (snapshots/ et out/ sont dans .gitignore)
find snapshots -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP_DAYS" -exec rm -rf {} + 2>/dev/null || true
find out -maxdepth 1 -type f -mtime +"$KEEP_DAYS" -delete 2>/dev/null || true
