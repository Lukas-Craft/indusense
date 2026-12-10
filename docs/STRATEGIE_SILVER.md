# Stratégie Silver et pipeline d'ingestion — Indusense

> Document de **préparation** : rien de ce qui suit n'est encore implémenté. Il anticipe les décisions de la couche
> Silver et la manière de rejouer les ingestions de façon fiable. Chaque décision s'appuie sur des **mesures faites
> sur les données réelles** du Bronze (section 1). Les points qui dépendent du métier sont listés en section 6.

Sommaire : [1. Ce que disent les données](#1-ce-que-disent-les-données) ·
[2. Hypothèses challengées](#2-hypothèses-challengées) · [3. Principes Silver](#3-principes-silver) ·
[4. Décisions par table](#4-décisions-par-table) · [5. Pipeline d'ingestion répétée](#5-pipeline-dingestion-répétée) ·
[6. Questions pour le métier](#6-questions-pour-le-métier) · [7. Vers Gold](#7-vers-gold) · [8. Plan de réalisation](#8-plan-de-réalisation)

---

## 1. Ce que disent les données

Mesures faites sur le lot Bronze de référence (137 001 lignes).

### Télémétrie

| Constat | Mesure | Conséquence pour Silver |
| --- | --- | --- |
| Grille horaire **complète** | 15 machines × 8 952 heures = 134 280 couples, tous présents | pas de reconstruction de grille à faire : une ligne par (machine, heure) |
| Relevés multiples sur une même heure | 1 346 lignes en trop sur 1 340 couples (au plus 3 relevés par couple) | à agréger, pas à supprimer à l'aveugle |
| Ces relevés sont **quasi identiques** | écart max 0,09 sur pression et rotation, médian 0,014 ; `pieces_produced` toujours identique | une moyenne ne change pas le signal : choix sans risque |
| Absences **groupées** | 115 trous en température, 126 en pression, 123 en rotation ; **tous durent au moins 3 h** (jusqu'à 15 h) | ce sont des pannes de capteur ou de collecte, pas du bruit : pas d'interpolation aveugle |
| Valeurs **plafonnées** | température à 80,000 (24 fois), rotation à 1 900 (93) et 1 100 (27), tension à 242,0 (12) | bornes de saturation des capteurs probables : la vraie valeur peut être au-delà |
| `pieces_produced` dépasse la capacité | 37 136 lignes au-dessus de `max_hourly_capacity_pieces` de la machine | soit la capacité n'est pas horaire, soit la mesure n'est pas par heure : **question métier** |
| Aucun fuseau | `timestamp` sans fuseau, alors que `maintenance_at` est en `+00` | fuseau commun à fixer avant toute jointure temporelle |

### Incidents et maintenance

| Constat | Mesure | Conséquence |
| --- | --- | --- |
| Toutes les machines sont connues | télémétrie et incidents ⊂ `machine.machine_code` | les jointures sur la machine sont sûres |
| Un incident peut avoir **2 types** | 15 incidents sur 1 245 | modèle multi-étiquettes, pas une colonne « type » unique |
| `severity` | valeurs 2 à 5 (336 / 704 / 167 / 38), jamais 1 | échelle ordinale, dont le niveau 1 n'apparaît jamais |
| Badges **partagés** | 15 noms pour 10 badges ; 5 badges utilisés par 2 opérateurs | le badge n'identifie pas une personne |
| Équipe cohérente avec l'heure | matin 6 h–13 h, après-midi 14 h–21 h, nuit 22 h–5 h | `shift` est dérivable de `time` : redondant |
| Maintenance | 90 `proactive` (changement programmé), 25 `reactive` (changement suite à panne) | **réactive = panne** : c'est la cible |
| Lien maintenance → incident | les 25 `related_incident_id` existent, mais **1 seul** concerne la même machine | le lien est **inexploitable en l'état** (voir section 2) |

## 2. Hypothèses challengées

L'exercice consistait aussi à « challenger » les premières intuitions. Voici celles que les données contredisent ou
nuancent :

| Intuition de départ | Ce que montrent les données | Décision |
| --- | --- | --- |
| « Les doublons horaires sont des copies, je garde la première ligne. » | Ce sont des relevés **différents** (empreintes toutes différentes), mais très proches. | Agréger par la **moyenne**, et garder le nombre de relevés (`n_readings`) comme trace. |
| « Les vides sont rares, j'interpole. » | Les vides forment **des blocs de 3 à 15 h**. Interpoler 15 h de température invente une courbe. | Pas d'interpolation en Silver. Indicateur `is_missing` ; le choix d'imputation se fait en Gold, mesuré par la performance du modèle. |
| « `related_incident_id` relie la panne à l'incident qui l'a causée. » | 24 liens sur 25 pointent vers **une autre machine**. | **Ne pas utiliser ce lien.** Relier incidents et pannes par (machine, fenêtre de temps), et signaler l'anomalie à la source. |
| « Le badge identifie l'opérateur. » | 5 badges servent à 2 personnes. | Pseudonymiser le **nom** (seul identifiant stable), et non le badge. Et d'abord se demander si l'opérateur est utile au modèle (minimisation). |
| « 80 °C est une température comme une autre. » | 80,000 pile, 24 fois, et c'est le maximum observé. | Ajouter `is_clipped` : la valeur réelle est ≥ 80. |
| « Une seule ingestion. » | Les données seront livrées et rechargées plusieurs fois. | Un pipeline idempotent (section 5). |

## 3. Principes Silver

1. **Silver = f(lot Bronze, version des règles).** On reconstruit Silver à partir d'un lot Bronze identifié, avec une
   version de règles identifiée (`silver_rules_version`). Même entrée et mêmes règles donnent le même résultat : Silver
   est **reproductible** et peut être reconstruit à tout moment.
2. **On ne consomme que des lots Bronze `SUCCEEDED`.** Un lot `PARTIAL` doit être relu et accepté explicitement.
3. **Lignage conservé.** Chaque ligne Silver garde `bronze_batch_id` et la liste de ses `source_record_index` (plusieurs
   en cas d'agrégation), ce qui permet de remonter à la ligne exacte du fichier.
4. **Typage réel.** Les types proposés en Bronze et validés par un humain (`types_valides.yaml`) deviennent de vrais
   types PostgreSQL (`TIMESTAMPTZ`, `NUMERIC`, `SMALLINT`, `BOOLEAN`).
5. **On marque, on ne corrige pas en silence.** Chaque arbitrage laisse une colonne d'indicateur (`is_missing_*`,
   `is_clipped_*`, `n_readings`) et une ligne dans le rapport Silver.
6. **Minimisation RGPD.** Seules les colonnes utiles au cas d'usage passent en Silver. Les données personnelles sont
   pseudonymisées ou supprimées.

## 4. Décisions par table

### `silver.telemetry_hourly` — une ligne par (machine, heure)

| Colonne | Règle |
| --- | --- |
| `machine_code` | `machine_id`, renommé pour s'aligner sur `silver.machine` |
| `measured_at` | `TIMESTAMPTZ` ; fuseau **à confirmer** (hypothèse : UTC, comme `maintenance_at`) |
| `temperature_c`, `pressure_bar`, `voltage_mean_v`, `rotation_mean_rpm` | `NUMERIC`, **moyenne** des relevés de l'heure ; `NULL` si tous sont vides |
| `pieces_produced` | `INTEGER` ; identique entre relevés, contrôlé (l'écart est un échec) |
| `is_missing_<mesure>` | `true` si la mesure est vide pour l'heure |
| `is_clipped_<mesure>` | `true` si la valeur est égale à une borne de saturation (à confirmer avec le métier) |
| `n_readings` | 1 à 3 relevés agrégés |
| `bronze_batch_id`, `source_record_indexes` | lignage |

Contrôles : 134 280 lignes ; unicité (machine, heure) ; aucune heure manquante dans la grille ; valeurs dans les
plages physiques plausibles.

### `silver.incident`

| Décision | Détail |
| --- | --- |
| `occurred_at` | `date` + `time` → `TIMESTAMPTZ` (même hypothèse de fuseau) |
| `severity` | `SMALLINT`, documenté comme **ordinal** (2 à 5) ; jamais traité comme une distance |
| `type_*` | `BOOLEAN` ; plus une table longue `silver.incident_type(incident_id, type)` pour les 15 incidents multi-types |
| `shift` | supprimé (dérivable de l'heure) ou contrôlé contre l'heure |
| `operator_name` | remplacé par `operator_key` = HMAC-SHA256(nom, clé secrète hors du repo). Pas un hash simple : avec 15 noms, il se retrouverait par essai |
| `operator_badge` | supprimé, sauf besoin métier (badges partagés) |
| `comment` | conservé seulement si l'on prévoit d'en tirer des catégories ; sinon supprimé (texte libre = risque RGPD) |

### `silver.maintenance`

- `maintenance_at` → `TIMESTAMPTZ` ; `duration_hours` → `NUMERIC` ; `is_failure = maintenance_type = 'reactive'`.
- `related_incident_id` : conservé **tel quel**, avec `related_incident_same_machine BOOLEAN` pour rendre l'anomalie
  visible ; **non utilisé** pour construire la cible.

### `silver.machine`

- `commissioning_date` → `DATE` ; capacités → `INTEGER` ; `criticality` → catégorie ordonnée `LOW < MEDIUM < HIGH`.
- Ajout possible : `age_days` au moment de la mesure (calculé en Gold, pas figé en Silver).

### Rapport Silver

Comme pour Bronze : comptes avant et après, nombre de lignes agrégées, de vides, de valeurs plafonnées, de liens
incohérents, et version des règles. Un écart inattendu arrête le pipeline.

## 5. Pipeline d'ingestion répétée

Les données ne seront pas livrées une seule fois. Le pipeline doit pouvoir tourner **autant de fois qu'on veut**
sans créer de doublons involontaires, et dire à chaque fois ce qu'il a fait.

### 5.1 Étapes

```text
  datas/inbox/  ──►  [1. détecter]  ──►  [2. Bronze]  ──►  [3. valider]  ──►  [4. Silver]  ──►  [5. Gold]
  (dépôt des        SHA-256 de          ingestion        lot SUCCEEDED ?   reconstruit       features +
   livraisons)      chaque fichier,     actuelle         contrôles OK ?    depuis le lot     cible 48 h
                    déjà vu ?                            sinon : arrêt     validé
                         │
                         └── déjà ingéré ─► rien à faire (log « skip »)
```

### 5.2 Idempotence : relancer ne doit rien casser

| Situation | Comportement voulu | Mécanisme |
| --- | --- | --- |
| Même fichier redéposé | **ignoré** | SHA-256 du fichier comparé à `sources_summary` des lots `SUCCEEDED` (déjà stocké aujourd'hui) |
| Nouvelle version d'un fichier | nouveau lot Bronze | SHA-256 différent |
| Lot Bronze `PARTIAL` ou `FAILED` | Silver **n'est pas** reconstruit | une porte de validation en étape 3 |
| Relance de Silver | même résultat | Silver = f(lot, version des règles) ; écriture dans une table temporaire puis bascule atomique (`ALTER TABLE ... RENAME` dans une transaction) |
| Réingestion volontaire (correction) | autorisée | option `--force`, tracée dans `ingestion_batch` |

### 5.3 Registre et suivi

- `bronze.ingestion_batch` existe déjà. J'ajouterais une table `pipeline_run` : `run_id`, étapes, statut par étape,
  lot Bronze utilisé, `silver_rules_version`, durées, et motif d'arrêt.
- Un fichier déposé dans `datas/inbox/` est déplacé dans `datas/archive/<sha256>/` après une ingestion réussie, et
  dans `datas/rejected/` sinon. Le dossier de dépôt reste ainsi lisible.

### 5.4 Orchestration : du plus simple au plus outillé

| Niveau | Outil | Quand |
| --- | --- | --- |
| 1 | `make pipeline` / `run.cmd`, qui enchaînent les étapes | maintenant (formation, poste local) |
| 2 | un script `python -m pipeline` avec les étapes ci-dessus, planifié (Planificateur de tâches Windows ou `cron`) | livraisons régulières, une seule machine |
| 3 | **Prefect** ou **Dagster** : étapes en tâches, reprises, historique, interface web | plusieurs sources, besoin de supervision |
| 4 | Airflow, avec déclenchement à l'arrivée d'un fichier | production à grande échelle |

**Mon choix pour la suite de la formation : le niveau 2.** Il ne demande aucune nouvelle infrastructure, reprend
les fonctions existantes (`bronze.ingest.run`, `bronze.report.build_report`) et prépare un passage simple au niveau
3, car chaque étape devient une fonction.

### 5.5 Qualité en continu

- Les contrôles du notebook (comptes, fidélité, absences) deviennent une commande `pipeline verify`, lancée à chaque
  run et en CI (GitHub Actions avec un service PostgreSQL), avec un échec bloquant.
- La **comparaison entre lots** (volumes, taux de vides, valeurs plafonnées, nouvelles catégories) est la première
  brique du suivi de dérive, qui servira au monitoring du modèle (MLOps).

## 6. Questions pour le métier

| # | Question | Pourquoi elle bloque |
| --- | --- | --- |
| 1 | Dans quel fuseau sont `timestamp` et `date` + `time` ? | Aligner télémétrie, incidents et maintenance |
| 2 | 32 °C / 80 °C, 1 100 / 1 900 tr/min et 242 V sont-ils des bornes de capteur ? | Définir `is_clipped` |
| 3 | `max_hourly_capacity_pieces` est-elle vraiment horaire ? (37 136 dépassements) | Fiabilité de `pieces_produced` ou de la capacité |
| 4 | Pourquoi `related_incident_id` pointe-t-il vers une autre machine dans 24 cas sur 25 ? | Erreur d'export ou sens différent ? |
| 5 | Un badge peut-il être partagé entre deux opérateurs ? | Pseudonymisation |
| 6 | L'opérateur et le commentaire sont-ils utiles à la prédiction ? | Minimisation RGPD : sinon, ils ne passent pas en Silver |
| 7 | Qu'est-ce qu'un « arrêt non planifié » : toute maintenance `reactive`, ou aussi un `type_arret_urgence` ? | Définition de la cible |

## 7. Vers Gold

- **Cible** : `panne_48h = 1` s'il y a une maintenance `reactive` sur la machine dans les 48 h qui suivent l'instant
  de prédiction. 25 pannes sur un an et 15 machines : la classe positive est **très rare**, il faudra en tenir compte
  dans les métriques (rappel, PR-AUC, pas l'exactitude).
- **Fuite de données à éviter** : aucune feature construite avec de l'information postérieure à l'instant de
  prédiction. Par exemple, un incident `type_arret_urgence` qui précède immédiatement une panne est un signal légitime
  s'il est connu au moment de la prédiction, mais pas s'il est horodaté après.
- **Features pressenties** : fenêtres glissantes de 6, 24 et 48 h (moyenne, écart-type, pente), nombre d'heures
  manquantes ou plafonnées dans la fenêtre, incidents récents par type et par gravité, temps depuis la dernière
  maintenance, âge et criticité de la machine.
- **Découpage** temporel (entraîner sur le passé, tester sur le futur), jamais aléatoire.

## 8. Plan de réalisation

| Ordre | Tâche | Effort | Statut |
| --- | --- | --- | --- |
| 1 | Détection de réingestion par SHA-256 + option `--force` | faible | à faire |
| 2 | `types_valides.yaml` + relecture humaine des types Bronze | faible | à faire |
| 3 | Réponses du métier aux questions 1 à 7 | — | à demander |
| 4 | Migration Alembic du schéma `silver` + `silver.machine` et `silver.maintenance` | moyen | à faire |
| 5 | `silver.telemetry_hourly` (agrégation, indicateurs, lignage) | moyen | à faire |
| 6 | `silver.incident` + pseudonymisation | moyen | à faire |
| 7 | Rapport Silver + `pipeline verify` | moyen | à faire |
| 8 | `python -m pipeline` (niveau 2) + planification | moyen | à faire |
| 9 | CI GitHub Actions | faible | optionnel |

Par manque de temps, l'ordre compte : les étapes 1 à 3 apportent le plus de fiabilité pour le moins d'effort, et
l'étape 3 conditionne tout le reste de Silver.
