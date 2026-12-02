from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "transform"))

from form4 import parse_form4


def main(paths: list[str]) -> None:
    if not paths:
        sys.exit(__doc__)
    for path in paths:
        p = Path(path)
        for t in parse_form4(p.read_bytes(), accession=p.stem):
            arrow = {"A": "+", "D": "-"}.get(t["direction"] or "", " ")
            price = f"${t['price']:>9,.2f}" if t["price"] is not None else "   no price"
            value = f"${t['value']:>14,.0f}" if t["value"] is not None else ""
            print(
                f"{t['date']}  {t['ticker'] or '?':<6} {(t['insider'] or '?')[:28]:<28} "
                f"{t['code_label'][:22]:<22} {arrow}{t['shares'] or 0:>12,.0f} sh @ {price}  {value}"
            )


if __name__ == "__main__":
    main(sys.argv[1:])
