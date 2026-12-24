"""Apply a Polaris extract to the local policy mirror.

Usage:
    uv run python -m scripts.mirror_import fixtures/polaris/extract_0043.psv

The importer enforces the inherited rules: contiguous sequences, whole-file
rejection for stale/gapped/truncated extracts, idempotent re-apply of an
already-recorded file, and row-level quarantine. Inspect outcomes on the
System evidence page or in `mirror_extracts` / `mirror_import_rejects`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.config import Settings
from app.db import initialize
from app.legacy.polaris import import_extract


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("extract", type=Path, help="Path to a Polaris .psv extract file")
    args = parser.parse_args()

    settings = Settings.from_env()
    initialize(settings.database_path)  # adds any table that is new since the file was made
    result = import_extract(settings.database_path, args.extract)

    print(f"extract   : {result.extract_file} (sequence {result.sequence})")
    print(f"outcome   : {result.status}")
    print(f"detail    : {result.reason}")
    if result.status == "applied":
        print(f"rows      : {result.applied_count} applied, {len(result.rejects)} quarantined")
        for line_number, _, reason in result.rejects:
            print(f"quarantine: line {line_number}: {reason}")
        print("evidence  : System evidence page, mirror_extracts, mirror_import_rejects")
    if result.status == "rejected":
        sys.exit(2)


if __name__ == "__main__":
    main()
