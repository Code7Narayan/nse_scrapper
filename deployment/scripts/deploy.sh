#!/usr/bin/env bash
# ============================================================
# NSE News Automation v2 — Overall VPS Deploy / Update Script
# Usage: bash deployment/scripts/deploy.sh
# ============================================================

set -euo pipefail

APP_DIR="/var/www/nse-news-automation"
VENV_DIR="$APP_DIR/venv"
BACKEND_DIR="$APP_DIR/backend"
BRANCH="${DEPLOY_BRANCH:-main}"

echo "▶ Deploying NSE News Automation from branch '$BRANCH'..."
cd "$APP_DIR"

echo "▶ Pulling latest code from GitHub..."
git fetch --all --prune
git reset --hard "origin/$BRANCH"

echo "▶ Ensuring required directories exist..."
mkdir -p "$BACKEND_DIR/app/storage/pdfs" "$BACKEND_DIR/app/logs" /var/log/nse-automation

echo "▶ Installing / updating Python dependencies..."
if [ ! -d "$VENV_DIR" ]; then
    python3.11 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install -r "$BACKEND_DIR/requirements.txt"

if [ ! -f "$BACKEND_DIR/.env" ]; then
    if [ -f "$BACKEND_DIR/.env.example" ]; then
        cp "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env"
        echo "⚠  Created $BACKEND_DIR/.env from .env.example — update it with your credentials!"
    else
        echo "❌ Missing $BACKEND_DIR/.env! Please create it before starting the app."
        exit 1
    fi
fi

echo "▶ Running database initialization & migrations..."
cd "$BACKEND_DIR"
"$VENV_DIR/bin/python" run.py --init-db
"$VENV_DIR/bin/python" run.py --migrate

echo "▶ Fixing file permissions..."
chown -R www-data:www-data "$APP_DIR" /var/log/nse-automation

echo "▶ Restarting Supervisor service..."
supervisorctl reread
supervisorctl update
supervisorctl restart nse-automation

echo "▶ Reloading Nginx..."
nginx -t && systemctl reload nginx

echo "✅ Deployment complete! Service status:"
supervisorctl status nse-automation
