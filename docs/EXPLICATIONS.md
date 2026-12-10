# Explications du projet — Bronze Indusense

Ce document explique **ce que fait chaque partie du projet et pourquoi**, pour qu'un formateur ou un autre
stagiaire puisse relire, rejouer et critiquer le travail. Le mode d'emploi rapide est dans le [README](../README.md).

Sommaire : [1. Contexte](#1-contexte) · [2. Flux](#2-le-flux-de-bout-en-bout) · [3. Contrat](#3-le-contrat-des-sources) ·
[4. Tables](#4-structure-dune-table-bronze) · [5. Empreinte](#5-lempreinte-row_checksum) ·
[6. Complétude](#6-la-complétude) · [7. Typage](#7-le-typage-proposé) · [8. Lecture](#8-lecture-des-sources) ·
[9. Transactions](#9-ingestion-et-transactions) · [10. Rapport](#10-le-rapport) · [11. Alembic](#11-schéma-et-migrations-alembic) ·
[12. RGPD](#12-rgpd-et-données-personnelles) · [13. Tester](#13-lancer-et-vérifier) ·
[14. Question 5](#14-réponses-à-la-question-métier-section-7) · [15. Limites](#15-limites-connues-et-suite-silver)

---

## 1. Contexte

**Objectif métier d'Indusense :** anticiper un arrêt non planifié d'une machine (fabrication de vis) dans les 48 h,
à partir de la télémétrie, des incidents et de l'historique de maintenance.

**Architecture *medallion* :**

| Couche | Rôle | Ce projet |
| --- | --- | --- |
| **Bronze** | Copie fidèle et traçable de ce qui a été reçu | **oui** |
| Silver | Valeurs converties, absences et doublons arbitrés, données personnelles pseudonymisées | non (étape suivante) |
| Gold | Séries sur 48 h par machine, cible « arrêt non planifié », jeux d'entraînement | non |

Règle d'or du Bronze : **on ne corrige rien, on ne convertit rien, on ne supprime rien**, mais on peut tout
retracer : quel fichier, quelle ligne, quel lot, quelle empreinte. Toute décision métier (une température vide
vaut-elle « inconnue » ? deux relevés à la même heure sont-ils un doublon ?) est repoussée en Silver, où elle sera
documentée.

## 2. Le flux de bout en bout

```text
datas/telemetry.csv ─────────┐
datas/releves_incidents.csv ─┼─► lecture (csv / sqlglot) ─► typage proposé par colonne (infer.py)
datas/machine.sql ───────────┘                │
                                              ▼
                       pour chaque ligne : valeurs TEXT + 2 types par champ
                                           + row_checksum + completeness_ratio
                                              │
                                              ▼
                 insertion ORM par paquets de 1 000 ─► bronze.telemetry / releves_incidents / machine / maintenance
                                              │
                    ┌─────────────────────────┼──────────────────────────────┐
                    ▼                         ▼                              ▼
          bronze.ingestion_batch   artifacts/bronze/errors_<lot>.jsonl   artifacts/bronze/rapport_<lot>.md
          (1 ligne par exécution)  (lignes refusées, sans leur valeur)   (python -m bronze.report)
```

| Fichier | Rôle |
| --- | --- |
| `bronze/models.py` | Contrat des sources (`SOURCES`) + modèles SQLAlchemy des 5 tables |
| `bronze/infer.py` | Règles de typage, empreinte de ligne, complétude (fonctions pures, testées) |
| `bronze/ingest.py` | Lecture CSV et SQL, ingestion par lots, journal d'erreurs, mode `--check` |
| `bronze/report.py` | Rapport Markdown d'un lot **réellement chargé** en base |
| `alembic/` | Migration `0001` : schéma `bronze` + tables |
| `notebooks/01_bronze.ipynb` | Cellules A→E du TP, qui appellent **les mêmes fonctions** que le Makefile |
| `tests/test_bronze.py` | Tests sans base : empreinte, complétude, typage, CSV mal formé, `NULL` SQL |
| `run.cmd` / `run.ps1` / `stop.cmd` | Lancement et nettoyage en un clic sous Windows |
| `Makefile` | Mêmes étapes pour macOS / Linux |

Le notebook et `make bronze` n'ont qu'**un seul code d'ingestion** : le notebook sert à montrer et à contrôler,
pas à dupliquer la logique.

## 3. Le contrat des sources

`SOURCES` dans `bronze/models.py` est la **seule source de vérité** des noms de champs, dans leur ordre.
Les modèles, la lecture, l'empreinte et le rapport en dépendent : un en-tête CSV qui ne correspond pas
exactement au contrat **arrête le lot** (statut `FAILED`) au lieu d'être deviné.

| Source | Structure lue | Table | Lignes | Champs |
| --- | --- | --- | ---: | ---: |
| `datas/telemetry.csv` | CSV | `bronze.telemetry` | 135 626 | 7 |
| `datas/releves_incidents.csv` | CSV | `bronze.releves_incidents` | 1 245 | 18 |
| `datas/machine.sql` | `INSERT INTO machine` | `bronze.machine` | 15 | 8 |
| `datas/machine.sql` | `INSERT INTO maintenance` | `bronze.maintenance` | 115 | 9 |

**Un fichier SQL peut produire plusieurs tables.** `machine.sql` contient du DDL (`CREATE TABLE`, index,
contraintes) et deux `INSERT`. Le DDL décrit le **système d'origine**, pas notre Bronze : on ne le reprend pas.
Les colonnes `created_at` / `updated_at` existent dans ce DDL mais ne figurent dans aucun `INSERT` : elles n'ont
pas de valeur source, donc elles ne sont pas ingérées (on n'invente pas les valeurs par défaut).

## 4. Structure d'une table Bronze

Pour chaque champ source `x`, trois colonnes :

| Colonne | Type PostgreSQL | Contenu |
| --- | --- | --- |
| `x` | `TEXT` (nullable) | la valeur **exacte** de la source |
| `x__orthogonal` | `TEXT NOT NULL` | type technique proposé : `int`, `float`, `bool`, `text` |
| `x__semantic` | `TEXT NOT NULL` | rôle proposé : `IDENTIFIER`, `NUMBER`, `DATETIME`, `CATEGORIAL`, `FREE_TEXT`, `UNKNOWN` |

Plus quatre colonnes techniques :

| Colonne | Rôle |
| --- | --- |
| `batch_id` | UUID du lot, clé étrangère vers `bronze.ingestion_batch` |
| `source_record_index` | rang de la ligne dans sa source (1 = première ligne de données, en-tête exclu) |
| `row_checksum` | empreinte SHA-256 des valeurs source (section 5) |
| `completeness_ratio` | part des champs non vides (section 6) |

**Clé primaire `(batch_id, source_record_index)`.** Si on réingère le même fichier, on obtient un **nouveau lot** :
les mêmes valeurs dans deux lots sont deux observations Bronze distinctes. Rien n'est écrasé.

Exemple réel (ligne 110 de `telemetry.csv`, vue dans pgAdmin) :

```text
machine_id=MACH-01 (text/IDENTIFIER)  timestamp=2025-06-05 11:00:00 (text/DATETIME)
temperature_c=49.682 (float/NUMBER)   pressure_bar=201.408   voltage_mean_v=227.76
rotation_mean_rpm=""  ← vide, conservé tel quel, pas NULL, pas 0 ; le type de la colonne reste float/NUMBER
pieces_produced=49 (int/NUMBER)
source_record_index=110  completeness_ratio=0.85714 (6/7)
row_checksum=00eac2d0d24e46a348d31f490a68987df005ba9ed0229830dc92e171487d06fd
```

`ingestion_batch` contient : `batch_id`, `datetime` (début UTC), `ended_at`, `total_duration` (secondes),
`status` et `sources_summary` (JSON : par table, fichier, taille, encodage, SHA-256 du fichier, début, fin,
durée, lignes lues / insérées / en erreur, types proposés par colonne).

## 5. L'empreinte (`row_checksum`)

```python
payload = json.dumps(values, ensure_ascii=False, separators=(",", ":"))   # valeurs source, dans l'ordre du contrat
row_checksum = sha256(payload.encode("utf-8")).hexdigest()
```

- **Pourquoi du JSON ?** Il distingue `null` (NULL SQL), `""` (vide), `"NULL"` (texte), `"0"` et `"001"`.
  Une simple concaténation `"a" + "b"` confondrait `["ab", ""]` et `["a", "b"]`.
- **Pourquoi seulement les valeurs source ?** Sans `batch_id` ni types, la même ligne a la même empreinte dans tous
  les lots. Silver pourra ainsi repérer les copies potentielles **et** vérifier le contenu.
- **Ce n'est pas une « somme » numérique**, c'est une empreinte. Deux empreintes identiques signalent une copie
  potentielle ; en Bronze, cela ne déclenche **aucune** suppression.
- Convention versionnée `json-values-v1`, écrite dans chaque lot : si on change la règle, on change la version.

On peut la recalculer à la main pour vérifier une ligne (c'est ce qui a été fait pour la ligne 110 ci-dessus).

## 6. La complétude

`completeness_ratio = champs non vides / champs source`, arrondi à 5 décimales.

- Seuls `""` (CSV vide) et `NULL` SQL comptent comme absents.
- `"NA"`, `"0"`, `"NULL"` sont **présents** tant qu'aucune règle métier ne dit le contraire.
- Ce n'est **pas** un indice de fiabilité : une ligne complète peut contenir une valeur aberrante.

Résultat sur `telemetry` : 132 798 lignes à 7/7, 2 809 à 6/7, 19 à 5/7.

## 7. Le typage proposé

Les types sont des **hypothèses documentées**, jamais des conversions : `timestamp` reste du texte en Bronze.
Une seule paire `(orthogonal, sémantique)` est proposée **par colonne** (pas par cellule), puis contrôlée sur
**toutes** les valeurs non vides.

Règles `rules-v1` (`bronze/infer.py`), la première qui s'applique gagne :

| Règle | Condition | Proposition |
| --- | --- | --- |
| R1 | nom en `_id`, `_code`, `_badge` | `text` / `IDENTIFIER` (même si ce ne sont que des chiffres) |
| R2 | toutes les valeurs sont des dates / heures ISO | `text` / `DATETIME` |
| R3 | toutes les valeurs dans `{0, 1, true, false}` | `bool` / `CATEGORIAL` |
| R4 | toutes entières | `int` / `NUMBER` |
| R5 | toutes décimales (ou entières) | `float` / `NUMBER` |
| R6 | texte, 20 valeurs distinctes au plus | `text` / `CATEGORIAL` |
| R7 | texte avec espaces, plus de 20 valeurs distinctes | `text` / `FREE_TEXT` |
| R8 | sinon | `text` / `UNKNOWN` |

**Une contradiction n'est jamais masquée par la majorité :** si au moins 90 % des valeurs sont, par exemple,
numériques mais pas toutes, la colonne passe en `text` / `UNKNOWN`, les valeurs contradictoires sont listées
et la colonne est signalée pour revue humaine (`needs_review`). C'est testé dans `tests/test_bronze.py`.

Résultat : aucune colonne contradictoire dans les fichiers fournis. Points que les règles ne peuvent pas trancher
(listés en fin de rapport) :

- `severity` : proposé `int` / `NUMBER`, mais 4 niveaux d'une échelle ordinale → plutôt `CATEGORIAL` ordonné, à confirmer ;
- fuseau horaire : absent de `telemetry.timestamp` et de `date` + `time`, présent (`+00`) dans `maintenance_at` ;
- 15 `operator_name` distincts pour 10 `operator_badge` : l'association nom ↔ badge n'est pas bijective.

## 8. Lecture des sources

**CSV — `csv.reader`, pas `pandas.read_csv`.** pandas convertirait `""` en `NaN`, `"001"` en `1`, `"46.348"` en
flottant : c'est exactement ce que le Bronze doit éviter. On lit en UTF-8 avec `newline=""`, puis :

- en-têtes dupliqués ou différents du contrat → **le lot échoue** (on ne devine pas les colonnes) ;
- ligne de mauvaise largeur → **cette ligne** est journalisée (`csv_width`) et le lot finit `PARTIAL`.

**SQL — `sqlglot`, jamais exécuté.** Le fichier est analysé (`sqlglot.parse(..., read="postgres")`) ; seuls les
`INSERT INTO t (colonnes) VALUES (...)` composés de littéraux sont acceptés. Une expression calculée ou un
`INSERT ... SELECT` lève une erreur explicite. Exécuter le SQL reçu serait dangereux (`DROP`, fonctions…) et
reprendrait le schéma d'origine.

- `NULL` SQL → `None` → `NULL` dans la colonne `TEXT` (90 `related_incident_id` dans `maintenance`) ;
- la chaîne `'NULL'` resterait le texte `"NULL"` ;
- un booléen SQL devient `"true"` / `"false"`.

**Encodage** : détecté sur le fichier entier (`US-ASCII` pour la télémétrie, `UTF-8` pour les deux autres) ;
un fichier ni ASCII ni UTF-8 fait échouer le lot.

## 9. Ingestion et transactions

Déroulé de `python -m bronze.ingest` (fonction `run()`) :

1. **Un `uuid4()` par exécution.** La ligne `ingestion_batch` est créée en `RUNNING` et **commitée tout de suite** :
   même si le programme plante ensuite, la trace du lot existe et finit en `FAILED`.
2. Pour chaque table : lecture, typage des colonnes, puis construction des objets ORM ligne par ligne.
3. **Paquets de 1 000 objets** : `session.add_all(...)` puis `commit()`. Un paquet = une transaction.
4. **Si un paquet échoue :**
   - `rollback()` du paquet. Sur PostgreSQL, après une erreur SQL, la transaction est « abortée » : un simple
     `try/except` ne suffit pas, toute instruction suivante serait refusée ;
   - on rejoue le paquet **ligne par ligne**, chacune dans un savepoint (`session.begin_nested()`) ;
   - les lignes valides sont insérées, les fautives vont dans `errors_<batch_id>.jsonl`.
   On n'ouvre pas 135 626 savepoints systématiquement : c'est coûteux. On ne les utilise que pour isoler une erreur.
5. **Statut final :**
   - `SUCCEEDED` : toutes les lignes lues sont insérées ;
   - `PARTIAL` : des lignes sont en erreur, **et** elles sont toutes journalisées ;
   - `FAILED` : exception, ou une ligne lue n'est ni insérée ni journalisée (`lues ≠ insérées + erreurs`).
   Un lot `PARTIAL` ne doit pas passer en Silver sans examen.

Le journal d'erreurs contient lot, fichier, table, rang et catégorie (`csv_width`, `db_insert:DataError`…),
**jamais la valeur** : elle peut contenir du texte libre ou des données d'opérateur.

**Test fait :** une ligne trop courte + une ligne contenant un octet NUL (refusé par PostgreSQL) ajoutées à une
copie du CSV → lot `PARTIAL`, 2 erreurs journalisées, les 135 626 autres lignes insérées.

**`--check`** fait toute la lecture, le typage et les empreintes **sans rien écrire** : à lancer avant un vrai lot.

## 10. Le rapport

`python -m bronze.report [batch_id]` lit **la base** (pas les fichiers) pour le lot demandé et produit
`artifacts/bronze/rapport_<batch_id>.md`, recopié dans `rapport_latest.md` (lien fixe du README), avec :

- par table : fichier, taille, encodage, SHA-256 du fichier, début / fin / durée, lignes lues / insérées / en erreur,
  répartition de la complétude, nombre de lignes partageant leur empreinte avec une autre ;
- un dictionnaire des colonnes : type SQL réel, types proposés, règle appliquée, non vides, vides `""`, `NULL`,
  valeurs distinctes, et pour les `NUMBER` seulement min / max / moyenne / médiane (calculés **à la lecture**,
  rien n'est converti en base, valeurs non convertibles comptées) ; pour les `DATETIME`, uniquement les bornes ;
- un contrôle `lues = insérées + erreurs` et une comparaison avec le comptage en base ;
- les règles de lecture, d'empreinte, de typage et les points à valider.

Pas de moyenne sur un identifiant ou une catégorie. Les exemples de `operator_name`, `operator_badge` et `comment`
sont masqués (`***`).

## 11. Schéma et migrations (Alembic)

- **Seul Alembic modifie le schéma** : jamais de `Base.metadata.create_all()`.
- `alembic/env.py` lit l'URL dans `DATABASE_URL` (fichier `.env`, non versionné), **pas** dans `alembic.ini`.
- `include_name` limite l'autogénération aux tables attendues du schéma `bronze` : Alembic ne proposera jamais
  de supprimer d'autres tables de la base.
- **Migration `0001` :** son squelette a été autogénéré, puis complété à la main avec
  `CREATE SCHEMA IF NOT EXISTS bronze` (l'autogénération ne sait pas créer un schéma absent). Le `downgrade`
  supprime les tables dans l'ordre inverse (clés étrangères vers `ingestion_batch`), puis le schéma.
  Vérifié : `upgrade` → `downgrade` → `upgrade`, puis `alembic check` sans écart.
- Les évolutions suivantes passeront par `make migration m="..."`, **avec relecture** du fichier généré.

**Piège trouvé dans l'exemple du TP.** Dans `IngestionBatch`, l'attribut s'appelle `datetime` : dans le corps de la
classe, il masque le type `datetime`. L'annotation suivante, `Mapped[datetime | None]`, est alors mal interprétée et
`ended_at` sort en `NOT NULL` dans la migration, alors que la colonne doit pouvoir rester vide pendant un lot
`RUNNING`. Correction : `import datetime as dt` et `Mapped[dt.datetime | None]`.

## 12. RGPD et données personnelles

`releves_incidents.csv` contient des **données personnelles** (`operator_name`, `operator_badge`) et du
**texte libre** (`comment`), qui peut en contenir aussi.

| Mesure | Où |
| --- | --- |
| `datas/` n'est **pas versionné** : aucune donnée source sur GitHub | `.gitignore` |
| `.env` (identifiants) n'est pas versionné ; `.env.example` contient les valeurs par défaut du Compose du formateur | `.gitignore` |
| Exemples masqués `***` dans l'inventaire, le typage, le rapport et le notebook | `SENSITIVE_FIELDS` dans `models.py` |
| Le journal d'erreurs ne contient jamais de valeur | `ErrorLog` dans `ingest.py` |
| En Bronze, les valeurs sont conservées telles quelles, dans une base **locale** | principe de fidélité |
| Pseudonymisation (ex. badge → identifiant haché) et minimisation | **à faire en Silver** |

Le nom de l'opérateur est-il seulement utile pour prédire une panne ? Probablement pas : c'est une question de
minimisation à poser avant Silver.

## 13. Lancer et vérifier

**Windows :** Docker Desktop démarré, `uv` installé (`winget install astral-sh.uv`), puis double-clic sur
`run.cmd`. Le script démarre PostgreSQL + pgAdmin, attend la base, lance les tests, la migration, l'ingestion et le
rapport. `stop.cmd` arrête et nettoie tout (après confirmation), en gardant le code, `datas/`, `.env` et les rapports.

**macOS / Linux :** `make install db-up migrate bronze report` (détail dans le README).

**Données :** copier `telemetry.csv`, `releves_incidents.csv` et `machine.sql` dans `datas/`. Elles ne sont pas
dans le repo, voir section 12.

Résultat attendu :

```text
5 passed
batch_id=… status=SUCCEEDED
  bronze.telemetry             lues= 135626 insérées= 135626 erreurs=  0
  bronze.releves_incidents     lues=   1245 insérées=   1245 erreurs=  0
  bronze.machine               lues=     15 insérées=     15 erreurs=  0
  bronze.maintenance           lues=    115 insérées=    115 erreurs=  0
```

**Contrôles de la section 7 dans pgAdmin** (<http://localhost:8080>, serveur `db:5432`) :

```sql
select batch_id, status, total_duration from bronze.ingestion_batch;
-- 135 626 / 1 245 / 15 / 115 pour un lot (filtrer par batch_id s'il y en a plusieurs)
select count(*) from bronze.telemetry where batch_id = '<lot>';
-- fidélité : '46.348' de type text ; 894 vides "" et 0 NULL ; 90 NULL SQL en maintenance
select temperature_c, pg_typeof(temperature_c) from bronze.telemetry order by source_record_index limit 1;
select count(*) filter (where temperature_c = '') vides, count(*) filter (where temperature_c is null) nulls from bronze.telemetry;
select count(*) from bronze.maintenance where related_incident_id is null;
```

## 14. Réponses à la question métier (section 7)

**Pourquoi une température absente ne doit-elle pas devenir 0 avant la prédiction ?**
0 °C est une mesure, et une mesure extrême pour une machine qui tourne autour de 48 °C. Le modèle apprendrait
qu'une chute brutale de température précède (ou non) une panne, alors qu'il s'agit d'un capteur muet. De plus, les
absences ne sont pas aléatoires : sur MACH-01, `rotation_mean_rpm` manque plusieurs heures de suite
(5 juin 2025, 11 h → 14 h). Une absence peut elle-même être un signal : un capteur qui décroche avant une panne.
Silver doit la représenter explicitement (valeur manquante + indicateur, ou interpolation **justifiée**), jamais
la masquer.

**Quel effet aurait une réingestion du même fichier ?**
Un **nouveau lot** (nouveau `batch_id`) : toutes les lignes sont présentes deux fois en Bronze, avec les mêmes
`row_checksum`. Rien n'est écrasé et rien n'est supprimé. C'est à Silver de choisir le lot de référence et
d'écarter les copies, en s'appuyant sur l'empreinte et le SHA-256 du fichier stocké dans `sources_summary`.

À distinguer des **doublons horaires** déjà présents dans la télémétrie : 1 346 lignes en trop sur 1 340 couples
(machine, heure). Leurs empreintes sont toutes différentes : ce ne sont pas des copies exactes, mais deux relevés
différents pour la même heure. C'est encore un arbitrage pour Silver (moyenne ? premier ? dernier ?).

## 15. Limites connues et suite (Silver)

- Une source est gardée en mémoire le temps d'inférer les types (8 Mo de CSV, aucun problème ici) ; au-delà de
  quelques centaines de Mo, il faudrait deux lectures en flux. Signalé en commentaire `shortcut:` dans `ingest.py`.
- Insertion ORM : environ 13 s pour la télémétrie sous Linux, environ 35 s sous Docker Desktop (Windows). Un `COPY`
  serait bien plus rapide, mais le TP demande l'ORM.
- Les règles de typage sont simples et explicables. Elles se trompent sur `severity` (ordinal), et le choix
  `FREE_TEXT` / `CATEGORIAL` dépend d'un seuil arbitraire (20 valeurs distinctes).
- Pas de `pandera` : il est optionnel dans le TP et inutile pour une simple conservation brute.

**À faire en Silver :** convertir les types validés ; fixer un fuseau commun ; arbitrer les vides, les doublons
horaires et les lots réingérés ; pseudonymiser les opérateurs ; garder `batch_id`, `source_record_index` et
`row_checksum` comme lien vers le Bronze. **Gold :** séries de 48 h par machine et cible « arrêt non planifié »
(maintenance `reactive`), sans confondre date d'ingestion et date de mesure.
