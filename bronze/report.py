"""Rapport Markdown d'un lot Bronze réellement chargé.

Usage : python -m bronze.report [batch_id]   (par défaut : dernier lot)
"""

import json
import os
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

from bronze.infer import infer_column
from bronze.ingest import ARTIFACTS, mask
from bronze.models import SENSITIVE_FIELDS, SOURCES

# Hypothèses relues à la main : ce que les règles automatiques ne peuvent pas trancher.
POINTS_A_VALIDER = [
    "`releves_incidents.severity` : proposé `int` / `NUMBER`, mais 4 niveaux d'une échelle "
    "ordinale ; à confirmer en `CATEGORIAL` ordonné avec le métier.",
    "`telemetry.timestamp`, `releves_incidents.date` + `time` : aucun fuseau dans la source ; "
    "`maintenance.maintenance_at` porte `+00`. Fuseau commun à fixer en Silver.",
    "`releves_incidents.operator_name` / `operator_badge` : nombres de valeurs distinctes différents "
    "(voir dictionnaire) ; association nom ↔ badge à clarifier. Données personnelles : à pseudonymiser en Silver.",
    "`releves_incidents.type_*` : drapeaux `0/1` proposés `bool` / `CATEGORIAL`.",
    "`maintenance.maintenance_id` : uniquement des chiffres, conservé `text` / `IDENTIFIER`.",
    "`machine.created_at` / `updated_at` existent dans le DDL d'origine mais ne figurent dans aucun "
    "`INSERT` : non ingérés (pas de valeur source).",
]


def fr(x: float, d: int = 3) -> str:
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


def n(x: int) -> str:
    return f"{x:,}".replace(",", " ")


def _column_rows(table: str, df: pd.DataFrame, summary_cols: dict, sql_types: dict) -> list[str]:
    rows = []
    for field in SOURCES[table]["fields"]:
        s = df[field]
        info = summary_cols[field]
        nulls = int(s.isna().sum())
        empty = int((s == "").sum())
        present = s[s.notna() & (s != "")]
        stats = ["—"] * 4
        conv = "—"
        if info["semantic"] == "NUMBER":
            num = pd.to_numeric(present, errors="coerce")
            conv = n(int(num.isna().sum()))
            num = num.dropna()
            if len(num):
                stats = [fr(num.min()), fr(num.max()), fr(num.mean()), fr(num.median())]
        elif info["semantic"] == "DATETIME" and len(present):
            stats[:2] = [present.min(), present.max()]  # formats ISO : ordre texte = ordre chronologique
        example = mask(field, present.iloc[0]) if len(present) else "—"
        rows.append(
            f"| `{field}` | {sql_types[field]} | {info['orthogonal']} | {info['semantic']} | {info['rule']} "
            f"| {n(len(present))} | {n(empty)} | {n(nulls)} | {n(present.nunique())} | {conv} "
            f"| {' | '.join(stats)} | `{example}` |"
        )
    return rows


def build_report(batch_id: str | None = None) -> Path:
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.connect() as cx:
        q = "select * from bronze.ingestion_batch "
        q += "where batch_id = :b" if batch_id else "order by datetime desc limit 1"
        batch = cx.execute(text(q), {"b": batch_id}).mappings().one()
        summary = json.loads(batch["sources_summary"])
        batch_id = str(batch["batch_id"])

        lines = [
            f"# Rapport d'ingestion Bronze — lot `{batch_id}`",
            "",
            f"- Statut : **{batch['status']}**",
            f"- Début / fin (UTC) : {batch['datetime']:%Y-%m-%d %H:%M:%S} → {batch['ended_at']:%Y-%m-%d %H:%M:%S}",
            f"- Durée totale : {fr(float(batch['total_duration']))} s",
            f"- Empreinte de ligne : SHA-256, convention `{summary['checksum_version']}` "
            "(tableau JSON ordonné des seules valeurs source, `separators=(',', ':')`, UTF-8)",
            f"- Typage : règles `{summary['infer_version']}` (détail en fin de rapport) — "
            "**hypothèses**, aucune conversion des valeurs conservées",
            "- Absence : seuls `\"\"` (CSV vide) et `NULL` SQL comptent comme absents ; "
            "`\"NA\"`, `\"0\"`, `\"NULL\"` restent des valeurs présentes",
            "",
        ]

        controls = []
        for table, s in summary["tables"].items():
            fields = SOURCES[table]["fields"]
            df = pd.read_sql(
                text(f"select {', '.join(fields)}, completeness_ratio, row_checksum "
                     f"from bronze.{table} where batch_id = :b"),
                cx, params={"b": batch_id},
            )
            sql_types = dict(cx.execute(text(
                "select column_name, upper(data_type) from information_schema.columns "
                "where table_schema='bronze' and table_name=:t"), {"t": table}).all())
            db_count = len(df)
            ok = s["read"] == s["inserted"] + s["failed"] and db_count == s["inserted"]
            controls.append(
                f"| `bronze.{table}` | {n(s['read'])} | {n(s['inserted'])} | {n(s['failed'])} "
                f"| {n(db_count)} | {'OK' if ok else '**ÉCART**'} |"
            )
            dup_rows = int(df["row_checksum"].duplicated(keep=False).sum())
            ratio = df["completeness_ratio"].value_counts().sort_index(ascending=False)
            k = len(fields)
            lines += [
                f"## bronze.{table}",
                "",
                f"- Source : `{s['file']}` ({s['structure']})",
                f"- Taille : {n(s['size_bytes'])} octets ; encodage : {s['encoding']} ; "
                f"SHA-256 fichier : `{s['file_sha256'][:16]}…`",
                f"- Début / fin : {s['started_at'][:19]} → {s['ended_at'][:19]} UTC ; durée : {fr(s['duration_s'])} s",
                f"- Lignes lues : {n(s['read'])} ; insérées : {n(s['inserted'])} ; en erreur : {n(s['failed'])} ; "
                f"champs source : {k}",
                f"- Complétude : " + " ; ".join(
                    f"{n(c)} à {round(float(r) * k)}/{k}" for r, c in ratio.items()),
                f"- Lignes partageant leur empreinte avec une autre (copies potentielles, conservées) : {n(dup_rows)}",
                "",
                "| Colonne | SQL | Orthogonal | Sémantique | Règle | Non vides | Vides `\"\"` | NULL | Distinctes "
                "| Non convertibles | Min | Max | Moyenne | Médiane | Exemple |",
                "| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
                *_column_rows(table, df, s["columns"], sql_types),
                "",
            ]
            review = [f for f, c in s["columns"].items() if c["needs_review"]]
            if review:
                lines += [f"Colonnes signalées pour revue : {', '.join(f'`{f}`' for f in review)}.", ""]

    lines += [
        "## Contrôles de cohérence",
        "",
        "| Table | Lues | Insérées | Erreurs | Lignes en base (ce lot) | lues = insérées + erreurs |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
        *controls,
        "",
        "Min / max / moyenne / médiane : calculés **à la lecture** sur les valeurs présentes convertibles "
        "(`n` = non vides) ; rien n'est converti en base. Pour `DATETIME`, seules les bornes sont données. "
        f"Exemples masqués (`***`) pour : {', '.join(f'`{f}`' for f in sorted(SENSITIVE_FIELDS))}.",
        "",
        "## Règles de lecture",
        "",
        "- CSV : `csv.reader`, `newline=\"\"`, UTF-8 ; en-tête comparé au contrat (ordre, doublons) ; "
        "une ligne de largeur incorrecte est journalisée en erreur, jamais corrigée.",
        "- SQL : `sqlglot` (dialecte postgres), seuls les `INSERT INTO t (colonnes) VALUES (...)` "
        "à littéraux sont lus ; le SQL source n'est jamais exécuté ; `NULL` SQL → `NULL`, distinct de `\"NULL\"`.",
        "- Aucune suppression ni déduplication en Bronze ; chaque exécution crée un nouveau `batch_id`.",
        "",
        "## Règles de typage",
        "",
        "```text",
        (infer_column.__doc__ or "").strip(),
        "```",
        "",
        "## Points à valider",
        "",
        *[f"- {p}" for p in POINTS_A_VALIDER],
        "",
    ]
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    out = ARTIFACTS / f"rapport_{batch_id}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    # nom fixe : le README pointe toujours vers le dernier rapport généré
    (ARTIFACTS / "rapport_latest.md").write_text("\n".join(lines), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(build_report(sys.argv[1] if len(sys.argv) > 1 else None))
