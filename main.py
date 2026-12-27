"""Sandbox entrypoint: copy PREDICTED.json to /output/PREDICTED.json.

Runs offline in the make.fun grading sandbox (Python 3.13, stdlib only).
The live trading bot is bot.py and runs on the entrant's own machine.
"""
import os
import shutil
import sys


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(here, "PREDICTED.json")
    if not os.path.exists(src):
        src = "/bot/PREDICTED.json"
    out_dir = "/output" if os.path.isdir("/output") else os.path.join(here, "output")
    os.makedirs(out_dir, exist_ok=True)
    shutil.copyfile(src, os.path.join(out_dir, "PREDICTED.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
