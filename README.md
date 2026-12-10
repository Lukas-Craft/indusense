# Indusense — ingestion Bronze (PostgreSQL, SQLAlchemy, Alembic)

TP de la formation « Concevoir et implémenter une solution d'IA » (Aelion) : charger les données brutes
du cas Indusense (prédiction de pannes machines) dans le schéma PostgreSQL `bronze`, sans perte ni conversion,
avec un registre des lots et un rapport d'ingestion vérifiable.

| Source | Structure | Table | Lignes |
| --- | --- | --- | ---: |
| `datas/telemetry.csv` | CSV | `bronze.telemetry` | 135 626 |
| `datas/releves_incidents.csv` | CSV | `bronze.releves_incidents` | 1 245 |
| `datas/machine.sql` | `INSERT INTO machine` | `bronze.machine` | 15 |
| `datas/machine.sql` | `INSERT INTO maintenance` | `bronze.maintenance` | 115 |
| une exécution | — | `bronze.ingestion_batch` | 1 par lot |

**Explications détaillées (choix, transactions, RGPD, réponses aux questions du TP) :** [`docs/EXPLICATIONS.md`](docs/EXPLICATIONS.md)

**Stratégie Silver et pipeline d'ingestion répétée (préparation, non implémenté) :** [`docs/STRATEGIE_SILVER.md`](docs/STRATEGIE_SILVER.md)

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
alembic/            migration 0001 : schéma bronze + tables
notebooks/01_bronze.ipynb   cellules A→E (mêmes fonctions que le Makefile)
tests/              pytest sans base
```

## Lancer

**Windows, en un clic :** Docker Desktop démarré + `uv` installé, puis double-clic sur `run.cmd`
(démarre PostgreSQL, lance les tests, la migration, l'ingestion et le rapport).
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
make test
```

pgAdmin : <http://localhost:8080> (identifiants `GUI_EMAIL` / `GUI_PASSWORD` du Compose).

## Données et RGPD

Le dossier `datas/` n'est **pas versionné** : `releves_incidents.csv` contient des noms et badges
d'opérateurs. Ils sont conservés tels quels en Bronze (base locale) mais masqués (`***`) dans tous les
exemples du notebook, du rapport et des journaux d'erreurs ; la pseudonymisation relève de Silver.

## Points à valider avant Silver

Listés en fin de rapport et détaillés dans [`docs/STRATEGIE_SILVER.md`](docs/STRATEGIE_SILVER.md) : fuseau horaire,
valeurs plafonnées, `related_incident_id` qui pointe vers une autre machine (24 cas sur 25), badges partagés,
`pieces_produced` au-dessus de la capacité horaire.
