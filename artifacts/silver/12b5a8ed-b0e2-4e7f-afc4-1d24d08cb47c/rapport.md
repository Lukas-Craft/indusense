# Rapport Silver — construction 12b5a8ed-b0e2-4e7f-afc4-1d24d08cb47c

- Lot Bronze : `e3411ac8-0040-426d-98d9-adb2e1b9909e` (statut SUCCEEDED)
- Règles : `silver-rules-v1` · code : `cae8692` · statut : **SUCCEEDED**
- Début / fin (UTC) : 2026-12-11T11:52:14.844588+00:00 → 2026-12-11T11:52:38.987814+00:00

## Bilan de rapprochement

| Table | Lignes Bronze lues | Lignes Silver | Lignes Bronze liées | Groupes dédupliqués | Lignes absorbées |
| --- | ---: | ---: | ---: | ---: | ---: |
| machine | 15 | 15 | 15 | 0 | 0 |
| telemetry | 135626 | 134280 | 135626 | 1340 | 1346 |
| incident | 1245 | 1245 | 1245 | 0 | 0 |
| maintenance | 115 | 115 | 115 | 0 | 0 |

Toute ligne Bronze est liée à une ligne Silver (lineage `bronze_batch_id`, `source_record_index`, `row_checksum`) ; aucune n'est supprimée.

## Journal des transformations

| Règle | Nature | Cible | Entrées | Touchées | Échecs | Validation |
| --- | --- | --- | ---: | ---: | ---: | --- |
| ABS-01 | absence | toutes colonnes | 2847 | 2847 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| TYP-01 | typage | silver.telemetry.{mesure} NUMERIC(10,3) | 542504 | 539657 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| TYP-02 | typage | INTEGER / SMALLINT | 137016 | 137016 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| TYP-03 | typage | silver.maintenance.duration_hours NUMERIC(6,2) | 115 | 115 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| TYP-04 | typage | silver.machine.commissioning_date DATE | 15 | 15 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| TPS-01 | temps | silver.telemetry.observed_at_local TIMESTAMP | 135626 | 135626 | 0 | hypothèse — à valider par le métier |
| TPS-02 | temps | silver.incident.occurred_at_local TIMESTAMP | 1245 | 1245 | 0 | hypothèse — à valider par le métier |
| TPS-03 | temps | silver.maintenance.maintenance_at TIMESTAMPTZ | 115 | 115 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| IDN-01 | identifiant | machine_code (FK -> silver.machine) | 136871 | 136871 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| CAT-01 | normalisation_valeur | silver.machine.criticality | 15 | 0 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| CAT-02 | normalisation_valeur | silver.maintenance.maintenance_type | 115 | 0 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| NRM-01 | 3FN | silver.maintenance_type.action_type | 115 | 115 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| NRM-02 | suppression_colonne | (non reprise) | 115 | 115 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| NRM-03 | suppression_colonne | silver.shift (référence) | 1245 | 1245 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| NRM-04 | 3FN | silver.incident_type | 11205 | 11205 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| RGPD-01 | suppression_colonne | (non reprises) | 1245 | 1245 | 0 | hypothèse — à valider par le métier |
| LNK-01 | identifiant | silver.maintenance.related_incident_id (FK) | 25 | 24 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| DED-02 | dedup | silver.telemetry | 0 | 0 | 0 | vérifié sur les données (contrôle bloquant dans le build) |
| DED-01 | dedup | silver.telemetry | 2686 | 1346 | 0 | hypothèse — à valider par le métier |
| IMP-00 | imputation | silver.missing_value | 537120 | 0 | 0 | vérifié sur les données (contrôle bloquant dans le build) |

## Absences (IMP-00 : aucune imputation)

| Mesure | Cellules NULL | Séquences | Plus courte (h) | Plus longue (h) |
| --- | ---: | ---: | ---: | ---: |
| temperature_c | 882 | 115 | 4 | 15 |
| pressure_bar | 981 | 126 | 4 | 12 |
| voltage_mean_v | 0 | 0 | 0 | 0 |
| rotation_mean_rpm | 948 | 123 | 4 | 12 |

Détails : `transformation_log.csv`, `transformation_events.csv`, `dedup_log.csv`, `missing_values.csv` dans ce dossier, et tables `silver.*` correspondantes.
