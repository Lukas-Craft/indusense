# Indusense — pipeline de données Bronze → Silver (PostgreSQL, SQLAlchemy, Alembic)

TP de la formation « Concevoir et implémenter une solution d'IA » (Aelion), cas Indusense (prédiction de pannes
machines). Un seul dépôt, qui s'enrichit d'un TP à l'autre ; chaque rendu est figé par un tag Git.

| TP | Date | Contenu | Tag | Documentation |
| --- | --- | --- | --- | --- |
| 1 — Bronze | 10/12 | Données brutes dans `bronze`, sans perte ni conversion ; registre des lots, rapport | `tp1-bronze` | [`docs/EXPLICATIONS.md`](docs/EXPLICATIONS.md) |
| 2 — Silver | 11/12 | Modèle **3FN** typé dans `silver`, lignage `batch_id` + `row_checksum`, journal des transformations, déduplication motivée, registre des absences | `tp2-silver` | [`docs/SILVER.md`](docs/SILVER.md) |

Le Silver dérive d'un **lot Bronze choisi explicitement** et d'une **version de règles** (`silver-rules-v1`). Chaque
ligne Silver remonte à sa ou ses lignes Bronze (lot, rang, empreinte), et chaque transformation, suppression,
(non-)imputation et déduplication est tracée en base et dans `artifacts/silver/<silver_run_id>/`.

**Rapport de la dernière construction Silver :** [`artifacts/silver/rapport_latest.md`](artifacts/silver/rapport_latest.md)

## TP 1 — Bronze

| Source | Structure | Table | Lignes |
| --- | --- | --- | ---: |
| `datas/telemetry.csv` | CSV | `bronze.telemetry` | 135 626 |
| `datas/releves_incidents.csv` | CSV | `bronze.releves_incidents` | 1 245 |
| `datas/machine.sql` | `INSERT INTO machine` | `bronze.machine` | 15 |
| `datas/machine.sql` | `INSERT INTO maintenance` | `bronze.maintenance` | 115 |
| une exécution | — | `bronze.ingestion_batch` | 1 par lot |

**Explications détaillées (choix, transactions, RGPD, réponses aux questions du TP) :** [`docs/EXPLICATIONS.md`](docs/EXPLICATIONS.md)

**Stratégie Silver et pipeline d'ingestion répétée (préparation du TP 2) :** [`docs/STRATEGIE_SILVER.md`](docs/STRATEGIE_SILVER.md)

**Rapport du dernier lot :** [`artifacts/bronze/rapport_latest.md`](artifacts/bronze/rapport_latest.md)
(copie du dernier `rapport_<batch_id>.md` généré ; tous les rapports restent dans `artifacts/bronze/`).

## Contrat Bronze

- Chaque champ source `x` donne trois colonnes : `x` (`TEXT`, valeur d'origine), `x__orthogonal`
  (`int` / `float` / `bool` / `text`) et `x__semantic` (`IDENTIFIER` / `NUMBER` / `DATETIME` / `CATEGORIAL` /
  `FREE_TEXT` / `UNKNOWN`). Les types sont des **hypothèses** documentées (règles `rules-v1`), jamais des conversions.
- Colonnes techniques : `batch_id` (UUID, FK vers `ingestion_batch`), `source_record_index`, `row_checksum`
  (SHA-256 du tableau JSON des valeurs source, convention `json-values-v1`), `completeness_ratio`.
  Clé primaire `(batch_id, source_record_index)`.
- `""` reste `""`, `NULL` SQL reste `NULL`, `"NULL"` reste une chaîne. Aucune suppression ni déduplication.
- Le SQL source n'est **jamais exécuté** : les `INSERT` sont lus avec `sqlglot` ; son DDL n'est pas repris.
- Insertion ORM par paquets de 1 000 ; un paquet en échec est annulé puis rejoué ligne par ligne en savepoint ;
  les lignes fautives vont dans `artifacts/bronze/errors_<batch_id>.jsonl` (rang + catégorie, jamais la valeur).
  Statut du lot : `SUCCEEDED`, `PARTIAL` ou `FAILED`.

## Structure

```text
bronze/models.py    contrat de sources + modèles SQLAlchemy (5 tables)
bronze/infer.py     règles de typage, checksum, complétude
bronze/ingest.py    lecture CSV / INSERT SQL, ingestion par lots, mode --check
bronze/report.py    rapport Markdown d'un lot chargé
silver/models.py    modèles SQLAlchemy du schéma silver (3FN + traçabilité)
silver/rules.py     règles versionnées + fonctions de conversion pures
silver/build.py     construction Silver depuis un lot, rapprochement, artefacts, mode --check
alembic/            migrations 0001 (bronze) et 0002 (silver)
notebooks/01_bronze.ipynb   cellules A→E (mêmes fonctions que le Makefile)
notebooks/02_silver.ipynb   étapes A→H du Silver (mêmes fonctions que le Makefile)
tests/              pytest sans base
```

## Lancer

**Windows, en un clic :** Docker Desktop démarré + `uv` installé, puis double-clic sur `run.cmd`
(démarre PostgreSQL, lance les tests, les migrations, l'ingestion, le rapport et la construction Silver).
`stop.cmd` arrête et nettoie tout (conteneurs, base, images Docker, environnement Python, caches) après confirmation ;
le code, `datas/`, `.env` et les rapports sont conservés.

Sinon, avec `make` (prérequis : Python ≥ 3.13, `uv`, Docker) :

```bash
cp .env.example .env              # identifiants du Compose du formateur + DATABASE_URL
mkdir datas                       # y copier telemetry.csv, releves_incidents.csv, machine.sql
make install
make db-up                        # clone .docker (PostgreSQL 15 + pgAdmin) et le démarre
make migrate                      # alembic upgrade head
make bronze-check                 # lecture + contrôles, sans écriture
make bronze                       # nouveau lot
make report                       # artifacts/bronze/rapport_<batch_id>.md
make silver-check batch=latest    # construction Silver calculée et contrôlée, sans écriture
make silver-build batch=latest    # ou batch=<UUID> ; artifacts/silver/<silver_run_id>/
make test
```

pgAdmin : <http://localhost:8080> (identifiants `GUI_EMAIL` / `GUI_PASSWORD` du Compose).

## Données et RGPD

Le dossier `datas/` n'est **pas versionné** : `releves_incidents.csv` contient des noms et badges
d'opérateurs. Ils sont conservés tels quels en Bronze (base locale) mais masqués (`***`) dans tous les
exemples du notebook, du rapport et des journaux d'erreurs ; Silver ne les reprend pas (règle RGPD-01, minimisation).

## TP 2 — Silver

| Table `silver.*` | Rôle |
| --- | --- |
| `machine`, `telemetry`, `incident`, `maintenance` | Faits et référentiel typés, une ligne par objet |
| `incident_type` (+ `incident_type_ref`) | Types d'un incident (multi-étiquettes, 1FN) |
| `maintenance_type`, `shift` | Références issues de dépendances fonctionnelles vérifiées (3FN) |
| `telemetry_source` | Lignes Bronze → observation (1 à 3 sources par observation) |
| `build_run`, `transformation_log`, `transformation_event` | Construction, journal des règles, détail par cellule |
| `dedup_decision`, `missing_value` | Décisions de déduplication motivées, registre des absences (aucune imputation) |

Résultat sur le lot de référence : 135 626 lignes de télémétrie → 134 280 observations (1 340 groupes consolidés,
1 346 lignes absorbées et toutes liées), 1 245 incidents, 115 maintenances, 15 machines ; rapprochement sans écart.
Choix du modèle, règles et questions métier ouvertes : [`docs/SILVER.md`](docs/SILVER.md).
