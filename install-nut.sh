#!/usr/bin/env bash
set -euo pipefail

sudo install -m 755 ups-watcher-nut.py /usr/local/bin/ups-watcher-nut.py

sudo tee /etc/systemd/system/ups-watcher-nut.service > /dev/null <<'EOF'
[Unit]
Description=UPS watcher NUT - desliga a máquina se faltar energia
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /usr/local/bin/ups-watcher-nut.py
Restart=always
RestartSec=5
User=root

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now ups-watcher-nut.service
sudo journalctl -u ups-watcher-nut.service -f
