#!/usr/bin/env python3
"""
ups-watcher.py

Monitora a URL do nobreak e força shutdown se detectar ausência de energia
segundo o critério: cBattery < 85 e vInput < 100.

Instalação:
  sudo cp ups-watcher.py /usr/local/bin/ups-watcher.py
  sudo chmod 755 /usr/local/bin/ups-watcher.py

Uso manual:
  sudo /usr/local/bin/ups-watcher.py         # executa (requer root para desligar)
  sudo /usr/local/bin/ups-watcher.py --dry-run

Assegure-se de executar via systemd para rodar em background (unit abaixo).
"""

import os
import sys
import time
import json
import logging
import urllib.request
import urllib.error
import subprocess
import argparse

# ------------ CONFIGURAÇÃO ------------
URL = "http://ups.ho.me:4470/mon/1.1/device/FFFFFFFF0A"
REQUEST_TIMEOUT = 5          # segundos para a requisição HTTP
POLL_INTERVAL = 3            # intervalo entre polls em segundos
CONSECUTIVE_REQUIRED = 3     # leituras consecutivas para acionar
MAX_TIME_TO_SHUTDOWN = 30    # tempo máximo (segundos)
LOG_FILE = "/var/log/ups-watcher.log"
# -------------------------------------

# logging
logger = logging.getLogger("ups-watcher")
logger.setLevel(logging.INFO)
formatter = logging.Formatter("%(asctime)s %(levelname)s: %(message)s")
try:
    fh = logging.FileHandler(LOG_FILE)
    fh.setFormatter(formatter)
    logger.addHandler(fh)
except Exception:
    pass
ch = logging.StreamHandler(sys.stdout)
ch.setFormatter(formatter)
logger.addHandler(ch)


def fetch_power_status(url):
    """Retorna True se energia presente, False se critério de falta detectado, None em erro."""
    try:
        with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT) as resp:
            raw = resp.read()
            data = json.loads(raw.decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as e:
        logger.warning("Erro HTTP ao acessar %s: %s", url, e)
        return None
    except json.JSONDecodeError as e:
        logger.error("JSON inválido recebido: %s", e)
        return None

    try:
        vars_ = data.get("device", {}).get("vars", {})
        cBattery = float(vars_.get("cBattery", -1))
        vInput = float(vars_.get("vInput", -1))
        logger.debug("Leitura: cBattery=%.2f vInput=%.2f", cBattery, vInput)

        # critério: falta se cBattery<85 e vInput<100
        if cBattery < 85 and vInput < 100:
            return False
        return True
    except Exception as e:
        logger.error("Erro interpretando JSON: %s", e)
        return None


def poweroff(dry_run=False):
    if dry_run:
        logger.info("[DRY-RUN] Iría executar desligamento agora.")
        return
    logger.info("Desligando o sistema agora.")
    try:
        subprocess.run(["/bin/systemctl", "poweroff", "-i"], check=False)
    except FileNotFoundError:
        subprocess.run(["/sbin/shutdown", "-h", "now"], check=False)


def main():
    parser = argparse.ArgumentParser(description="Monitora nobreak e desliga se faltar energia.")
    parser.add_argument("--dry-run", action="store_true", help="Não desliga de verdade (teste).")
    parser.add_argument("--url", default=URL, help="URL do nobreak.")
    parser.add_argument("--poll", type=float, default=POLL_INTERVAL, help="Intervalo entre polls.")
    parser.add_argument("--consecutive", type=int, default=CONSECUTIVE_REQUIRED,
                        help="Leituras consecutivas para acionar.")
    args = parser.parse_args()

    url = args.url
    dry_run = args.dry_run
    poll_interval = args.poll
    consecutive_required = args.consecutive

    logger.info("ups-watcher iniciado. url=%s poll=%s consecutive=%d dry_run=%s",
                url, poll_interval, consecutive_required, dry_run)

    if os.geteuid() != 0 and not dry_run:
        logger.warning("Não está rodando como root — desligamento pode falhar.")

    consecutive_fail = 0
    t0 = time.time()
    while True:
        status = fetch_power_status(url)
        now = time.time()

        if status is True:
            if consecutive_fail:
                logger.info("Energia normalizada. Resetando contador.")
            consecutive_fail = 0
        elif status is False:
            consecutive_fail += 1
            logger.info("Critério de falta detectado (cont=%d).", consecutive_fail)
            if consecutive_fail >= consecutive_required:
                logger.info("Atingido %d leituras consecutivas sem energia.", consecutive_fail)
                poweroff(dry_run=dry_run)
                break
            if (now - t0) >= MAX_TIME_TO_SHUTDOWN:
                logger.info("Tempo máximo %ds atingido. Forçando desligamento.", MAX_TIME_TO_SHUTDOWN)
                poweroff(dry_run=dry_run)
                break
        else:
            logger.warning("Estado indeterminado (erro na leitura).")

        time.sleep(poll_interval)


if __name__ == "__main__":
    main()

