"""Construction Silver (3FN) depuis UN lot Bronze choisi explicitement.

Usage :
  python -m silver.build --bronze-batch <UUID|latest>            construit et publie
  python -m silver.build --bronze-batch <UUID|latest> --check    calcule tout, n'écrit rien
  --accept-partial : accepte un lot PARTIAL (décision tracée dans le manifeste)

Silver = f(lot Bronze, version des règles) : même entrée, même résultat. Chaque construction remplace le contenu
Silver dans UNE transaction ; l'historique reste dans silver.build_run et artifacts/silver/<silver_run_id>/.
"""

import argparse
import csv
import json
import os
import subprocess
import sys
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import create_engine, delete, insert, select, text, update
from sqlalchemy.engine import Connection

from bronze.models import IngestionBatch
from silver import models as m
from silver.rules import (
    RULES, RULES_VERSION, SHIFTS, ConversionError, consolidate, expected_description, merge_date_time, norm_code,
    shift_of, to_aware_timestamp, to_date, to_decimal, to_flag, to_int, to_local_timestamp,
)

ARTIFACTS = Path("artifacts/silver")
TYPE_COLUMNS = ["type_surchauffe", "type_baisse_pression", "type_vibration", "type_bruit_mecanique",
                "type_surconsommation", "type_blocage_mecanique", "type_alarme_capteur", "type_arret_urgence",
                "type_defaut_qualite"]


class BuildError(RuntimeError):
    """Contrôle bloquant : le Silver n'est pas publié."""


# ---------- Suivi des règles et des cellules ----------

class Tracker:
    def __init__(self, run_id: UUID, batch_id: UUID):
        self.run_id, self.batch_id = run_id, batch_id
        self.stats: dict[str, dict] = defaultdict(lambda: {"rows_in": 0, "affected": 0, "failed": 0, "example": None})
        self.events: list[dict] = []

    def count(self, rule: str, *, rows_in=0, affected=0, failed=0, example=None) -> None:
        s = self.stats[rule]
        s["rows_in"] += rows_in
        s["affected"] += affected
        s["failed"] += failed
        if example and not s["example"]:
            s["example"] = example

    def event(self, rule, table, row, column, before, after, outcome) -> None:
        self.events.append({
            "silver_run_id": self.run_id, "rule_id": rule, "bronze_table": f"bronze.{table}",
            "bronze_batch_id": self.batch_id, "source_record_index": row["source_record_index"],
            "row_checksum": row["row_checksum"], "column_name": column,
            "value_before": before, "value_after": None if after is None else str(after), "outcome": outcome,
        })

    def conv(self, rule: str, table: str, row: dict, column: str, fn, *args, required: bool = False):
        """Convertit une cellule ; trace vide -> NULL (ABS-01) et échec (rows_failed) ; jamais de valeur par défaut."""
        raw = row[column]
        self.count(rule, rows_in=1)
        if raw is None or raw == "":
            if required:
                raise BuildError(f"{table}#{row['source_record_index']} : {column} obligatoire et vide")
            self.count("ABS-01", rows_in=1, affected=1, example=f"{table}.{column} : '' -> NULL")
            self.event("ABS-01", table, row, column, raw, None, "vide_vers_null")
            return None
        try:
            value = fn(raw, *args)
        except ConversionError as e:
            if required:
                raise BuildError(f"{table}#{row['source_record_index']} : {e}") from e
            self.count(rule, failed=1)
            self.event(rule, table, row, column, raw, None, f"conversion_echouee : {e}")
            return None
        self.count(rule, affected=1, example=f"{column} : {raw!r} -> {value!r}")
        return value


# ---------- Lecture Bronze ----------

def choose_batch(conn: Connection, wanted: str, accept_partial: bool) -> tuple[UUID, str]:
    b = IngestionBatch.__table__
    if wanted == "latest":
        row = conn.execute(select(b.c.batch_id, b.c.status).where(b.c.status == "SUCCEEDED")
                           .order_by(b.c.datetime.desc()).limit(1)).first()
        if row is None:
            raise BuildError("aucun lot Bronze SUCCEEDED")
    else:
        row = conn.execute(select(b.c.batch_id, b.c.status).where(b.c.batch_id == UUID(wanted))).first()
        if row is None:
            raise BuildError(f"lot Bronze inconnu : {wanted}")
    if row.status == "SUCCEEDED" or (row.status == "PARTIAL" and accept_partial):
        return row.batch_id, row.status
    raise BuildError(f"lot {row.batch_id} au statut {row.status} : non admissible"
                     + (" (relancer avec --accept-partial après relecture)" if row.status == "PARTIAL" else ""))


def read_bronze(conn: Connection, table: str, batch_id: UUID, columns: list[str]) -> list[dict]:
    cols = ", ".join(["source_record_index", "row_checksum", *columns])
    sql = text(f"SELECT {cols} FROM bronze.{table} WHERE batch_id = :b ORDER BY source_record_index")
    return [dict(r._mapping) for r in conn.execute(sql, {"b": batch_id})]


def lineage(t: Tracker, row: dict) -> dict:
    return {"bronze_batch_id": t.batch_id, "source_record_index": row["source_record_index"],
            "row_checksum": row["row_checksum"]}


# ---------- Transformations par table ----------

def build_machines(t: Tracker, rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        crit_raw = r["criticality"]
        crit = norm_code(crit_raw, upper=True)
        t.count("CAT-01", rows_in=1, affected=int(crit != crit_raw), example=f"{crit_raw!r} -> {crit!r}")
        if crit is not None and crit not in ("LOW", "MEDIUM", "HIGH"):
            raise BuildError(f"criticality hors domaine : {crit_raw!r}")
        out.append({
            "machine_code": r["machine_code"],
            "commissioning_date": t.conv("TYP-04", "machine", r, "commissioning_date", to_date),
            "max_daily_capacity": t.conv("TYP-02", "machine", r, "max_daily_capacity", to_int),
            "max_hourly_capacity_pieces": t.conv("TYP-02", "machine", r, "max_hourly_capacity_pieces", to_int),
            "model": r["model"] or None, "production_line": r["production_line"] or None,
            "location": r["location"] or None, "criticality": crit, **lineage(t, r),
        })
    codes = [x["machine_code"] for x in out]
    if len(set(codes)) != len(codes) or not all(codes):
        raise BuildError("machine_code vide ou dupliqué dans le référentiel")
    return out


def build_telemetry(t: Tracker, rows: list[dict], machines: set[str]):
    """Typage, contrôle des identifiants, puis regroupement par (machine, heure) : DED-02 / DED-01."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    failed_cells: set[tuple[int, str]] = set()
    for r in rows:
        if r["machine_id"] not in machines:
            raise BuildError(f"telemetry#{r['source_record_index']} : machine orpheline {r['machine_id']!r}")
        t.count("IDN-01", rows_in=1, affected=1, example="machine_id -> machine_code")
        at = t.conv("TPS-01", "telemetry", r, "timestamp", to_local_timestamp, required=True)
        typed = {"_row": r}
        for c in m.MESURES:
            n_failed = t.stats["TYP-01"]["failed"]
            typed[c] = t.conv("TYP-01", "telemetry", r, c, to_decimal)
            if t.stats["TYP-01"]["failed"] > n_failed:
                failed_cells.add((r["source_record_index"], c))
        typed["pieces_produced"] = t.conv("TYP-02", "telemetry", r, "pieces_produced", to_int)
        groups[(r["machine_id"], at)].append(typed)

    telemetry, sources, decisions, dedup_rows = [], [], [], []
    for telemetry_id, key in enumerate(sorted(groups), start=1):
        g = groups[key]
        obs = {"telemetry_id": telemetry_id, "machine_code": key[0], "observed_at_local": key[1]}
        for c in m.MESURES:
            vals = [x[c] for x in g]
            obs[c] = consolidate(vals)
            if len(g) > 1 and None in vals and obs[c] is not None:
                for x in g:
                    if x[c] is None:  # l'absence n'est pas comptée comme une valeur dans la moyenne
                        t.event("DED-01", "telemetry", x["_row"], c, "", obs[c], "moyenne_sur_valeurs_presentes")
        pieces = {x["pieces_produced"] for x in g} - {None}
        obs["pieces_produced"] = pieces.pop() if len(pieces) == 1 else None
        telemetry.append(obs)
        for x in g:
            sources.append({"telemetry_id": telemetry_id, **lineage(t, x["_row"])})
        if len(g) == 1:
            continue

        spreads = {c: max(v) - min(v) for c in m.MESURES if len(v := [x[c] for x in g if x[c] is not None]) > 1}
        max_spread = max(spreads.values(), default=None)
        if len({x["_row"]["row_checksum"] for x in g}) == 1:
            rule, decision = "DED-02", "copie_exacte"
            motivation = (f"{len(g)} lignes Bronze au checksum identique : même relevé livré plusieurs fois ; "
                          "une seule observation, toutes les lignes restent liées.")
        elif len(pieces) > 1:
            rule, decision = "DED-01", "consolide_avec_conflit"
            obs["pieces_produced"] = None
            for x in g:
                t.event("DED-01", "telemetry", x["_row"], "pieces_produced", x["_row"]["pieces_produced"], None,
                        "conflit_pieces_produced")
            motivation = (f"{len(g)} relevés ; pieces_produced divergent -> NULL en attente du métier ; "
                          f"mesures moyennées (écart max {max_spread}).")
        else:
            rule, decision = "DED-01", "consolide_moyenne"
            detail = ", ".join(f"{c} {s}" for c, s in spreads.items())
            motivation = (f"{len(g)} relevés distincts pour la même machine et la même heure, pieces_produced "
                          f"identique ; écarts max-min : {detail or 'aucun'}. Écart négligeable -> moyenne.")
        t.count(rule, rows_in=len(g), affected=len(g) - 1, example=motivation)
        decisions.append({"telemetry_id": telemetry_id, "silver_run_id": t.run_id, "rule_id": rule,
                          "decision": decision, "n_sources": len(g), "max_spread": max_spread,
                          "motivation": motivation})
        for x in g:
            r = x["_row"]
            dedup_rows.append({
                "telemetry_id": telemetry_id, "machine_code": key[0], "observed_at_local": key[1].isoformat(" "),
                "bronze_batch_id": str(t.batch_id), "source_record_index": r["source_record_index"],
                "row_checksum": r["row_checksum"], "decision": decision, "rule_id": rule,
                **{f"{c}__bronze": r[c] for c in [*m.MESURES, "pieces_produced"]},
                **{f"{c}__silver": obs[c] for c in [*m.MESURES, "pieces_produced"]},
                "motivation": motivation,
            })
    t.count("DED-01", rows_in=0)  # la règle apparaît au journal même sans groupe
    t.count("DED-02", rows_in=0)

    missing = find_missing(t, telemetry, sources, failed_cells)
    return telemetry, sources, decisions, dedup_rows, missing


def find_missing(t: Tracker, telemetry: list[dict], sources: list[dict], failed_cells: set) -> list[dict]:
    """IMP-00 : chaque mesure NULL est enregistrée avec sa séquence (heures consécutives de la même machine)."""
    failed_obs = defaultdict(set)
    for s in sources:
        for idx, c in failed_cells:
            if idx == s["source_record_index"]:
                failed_obs[s["telemetry_id"]].add(c)
    out = []
    by_machine = defaultdict(list)
    for o in telemetry:  # déjà trié par (machine, heure)
        by_machine[o["machine_code"]].append(o)
    for obs in by_machine.values():
        for c in m.MESURES:
            run: list[dict] = []
            for o in [*obs, None]:  # None : sentinelle de fin
                contiguous = o is not None and o[c] is None and (
                    not run or o["observed_at_local"] - run[-1]["observed_at_local"] == timedelta(hours=1))
                if contiguous:
                    run.append(o)
                    continue
                for x in run:
                    out.append({
                        "telemetry_id": x["telemetry_id"], "variable": c, "silver_run_id": t.run_id,
                        "cause": "conversion_echouee" if c in failed_obs[x["telemetry_id"]] else "vide_source",
                        "gap_start_local": run[0]["observed_at_local"], "gap_hours": len(run),
                        "decision": "non_imputee (IMP-00) — en attente d'une règle par usage",
                    })
                run = [o] if o is not None and o[c] is None else []
    t.count("IMP-00", rows_in=len(telemetry) * len(m.MESURES), affected=0,
            example=f"{len(out)} cellules absentes enregistrées, 0 imputée")
    return out


def build_incidents(t: Tracker, rows: list[dict], machines: set[str]):
    incidents, types = [], []
    for r in rows:
        if r["machine_id"] not in machines:
            raise BuildError(f"releves_incidents#{r['source_record_index']} : machine orpheline")
        t.count("IDN-01", rows_in=1, affected=1)
        try:
            at = merge_date_time(r["date"], r["time"])
        except ConversionError as e:
            raise BuildError(f"incident {r['incident_id']} : {e}") from e
        if at is None:
            raise BuildError(f"incident {r['incident_id']} : date ou heure vide")
        t.count("TPS-02", rows_in=1, affected=1, example=f"{r['date']!r} + {r['time']!r} -> {at!r}")
        if r["shift"] != shift_of(at.hour):
            raise BuildError(f"incident {r['incident_id']} : shift {r['shift']!r} incohérent avec {at:%H:%M}")
        t.count("NRM-03", rows_in=1, affected=1, example=f"shift {r['shift']!r} retrouvé depuis {at:%H:%M}")
        t.count("RGPD-01", rows_in=1, affected=1, example="operator_name, operator_badge, comment non recopiés")
        incidents.append({"incident_id": r["incident_id"], "machine_code": r["machine_id"], "occurred_at_local": at,
                          "severity": t.conv("TYP-02", "releves_incidents", r, "severity", to_int),
                          **lineage(t, r)})
        flags = [c for c in TYPE_COLUMNS if t.conv("NRM-04", "releves_incidents", r, c, to_flag)]
        types += [{"incident_id": r["incident_id"], "type_code": c.removeprefix("type_")} for c in flags]
    ids = [i["incident_id"] for i in incidents]
    if len(set(ids)) != len(ids):
        raise BuildError("incident_id dupliqué : règle de version à définir avant Silver")
    return incidents, types


def build_maintenance(t: Tracker, rows: list[dict], machines: set[str], incidents: dict[str, str]):
    out, action_of = [], {}
    for r in rows:
        if r["machine_code"] not in machines:
            raise BuildError(f"maintenance#{r['source_record_index']} : machine orpheline")
        mtype = norm_code(r["maintenance_type"], upper=False)
        t.count("CAT-02", rows_in=1, affected=int(mtype != r["maintenance_type"]),
                example=f"{r['maintenance_type']!r} -> {mtype!r}")
        if action_of.setdefault(mtype, r["action_type"]) != r["action_type"]:
            raise BuildError(f"DF maintenance_type -> action_type violée pour {mtype!r}")
        t.count("NRM-01", rows_in=1, affected=1, example=f"{mtype} -> {r['action_type']}")
        rel = r["related_incident_id"] or None
        if rel is not None and rel not in incidents:
            raise BuildError(f"maintenance {r['maintenance_id']} : incident {rel!r} inconnu")
        if rel is not None:
            same = incidents[rel] == r["machine_code"]
            t.count("LNK-01", rows_in=1, affected=int(not same),
                    example=f"maintenance {r['maintenance_id']} ({r['machine_code']}) -> {rel} ({incidents[rel]})")
        if r["description"] != expected_description(mtype, r["component"], rel):
            raise BuildError(f"maintenance {r['maintenance_id']} : description non dérivable, à conserver")
        t.count("NRM-02", rows_in=1, affected=1, example=r["description"])
        out.append({
            "maintenance_id": t.conv("TYP-02", "maintenance", r, "maintenance_id", to_int, required=True),
            "machine_code": r["machine_code"],
            "maintenance_at": t.conv("TPS-03", "maintenance", r, "maintenance_at", to_aware_timestamp, required=True),
            "maintenance_type": mtype, "component": r["component"] or None, "related_incident_id": rel,
            "duration_hours": t.conv("TYP-03", "maintenance", r, "duration_hours", to_decimal, Decimal("0.01")),
            **lineage(t, r),
        })
    return out, [{"maintenance_type": k, "action_type": v} for k, v in sorted(action_of.items())]


# ---------- Orchestration ----------

def transform(conn: Connection, run_id: UUID, batch_id: UUID) -> dict:
    t = Tracker(run_id, batch_id)
    f = lambda table: [c.name for c in m.Base.metadata.tables[f"bronze.{table}"].columns  # noqa: E731
                       if "__" not in c.name and c.name not in ("batch_id", "source_record_index", "row_checksum",
                                                                "completeness_ratio")]
    bronze = {tb: read_bronze(conn, tb, batch_id, f(tb))
              for tb in ("machine", "telemetry", "releves_incidents", "maintenance")}
    if not all(bronze.values()):
        raise BuildError(f"lot {batch_id} : une table Bronze est vide pour ce lot")

    machines = build_machines(t, bronze["machine"])
    codes = {x["machine_code"] for x in machines}
    telemetry, sources, decisions, dedup_rows, missing = build_telemetry(t, bronze["telemetry"], codes)
    incidents, incident_types = build_incidents(t, bronze["releves_incidents"], codes)
    maintenance, mtypes = build_maintenance(t, bronze["maintenance"], codes,
                                            {i["incident_id"]: i["machine_code"] for i in incidents})

    reconciliation = {
        "machine": {"bronze": len(bronze["machine"]), "silver": len(machines), "sources_liees": len(machines)},
        "telemetry": {"bronze": len(bronze["telemetry"]), "silver": len(telemetry), "sources_liees": len(sources),
                      "groupes_dedupliques": len(decisions),
                      "lignes_absorbees": sum(d["n_sources"] - 1 for d in decisions)},
        "incident": {"bronze": len(bronze["releves_incidents"]), "silver": len(incidents),
                     "sources_liees": len(incidents), "types": len(incident_types)},
        "maintenance": {"bronze": len(bronze["maintenance"]), "silver": len(maintenance),
                        "sources_liees": len(maintenance)},
    }
    for name, r in reconciliation.items():  # aucune ligne Bronze sans destination Silver
        if r["bronze"] != r["sources_liees"]:
            raise BuildError(f"rapprochement {name} : {r['bronze']} lues ≠ {r['sources_liees']} liées")
    tel = reconciliation["telemetry"]
    assert tel["bronze"] == tel["silver"] + tel["lignes_absorbees"]

    log = [{"silver_run_id": run_id, "rule_id": rid, "rules_version": RULES_VERSION, "kind": kind, "source": src,
            "target": tgt, "description": desc, "example": t.stats[rid]["example"],
            "rows_in": t.stats[rid]["rows_in"], "rows_affected": t.stats[rid]["affected"],
            "rows_failed": t.stats[rid]["failed"], "justification": just, "validation": val}
           for rid, (kind, src, tgt, desc, just, val) in RULES.items()]
    return {
        "tables": {
            m.Machine: machines, m.MaintenanceType: mtypes,
            m.Shift: [{"shift_code": k, "start_hour": a, "end_hour": b} for k, (a, b) in SHIFTS.items()],
            m.IncidentTypeRef: [{"type_code": c.removeprefix("type_"), "source_column": c} for c in TYPE_COLUMNS],
            m.Telemetry: telemetry, m.TelemetrySource: sources, m.Incident: incidents,
            m.IncidentType: incident_types, m.Maintenance: maintenance,
            m.TransformationLog: log, m.TransformationEvent: t.events, m.DedupDecision: decisions,
            m.MissingValue: missing,
        },
        "reconciliation": reconciliation, "log": log, "dedup_rows": dedup_rows, "missing": missing,
    }


# Ordre d'écriture (FK) ; la suppression se fait dans l'ordre inverse.
WRITE_ORDER = [m.Machine, m.MaintenanceType, m.Shift, m.IncidentTypeRef, m.Telemetry, m.TelemetrySource,
               m.Incident, m.IncidentType, m.Maintenance, m.TransformationLog, m.TransformationEvent,
               m.DedupDecision, m.MissingValue]


def publish(conn: Connection, tables: dict) -> None:
    for model in reversed(WRITE_ORDER):
        conn.execute(delete(model))
    for model in WRITE_ORDER:
        rows = tables[model]
        for i in range(0, len(rows), 5000):
            conn.execute(insert(model), rows[i:i + 5000])


def git_version() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "inconnu"


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[k for k in rows[0] if k != "silver_run_id"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def write_artifacts(run_id: UUID, manifest: dict, result: dict) -> Path:
    out = ARTIFACTS / str(run_id)
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False, default=str),
                                       encoding="utf-8")
    write_csv(out / "transformation_log.csv", result["log"])
    write_csv(out / "dedup_log.csv", result["dedup_rows"])
    write_csv(out / "missing_values.csv", result["missing"])
    write_csv(out / "transformation_events.csv", result["tables"][m.TransformationEvent])
    (out / "rapport.md").write_text(report_md(manifest, result), encoding="utf-8")
    (ARTIFACTS / "rapport_latest.md").write_text(report_md(manifest, result), encoding="utf-8")
    return out


def report_md(manifest: dict, result: dict) -> str:
    rec = result["reconciliation"]
    lines = [
        f"# Rapport Silver — construction {manifest['silver_run_id']}", "",
        f"- Lot Bronze : `{manifest['bronze_batch_id']}` (statut {manifest['bronze_status']})",
        f"- Règles : `{manifest['rules_version']}` · code : `{manifest['code_version']}` · statut : "
        f"**{manifest['status']}**",
        f"- Début / fin (UTC) : {manifest['started_at']} → {manifest.get('ended_at', '')}", "",
        "## Bilan de rapprochement", "",
        "| Table | Lignes Bronze lues | Lignes Silver | Lignes Bronze liées | Groupes dédupliqués | Lignes absorbées |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, r in rec.items():
        lines.append(f"| {name} | {r['bronze']} | {r['silver']} | {r['sources_liees']} | "
                     f"{r.get('groupes_dedupliques', 0)} | {r.get('lignes_absorbees', 0)} |")
    lines += ["", "Toute ligne Bronze est liée à une ligne Silver (lineage `bronze_batch_id`, `source_record_index`, "
              "`row_checksum`) ; aucune n'est supprimée.", "", "## Journal des transformations", "",
              "| Règle | Nature | Cible | Entrées | Touchées | Échecs | Validation |",
              "| --- | --- | --- | ---: | ---: | ---: | --- |"]
    for x in result["log"]:
        lines.append(f"| {x['rule_id']} | {x['kind']} | {x['target']} | {x['rows_in']} | {x['rows_affected']} | "
                     f"{x['rows_failed']} | {x['validation']} |")
    by_var = defaultdict(int)
    for x in result["missing"]:
        by_var[x["variable"]] += 1
    gaps = defaultdict(set)
    for x in result["missing"]:
        gaps[x["variable"]].add((x["gap_start_local"], x["gap_hours"]))
    lines += ["", "## Absences (IMP-00 : aucune imputation)", "",
              "| Mesure | Cellules NULL | Séquences | Plus courte (h) | Plus longue (h) |", "| --- | ---: | ---: | ---: | ---: |"]
    for v in m.MESURES:
        g = gaps.get(v, set())
        lens = [h for _, h in g] or [0]
        lines.append(f"| {v} | {by_var.get(v, 0)} | {len(g)} | {min(lens)} | {max(lens)} |")
    lines += ["", "Détails : `transformation_log.csv`, `transformation_events.csv`, `dedup_log.csv`, "
              "`missing_values.csv` dans ce dossier, et tables `silver.*` correspondantes.", ""]
    return "\n".join(lines)


def run(wanted_batch: str, check: bool = False, accept_partial: bool = False) -> dict:
    engine = create_engine(os.environ["DATABASE_URL"])
    run_id = uuid4()
    started = datetime.now(UTC)
    with engine.connect() as conn:
        batch_id, bronze_status = choose_batch(conn, wanted_batch, accept_partial)
        manifest = {"silver_run_id": str(run_id), "bronze_batch_id": str(batch_id), "bronze_status": bronze_status,
                    "accept_partial": accept_partial, "rules_version": RULES_VERSION, "code_version": git_version(),
                    "started_at": started.isoformat(), "status": "CHECK" if check else "RUNNING"}
        if check:
            result = transform(conn, run_id, batch_id)
            manifest["reconciliation"] = result["reconciliation"]
            return manifest

        conn.execute(insert(m.BuildRun), {"silver_run_id": run_id, "bronze_batch_id": batch_id,
                                          "rules_version": RULES_VERSION, "started_at": started,
                                          "status": "RUNNING"})
        conn.commit()
        try:
            result = transform(conn, run_id, batch_id)
            publish(conn, result["tables"])
            manifest["status"] = "SUCCEEDED"
        except Exception as e:
            conn.rollback()
            manifest.update(status="FAILED", error=str(e))
            result = None
            raise
        finally:
            manifest["ended_at"] = datetime.now(UTC).isoformat()
            if result:
                manifest["reconciliation"] = result["reconciliation"]
                manifest["artifacts"] = str(write_artifacts(run_id, manifest, result))
            conn.execute(update(m.BuildRun).where(m.BuildRun.silver_run_id == run_id).values(
                status=manifest["status"], ended_at=datetime.now(UTC),
                summary=json.dumps(manifest, ensure_ascii=False, default=str)))
            conn.commit()  # contenu Silver + statut publiés ensemble
    return manifest


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bronze-batch", required=True, help="UUID du lot Bronze, ou 'latest' (dernier SUCCEEDED)")
    p.add_argument("--check", action="store_true", help="calcule et contrôle, n'écrit rien")
    p.add_argument("--accept-partial", action="store_true", help="accepte un lot PARTIAL relu")
    a = p.parse_args()
    try:
        manifest = run(a.bronze_batch, a.check, a.accept_partial)
    except BuildError as e:
        print(f"ARRÊT : {e}", file=sys.stderr)
        sys.exit(1)
    print(f"silver_run_id={manifest['silver_run_id']} bronze_batch_id={manifest['bronze_batch_id']} "
          f"status={manifest['status']}")
    for name, r in manifest["reconciliation"].items():
        print(f"  {name:<12} bronze={r['bronze']:>7} silver={r['silver']:>7} liées={r['sources_liees']:>7}")
    if manifest.get("artifacts"):
        print(f"  artefacts : {manifest['artifacts']}")


if __name__ == "__main__":
    main()
