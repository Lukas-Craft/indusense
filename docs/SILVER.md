# Silver Indusense — modèle 3FN, traçabilité et décisions

> TP du 11 décembre : passer de Bronze à Silver. Le Silver est en **3ᵉ forme normale**, alimenté par **un lot Bronze
> choisi explicitement**. Chaque ligne Silver garde le `batch_id` et le `row_checksum` de sa ou ses lignes Bronze.
> Toutes les transformations, suppressions et (non-)imputations sont tracées, et chaque ligne dédupliquée est
> journalisée avec son motif.

Sommaire : [1. Choix du modèle](#1-choix-du-modèle-de-données) · [2. Schéma](#2-schéma) ·
[3. Dictionnaire](#3-dictionnaire) · [4. Traçabilité](#4-traçabilité-bronze--silver) ·
[5. Règles](#5-règles-de-transformation-silver-rules-v1) · [6. Déduplication](#6-déduplication) ·
[7. Absences et imputation](#7-absences-et-imputation) · [8. Lancer](#8-lancer) · [9. Questions métier](#9-questions-ouvertes-pour-le-métier)

---

## 1. Choix du modèle de données

### Pourquoi la 3FN plutôt qu'une table large

Une table unique « télémétrie + machine » répèterait `model`, `production_line`, `location` et `criticality` sur
134 280 lignes. Une correction du référentiel demanderait alors 8 952 mises à jour par machine, avec un risque
d'incohérence. Silver sert de **référence propre** : chaque fait est stocké une seule fois, à l'endroit de l'objet
qu'il décrit. Les tables larges et dénormalisées pour le ML (features, fenêtres de 48 h) relèvent du **Gold**, et se
construisent par jointure.

### Comment j'ai appliqué les trois formes normales

| Forme | Exigence | Application |
| --- | --- | --- |
| **1FN** | Valeurs atomiques, pas de groupe répété | Les 9 drapeaux `type_*` d'un incident forment un groupe répété : ils deviennent `silver.incident_type`, une ligne par type. Une observation consolidée a **plusieurs** lignes Bronze sources : elles vont dans `silver.telemetry_source` plutôt que dans une liste. |
| **2FN** | Pas de dépendance à une partie de la clé | Toutes les clés composées (`telemetry_source`, `incident_type`, `missing_value`) ne portent que des attributs qui dépendent de la clé entière. |
| **3FN** | Pas de dépendance transitive entre attributs non clés | Les dépendances fonctionnelles ont été **mesurées sur les données**, puis traitées une par une (tableau ci-dessous). |

### Dépendances fonctionnelles vérifiées (lot de référence)

| Dépendance testée | Résultat sur les données | Décision |
| --- | --- | --- |
| `maintenance_type → action_type` | vraie sur 115/115 (`proactive → changement_programme`, `reactive → changement_suite_panne`) | `action_type` sort de `maintenance` vers **`silver.maintenance_type`** (NRM-01) |
| `(maintenance_type, component, related_incident_id) → description` | vraie sur 115/115 (`Remplacement programmé <component>` / `Intervention corrective après <incident>`) | `description` **non recopiée**, car reconstructible (NRM-02) |
| `heure de l'incident → shift` | vraie sur 1 245/1 245 (matin 6-13 h, après-midi 14-21 h, nuit 22-5 h) | `shift` non recopié, la règle est dans **`silver.shift`** (NRM-03) |
| `production_line → location` | **fausse** (Ligne-A est présente dans 3 ateliers) | aucune table « ligne » : ce sont deux attributs indépendants de la machine |
| `model → capacités` | **fausse** (InduPress-X2 : 7 capacités pour 7 machines) | les capacités restent sur `machine` |
| `operator_badge → operator_name` | **fausse** (5 badges partagés par 2 personnes) | pas de table opérateur : les données personnelles ne passent pas en Silver (RGPD-01) |
| `max_daily_capacity ≈ 16 × max_hourly_capacity_pieces` | approchée (770 contre 768), mais pas exacte | les deux colonnes sont conservées ; question posée au métier |

Les DF « vraies » sont des **contrôles bloquants** dans `silver/build.py` : si un futur lot les viole, la
construction s'arrête au lieu de perdre de l'information en silence.

### Identifiants

- `machine_code` (texte) est la clé naturelle et stable du référentiel. Le `machine_id` de la télémétrie et des
  incidents y est **rapproché** après contrôle : tout orphelin arrête le build (IDN-01). Aucune ligne ne peut donc
  disparaître à cause d'une jointure interne.
- `telemetry_id` est une clé technique **déterministe** : le rang de `(machine_code, observed_at_local)`. Le même lot
  avec les mêmes règles produit les mêmes identifiants, ce qui rend le Silver reproductible.
- `UNIQUE(machine_code, observed_at_local)` est posée **parce que** la règle de déduplication DED-01 a été décidée et
  versionnée, conformément à la consigne.

## 2. Schéma

```mermaid
erDiagram
    MACHINE ||--o{ TELEMETRY : "machine_code"
    MACHINE ||--o{ INCIDENT : "machine_code"
    MACHINE ||--o{ MAINTENANCE : "machine_code"
    MAINTENANCE_TYPE ||--o{ MAINTENANCE : "maintenance_type"
    INCIDENT |o--o{ MAINTENANCE : "related_incident_id"
    INCIDENT ||--o{ INCIDENT_TYPE : "incident_id"
    INCIDENT_TYPE_REF ||--o{ INCIDENT_TYPE : "type_code"
    TELEMETRY ||--|{ TELEMETRY_SOURCE : "1 à 3 lignes Bronze"
    TELEMETRY ||--o| DEDUP_DECISION : "si plusieurs sources"
    TELEMETRY ||--o{ MISSING_VALUE : "mesure absente"
    BRONZE_TELEMETRY ||--|| TELEMETRY_SOURCE : "batch_id, source_record_index"
    BRONZE_MACHINE ||--|| MACHINE : "lineage"
    BRONZE_RELEVES_INCIDENTS ||--|| INCIDENT : "lineage"
    BRONZE_MAINTENANCE ||--|| MAINTENANCE : "lineage"
    BUILD_RUN ||--o{ TRANSFORMATION_LOG : "silver_run_id"
    BUILD_RUN ||--o{ TRANSFORMATION_EVENT : "silver_run_id"
    BRONZE_INGESTION_BATCH ||--o{ BUILD_RUN : "bronze_batch_id"
```

`SHIFT` est une table de référence isolée : elle contient la règle heure → équipe et se joint sur l'heure.

## 3. Dictionnaire

### Données

| Table | Granularité | Clé | Colonnes (type) | FK |
| --- | --- | --- | --- | --- |
| `machine` | 1 machine | `machine_code` | `commissioning_date` DATE, `max_daily_capacity` INT, `max_hourly_capacity_pieces` INT, `model`, `production_line`, `location`, `criticality` ∈ {LOW, MEDIUM, HIGH} | lignage → `bronze.machine` |
| `telemetry` | 1 observation (machine, heure locale) | `telemetry_id` ; unique (`machine_code`, `observed_at_local`) | `observed_at_local` TIMESTAMP **sans fuseau**, `temperature_c` (°C), `pressure_bar` (bar), `voltage_mean_v` (V), `rotation_mean_rpm` (tr/min) NUMERIC(10,3), `pieces_produced` INT | `machine_code` → `machine` |
| `telemetry_source` | 1 ligne Bronze de télémétrie | (`bronze_batch_id`, `source_record_index`) | `row_checksum` CHAR(64) | → `bronze.telemetry`, `telemetry_id` → `telemetry` |
| `incident` | 1 incident | `incident_id` | `occurred_at_local` TIMESTAMP, `severity` SMALLINT ordinal (1-5) | `machine_code` → `machine` ; lignage → `bronze.releves_incidents` |
| `incident_type` | 1 type d'un incident | (`incident_id`, `type_code`) | — | → `incident`, → `incident_type_ref` |
| `incident_type_ref` | 1 type possible | `type_code` | `source_column` (colonne Bronze d'origine) | — |
| `maintenance` | 1 intervention | `maintenance_id` | `maintenance_at` TIMESTAMPTZ, `component`, `duration_hours` NUMERIC(6,2) | `machine_code` → `machine`, `maintenance_type` → `maintenance_type`, `related_incident_id` → `incident` (facultatif) ; lignage → `bronze.maintenance` |
| `maintenance_type` | 1 type d'intervention | `maintenance_type` | `action_type` (unique) | — |
| `shift` | 1 équipe | `shift_code` | `start_hour`, `end_hour` (inclus ; la nuit passe minuit) | — |

**Lignage 1-1** (`machine`, `incident`, `maintenance`) : chaque ligne porte `bronze_batch_id`, `source_record_index`
et `row_checksum`. La FK composée vers la table Bronze garantit que la ligne source existe. Le couple
(`bronze_batch_id`, `source_record_index`) est une clé candidate (UNIQUE), donc le checksum, qui en dépend, ne viole pas
la 3FN.

### Traçabilité

| Table | Granularité | Contenu |
| --- | --- | --- |
| `build_run` | 1 construction | `silver_run_id`, `bronze_batch_id` (FK → `bronze.ingestion_batch`), `rules_version`, dates, statut, résumé JSON (rapprochement) |
| `transformation_log` | 1 règle appliquée | nature, source, cible, description, exemple avant → après, lignes en entrée / touchées / en échec, justification, statut de validation |
| `transformation_event` | 1 cellule traitée hors cas trivial | table Bronze, `bronze_batch_id`, `source_record_index`, `row_checksum`, colonne, valeur avant, valeur après, issue (`vide_vers_null`, `conversion_echouee`, `moyenne_sur_valeurs_presentes`, `conflit_pieces_produced`) |
| `dedup_decision` | 1 groupe dédupliqué | règle, décision, nombre de sources, plus grand écart, **motivation rédigée** avec les écarts mesurés |
| `missing_value` | 1 mesure absente | cause, début et longueur de la séquence d'absence, décision (`non_imputee`) |

## 4. Traçabilité Bronze → Silver

Pour une ligne Silver donnée, on retrouve sa source exacte :

```sql
-- télémétrie : 1 observation -> ses 1 à 3 lignes Bronze, avec leur empreinte et leurs valeurs brutes
SELECT t.telemetry_id, s.bronze_batch_id, s.source_record_index, s.row_checksum, b.temperature_c AS brut
FROM silver.telemetry t
JOIN silver.telemetry_source s USING (telemetry_id)
JOIN bronze.telemetry b ON (b.batch_id, b.source_record_index) = (s.bronze_batch_id, s.source_record_index)
WHERE t.machine_code = 'MACH-01' AND t.observed_at_local = '2025-06-01 00:00';
```

Le contrôle de rapprochement est **bloquant** : pour chaque table, le nombre de lignes Bronze lues doit être égal au
nombre de lignes Bronze liées, et pour la télémétrie, `lues = observations Silver + lignes absorbées`.

| Table | Bronze lues | Silver | Bronze liées | Groupes dédupliqués | Lignes absorbées |
| --- | ---: | ---: | ---: | ---: | ---: |
| machine | 15 | 15 | 15 | 0 | 0 |
| telemetry | 135 626 | 134 280 | 135 626 | 1 340 | 1 346 |
| incident | 1 245 | 1 245 | 1 245 | 0 | 0 |
| maintenance | 115 | 115 | 115 | 0 | 0 |

## 5. Règles de transformation (`silver-rules-v1`)

Les règles sont déclarées dans `silver/rules.py` (`RULES`). Leurs comptes réels sont écrits à chaque construction
dans `silver.transformation_log` et dans `artifacts/silver/<run>/transformation_log.csv`. Les fonctions de conversion
sont pures et testées (`tests/test_silver.py`). Aucun prompt n'intervient pendant l'exécution.

| Règle | Nature | Décision | Statut |
| --- | --- | --- | --- |
| ABS-01 | absence | `''` → `NULL` **dans Silver seulement** ; « NA », « 0 » ou « NULL » ne sont pas des absences | vérifié |
| TYP-01 à TYP-04 | typage | texte → NUMERIC / INTEGER / DATE ; une valeur illisible est mise à NULL et donne lieu à un événement `conversion_echouee`, jamais à un zéro | vérifié |
| TPS-01 / TPS-02 | temps | télémétrie et incidents en TIMESTAMP **sans fuseau** : on n'attribue pas UTC arbitrairement | à valider |
| TPS-03 | temps | `maintenance_at` en TIMESTAMPTZ (décalage `+00` explicite) | vérifié |
| IDN-01 | identifiant | `machine_id` → `machine_code`, tout orphelin arrête le build | vérifié |
| CAT-01 / CAT-02 | normalisation de valeur | trim + casse, domaine fermé | vérifié (0 ligne modifiée sur ce lot) |
| NRM-01 à NRM-04 | 3FN | voir section 1 | vérifié |
| RGPD-01 | suppression | `operator_name`, `operator_badge`, `comment` non recopiés (minimisation) ; ils restent en Bronze | à valider |
| LNK-01 | identifiant | FK `related_incident_id` après contrôle d'existence ; 24 liens sur 25 visent une autre machine : anomalie **signalée**, pas corrigée | vérifié |
| DED-02 | dédup | copies strictes (même checksum) : une seule observation | vérifié (0 cas sur ce lot) |
| DED-01 | dédup | relevés multiples sur la même heure : moyenne (section 6) | à valider |
| IMP-00 | imputation | **aucune imputation** (section 7) | vérifié |

## 6. Déduplication

**Constat.** 1 340 couples (machine, heure) ont plusieurs lignes : 1 334 doubles et 6 triples, soit 1 346 lignes
de plus qu'une ligne par couple. Aucune n'est une copie stricte : les checksums sont tous différents.
`pieces_produced` est toujours identique dans un groupe, et le plus grand écart entre deux mesures est de **0,088**.

**Décision DED-01 (versionnée, à confirmer par le métier).** Une seule observation par machine et par heure, avec,
pour chaque mesure, la **moyenne des valeurs présentes**, arrondie au millième.

- **Pourquoi la moyenne plutôt que « garder la première ».** Rien n'indique quelle ligne est la bonne. Garder
  l'une ou l'autre serait un choix arbitraire. Avec des écarts inférieurs à 0,1, la moyenne ne change pas le signal.
- **Pourquoi consolider maintenant.** Une clé (machine, heure) unique évite de compter certaines heures deux fois
  dans les fenêtres glissantes du Gold.
- **Ce qui est conservé.** Toutes les lignes sources restent liées à l'observation (`telemetry_source`). La décision
  et sa motivation chiffrée sont dans `dedup_decision`. Le détail ligne par ligne (valeurs Bronze, puis valeurs
  Silver) est dans `artifacts/silver/<run>/dedup_log.csv`.
- **Garde-fous.** Si un groupe a des checksums identiques, il est classé `copie_exacte` (DED-02). Si
  `pieces_produced` diverge, la valeur est mise à NULL, le groupe est classé `consolide_avec_conflit` et un
  événement `conflit_pieces_produced` est créé par ligne. Une mesure vide dans un groupe n'entre pas dans la moyenne
  (elle n'est pas comptée comme un zéro) ; 4 cellules sont concernées et chacune donne un événement
  `moyenne_sur_valeurs_presentes`.

Exemple journalisé (MACH-01, 2025-06-01 00:00) : températures 46,348 et 46,332 → 46,340. Écarts max-min :
température 0,016 ; pression 0,003 ; tension 0,002 ; rotation 0,027.

## 7. Absences et imputation

**Décision IMP-00 : aucune imputation en Silver.** Les absences ne sont pas isolées : elles forment des séquences
de **4 à 15 heures consécutives** (115 séquences en température, 126 en pression, 123 en rotation). Ce sont des
pannes de capteur ou de collecte. Les combler effacerait un signal qui peut annoncer la panne à prédire. Le TP
demande aussi de rendre ces artefacts **avant** de remplacer le moindre `NULL`.

| Mesure | Cellules NULL en Silver | Cellules vides en Bronze | Écart |
| --- | ---: | ---: | --- |
| temperature_c | 882 | 894 | 12 vides absorbés par la consolidation (heure en double, les deux vides) ou complétés par l'autre relevé |
| pressure_bar | 981 | 995 | idem (14) |
| rotation_mean_rpm | 948 | 958 | idem (10) |

Chaque cellule NULL figure dans `silver.missing_value`, avec sa cause (`vide_source` ou `conversion_echouee`), le
début et la longueur de sa séquence. Chaque `''` Bronze devenu `NULL` figure dans `transformation_event`. Une
imputation éventuelle se décidera **par usage** (temps B du TP), dans une table d'estimations séparée des mesures et
accompagnée d'un indicateur `was_missing`.

## 8. Lancer

```bash
make migrate                         # 0001 bronze + 0002 silver
make silver-check batch=latest       # calcule et contrôle tout, n'écrit rien
make silver-build batch=<UUID>       # ou batch=latest (dernier lot SUCCEEDED)
```

- Un lot `FAILED` ou `RUNNING` est refusé. Un lot `PARTIAL` n'est accepté qu'avec `--accept-partial`, et ce choix
  est tracé dans le manifeste.
- Chaque construction remplace le contenu Silver dans **une seule transaction**. En cas d'échec, l'ancien Silver
  reste en place.
- Sorties dans `artifacts/silver/<silver_run_id>/` : `manifest.json` (lot, version des règles, commit, dates,
  statut, rapprochement), `rapport.md`, `transformation_log.csv`, `transformation_events.csv`, `dedup_log.csv` et
  `missing_values.csv`. `artifacts/silver/rapport_latest.md` contient la dernière construction.
- Deux constructions sur le même lot produisent un contenu `silver.telemetry` identique (vérifié par empreinte MD5).

## 9. Questions ouvertes pour le métier

| # | Question | Règle concernée |
| --- | --- | --- |
| 1 | Dans quel fuseau sont `timestamp` (télémétrie) et `date` + `time` (incidents) ? | TPS-01, TPS-02 |
| 2 | Deux relevés à la même heure : réémission, deuxième acquisition, autre capteur ? La moyenne est-elle acceptable ? | DED-01 |
| 3 | L'opérateur ou le commentaire servent-ils la prédiction ? Sinon, ils restent hors Silver. | RGPD-01 |
| 4 | Pourquoi `related_incident_id` vise-t-il une autre machine dans 24 cas sur 25 ? | LNK-01 |
| 5 | `max_daily_capacity` vaut-elle 16 × la capacité horaire (deux équipes de 8 h) ? | — |
| 6 | Valeurs plafonnées (80 °C, 1 100 / 1 900 tr/min, 242 V) : bornes de capteur ? | profilage / atypies |

Non traités dans cette étape : les boxplots et le registre d'atypies (section 4 de l'énoncé), et l'imputation
(temps B).
