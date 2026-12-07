#!/usr/bin/env bash
# Build, and put UEFI Settings in this person's menu. No administrator needed.
set -e
cd "$(dirname "$0")"
app="$HOME/.local/share/uefi-settings/app"
mkdir -p "$(dirname "$app")" "$HOME/.local/share/applications"
nix-build -o "$app"
sed "s|^Exec=.*|Exec=$app/bin/uefi-settings|" uefi-settings.desktop > "$HOME/.local/share/applications/uefi-settings.desktop"
echo "Installed. Look for UEFI Settings in the menu."
