#!/usr/bin/env python3
"""Package-to-package variant of laboratory work 2.

PACKAGE_1 is read as a package in FORMAT_FROM; PACKAGE_2 is created as a new
ZIP package in FORMAT_TO.  The converter reuses the format readers/writers
from the preserved implementation in ../lab_2-solution.
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
import zipfile
from pathlib import Path


# The built EXE embeds the implementation.  The source-script variant loads
# the sibling implementation kept for the other interpretation of the task.
if getattr(sys, "frozen", False):
    IMPLEMENTATION = Path(sys._MEIPASS) / "main.py"
else:
    IMPLEMENTATION = Path(__file__).resolve().parent.parent / "lab_2-solution" / "main.py"
spec = importlib.util.spec_from_file_location("package_formats", IMPLEMENTATION)
assert spec is not None and spec.loader is not None
formats = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = formats
spec.loader.exec_module(formats)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convert one contest package ZIP into another")
    parser.add_argument("format_from", type=str.upper, choices=sorted(formats.FORMATS))
    parser.add_argument("format_to", type=str.upper, choices=sorted(formats.FORMATS))
    parser.add_argument("package_from", type=Path)
    parser.add_argument("package_to", type=Path)
    args = parser.parse_args(argv)
    if args.format_from == args.format_to:
        parser.error("source and destination formats must differ")
    source: formats.Package | None = None
    try:
        source = formats.Package(args.package_from)
        problem = formats.PARSERS[args.format_from](source)
        args.package_to.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(args.package_to, "w", zipfile.ZIP_DEFLATED) as result:
            formats.WRITERS[args.format_to](problem, result)
        print(f"Converted {args.format_from} -> {args.format_to}: {len(problem.tests)} tests -> {args.package_to}")
        return 0
    except (formats.ConvertError, ValueError, zipfile.BadZipFile) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    finally:
        if source is not None:
            source.close()


if __name__ == "__main__":
    raise SystemExit(main())
