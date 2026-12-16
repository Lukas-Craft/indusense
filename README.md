# Indusense — pipeline de données Bronze → Silver → Gold (PostgreSQL, SQLAlchemy, Alembic)

TP de la formation « Concevoir et implémenter une solution d'IA » (Aelion), cas Indusense (prédiction de pannes
machines). Un seul dépôt, qui s'enrichit d'un TP à l'autre ; chaque rendu est figé par un tag Git.

| TP | Date | Contenu | Tag | Documentation |
| --- | --- | --- | --- | --- |
| 1 — Bronze | 10/12 | Données brutes dans `bronze`, sans perte ni conversion ; registre des lots, rapport | `tp1-bronze` | [`docs/EXPLICATIONS.md`](docs/EXPLICATIONS.md) |
| 2 — Silver | 11/12 | Modèle **3FN** typé dans `silver`, lignage `batch_id` + `row_checksum`, journal des transformations, déduplication motivée, registre des absences | `tp2-silver` | [`docs/SILVER.md`](docs/SILVER.md) |
| 3 — Gold | 16/12 | Jeu d'apprentissage `gold` : une ligne par machine et par heure, features « as of t », label « panne dans 24 h » avec statuts (non mûr, censure…), découpage chronologique purgé, contrôles anti-fuite bloquants | `tp3-gold` | [`docs/GOLD.md`](docs/GOLD.md) |

Le Silver dérive d'un **lot Bronze choisi explicitement** et d'une **version de règles** (`silver-rules-v1`). Chaque
ligne Silver remonte à sa ou ses lignes Bronze (lot, rang, empreinte), et chaque transformation, suppression,
(non-)imputation et déduplication est tracée en base et dans `artifacts/silver/<silver_run_id>/`.

**Rapport de la dernière construction Silver :** [`artifacts/silver/rapport_latest.md`](artifacts/silver/rapport_latest.md)
· **Gold :** [`artifacts/gold/rapport_latest.md`](artifacts/gold/rapport_latest.md)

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
gold/rules.py       contrat Gold versionné : features « as of t », labels, découpage (fonctions pures)
gold/models.py      schéma gold : build_run, observation, split_assignment
gold/build.py       construction Gold depuis le dernier Silver, contrôles anti-fuite, artefacts, snapshot Parquet
gold/baseline.py    pipelines ajustés sur le train, comparés sur la validation (test gelé)
alembic/            migrations 0001 (bronze), 0002 (silver) et 0003 (gold)
notebooks/01_bronze.ipynb   cellules A→E (mêmes fonctions que le Makefile)
notebooks/02_silver.ipynb   étapes A→H du Silver (mêmes fonctions que le Makefile)
notebooks/03_gold.ipynb     étapes A→H du Gold (mêmes fonctions que le Makefile)
tests/              pytest sans base
```

## Lancer

**Windows, en un clic :** Docker Desktop démarré + `uv` installé, puis double-clic sur `run.cmd`
(démarre PostgreSQL, lance les tests, les migrations, l'ingestion, le rapport et les constructions Silver et Gold).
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
make gold-check                   # Gold calculé et contrôlé (anti-fuite), sans écriture
make gold-build                   # gold.* ; artifacts/gold/<gold_run_id>/ ; data/gold/gold.parquet
make gold-version                 # dvc add + dvc push du Parquet, puis commit du .dvc et tag gold-vN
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

## TP 3 — Gold

| Table `gold.*` | Rôle |
| --- | --- |
| `observation` | Une ligne par (machine, heure t) : 33 features calculées sur `[t-W, t)`, label « panne confirmée dans `(t, t+24 h]` », statut du label |
| `split_assignment` | Partition de chaque ligne (`split-v1`) : train / validation / test / purge |
| `build_run` | Construction : Silver lu, configuration, comptes, contrôles anti-fuite |

Cible : les 25 maintenances correctives (`changement_suite_panne`). Les incidents servent de features. 134 280 lignes,
dont 442 positives (25 pannes distinctes : 16 en train, 3 en validation, 6 en test). Les lignes non mûres,
censurées ou en cours de panne sont gardées avec leur statut, jamais forcées à 0. Aucun paramètre appris dans le Gold :
imputation, encodeur et scaler sont ajustés sur le train (`gold/baseline.py`, pas de SMOTE).
Le snapshot `data/gold/gold.parquet` est versionné par **DVC** (tag `gold-v1`) : Git garde le pointeur
`gold.parquet.dvc`, DVC garde les octets (cache + réserve `../dvc_store_indusense/`).
Choix, contrôles, versioning et questions métier : [`docs/GOLD.md`](docs/GOLD.md).
