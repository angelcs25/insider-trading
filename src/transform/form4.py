"""Turn one SEC Form 4 XML file into a list of trades (one dict per transaction)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

# What each transaction code means. P and S are the ones we care about,
# Because they are the insider choosing to spend or take cash at market prices.
CODES = {
    "P": "Open-market buy",
    "S": "Open-market sell",
    "M": "Option exercise",
    "A": "Grant / award",
    "F": "Tax withholding",
    "G": "Gift",
    "C": "Conversion",
    "D": "Sale back to issuer",
    "X": "Option exercise (in the money)",
    "J": "Other",
}

TRUE_VALUES = {"1", "true"}

# Column order for the CSV report. Keeping it here means every script agrees on it.
FIELDS = [
    "filing_date",
    "accession",
    "form",
    "ticker",
    "issuer_name",
    "insider",
    "insider_cik",
    "all_insiders",
    "role",
    "is_director",
    "is_officer",
    "is_ten_percent_owner",
    "table",
    "security",
    "date",
    "code",
    "code_label",
    "direction",
    "shares",
    "price",
    "value",
    "shares_owned_after",
    "ownership",
    "planned_10b5_1",
    "price_note",
]


def _text(node: ET.Element | None, path: str) -> str | None:
    """Follow `path` from `node` and return the text inside, or None if it isn't there."""
    if node is None:
        return None
    el = node.find(path)
    if el is None or el.text is None:
        return None
    text = el.text.strip()
    return text or None


def _number(text: str | None) -> float | None:
    """XML holds text. Turn "10000" into 10000.0, and anything unparseable into None."""
    if text is None:
        return None
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def _flag(node: ET.Element | None, path: str) -> bool:
    return (_text(node, path) or "").lower() in TRUE_VALUES


# Some issuers (e.g. PLTR) put "See Remarks" in the title box and the real title in the
# filing's <remarks>: "Officer title: Chief Executive Officer. This Form 4 has been ..."
_REMARKS_TITLE = re.compile(r"officer title:\s*([^.;\n]+)", re.IGNORECASE)


def _role(owner: ET.Element, remarks: str | None = None) -> str:
    """Describe what the insider is to the company, e.g. "CEO; Director"."""
    rel = owner.find("reportingOwnerRelationship")
    parts = []
    title = _text(rel, "officerTitle")
    if title and title.strip().lower() == "see remarks" and remarks:
        found = _REMARKS_TITLE.search(remarks)
        if found:
            title = found.group(1).strip()
    if title:
        parts.append(title)
    elif _flag(rel, "isOfficer"):
        parts.append("Officer")
    if _flag(rel, "isDirector"):
        parts.append("Director")
    if _flag(rel, "isTenPercentOwner"):
        parts.append("10% owner")
    if not parts and _flag(rel, "isOther"):
        parts.append(_text(rel, "otherText") or "Other")
    return "; ".join(parts)


def _footnotes(root: ET.Element) -> dict[str, str]:
    """Map footnote ids ("F1") to their text. Prices are sometimes only given here."""
    notes = {}
    for fn in root.iter("footnote"):
        fid = fn.get("id")
        if fid:
            notes[fid] = " ".join("".join(fn.itertext()).split())
    return notes


def parse_form4(xml_bytes: bytes, accession: str | None = None, filing_date: str | None = None) -> list[dict]:
    """Return one dict per transaction in the filing (both tables), using FIELDS as keys."""
    root = ET.fromstring(xml_bytes)
    footnotes = _footnotes(root)

    # A filing can list several reporting owners (e.g. a fund AND the person who runs it).
    # They report the SAME shares jointly, so we keep ONE row per transaction and list
    # everyone in `all_insiders`. Making one row per owner would double-count dollars.
    owners = root.findall("reportingOwner")
    names = [_text(o, "reportingOwnerId/rptOwnerName") or "?" for o in owners]
    first = owners[0] if owners else None

    base = {
        "filing_date": filing_date,
        "accession": accession,
        "form": _text(root, "documentType"),
        "ticker": (_text(root, "issuer/issuerTradingSymbol") or "").upper() or None,
        "issuer_name": _text(root, "issuer/issuerName"),
        "insider": names[0] if names else None,
        # Names get spelled differently across filings ("Jassy Andrew R" vs "JASSY ANDREW").
        # The CIK is the SEC's permanent id for the person, so the warehouse keys on it.
        "insider_cik": _text(first, "reportingOwnerId/rptOwnerCik"),
        "all_insiders": "; ".join(names),
        "role": _role(first, _text(root, "remarks")) if first is not None else "",
        # Titles are free text ("CEO Amazon Web Services", "See Remarks"), so keep the
        # yes/no boxes too. They are what the dashboard groups by.
        "is_director": _flag(first, "reportingOwnerRelationship/isDirector"),
        "is_officer": _flag(first, "reportingOwnerRelationship/isOfficer"),
        "is_ten_percent_owner": _flag(first, "reportingOwnerRelationship/isTenPercentOwner"),
        "planned_10b5_1": _flag(root, "aff10b5One"),
    }

    trades = []
    tables = (("non-derivative", "nonDerivativeTransaction"), ("derivative", "derivativeTransaction"))
    for table, tag in tables:
        for tx in root.iter(tag):
            code = _text(tx, "transactionCoding/transactionCode")
            shares = _number(_text(tx, "transactionAmounts/transactionShares/value"))
            price = _number(_text(tx, "transactionAmounts/transactionPricePerShare/value"))

            # When there's no price value, the filer usually explains why in a footnote
            # (e.g. "weighted average of prices from $249.10 to $251.00").
            price_note = None
            price_el = tx.find("transactionAmounts/transactionPricePerShare")
            if price_el is not None:
                ids = [f.get("id") for f in price_el.findall("footnoteId")]
                price_note = " | ".join(footnotes[i] for i in ids if i in footnotes) or None

            trades.append(
                {
                    **base,
                    "table": table,
                    "security": _text(tx, "securityTitle/value"),
                    "date": _text(tx, "transactionDate/value"),
                    "code": code,
                    "code_label": CODES.get(code or "", code),
                    # A = acquired (shares came in), D = disposed (shares went out)
                    "direction": _text(tx, "transactionAmounts/transactionAcquiredDisposedCode/value"),
                    "shares": shares,
                    "price": price,
                    "value": round(shares * price, 2) if shares and price else None,
                    "shares_owned_after": _number(
                        _text(tx, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")
                    ),
                    # D = owned directly, I = indirectly (through a trust, fund, spouse...)
                    "ownership": _text(tx, "ownershipNature/directOrIndirectOwnership/value"),
                    "price_note": price_note,
                }
            )
    return trades
