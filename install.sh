sudo cp ups-watcher.py /usr/local/bin/ups-watcher.py
sudo chmod 755 /usr/local/bin/ups-watcher.py

# copiar o unit
sudo tee /etc/systemd/system/ups-watcher.service > /dev/null <<'EOF'
[Unit]
Description=UPS watcher - desliga a máquina se faltar energia
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /usr/local/bin/ups-watcher.py
Restart=always
RestartSec=5
User=root

[Install]
WantedBy=multi-user.target
EOF

# recarregar systemd, habilitar e iniciar
sudo systemctl daemon-reload
sudo systemctl enable --now ups-watcher.service
sudo journalctl -u ups-watcher.service -f
