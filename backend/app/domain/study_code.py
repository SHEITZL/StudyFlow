"""Systemvergabe der Studien-ID: <Vorlagenkürzel>-<Testkürzel>-<laufende Nummer je Kombination>."""

import re
from collections.abc import Iterable

PREFIX_PATTERN = r"^[A-Z0-9]{1,12}$"
MAX_PREFIX = 12
NUMBER_WIDTH = 3


class CodeError(ValueError):
    pass


def assay_part(assay_code: str) -> str:
    part = re.sub(r"[^A-Za-z0-9]", "", assay_code)
    if not part:
        raise CodeError(f"Testkürzel {assay_code!r} enthält keine verwendbaren Zeichen")
    return part


def next_code(prefix: str, assay_code: str, existing: Iterable[str]) -> str:
    """Nächste freie Nummer; berücksichtigt alle je vergebenen IDs, damit Nummern nie wiederverwendet werden."""
    if not prefix:
        raise CodeError("Die Vorlage hat kein ID-Kürzel")
    stem = f"{prefix}-{assay_part(assay_code)}-"
    numbers = [int(c[len(stem):]) for c in existing if c.startswith(stem) and c[len(stem):].isdigit()]
    return f"{stem}{max(numbers, default=0) + 1:0{NUMBER_WIDTH}d}"


def suggest_prefix(name: str, taken: set[str]) -> str:
    """Kürzel aus dem Vorlagennamen, z. B. "Integration Precision" -> INTEP; Klammerzusätze bleiben unberücksichtigt."""
    words = re.findall(r"[A-Za-z0-9]+", re.sub(r"\(.*?\)", " ", name)) or ["T"]
    first, rest = words[0], words[1:]
    head = first.upper() if len(first) <= 5 else first[:4].upper()
    tail = [w.upper() if any(ch.isdigit() for ch in w) else w[0].upper() for w in rest]
    base = (head + "".join(tail))[:MAX_PREFIX]
    # Bei Kollision weitere Buchstaben des letzten Worts, danach eine Ziffer anhängen
    last = rest[-1].upper() if rest and rest[-1].isalpha() else ""
    candidates = [base] + [(base + last[1:i])[:MAX_PREFIX] for i in range(2, len(last) + 1)]
    candidates += [f"{base[: MAX_PREFIX - len(str(n))]}{n}" for n in range(2, 100)]
    return next(c for c in candidates if c not in taken)
