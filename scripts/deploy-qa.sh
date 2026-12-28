#!/usr/bin/env bash
# Publica la API de calidad desde la rama qa.
# GitHub Actions no tiene minutos: este script hace el mismo trabajo
# que .github/workflows/deploy-qa.yml, y se niega a tocar otra rama
# o el stack de producción.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOST="${AERO_QA_HOST:-104.251.211.39}"
USER_NAME="${AERO_QA_USER:-root}"
KEY="${AERO_QA_KEY:-$HOME/.ssh/aereo_qa_web}"
APP=/root/axiom_aeronave_backend
REPO=https://github.com/735dev/axiom_aeronave_backend.git

cd "$ROOT"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "Uso: scripts/deploy-qa.sh"
  echo "Solo despliega origin/qa en $USER_NAME@$HOST ($APP). No acepta otra rama."
  echo "SKIP_CHECKS=1 omite pytest tests/unit."
  exit 0
fi
if [[ $# -gt 0 ]]; then
  echo "Este script no acepta una rama. El único destino es qa." >&2
  exit 1
fi

branch="$(git rev-parse --abbrev-ref HEAD)"
if [[ "$branch" != "qa" ]]; then
  echo "Rechazado: el despliegue solo corre en la rama qa (ahora: $branch)." >&2
  exit 1
fi
if [[ -n "$(git status --porcelain)" ]]; then
  echo "Rechazado: hay cambios sin commit. Primero se suben a origin/qa." >&2
  exit 1
fi
git fetch origin qa
local_sha="$(git rev-parse HEAD)"
remote_sha="$(git rev-parse origin/qa)"
if [[ "$local_sha" != "$remote_sha" ]]; then
  echo "Rechazado: qa local ($local_sha) no es origin/qa ($remote_sha)." >&2
  exit 1
fi
if [[ ! -f "$KEY" ]]; then
  echo "No está la llave de calidad: $KEY" >&2
  exit 1
fi

if [[ "${SKIP_CHECKS:-}" != "1" ]]; then
  if [[ -x "$ROOT/.venv/bin/python" ]]; then
    PY="$ROOT/.venv/bin/python"
  else
    PY=python3
  fi
  echo "Pruebas unitarias de la API…"
  (cd "$ROOT" && "$PY" -m pytest tests/unit -q)
fi

echo "Publicando API ${remote_sha:0:7} en calidad…"
ssh -i "$KEY" -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes \
  "$USER_NAME@$HOST" bash -s << EOF
set -euo pipefail
APP=$APP
REPO=$REPO
EXPECTED=$remote_sha
if [[ ! -d "\$APP/.git" ]]; then
  git clone --branch qa "\$REPO" "\$APP"
fi
cd "\$APP"
git remote set-url origin "\$REPO"
git fetch origin qa
git checkout qa
git pull --ff-only origin qa
got="\$(git rev-parse HEAD)"
if [[ "\$got" != "\$EXPECTED" ]]; then
  echo "El servidor quedó en \$got y se esperaba \$EXPECTED" >&2
  exit 1
fi
test -f .env
make qa
for _ in 1 2 3 4 5 6 7 8 9 10 11 12; do
  if curl -fsS --max-time 5 http://127.0.0.1:8022/health >/dev/null; then
    echo "API qa lista en \$(git rev-parse --short HEAD)"
    if docker exec aero-api-qa python -m app.scripts.check_config </dev/null; then
      exit 0
    fi
    echo "La API quedó publicada, pero a la base le falta configuración (ver arriba)." >&2
    exit 1
  fi
  sleep 10
done
echo "aero-api-qa no respondió en :8022/health" >&2
exit 1
EOF
