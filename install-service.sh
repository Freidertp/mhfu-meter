#!/bin/sh
# Usage: ./install-service.sh [uninstall]
set -e
dir="$(cd "$(dirname "$0")" && pwd)"
unit=mhfu-meter.service
dest="$HOME/.config/systemd/user"
if [ "$1" = uninstall ]; then
    systemctl --user disable --now "$unit" 2>/dev/null || true
    rm -f "$dest/$unit"
    systemctl --user daemon-reload
    echo "uninstalled $unit"
    exit 0
fi
mkdir -p "$dest"
sed "s|%h/mhfu-meter|$dir|g" "$dir/systemd/$unit" > "$dest/$unit"
systemctl --user daemon-reload
systemctl --user enable --now "$unit"
systemctl --user --no-pager status "$unit" | head -n 8
