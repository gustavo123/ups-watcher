#!/usr/bin/env python3
"""
ups-watcher.py

Monitora a URL do nobreak e força shutdown se detectar ausência de energia.

Instalação:
  sudo cp ups-watcher.py /usr/local/bin/ups-watcher.py
  sudo chmod 755 /usr/local/bin/ups-watcher.py

Uso manual:
  sudo /usr/local/bin/ups-watcher.py         # executa (requer root para desligar)
  sudo /usr/local/bin/ups-watcher.py --dry-run

Assegure-se de executar via systemd para rodar em background (unit abaixo).
"""

#!/usr/bin/env python3

import argparse
import json
import logging
import os
import subprocess
import sys
import time
import urllib.request
import urllib.error
from enum import Enum

# -------------------------------------------------------
# Configuração
# -------------------------------------------------------

URL = "http://ups.ho.me:4470/mon/1.1/device/FFFFFFFF0A"

REQUEST_TIMEOUT = 5
POLL_INTERVAL = 3

BATTERY_EMERGENCY = 60        # %
BATTERY_HYSTERESIS = 2        # %

MAX_DISCHARGE_TIME = 60       # segundos (0 desabilita)
MAX_UNKNOWN_TIME = 300        # 5 minutos

LOG_FILE = "/var/log/ups-watcher.log"

# -------------------------------------------------------

logger = logging.getLogger("ups-watcher")
logger.setLevel(logging.INFO)

formatter = logging.Formatter(
    "%(asctime)s %(levelname)s: %(message)s"
)

try:
    fh = logging.FileHandler(LOG_FILE)
    fh.setFormatter(formatter)
    logger.addHandler(fh)
except Exception:
    pass

sh = logging.StreamHandler(sys.stdout)
sh.setFormatter(formatter)
logger.addHandler(sh)


class UPSState(Enum):
    UNKNOWN = "unknown"
    CHARGED = "charged"
    DISCHARGING = "discharging"
    EMERGENCY = "emergency"


# -------------------------------------------------------

def fetch_status(url):

    try:

        with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT) as resp:
            data = json.loads(resp.read().decode())

        device = data["device"]

        status = device["status"]
        vars = device["vars"]

        if not status.get("connected", 0):
            return None

        return {
            "battery": float(vars["cBattery"]),
            "opBattery": bool(status.get("opBattery", 0))
        }

    except Exception as e:

        logger.warning("Falha lendo UPS: %s", e)

        return None


# -------------------------------------------------------

def poweroff(dry_run=False):

    if dry_run:
        logger.warning("[DRY RUN] Shutdown seria executado.")
        return

    logger.warning("Executando shutdown.")

    try:
        subprocess.run(
            ["/bin/systemctl", "poweroff", "-i"],
            check=False
        )
    except FileNotFoundError:
        subprocess.run(
            ["/sbin/shutdown", "-h", "now"],
            check=False
        )


# -------------------------------------------------------

def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--url", default=URL)
    parser.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()

    if os.geteuid() != 0 and not args.dry_run:
        logger.warning("Não está executando como root.")

    logger.info("Aguardando primeira leitura válida...")

    state = UPSState.UNKNOWN
    discharge_since = None
    last_valid = None

    #
    # Bootstrap
    #

    while True:

        ups = fetch_status(args.url)

        if ups is not None:
            last_valid = time.monotonic()
            logger.info("Primeira leitura válida.")
            break

        time.sleep(POLL_INTERVAL)

    #
    # Loop principal
    #

    while True:

        now = time.monotonic()

        ups = fetch_status(args.url)

        #
        # Comunicação perdida
        #

        if ups is None:

            elapsed = now - last_valid

            logger.warning(
                "Sem comunicação com UPS há %.0fs",
                elapsed
            )

            if elapsed >= MAX_UNKNOWN_TIME:

                logger.error(
                    "Tempo máximo sem comunicação atingido."
                )

                poweroff(args.dry_run)
                return

            time.sleep(POLL_INTERVAL)
            continue

        last_valid = now

        battery = ups["battery"]
        on_battery = ups["opBattery"]

        #
        # Determina estado
        #

        if not on_battery:

            new_state = UPSState.CHARGED

        else:

            if state == UPSState.EMERGENCY:
                threshold = BATTERY_EMERGENCY + BATTERY_HYSTERESIS
            else:
                threshold = BATTERY_EMERGENCY

            if battery <= threshold:
                new_state = UPSState.EMERGENCY
            else:
                new_state = UPSState.DISCHARGING

        #
        # Mudança de estado
        #

        if new_state != state:

            logger.info(
                "Estado %s -> %s (bateria %.1f%%)",
                state.value,
                new_state.value,
                battery
            )

            if new_state == UPSState.DISCHARGING:
                discharge_since = now

            elif new_state == UPSState.CHARGED:
                discharge_since = None

            state = new_state

        #
        # Logs
        #

        #logger.info(
        #    "Estado=%s bateria=%.1f%%",
        #    state.value,
        #    battery
        #)

        #
        # Emergência
        #

        if state == UPSState.EMERGENCY:

            logger.warning(
                "Nível crítico de bateria atingido (%.1f%%).",
                battery
            )

            poweroff(args.dry_run)
            return

        #
        # Timeout funcionando na bateria
        #

        if (
            state == UPSState.DISCHARGING
            and discharge_since is not None
            and MAX_DISCHARGE_TIME > 0
        ):

            elapsed = now - discharge_since

            if elapsed >= MAX_DISCHARGE_TIME:

                logger.warning(
                    "Tempo máximo na bateria atingido."
                )

                poweroff(args.dry_run)
                return

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
