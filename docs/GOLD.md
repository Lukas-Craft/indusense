# Gold Indusense — contrat, labels, découpage et preuves anti-fuite

> TP 3 : passer du Silver au Gold. Le Gold répond à une seule question : **« à l'instant t, que pouvait-on savoir,
> et que veut-on prédire ? »** Une ligne = une machine à une heure t. Les features sont calculées sur le passé
> strict, et le label est vérifiable plus tard. Rien n'est appris dans le Gold : imputation, encodage et mise à
> l'échelle appartiennent au pipeline d'entraînement, ajusté sur le train.

Sommaire : [1. Contrat](#1-contrat-artefact-a) · [2. Cible](#2-cible--quest-ce-quune-panne) ·
[3. Dictionnaire](#3-dictionnaire) · [4. Labels](#4-statuts-de-label) · [5. Découpage](#5-découpage) ·
[6. Transformations](#6-transformations-après-le-split) · [7. Fuites](#7-revue-des-fuites) ·
[8. Lancer](#8-lancer) · [9. Questions](#9-questions-ouvertes-pour-le-métier)

---

## 1. Contrat (artefact A)

> **Pour chaque machine du parc et chaque heure t, estimer la probabilité d'une panne confirmée (maintenance
> corrective) dans `(t, t + 24 h]`, afin de planifier l'intervention avant l'arrêt. Le label n'est final que 48 h
> après la fin de l'horizon.**

| Élément | Décision (`gold-rules-v1`, `gold/rules.py`) | Statut |
| --- | --- | --- |
| Unité, clé | `(machine_code, prediction_at)`, une ligne par heure de télémétrie : 134 280 lignes | décidé |
| Population | les 15 machines, toutes les heures (aucun état marche/arrêt dans les données) | à valider |
| Horizon H | 24 h | à valider |
| Consolidation C | 48 h après `t + H` | à valider |
| Arrêté des données | fin de la dernière heure de télémétrie reçue (2026-06-09 00:00) | décidé |
| GLD-AV — disponibilité | un relevé horaire daté `h` n'est connu qu'à `h + 1 h` : fenêtres `[t-W, t)` ; le relevé daté t n'entre pas dans la ligne t | hypothèse prudente |
| GLD-TZ — fuseau | `maintenance_at` (UTC) comparée telle quelle à l'heure locale de la télémétrie ; la marge de 6 h (§ 2) absorbe ±2 h | à valider |
| GLD-LBL — événement | maintenance `reactive` (`changement_suite_panne`) sur **sa** machine, à `maintenance_at` | décidé, § 2 |

## 2. Cible : qu'est-ce qu'une panne ?

| Candidat | Volume | Décision |
| --- | ---: | --- |
| Incidents opérateurs (gravité, types) | 1 245 | **features** : ce sont des signalements, pas des pannes confirmées |
| Maintenance `reactive` (`changement_suite_panne`) | 25 | **cible** : seuls arrêts non programmés confirmés |
| `related_incident_id` | 25 liens | **non utilisé** : 24 sur 25 visent une autre machine (LNK-01) |

**Mesure sur la télémétrie.** Avant une maintenance corrective, la température monte (jusqu'au plafond de 80 °C), la
tension monte, la rotation et la pression baissent pendant ~8 h. Puis tout redevient normal. Dans 18 pannes sur 25,
cette remise à zéro survient **0 à 3 h avant** `maintenance_at`. La panne a donc déjà eu lieu quand la maintenance est
horodatée. Les lignes des **6 h** précédant une maintenance corrective sont **exclues** (`exclu_panne_en_cours`) :
les étiqueter `1` apprendrait à reconnaître une machine déjà réparée.

**Signal non expliqué.** On compte 64 chutes brutales de température (≤ −10 °C en une heure), pour 25 pannes
déclarées. Elles ne sont **pas** converties en pannes, car ce serait inventer des labels. Elles sont signalées au
métier (question 3).

## 3. Dictionnaire

### `gold.observation` (jeu canonique, une ligne par machine et par heure)

| Colonne(s) | Calcul (fenêtres par machine, `[t-W, t)`) | Rôle |
| --- | --- | --- |
| `machine_code`, `prediction_at` | clé ; t en heure locale comme la télémétrie | traçabilité et split, **pas** une feature |
| `{mesure}_last` | dernier relevé avant t, au plus 6 h d'âge, sinon NULL | feature |
| `{mesure}_mean_6h`, `_std_6h` | sur les relevés présents dans `[t-6h, t)`, au moins 3 points | feature |
| `{mesure}_trend_6h` | relevé `t-1h` moins relevé `t-6h` | feature |
| `{mesure}_mean_24h` | au moins 12 points | feature |
| `{mesure}_n_missing_6h` | nombre de relevés absents dans `[t-6h, t)` : une panne de capteur n'est pas un état normal | feature |
| `pieces_sum_6h` | pièces produites sur `[t-6h, t)` | feature |
| `machine_age_days`, `model`, `criticality` | référentiel machine | feature (catégories encodées au train) |
| `hours_since_maintenance`, `hours_since_reactive` | dernière intervention **strictement avant** t ; NULL s'il n'y en a pas encore | feature |
| `incidents_24h`, `incidents_7d`, `max_severity_24h` | signalements opérateurs dans `[t-W, t)` (horodatage système) | feature |
| `label` | 1 / 0 seulement si le statut est final, sinon NULL | cible |
| `label_status` | § 4 | traçabilité |
| `label_event_id` | `maintenance_id` de la panne visée (positifs) | registre, comptage des pannes distinctes |
| `horizon_end`, `label_mature_at` | `t + H`, `t + H + C` | contrôle de maturité et de purge |

`{mesure}` ∈ `temperature_c`, `pressure_bar`, `voltage_mean_v`, `rotation_mean_rpm` : 33 features au total. Les
valeurs NULL sont **gardées** : aucune imputation dans le Gold.

### Autres tables

| Table | Contenu |
| --- | --- |
| `gold.build_run` | une construction : `silver_run_id` lu, version des règles, statut, manifeste JSON (configuration, comptes, contrôles) |
| `gold.split_assignment` | `(machine_code, prediction_at, split_version) → partition` : le découpage, séparé du Gold canonique |

## 4. Statuts de label

| Statut (priorité décroissante) | Règle | Lignes |
| --- | --- | ---: |
| `non_mur` | `t + H + C` > arrêté des données | 1 065 |
| `exclu_intervention_en_cours` | une maintenance est en cours à t (`maintenance_at ≤ t < + durée`) | 402 |
| `exclu_panne_en_cours` | maintenance corrective dans `[t, t + 6 h]` | 150 |
| `positif` → `1` | maintenance corrective dans `(t, t + 24 h]` | 442 |
| `censure_maintenance_planifiee` | maintenance proactive dans `(t, t + 24 h]` : elle a pu empêcher la panne, pas de 0 forcé | 2 147 |
| `negatif` → `0` | sinon | 130 074 |

442 lignes positives, mais **25 pannes indépendantes** : c'est ce nombre qui borne la confiance dans les métriques.
Le registre `label_registry.csv` donne une ligne par panne.

## 5. Découpage

| Partition | Période | Lignes à label final | Positifs | Pannes distinctes | Prévalence |
| --- | --- | ---: | ---: | ---: | ---: |
| train | 2025-06-01 → 2025-11-27 | 63 419 | 284 | 16 | 0,45 % |
| validation | 2025-12-01 → 2026-03-28 | 41 630 | 54 | 3 | 0,13 % |
| test (gelé) | 2026-04-01 → 2026-06-08 | 23 309 | 104 | 6 | 0,45 % |
| purge | 72 h avant chaque frontière | — | — | — | — |

- **Chronologique**, jamais aléatoire : des lignes voisines d'une même panne seraient sinon des deux côtés.
- **Purge `H + C = 72 h`** avant chaque frontière : la fenêtre cible traverse la frontière, et le label n'aurait pas
  été connu à la date de coupe simulée.
- Bornes choisies pour qu'aucune partition d'évaluation ne soit vide : il n'y a aucune maintenance corrective en
  février et mars 2026.
- 3 pannes en validation, c'est peu. Une validation *walk-forward* est la piste suivante.

## 6. Transformations après le split

| Transformation | Décision | `fit` |
| --- | --- | --- |
| Imputation | médiane **+ indicateur de manquant** : les trous de capteur peuvent annoncer une panne | train |
| OneHotEncoder | `model`, `criticality`, `handle_unknown="ignore"` ; **jamais** `machine_code` (mémorisation) | train |
| Scaler | `StandardScaler` pour la régression logistique (échelles 2 à 1 600) ; inutile pour un arbre | train |
| Rééquilibrage | **pas de SMOTE** (16 pannes en train, séries temporelles, interpolations entre machines non physiques) ; `class_weight="balanced"` | — |

Vérification sur la validation uniquement (`gold/baseline.py`, seuil = budget de 0,5 % des heures-machine fixé sur la
validation) :

| Modèle | PR-AUC | Alertes | Précision | Pannes détectées |
| --- | ---: | ---: | ---: | --- |
| Dummy (prévalence) | 0,0013 | toutes | 0,001 | 3 / 3 |
| Règle : hausse de température sur 6 h | 0,0031 | 209 | 0,010 | 1 / 3 |
| Régression logistique pondérée | 0,2426 | 209 | 0,167 | 2 / 3 |

Le test reste gelé. `compare()` refuse toute ligne `test`.

## 7. Revue des fuites

Contrôles **bloquants** à chaque construction (`leak_checks.csv`) :

1. Recalcul indépendant de 300 lignes tirées au hasard, depuis `silver.telemetry` filtré sur `[t-6h, t)`. Testé par
   mutation : une fenêtre qui inclut t fait échouer ce contrôle et deux tests unitaires.
2. Aucune clé, date, ni colonne de label parmi les features.
3. Tous les labels 0/1 sont mûrs à la date d'arrêté.
4. Train et validation : `t + H + C ≤ frontière`.
5. Clé `(machine_code, prediction_at)` unique.

Tests sans base : `tests/test_gold.py` (fenêtres « as of t », statuts autour d'une panne, censure, maturité, purge).

## 8. Lancer

```bash
make migrate      # 0003 : schéma gold
make gold-check   # calcule et contrôle, n'écrit rien
make gold-build   # publie gold.*, artifacts/gold/<gold_run_id>/, snapshot data/gold/gold.parquet
make gold-version # dvc add + dvc push du Parquet ; puis git commit du .dvc et git tag gold-vN
```

- Le Gold lit le dernier `silver.build_run` `SUCCEEDED`. Son `silver_run_id` est inscrit dans `gold.build_run` et
  dans le manifeste.
- Le snapshot est un **Parquet typé** à chemin fixe, `data/gold/gold.parquet` (14 Mo, 134 280 lignes, colonne
  `partition` incluse), trié par `(machine_code, prediction_at)` et relu avant d'être déclaré écrit. Deux
  constructions sur le même Silver donnent **les mêmes octets** (SHA-256 dans `manifest.json`).

### Versionner le Gold avec DVC

| Élément | Suivi par |
| --- | --- |
| `data/gold/gold.parquet` | **DVC** : cache `.dvc/cache` + réserve locale `../dvc_store_indusense/` (hors dépôt) |
| `data/gold/gold.parquet.dvc` (empreinte md5) | **Git** : un commit + un tag `gold-vN` par version figée |
| `.dvc/config.local` (chemin de la réserve, propre à la machine) | ignoré par Git |

| Version | Commit Git | Contenu |
| --- | --- | --- |
| `gold-v1` | TP 3 | `gold-rules-v1`, `split-v1`, Silver `silver-rules-v1` sur le lot de référence |

Figer une nouvelle version, seulement si le Gold a changé (`uv run dvc status` l'indique) :

```bash
make gold-build && make gold-version
git add data/gold/gold.parquet.dvc && git commit -m "Gold vN : <raison>" && git tag gold-vN
```

Revenir à une version : `git switch --detach gold-v1` puis `uv run dvc checkout` (ou `uv run dvc pull` si le cache a
été vidé ; supprimer d'abord le Parquet présent). L'empreinte prouve l'**identité** du contenu, pas sa justesse : la
justesse se lit dans le manifeste, le rapport et la revue des fuites de la construction. Pas de SMOTE ni de scaler dans
ce fichier : il doit permettre de refaire un découpage honnête. Réserve sur le même disque : démonstration, pas une
sauvegarde.
- Artefacts : `manifest.json`, `rapport.md`, `label_registry.csv`, `leak_checks.csv` ;
  `artifacts/gold/rapport_latest.md` contient la dernière construction.

## 9. Questions ouvertes pour le métier

| # | Question | Règle concernée |
| --- | --- | --- |
| 1 | Fuseau de la télémétrie et des incidents ? | GLD-TZ |
| 2 | Heure de réception réelle d'un relevé (`available_at`) ? | GLD-AV |
| 3 | 64 chutes brutales pour 25 pannes : y a-t-il des pannes ou des arrêts non déclarés ? | labels `0` possiblement faux |
| 4 | H = 24 h laisse-t-il le temps d'intervenir ? C = 48 h est-il suffisant ? | H, C, purge |
| 5 | Une maintenance préventive annule-t-elle le risque ? | `censure_maintenance_planifiee` |
