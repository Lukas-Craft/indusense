"""Typage proposé par colonne, empreinte et complétude. Aucune conversion de la valeur conservée."""

import hashlib
import json
import re
from decimal import Decimal

INFER_VERSION = "rules-v1"
CHECKSUM_VERSION = "json-values-v1"

_INT = re.compile(r"-?\d+")
_FLOAT = re.compile(r"-?\d+\.\d+")
_DATETIME = re.compile(
    r"\d{4}-\d{2}-\d{2}"                                      # date seule
    r"|\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?([+-]\d{2}(:?\d{2})?|Z)?"  # date + heure (+ fuseau)
    r"|\d{2}:\d{2}(:\d{2})?"                                  # heure seule
)
_BOOL = {"0", "1", "true", "false"}
_ID_SUFFIXES = ("_id", "_code", "_badge")


def checksum_row(values: list[str | None]) -> str:
    """SHA-256 du tableau JSON ordonné des seules valeurs source (None ≠ "" ≠ "NULL")."""
    payload = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def completeness(values: list[str | None]) -> Decimal:
    """Champs non vides / champs source. Seuls "" et None comptent comme absents."""
    present = sum(v is not None and v != "" for v in values)
    return (Decimal(present) / Decimal(len(values))).quantize(Decimal("0.00001"))


def _matches(kind: str, v: str) -> bool:
    return {
        "bool": v.lower() in _BOOL,
        "int": bool(_INT.fullmatch(v)),
        "float": bool(_FLOAT.fullmatch(v) or _INT.fullmatch(v)),
        "datetime": bool(_DATETIME.fullmatch(v)),
    }[kind]


def infer_column(name: str, values: list[str | None]) -> dict:
    """Propose UNE paire (orthogonal, sémantique) pour la colonne, contrôlée sur toutes ses valeurs non vides.

    Règles, dans l'ordre (la première qui s'applique gagne) :
      R1 nom en *_id / *_code / *_badge            -> text / IDENTIFIER
      R2 toutes les valeurs date/heure ISO          -> text / DATETIME
      R3 toutes les valeurs dans {0,1,true,false}   -> bool / CATEGORIAL
      R4 toutes entières                            -> int / NUMBER
      R5 toutes décimales (ou entières)             -> float / NUMBER
      R6 texte, <= 20 valeurs distinctes            -> text / CATEGORIAL
      R7 texte avec espaces, > 20 distinctes        -> text / FREE_TEXT
      R8 sinon                                      -> text / UNKNOWN
    Une colonne à majorité numérique/date mais avec des valeurs contradictoires tombe en
    text / UNKNOWN et est signalée : la majorité ne masque jamais une contradiction.
    """
    non_empty = [v for v in values if v not in (None, "")]
    n = len(non_empty)
    result = {"n_non_empty": n, "examples": list(dict.fromkeys(non_empty))[:3]}

    def done(ortho, sem, rule, compatible=n, contradictions=()):
        return result | {
            "orthogonal": ortho, "semantic": sem, "rule": rule,
            "compatible": compatible, "contradictions": list(contradictions)[:5],
            "needs_review": bool(contradictions) or sem == "UNKNOWN",
        }

    if n == 0:
        return done("text", "UNKNOWN", "vide")
    if name.endswith(_ID_SUFFIXES):
        return done("text", "IDENTIFIER", "R1")

    for kind, ortho, sem, rule in (
        ("datetime", "text", "DATETIME", "R2"),
        ("bool", "bool", "CATEGORIAL", "R3"),
        ("int", "int", "NUMBER", "R4"),
        ("float", "float", "NUMBER", "R5"),
    ):
        ok = [v for v in non_empty if _matches(kind, v)]
        if len(ok) == n:
            return done(ortho, sem, rule)
        if len(ok) >= 0.9 * n:  # quasi homogène : on signale au lieu de trancher
            bad = list(dict.fromkeys(v for v in non_empty if not _matches(kind, v)))
            return done("text", "UNKNOWN", f"{rule}-contredit", len(ok), bad)

    distinct = set(non_empty)
    if len(distinct) <= 20:
        return done("text", "CATEGORIAL", "R6")
    if any(" " in v for v in non_empty):
        return done("text", "FREE_TEXT", "R7")
    return done("text", "UNKNOWN", "R8")
