"""Compare a UI run to reviewed PNGs without modifying either directory.

Run python -m verification.ui.compare REFERENCE_DIRECTORY RUN_DIRECTORY.
Only top-level reference PNGs are expected. Use a matching fixture and GPU.
The default flags a change if over 0.1% of pixels differ by more than 12/255
in any RGB channel. Supply --fraction 0 --delta 0 for exact comparisons.
"""

import argparse
from pathlib import Path

from PIL import Image, ImageChops


def difference(expected, actual, delta):
    if expected.size != actual.size:
        raise ValueError(f"expected {expected.size}, got {actual.size}")
    diff = ImageChops.difference(expected.convert("RGB"), actual.convert("RGB"))
    r, g, b = diff.split()
    mask = ImageChops.lighter(ImageChops.lighter(r, g), b).point(
        lambda value: 255 if value > delta else 0
    )
    return mask.histogram()[255] / (mask.width * mask.height), mask.getbbox()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("--delta", type=int, default=12)
    parser.add_argument("--fraction", type=float, default=0.001)
    args = parser.parse_args()
    if not 0 <= args.delta < 255 or not 0 <= args.fraction < 1:
        parser.error("Expected delta in [0,255) and fraction in [0,1)")
    references = sorted(args.reference.glob("*.png"))
    if not references or args.reference.resolve() == args.run.resolve():
        parser.error("Choose a nonempty reference directory separate from the run")
    failures = 0
    for ref in references:
        try:
            with Image.open(ref) as expected, Image.open(args.run / ref.name) as actual:
                fraction, box = difference(expected, actual, args.delta)
            if fraction > args.fraction:
                print("FAIL", ref.name, f"{fraction:.3%} pixels changed in {box}")
                failures += 1
        except (ValueError, OSError) as error:
            print("FAIL", ref.name, error)
            failures += 1
    print(len(references), "references,", failures, "failed")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
