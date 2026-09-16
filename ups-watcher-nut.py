#!/usr/bin/env python3
"""
ups-watcher-nut.py

Monitora um nobreak exposto pelo NUT e força shutdown se detectar ausência
de energia. Por padrão consulta:

    upsc easypro@ups.ho.me

Instalação:
  sudo cp ups-watcher-nut.py /usr/local/bin/ups-watcher-nut.py
  sudo chmod 755 /usr/local/bin/ups-watcher-nut.py

Uso manual:
  sudo /usr/local/bin/ups-watcher-nut.py
  sudo /usr/local/bin/ups-watcher-nut.py --dry-run
"""

import argparse
import logging
import os
import subprocess
import sys
import time
from enum import Enum

# -------------------------------------------------------
# Configuração
# -------------------------------------------------------

UPS = "easypro@ups.ho.me"
UPSC_COMMAND = "/usr/bin/upsc"

REQUEST_TIMEOUT = 5
POLL_INTERVAL = 3

BATTERY_EMERGENCY = 60        # %
BATTERY_HYSTERESIS = 2        # %

MAX_DISCHARGE_TIME = 60       # segundos (0 desabilita)
MAX_UNKNOWN_TIME = 300        # 5 minutos

LOG_FILE = "/var/log/ups-watcher-nut.log"

# -------------------------------------------------------

logger = logging.getLogger("ups-watcher-nut")
logger.setLevel(logging.INFO)

formatter = logging.Formatter("%(asctime)s %(levelname)s: %(message)s")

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


def fetch_status(ups):
    """Obtém battery.charge e ups.status por meio do cliente NUT upsc."""
    try:
        result = subprocess.run(
            [UPSC_COMMAND, ups],
            check=True,
            capture_output=True,
            text=True,
            timeout=REQUEST_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Falha lendo UPS via NUT: %s", exc)
        return None

    values = {}
    for line in result.stdout.splitlines():
        key, separator, value = line.partition(":")
        if separator:
            values[key.strip()] = value.strip()

    try:
        battery = float(values["battery.charge"])
        status = values["ups.status"].split()
    except (KeyError, ValueError) as exc:
        logger.warning("Resposta NUT inválida: %s", exc)
        return None

    return {
        "battery": battery,
        # No NUT, OB (On Battery) significa que a rede elétrica está ausente.
        "opBattery": "OB" in status,
    }


def poweroff(dry_run=False):
    if dry_run:
        logger.warning("[DRY RUN] Shutdown seria executado.")
        return

    logger.warning("Executando shutdown.")

    try:
        subprocess.run(["/bin/systemctl", "poweroff", "-i"], check=False)
    except FileNotFoundError:
        subprocess.run(["/sbin/shutdown", "-h", "now"], check=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--ups",
        default=UPS,
        help="identificador NUT no formato nome@host (padrão: %(default)s)",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if os.geteuid() != 0 and not args.dry_run:
        logger.warning("Não está executando como root.")

    logger.info("Aguardando primeira leitura válida de %s...", args.ups)

    state = UPSState.UNKNOWN
    discharge_since = None
    last_valid = None

    while True:
        ups = fetch_status(args.ups)
        if ups is not None:
            last_valid = time.monotonic()
            logger.info("Primeira leitura válida.")
            break
        time.sleep(POLL_INTERVAL)

    while True:
        now = time.monotonic()
        ups = fetch_status(args.ups)

        if ups is None:
            elapsed = now - last_valid
            logger.warning("Sem comunicação com UPS há %.0fs", elapsed)
            if elapsed >= MAX_UNKNOWN_TIME:
                logger.error("Tempo máximo sem comunicação atingido.")
                poweroff(args.dry_run)
                return
            time.sleep(POLL_INTERVAL)
            continue

        last_valid = now
        battery = ups["battery"]
        on_battery = ups["opBattery"]

        if not on_battery:
            new_state = UPSState.CHARGED
        else:
            threshold = (
                BATTERY_EMERGENCY + BATTERY_HYSTERESIS
                if state == UPSState.EMERGENCY
                else BATTERY_EMERGENCY
            )
            new_state = (
                UPSState.EMERGENCY if battery <= threshold else UPSState.DISCHARGING
            )

        if new_state != state:
            logger.info(
                "Estado %s -> %s (bateria %.1f%%)",
                state.value,
                new_state.value,
                battery,
            )
            if new_state == UPSState.DISCHARGING:
                discharge_since = now
            elif new_state == UPSState.CHARGED:
                discharge_since = None
            state = new_state

        if state == UPSState.EMERGENCY:
            logger.warning("Nível crítico de bateria atingido (%.1f%%).", battery)
            poweroff(args.dry_run)
            return

        if (
            state == UPSState.DISCHARGING
            and discharge_since is not None
            and MAX_DISCHARGE_TIME > 0
            and now - discharge_since >= MAX_DISCHARGE_TIME
        ):
            logger.warning("Tempo máximo na bateria atingido.")
            poweroff(args.dry_run)
            return

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
