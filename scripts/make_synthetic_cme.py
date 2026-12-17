"""Generate the fictional Capital Market Exposure (CME) summary workbook used as a prototype input.

Command-line wrapper around `saakshya.synthetic_cme` (run with the backend environment, e.g.
`cd backend; python -m uv run python ../scripts/make_synthetic_cme.py --out ...`).
"""

import argparse
from pathlib import Path

from saakshya.synthetic_cme import DEFAULT_ISSUER_LABEL, build, save_deterministic


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--issuer-label",
        default=DEFAULT_ISSUER_LABEL,
        help="short issuer name for the 'Single issuer (<label>)' Limits row",
    )
    args = parser.parse_args()
    label = args.issuer_label.strip()
    if not label or not all(c.isalnum() or c in " .&-" for c in label):
        parser.error("--issuer-label must be a short name (letters, digits, space . & -)")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    save_deterministic(build(label), args.out)


if __name__ == "__main__":
    main()
