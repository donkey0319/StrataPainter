"""Run from the repository root with python -m verification.ui."""

import argparse
import os
from pathlib import Path
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--suite", choices=("all", "workspace", "catalog", "conditional"), default="all"
    )
    parser.add_argument(
        "--matrix", action="store_true", help="Exercise additional sizes and scales"
    )
    parser.add_argument("--stress", type=int, default=0, metavar="STEPS")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    base = Path(__file__).resolve().parents[2] / ".artifacts"
    base.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="ui-", dir=base))
    print("UI evidence", out, flush=True)
    # Isolate preferences and shelves before importing Strata.
    for key in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "CODEX_HOME",
        "CLAUDE_CONFIG_DIR",
    ):
        os.environ[key] = str(out)
    for key in ("STRATA_RESOURCE_CACHE", "STRATA_LIBRARY", "STRATA_SUBSTANCE_CACHE"):
        os.environ[key] = str(out / key)
    from .driver import Driver
    from .cases import run

    driver = Driver(out)
    try:
        if args.suite in ("all", "conditional"):
            from .conditional import conditional

            conditional(driver)
            driver.app._close_project()
            driver.frames(5)
        if args.suite in ("all", "catalog"):
            from .catalog import catalog

            catalog(driver)
            if args.suite == "all":
                driver.app._close_project()
                driver.app.new_unit = 0
                driver.frames(5)
        if args.suite in ("all", "workspace"):
            run(driver, args)
        if args.suite == "all":
            driver.check_coverage()
    finally:
        driver.finish()
    return int(bool(driver.failures))


if __name__ == "__main__":
    raise SystemExit(main())
