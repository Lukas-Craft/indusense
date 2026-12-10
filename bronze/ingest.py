"""Ingestion Bronze : lit les 3 fichiers, conserve les valeurs en TEXT, enregistre le lot.

Usage : python -m bronze.ingest [--check]
"""

import argparse
import csv
import hashlib
import json
import os
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import sqlglot
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlglot import exp

from bronze.infer import CHECKSUM_VERSION, INFER_VERSION, checksum_row, completeness, infer_column
from bronze.models import MODELS, SENSITIVE_FIELDS, SOURCES, IngestionBatch

CHUNK_SIZE = 1000
ARTIFACTS = Path("artifacts/bronze")

Record = tuple[int, list[str | None] | None, str | None]  # (rang, valeurs, catégorie d'erreur)


# ---------- Lecture des sources (jamais d'exécution du SQL source) ----------

def detect_encoding(path: Path) -> str:
    raw = path.read_bytes()
    try:
        raw.decode("ascii")
        return "US-ASCII (compatible UTF-8)"
    except UnicodeDecodeError:
        raw.decode("utf-8")  # lève si ni ASCII ni UTF-8 : on ne devine pas
        return "UTF-8"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lire_insert_values(path: Path) -> dict[str, list[dict[str, str | None]]]:
    """Lignes des `INSERT INTO t (cols) VALUES (...)`, littéraux uniquement. Le DDL est ignoré."""
    resultat: dict[str, list[dict[str, str | None]]] = {}
    for instruction in sqlglot.parse(path.read_text(encoding="utf-8"), read="postgres"):
        if not isinstance(instruction, exp.Insert):
            continue  # BEGIN, CREATE TABLE, CREATE INDEX, COMMIT...
        if not isinstance(instruction.this, exp.Schema) or not isinstance(instruction.expression, exp.Values):
            raise ValueError("Seuls INSERT INTO table (colonnes) VALUES (...) sont acceptés")
        table = instruction.this.this.name
        colonnes = [col.name for col in instruction.this.expressions]
        for tuple_sql in instruction.expression.expressions:
            if not isinstance(tuple_sql, exp.Tuple) or len(tuple_sql.expressions) != len(colonnes):
                raise ValueError(f"Nombre de valeurs incohérent dans {table}")
            valeurs: list[str | None] = []
            for expression in tuple_sql.expressions:
                if isinstance(expression, exp.Null):
                    valeurs.append(None)
                elif isinstance(expression, exp.Boolean):
                    valeurs.append("true" if expression.this else "false")
                elif isinstance(expression, exp.Literal):
                    valeurs.append(str(expression.this))
                else:
                    raise ValueError(f"Expression SQL non prise en charge : {expression.sql()}")
            resultat.setdefault(table, []).append(dict(zip(colonnes, valeurs, strict=True)))
    return resultat


def read_csv_records(path: Path, fields: list[str]) -> Iterator[Record]:
    """Lecture en flux. En-tête invalide -> exception (lot FAILED) ; ligne de mauvaise largeur -> erreur de ligne."""
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        if len(set(header)) != len(header):
            raise ValueError(f"{path} : en-têtes dupliqués")
        if header != fields:
            raise ValueError(f"{path} : en-têtes {header} ≠ contrat {fields}")
        for index, row in enumerate(reader, start=1):
            if len(row) != len(fields):
                yield index, None, "csv_width"
            else:
                yield index, row, None  # "" reste "" : aucune conversion en NaN


def iter_records(table: str, sql_cache: dict[Path, dict]) -> Iterator[Record]:
    source = SOURCES[table]
    path = Path(source["file"])
    if source["structure"] == "csv":
        yield from read_csv_records(path, source["fields"])
        return
    if path not in sql_cache:
        sql_cache[path] = lire_insert_values(path)
    sql_table = source["structure"].removeprefix("INSERT INTO ")
    for index, row in enumerate(sql_cache[path].get(sql_table, []), start=1):
        if list(row) != source["fields"]:
            yield index, None, "sql_columns"
        else:
            yield index, list(row.values()), None


def mask(field: str, value: str | None) -> str | None:
    return "***" if field in SENSITIVE_FIELDS and value not in (None, "") else value


def inventory() -> list[dict]:
    """Cellule A : ce qu'on va lire, sans rien écrire en base."""
    sql_cache: dict[Path, dict] = {}
    out = []
    for table, source in SOURCES.items():
        path = Path(source["file"])
        records = list(iter_records(table, sql_cache))
        out.append({
            "table": f"bronze.{table}",
            "file": source["file"],
            "structure": source["structure"],
            "size_bytes": path.stat().st_size,
            "encoding": detect_encoding(path),
            "fields": source["fields"],
            "records": len(records),
            "bad_records": sum(err is not None for _, _, err in records),
            "head": [
                {f: mask(f, v) for f, v in zip(source["fields"], values)}
                for _, values, _ in records[:3] if values
            ],
        })
    return out


# ---------- Ingestion ----------

def _row_kwargs(table: str, batch_id: UUID, index: int, values: list[str | None], types: dict) -> dict:
    kwargs: dict = {
        "batch_id": batch_id,
        "source_record_index": index,
        "row_checksum": checksum_row(values),
        "completeness_ratio": completeness(values),
    }
    for field, value in zip(SOURCES[table]["fields"], values, strict=True):
        kwargs[field] = value
        kwargs[f"{field}__orthogonal"] = types[field]["orthogonal"]
        kwargs[f"{field}__semantic"] = types[field]["semantic"]
    return kwargs


def _infer_types(table: str, records: list[Record]) -> dict:
    fields = SOURCES[table]["fields"]
    rows = [values for _, values, _ in records if values is not None]
    types = {}
    for i, field in enumerate(fields):
        info = infer_column(field, [r[i] for r in rows])
        if field in SENSITIVE_FIELDS:
            info["examples"] = ["***"] * len(info["examples"])
            info["contradictions"] = ["***"] * len(info["contradictions"])
        types[field] = info
    return types


class ErrorLog:
    """errors_<batch_id>.jsonl : rang + catégorie, jamais la valeur (texte libre, données opérateur)."""

    def __init__(self, batch_id: UUID):
        self.path = ARTIFACTS / f"errors_{batch_id}.jsonl"
        self.batch_id = batch_id
        self.count = 0

    def write(self, table: str, index: int, category: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "batch_id": str(self.batch_id), "source": SOURCES[table]["file"],
                "table": f"bronze.{table}", "source_record_index": index, "category": category,
            }) + "\n")
        self.count += 1


def _insert_chunk(session: Session, table: str, chunk: list[dict], errors: ErrorLog) -> int:
    """Un paquet = une transaction. En cas d'échec : rollback puis une ligne par savepoint."""
    model = MODELS[table]
    try:
        session.add_all([model(**kw) for kw in chunk])
        session.commit()
        return len(chunk)
    except SQLAlchemyError:
        session.rollback()  # PostgreSQL refuse toute suite à une transaction en erreur
    inserted = 0
    for kw in chunk:
        try:
            with session.begin_nested():
                session.add(model(**kw))
            inserted += 1
        except SQLAlchemyError as e:
            errors.write(table, kw["source_record_index"], f"db_insert:{type(e.orig or e).__name__}")
    session.commit()
    return inserted


def ingest_table(session: Session | None, table: str, batch_id: UUID, errors: ErrorLog,
                 sql_cache: dict) -> dict:
    started = datetime.now(UTC)
    path = Path(SOURCES[table]["file"])
    # shortcut: la source est gardée en mémoire le temps d'inférer les types (8 Mo de CSV),
    # passer à deux lectures en flux si les fichiers dépassent quelques centaines de Mo.
    records = list(iter_records(table, sql_cache))
    types = _infer_types(table, records)

    errors_before = errors.count
    read_errors = inserted = 0
    chunk: list[dict] = []
    for index, values, err in records:
        if err:
            read_errors += 1
            if session:
                errors.write(table, index, err)
            continue
        chunk.append(_row_kwargs(table, batch_id, index, values, types))
        if len(chunk) == CHUNK_SIZE:
            inserted += _insert_chunk(session, table, chunk, errors) if session else len(chunk)
            chunk = []
    if chunk:
        inserted += _insert_chunk(session, table, chunk, errors) if session else len(chunk)

    read = len(records)
    # Erreurs réellement journalisées : sert à vérifier lues = insérées + erreurs.
    failed = errors.count - errors_before if session else read_errors
    ended = datetime.now(UTC)
    return {
        "table": f"bronze.{table}", "file": str(path), "structure": SOURCES[table]["structure"],
        "size_bytes": path.stat().st_size, "encoding": detect_encoding(path),
        "file_sha256": file_sha256(path),
        "started_at": started.isoformat(), "ended_at": ended.isoformat(),
        "duration_s": round((ended - started).total_seconds(), 3),
        "read": read, "inserted": inserted, "failed": failed,
        "n_fields": len(SOURCES[table]["fields"]),
        "columns": types,
    }


def run(check: bool = False) -> dict:
    """Ingère les 4 structures dans un nouveau lot. `check=True` : tout calculer, ne rien écrire."""
    batch_id = uuid4()
    started = datetime.now(UTC)
    errors = ErrorLog(batch_id)
    sql_cache: dict = {}
    summary: dict = {"batch_id": str(batch_id), "checksum_version": CHECKSUM_VERSION,
                     "infer_version": INFER_VERSION, "tables": {}}

    if check:
        for table in SOURCES:
            summary["tables"][table] = ingest_table(None, table, batch_id, errors, sql_cache)
        summary["status"] = "CHECK"
        return summary

    engine = create_engine(os.environ["DATABASE_URL"])
    with Session(engine) as session:
        batch = IngestionBatch(batch_id=batch_id, datetime=started, status="RUNNING")
        session.add(batch)
        session.commit()
        status = "FAILED"
        try:
            for table in SOURCES:
                summary["tables"][table] = ingest_table(session, table, batch_id, errors, sql_cache)
            t = summary["tables"].values()
            if all(s["read"] == s["inserted"] + s["failed"] for s in t):
                status = "PARTIAL" if any(s["failed"] for s in t) else "SUCCEEDED"
        finally:
            session.rollback()
            ended = datetime.now(UTC)
            batch = session.get(IngestionBatch, batch_id)
            batch.status = status
            batch.ended_at = ended
            batch.total_duration = Decimal(str(round((ended - started).total_seconds(), 3)))
            summary["status"] = status
            batch.sources_summary = json.dumps(summary, ensure_ascii=False)
            session.commit()
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="lecture + contrôles, aucune écriture")
    args = parser.parse_args()
    summary = run(check=args.check)
    print(f"batch_id={summary['batch_id']} status={summary['status']}")
    for s in summary["tables"].values():
        print(f"  {s['table']:<28} lues={s['read']:>7} insérées={s['inserted']:>7} "
              f"erreurs={s['failed']:>3} ({s['duration_s']} s)")
    sys.exit(0 if summary["status"] in ("SUCCEEDED", "CHECK") else 1)


if __name__ == "__main__":
    main()
