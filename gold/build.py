"""Construction Gold depuis le Silver publié (dernier silver.build_run SUCCEEDED).

Usage :
  python -m gold.build            construit, contrôle, publie, écrit les artefacts et le snapshot
  python -m gold.build --check    calcule et contrôle tout, n'écrit rien

Gold = f(run Silver, gold-rules-v1, split-v1). Les contrôles anti-fuite sont bloquants : un échec n'est pas publié.
"""

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, delete, insert, text, update
from sqlalchemy.engine import Connection

from gold import models as gm
from gold import rules as r
from silver.build import git_version

ARTIFACTS = Path("artifacts/gold")
SNAPSHOT = Path("data/gold/gold.parquet")  # chemin fixe, versionné par DVC (gold.parquet.dvc dans Git)


class BuildError(RuntimeError):
    """Contrôle bloquant : le Gold n'est pas publié."""


def read_silver(conn: Connection) -> dict:
    run = conn.execute(text("SELECT silver_run_id FROM silver.build_run WHERE status = 'SUCCEEDED' "
                            "ORDER BY started_at DESC LIMIT 1")).scalar()
    if run is None:
        raise BuildError("aucune construction Silver SUCCEEDED")
    q = lambda sql: pd.read_sql(text(sql), conn)
    tel = q("SELECT machine_code, observed_at_local, temperature_c, pressure_bar, voltage_mean_v, "
            "rotation_mean_rpm, pieces_produced FROM silver.telemetry")
    machines = q("SELECT machine_code, commissioning_date, model, criticality FROM silver.machine").set_index(
        "machine_code")
    maint = q("SELECT maintenance_id, machine_code, maintenance_at, maintenance_type, duration_hours "
              "FROM silver.maintenance")
    # GLD-TZ (hypothèse à valider) : maintenance_at (UTC explicite) est comparée telle quelle aux heures locales.
    maint["maintenance_at"] = pd.to_datetime(maint["maintenance_at"], utc=True).dt.tz_convert(None)
    incidents = q("SELECT machine_code, occurred_at_local, severity FROM silver.incident")
    return {"silver_run_id": run, "tel": tel, "machines": machines, "maint": maint, "incidents": incidents}


def transform(src: dict) -> dict:
    tel = src["tel"]
    cutoff = tel["observed_at_local"].max() + r.H  # arrêté des données : fin de la dernière heure reçue
    gold = r.build_features(tel, src["machines"], src["maint"], src["incidents"])
    gold = gold.join(r.build_labels(gold, src["maint"], cutoff))
    part = r.assign_split(gold["prediction_at"])
    checks = leak_checks(gold, part, tel, cutoff)
    return {"gold": gold, "partition": part, "cutoff": cutoff, "checks": checks,
            "summary": summarize(gold, part, src["maint"])}


def leak_checks(gold: pd.DataFrame, part: pd.Series, tel: pd.DataFrame, cutoff: pd.Timestamp) -> list[dict]:
    """Revue des fuites (artefact G), exécutée à chaque construction."""
    out = []
    # 1. Recalcul indépendant « as of t » sur un échantillon : seuls les relevés observés dans [t-6h, t) comptent.
    sample = gold.sample(300, random_state=0)
    tel_i = tel.set_index(["machine_code", "observed_at_local"]).sort_index()
    bad = 0
    for _, row in sample.iterrows():
        t = row["prediction_at"]
        w = tel_i.loc[row["machine_code"]].loc[t - pd.Timedelta(hours=6): t - r.H, "temperature_c"].astype(float)
        exp = w.mean() if w.notna().sum() >= r.MIN_POINTS_6H else np.nan
        got = row["temperature_c_mean_6h"]
        bad += not ((np.isnan(exp) and np.isnan(got)) or abs(exp - got) < 1e-9)
    out.append({"controle": "features recalculées as of t (300 lignes, fenêtre [t-6h, t))", "ok": bad == 0,
                "detail": f"{bad} écart(s)"})
    # 2. Aucune colonne interdite parmi les entrées du modèle.
    leaked = set(r.NOT_FEATURES) & set(r.NUM_FEATURES + r.CAT_FEATURES)
    out.append({"controle": "clés, label et dates absentes des features", "ok": not leaked, "detail": str(leaked or "")})
    # 3. Labels utilisés : tous mûrs à la date d'arrêté.
    used = gold["label"].notna()
    late = int((gold.loc[used, "label_mature_at"] > cutoff).sum())
    out.append({"controle": "labels 0/1 mûrs (t+H+C <= arrêté)", "ok": late == 0, "detail": f"{late} ligne(s)"})
    # 4. Une partition ne voit pas la suivante : label mûr avant la frontière.
    for name, bound in r.SPLIT_BOUNDS.items():
        m = used & (part == name)
        cross = int((gold.loc[m, "label_mature_at"] > pd.Timestamp(bound)).sum())
        out.append({"controle": f"{name} : t+H+C <= {bound} (purge)", "ok": cross == 0, "detail": f"{cross} ligne(s)"})
    # 5. Unicité de la clé.
    dup = int(gold.duplicated(["machine_code", "prediction_at"]).sum())
    out.append({"controle": "clé (machine_code, prediction_at) unique", "ok": dup == 0, "detail": f"{dup} doublon(s)"})
    return out


def summarize(gold: pd.DataFrame, part: pd.Series, maint: pd.DataFrame) -> dict:
    by = pd.crosstab(part, gold["label_status"])
    events = {p: sorted(int(x) for x in gold.loc[(part == p) & (gold.label == 1), "label_event_id"].unique())
              for p in ("train", "validation", "test")}
    react = maint[maint.maintenance_type == "reactive"]
    registry = []
    for _, e in react.sort_values("maintenance_at").iterrows():
        rows = gold[gold.label_event_id == e.maintenance_id]
        registry.append({"maintenance_id": int(e.maintenance_id), "machine_code": e.machine_code,
                         "event_at": e.maintenance_at, "lignes_positives": len(rows),
                         "partition": ", ".join(sorted(part[rows.index].unique())) or "aucune (non mûr ou purge)"})
    return {"rows": len(gold), "status_by_partition": by.to_dict(orient="index"),
            "distinct_events_by_partition": events, "label_registry": registry}


def publish(conn: Connection, run_id: UUID, gold: pd.DataFrame, part: pd.Series) -> None:
    conn.execute(delete(gm.split_assignment))
    conn.execute(delete(gm.observation))
    cols = [c.name for c in gm.observation.columns if c.name != "gold_run_id"]
    df = gold[cols].astype(object).where(gold[cols].notna(), None)
    rows = [{**x, "gold_run_id": run_id} for x in df.to_dict("records")]
    for i in range(0, len(rows), 5000):
        conn.execute(insert(gm.observation), rows[i:i + 5000])
    sp = pd.DataFrame({"machine_code": gold.machine_code, "prediction_at": gold.prediction_at,
                       "split_version": r.SPLIT_VERSION, "partition": part}).to_dict("records")
    for i in range(0, len(sp), 5000):
        conn.execute(insert(gm.split_assignment), sp[i:i + 5000])


def write_artifacts(run_id: UUID, manifest: dict, res: dict) -> Path:
    out = ARTIFACTS / str(run_id)
    out.mkdir(parents=True, exist_ok=True)
    snap = write_snapshot(res["gold"].assign(partition=res["partition"]))
    manifest["snapshot"] = {"path": str(snap), "sha256": hashlib.sha256(snap.read_bytes()).hexdigest(),
                            "rows": len(res["gold"])}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False, default=str), "utf-8")
    pd.DataFrame(res["summary"]["label_registry"]).to_csv(out / "label_registry.csv", index=False)
    pd.DataFrame(res["checks"]).to_csv(out / "leak_checks.csv", index=False)
    md = report_md(manifest, res)
    (out / "rapport.md").write_text(md, "utf-8")
    (ARTIFACTS / "rapport_latest.md").write_text(md, "utf-8")
    return out


def write_snapshot(df: pd.DataFrame, path: Path = SNAPSHOT) -> Path:
    """Parquet typé, ordre stable (même Silver + même code = mêmes octets), relu avant d'être déclaré écrit."""
    df = df.sort_values(["machine_code", "prediction_at"]).reset_index(drop=True)
    df = df.astype({c: "string" for c in ["machine_code", "label_status", "partition", *r.CAT_FEATURES]})
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, engine="pyarrow", index=False)
    back = pd.read_parquet(path, engine="pyarrow")
    if back.shape != df.shape or back.dtypes.to_dict() != df.dtypes.to_dict():
        raise BuildError(f"snapshot Parquet relu différent : {path}")
    return path


def report_md(manifest: dict, res: dict) -> str:
    s = res["summary"]
    st = list(r.LABEL_STATUSES)
    lines = [f"# Rapport Gold — construction {manifest['gold_run_id']}", "",
             f"- Silver lu : `{manifest['silver_run_id']}` · règles `{r.GOLD_RULES_VERSION}` · découpage "
             f"`{r.SPLIT_VERSION}` · code `{manifest['code_version']}` · statut **{manifest['status']}**",
             f"- H = {r.HORIZON_H} h · C = {r.CONSOLIDATION_H} h · exclusion avant panne = {r.PRE_EVENT_EXCL_H} h · "
             f"purge = {r.PURGE_H} h · arrêté des données : {res['cutoff']}",
             f"- Snapshot : `{manifest.get('snapshot', {}).get('path', '')}` "
             f"(SHA-256 `{manifest.get('snapshot', {}).get('sha256', '')[:16]}…`)", "",
             "## Lignes par partition et statut de label", "",
             "| Partition | " + " | ".join(st) + " |", "| --- |" + " ---: |" * len(st)]
    for p, d in s["status_by_partition"].items():
        lines.append(f"| {p} | " + " | ".join(str(d.get(x, 0)) for x in st) + " |")
    lines += ["", "## Pannes distinctes par partition", "", "| Partition | Pannes | maintenance_id |",
              "| --- | ---: | --- |"]
    for p, ids in s["distinct_events_by_partition"].items():
        lines.append(f"| {p} | {len(ids)} | {', '.join(map(str, ids))} |")
    lines += ["", "## Revue des fuites (bloquante)", "", "| Contrôle | OK | Détail |", "| --- | --- | --- |"]
    lines += [f"| {c['controle']} | {'oui' if c['ok'] else '**non**'} | {c['detail']} |" for c in res["checks"]]
    lines += ["", "Détails : `label_registry.csv` (une ligne par panne), `leak_checks.csv`, `manifest.json`.", ""]
    return "\n".join(lines)


def run(check: bool = False) -> dict:
    engine = create_engine(os.environ["DATABASE_URL"])
    run_id, started = uuid4(), datetime.now(UTC)
    with engine.connect() as conn:
        src = read_silver(conn)
        manifest = {"gold_run_id": str(run_id), "silver_run_id": str(src["silver_run_id"]),
                    "rules_version": r.GOLD_RULES_VERSION, "split_version": r.SPLIT_VERSION,
                    "config": {"horizon_h": r.HORIZON_H, "consolidation_h": r.CONSOLIDATION_H,
                               "pre_event_excl_h": r.PRE_EVENT_EXCL_H, "purge_h": r.PURGE_H,
                               "split_bounds": r.SPLIT_BOUNDS, "features": r.NUM_FEATURES + r.CAT_FEATURES},
                    "code_version": git_version(), "started_at": started.isoformat(),
                    "status": "CHECK" if check else "RUNNING"}
        res = transform(src)
        manifest.update(cutoff=res["cutoff"], checks=res["checks"], summary=res["summary"])
        failed = [c["controle"] for c in res["checks"] if not c["ok"]]
        if failed:
            raise BuildError(f"contrôles anti-fuite en échec : {failed}")
        if check:
            return manifest
        conn.execute(insert(gm.build_run), {"gold_run_id": run_id, "silver_run_id": src["silver_run_id"],
                                            "rules_version": r.GOLD_RULES_VERSION, "started_at": started,
                                            "status": "RUNNING"})
        conn.commit()
        try:
            publish(conn, run_id, res["gold"], res["partition"])
            manifest["status"] = "SUCCEEDED"
        except Exception as e:
            conn.rollback()
            manifest.update(status="FAILED", error=str(e))
            raise
        finally:
            manifest["ended_at"] = datetime.now(UTC).isoformat()
            if manifest["status"] == "SUCCEEDED":
                manifest["artifacts"] = str(write_artifacts(run_id, manifest, res))
            conn.execute(update(gm.build_run).where(gm.build_run.c.gold_run_id == run_id).values(
                status=manifest["status"], ended_at=datetime.now(UTC),
                summary=json.dumps(manifest, ensure_ascii=False, default=str)))
            conn.commit()  # contenu Gold + statut publiés ensemble
    return manifest


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--check", action="store_true", help="calcule et contrôle, n'écrit rien")
    a = p.parse_args()
    try:
        manifest = run(a.check)
    except BuildError as e:
        print(f"ARRÊT : {e}", file=sys.stderr)
        sys.exit(1)
    print(f"gold_run_id={manifest['gold_run_id']} silver_run_id={manifest['silver_run_id']} "
          f"status={manifest['status']} lignes={manifest['summary']['rows']}")
    for c in manifest["checks"]:
        print(f"  [{'ok' if c['ok'] else 'ÉCHEC'}] {c['controle']} — {c['detail']}")
    if manifest.get("artifacts"):
        print(f"  artefacts : {manifest['artifacts']} · snapshot : {manifest['snapshot']['path']}")


if __name__ == "__main__":
    main()
