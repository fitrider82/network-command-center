#!/bin/sh
# Install the systemd units for this checkout, then (re)start the services.
# Usage: sudo sh deploy/install.sh [service-user]
set -eu

APP_DIR=$(cd "$(dirname "$0")/.." && pwd)
APP_USER=${1:-$(stat -c %U "$APP_DIR")}
UNIT_DIR=/etc/systemd/system

SERVICES="command-center.service command-center-api.service
command-center-device-monitor.service"
TRIGGERS="command-center-manual-scan.path command-center-scan.timer
command-center-incidents.timer command-center-storage.timer"

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo." >&2
    exit 1
fi

for template in "$APP_DIR"/deploy/systemd/*; do
    unit="$UNIT_DIR/$(basename "$template")"
    sed -e "s|@APP_DIR@|$APP_DIR|g" -e "s|@APP_USER@|$APP_USER|g" \
        "$template" > "$unit"
    chmod 0644 "$unit"
done

systemctl daemon-reload

# Device checks used to be a timed one-shot; the monitor now runs continuously.
systemctl disable --now command-center-device-monitor.timer 2>/dev/null || true

systemctl reset-failed 'command-center*' 2>/dev/null || true
# shellcheck disable=SC2086
systemctl enable $SERVICES $TRIGGERS
# shellcheck disable=SC2086
systemctl restart $SERVICES $TRIGGERS
