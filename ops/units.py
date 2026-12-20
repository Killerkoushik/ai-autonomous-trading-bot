"""Render the user services for this installation. No credentials in units."""
from pathlib import Path
import shutil
import tomllib

root = Path(__file__).resolve().parents[1]
base = root/'ops'
cfg = tomllib.loads((root/'rules.toml').read_text())['schedule']
bin_dir = Path(shutil.which('codex')).parent
common = f"""[Service]
WorkingDirectory={root}
UMask=0077
NoNewPrivileges=yes
Environment="PATH={bin_dir}:/usr/local/bin:/usr/bin:/bin"
"""
(base/'spot-observer.service').write_text("""[Unit]
Description=Multi-pair Binance Spot research observer (no order capability)
StartLimitIntervalSec=0

"""+common+"""Type=simple
ExecStart=/usr/bin/python3 -u coordinator.py watch
Restart=always
RestartSec=15s

[Install]
WantedBy=default.target
""")
(base/'spot-review.service').write_text("""[Unit]
Description=Read-only Spot Observer night review

"""+common+"""Type=oneshot
ExecStart=/usr/bin/python3 night.py
TimeoutStartSec=18min
""")
(base/'spot-review.timer').write_text(f"""[Unit]
Description=Spot Observer local night review

[Timer]
OnCalendar=*-*-* {cfg['review_time']}:00 {cfg['timezone']}
AccuracySec=1s
Persistent=true

[Install]
WantedBy=timers.target
""")
(base/'spot-observer.desktop').write_text(f"""[Desktop Entry]
Type=Application
Name=Spot Observer
Comment=Check the research report and configure private connections
Exec=/usr/bin/python3 "{root}/desktop.py"
Icon=utilities-system-monitor
Terminal=false
Categories=Office;Finance;
""")
