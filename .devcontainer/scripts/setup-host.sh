#!/usr/bin/env bash
set -e

ENV_VAR="BUILDX_BAKE_ENTITLEMENTS_FS=0"
EXPORT_CMD="export BUILDX_BAKE_ENTITLEMENTS_FS=0"
TARGET_FILES=("$HOME/.bashrc" "$HOME/.profile")

if [ ! -f "$HOME/.bashrc" ] && [ ! -f "$HOME/.profile" ]; then
    touch "$HOME/.bashrc" 2>/dev/null || true
fi

if [ -f "$HOME/.zshrc" ]; then
    TARGET_FILES+=("$HOME/.zshrc")
fi

UPDATED=false

for file in "${TARGET_FILES[@]}"; do
    if [ -f "$file" ]; then
        if ! grep -q "$ENV_VAR" "$file" 2>/dev/null; then
            echo "" >> "$file"
            echo "# Workaround for Docker Buildx Bake filesystem entitlement check in Dev Containers (Issue #11896)" >> "$file"
            echo "$EXPORT_CMD" >> "$file"
            echo "[setup-host] Added $EXPORT_CMD to $file"
            UPDATED=true
        fi
    fi
done

if [ "$UPDATED" = true ]; then
    echo "[setup-host] Host environment configured. If Dev Container build fails on the first run, restart VS Code to reload your shell environment."
fi
