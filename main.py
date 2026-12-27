"""Sandbox entrypoint: copy the bind receipt to /output, nothing else.

The live bot is python/main.py and runs outside the sandbox. This file
uses no network and reads no secrets.
"""

import json
import os
from pathlib import Path
import shutil
import sys


def main():
    src_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    try:
        doc = json.loads((src_dir / "PREDICTED.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"PREDICTED.json unreadable: {exc}", file=sys.stderr)
        return 1
    receipt = doc.get("receipt") if isinstance(doc, dict) else None
    if not doc.get("handle") or not (receipt or {}).get("signature"):
        print("PREDICTED.json has no signed receipt yet", file=sys.stderr)
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src_dir / "PREDICTED.json", out_dir / "PREDICTED.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
