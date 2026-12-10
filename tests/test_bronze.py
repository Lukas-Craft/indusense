"""Tests sans base de données : uv run pytest"""

from decimal import Decimal
from pathlib import Path

import pytest

from bronze.infer import checksum_row, completeness, infer_column
from bronze.ingest import lire_insert_values, read_csv_records

DATAS = Path("datas")
needs_data = pytest.mark.skipif(not (DATAS / "machine.sql").exists(), reason="datas/ absent (non versionné)")


def test_checksum_distingue_les_valeurs():
    assert checksum_row(["001"]) != checksum_row(["1"])
    assert len({checksum_row([v]) for v in (None, "", "0", "NULL")}) == 4
    assert checksum_row(["a", "b"]) == checksum_row(["a", "b"])  # indépendant du batch_id
    assert len(checksum_row(["x"])) == 64


def test_completude():
    assert completeness(["MACH-01", "2025-06-01 00:00:00", "", "1", "2", "3", "4"]) == Decimal("0.85714")
    assert completeness(["NA", "0", "NULL"]) == Decimal("1.00000")  # présents jusqu'à règle métier
    assert completeness([None, ""]) == Decimal("0.00000")


def test_inference():
    assert infer_column("machine_id", ["MACH-01"])["semantic"] == "IDENTIFIER"
    t = infer_column("timestamp", ["2025-06-01 00:00:00"])
    assert (t["orthogonal"], t["semantic"]) == ("text", "DATETIME")
    t = infer_column("temperature_c", ["46.348", "", "47"])
    assert (t["orthogonal"], t["semantic"]) == ("float", "NUMBER")
    t = infer_column("pieces_produced", ["4", "13"])
    assert (t["orthogonal"], t["semantic"]) == ("int", "NUMBER")
    # une contradiction n'est pas masquée par la majorité
    t = infer_column("pressure_bar", ["1.5"] * 20 + ["ERR"])
    assert (t["orthogonal"], t["semantic"], t["needs_review"]) == ("text", "UNKNOWN", True)
    assert t["contradictions"] == ["ERR"]


def test_csv_largeur_incorrecte(tmp_path):
    f = tmp_path / "t.csv"
    f.write_text("a,b\n1,2\n3\n4,5,6\n,\n", encoding="utf-8")
    assert list(read_csv_records(f, ["a", "b"])) == [
        (1, ["1", "2"], None), (2, None, "csv_width"), (3, None, "csv_width"), (4, ["", ""], None),
    ]
    with pytest.raises(ValueError):
        list(read_csv_records(f, ["a", "c"]))


@needs_data
def test_insert_sql():
    tables = lire_insert_values(DATAS / "machine.sql")
    assert {k: len(v) for k, v in tables.items()} == {"machine": 15, "maintenance": 115}
    nulls = [r["related_incident_id"] for r in tables["maintenance"] if r["related_incident_id"] is None]
    assert nulls and all(v is None for v in nulls)  # NULL SQL -> None, pas "NULL"
