#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 ops/units.py
systemd-analyze --user verify ops/spot-observer.service ops/spot-review.service ops/spot-review.timer
desktop-file-validate ops/spot-observer.desktop
python3 -m unittest discover -s tests -q
install -d "$HOME/.config/systemd/user" "$HOME/.local/share/applications"
for unit in spot-observer.service spot-review.service spot-review.timer; do
    install -m 0644 "ops/$unit" "$HOME/.config/systemd/user/$unit"
done
install -m 0644 ops/spot-observer.desktop "$HOME/.local/share/applications/spot-observer.desktop"
systemctl --user daemon-reload
systemctl --user enable --now spot-observer.service spot-review.timer
systemctl --user is-active spot-observer.service spot-review.timer
systemctl --user list-timers spot-review.timer
