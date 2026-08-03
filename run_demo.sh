#!/usr/bin/env bash
# Marketplace Rescue — one-command demo launcher.
#
#   ./run_demo.sh              start backend, seed memory, publish live events
#   ./run_demo.sh --no-seed    skip seeding (memory already loaded)
#   ./run_demo.sh --check      verify all four sponsors, then stop
#
# Assumes FalkorDB (Docker) and Laser Stack are already running.

set -uo pipefail
cd "$(dirname "$0")"

GREEN=$'\033[32m'; RED=$'\033[31m'; YEL=$'\033[33m'; DIM=$'\033[2m'; OFF=$'\033[0m'
say()  { printf "%s==>%s %s\n" "$GREEN" "$OFF" "$1"; }
warn() { printf "%s!  %s%s\n" "$YEL" "$1" "$OFF"; }
die()  { printf "%sx  %s%s\n" "$RED" "$1" "$OFF"; exit 1; }

SEED=1; CHECK_ONLY=0
for a in "$@"; do
  case "$a" in
    --no-seed) SEED=0 ;;
    --check)   CHECK_ONLY=1 ;;
    *) die "unknown flag: $a" ;;
  esac
done

# --- python -------------------------------------------------------------
[ -d .venv ] && source .venv/bin/activate
PYV=$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')
case "$PYV" in
  3.1[1-9]|3.[2-9]*) ;;
  *) die "Python $PYV — rocketride needs 3.11+. See HANDOFF.md gotcha #1." ;;
esac
say "Python $PYV"

[ -f .env ] || die ".env missing. cp .env.example .env and fill in the two blanks."

# --- sponsor checks -----------------------------------------------------
say "Verifying sponsor integrations"
FAILED=0
for t in falkordb laserdata rocketride guild; do
  printf "  %-12s " "$t"
  if out=$(python3 "scripts/test_${t}.py" 2>&1); then
    printf "%sOK%s\n" "$GREEN" "$OFF"
  else
    printf "%sFAILED%s\n" "$RED" "$OFF"
    printf "%s%s%s\n" "$DIM" "$(echo "$out" | tail -6 | sed 's/^/      /')" "$OFF"
    FAILED=1
  fi
done
[ "$FAILED" -eq 1 ] && die "Fix the failing integration before demoing. Nothing is faked here."
say "All four sponsors verified"
[ "$CHECK_ONLY" -eq 1 ] && exit 0

# --- seed memory --------------------------------------------------------
if [ "$SEED" -eq 1 ]; then
  say "Seeding historical memory into FalkorDB"
  python3 backend/data/seed_falkordb.py --reset >/dev/null \
    || die "seeding failed — run it directly to see why"
  say "Memory seeded (25 historical campaigns)"
fi

# --- backend ------------------------------------------------------------
# Clear anything still holding the port. A stale backend binds 8000, the new
# one fails silently, and you end up demoing yesterday's code without knowing.
if OLD=$(lsof -ti :8000 2>/dev/null); then
  warn "Port 8000 held by PID(s) $OLD — stopping them"
  echo "$OLD" | xargs kill -9 2>/dev/null
  sleep 1
fi

say "Starting backend on http://127.0.0.1:8000"
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --log-level warning &
BACKEND_PID=$!
cleanup() { kill "$BACKEND_PID" 2>/dev/null; }
trap cleanup EXIT INT TERM

for _ in $(seq 1 30); do
  curl -sf http://127.0.0.1:8000/api/health >/dev/null 2>&1 && break
  sleep 0.5
done
curl -sf http://127.0.0.1:8000/api/health >/dev/null 2>&1 \
  || die "backend did not come up"
say "Backend healthy"

# --- live events --------------------------------------------------------
say "Publishing live events into LaserData"
python3 backend/data/simulator.py || warn "producer exited non-zero"

echo
printf "%s──────────────────────────────────────────────────────%s\n" "$GREEN" "$OFF"
printf "  App          %shttp://127.0.0.1:8000%s\n" "$GREEN" "$OFF"
printf "  Graph browser %shttp://localhost:3001%s  ${DIM}(open this too)${OFF}\n" "$GREEN" "$OFF"
printf "%s──────────────────────────────────────────────────────%s\n" "$GREEN" "$OFF"
echo
echo "  Demo: Analyze opportunity  ->  Activate rescue"
echo "  Ctrl-C to stop."
echo
wait "$BACKEND_PID"
