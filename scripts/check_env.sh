#!/usr/bin/env bash
# Marketplace Rescue — environment check
# Run this on your Mac (Terminal), from the project root:
#   bash scripts/check_env.sh
# Read-only. Installs nothing. Prints no secrets.

set -uo pipefail

ok()   { printf "  \033[32m✓\033[0m %-22s %s\n" "$1" "$2"; }
bad()  { printf "  \033[31m✗\033[0m %-22s %s\n" "$1" "$2"; }
warn() { printf "  \033[33m!\033[0m %-22s %s\n" "$1" "$2"; }

check() { # name, command, install-hint
  local name="$1" cmd="$2" hint="$3"
  if command -v "$cmd" >/dev/null 2>&1; then
    ok "$name" "$("$cmd" --version 2>&1 | head -n1)"
  else
    bad "$name" "not found — $hint"
  fi
}

echo
echo "=== Runtimes ==="
check "Python 3"  python3  "install from python.org or 'brew install python'"
check "Node"      node     "install Node 18+ from nodejs.org"
check "npm"       npm      "ships with Node"
check "git"       git      "xcode-select --install"

echo
echo "=== Docker (needed for local FalkorDB / local Iggy) ==="
if command -v docker >/dev/null 2>&1; then
  if docker info >/dev/null 2>&1; then
    ok "Docker" "$(docker --version)  [daemon running]"
  else
    warn "Docker" "installed but daemon not running — open Docker Desktop"
  fi
else
  bad "Docker" "not found — install Docker Desktop, or use FalkorDB Cloud instead"
fi

echo
echo "=== Sponsor CLIs ==="
check "Guild CLI"     guild  "npm i @guildai/cli -g"
check "LaserData CLI" laser  "curl -fsSL https://cli.laserdata.cloud/install.sh | sh -s -- --with-cc-skills"

echo
echo "=== Sponsor auth status (no secrets printed) ==="
if command -v guild >/dev/null 2>&1; then
  guild auth status 2>&1 | sed 's/^/  guild: /' || true
else
  echo "  guild: CLI not installed"
fi

if command -v laser >/dev/null 2>&1; then
  laser tenant key context -o json >/dev/null 2>&1 \
    && ok "laser auth" "API key valid for active tenant" \
    || bad "laser auth" "not signed in — laser auth login --tenant-id <id>"
else
  echo "  laser: CLI not installed"
fi

echo
echo "=== Python packages ==="
for pkg in falkordb laser_sdk rocketride fastapi uvicorn; do
  if python3 -c "import $pkg" 2>/dev/null; then
    ok "$pkg" "importable"
  else
    warn "$pkg" "not installed (expected before setup)"
  fi
done

echo
echo "=== Local services ==="
nc -z localhost 6379 2>/dev/null && ok "FalkorDB :6379" "reachable" || warn "FalkorDB :6379" "not running"
nc -z localhost 3000 2>/dev/null && ok "FalkorDB UI :3000" "reachable" || warn "FalkorDB UI :3000" "not running"
nc -z localhost 8090 2>/dev/null && ok "Local Iggy :8090" "reachable" || warn "Local Iggy :8090" "not running"

echo
echo "=== Secrets hygiene ==="
[ -f .env ] && warn ".env" "present — confirm it is gitignored" || ok ".env" "absent (expected before setup)"
grep -q '^\.env$' .gitignore 2>/dev/null && ok ".gitignore" ".env is ignored" || bad ".gitignore" ".env NOT ignored"

echo
echo "Done. Anything marked ✗ needs action before the sponsor integrations can be validated."
echo
