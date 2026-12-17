"""Copy the built data and models of the source projects into vendor/.

Use it when the projects are already built somewhere else on this machine:
    make artifacts CREDIT=/path/to/credit-risk-strategy FX=/path/to/usdmxn-risk COMPLAINTS=/path/to/complaint-classifier
Without paths it only reports what is missing and which project has to be built.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from risk_mcp.config import ROOT, load_config


def main() -> int:
    vendor = load_config()["vendor"]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in vendor:
        ap.add_argument(f"--{name}", type=Path, help=f"built checkout of {Path(vendor[name]['root']).name}")
    args = vars(ap.parse_args())
    missing = []
    for name, spec in vendor.items():
        for rel in spec["artifacts"]:
            dst = ROOT / spec["root"] / rel
            src = args[name] / rel if args[name] else None
            if src and src.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                print(f"copied   {name}: {rel} ({dst.stat().st_size / 1e6:.1f} MB)")
            elif dst.exists():
                print(f"present  {name}: {rel}")
            else:
                missing.append((spec["root"], rel))
                print(f"MISSING  {name}: {rel}")
    if missing:
        print("\nBuild the projects first (see each README), for example:")
        for r in dict.fromkeys(r for r, _ in missing):
            print(f"  make -C {r} all")
        return 1
    print("\nAll artifacts are in place.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
