# Rapport d'ingestion Bronze — lot `4b2ec356-a5da-4d9c-84df-a63f886d3d40`

- Statut : **SUCCEEDED**
- Début / fin (UTC) : 2026-12-10 13:48:44 → 2026-12-10 13:49:24
- Durée totale : 39,781 s
- Empreinte de ligne : SHA-256, convention `json-values-v1` (tableau JSON ordonné des seules valeurs source, `separators=(',', ':')`, UTF-8)
- Typage : règles `rules-v1` (détail en fin de rapport) — **hypothèses**, aucune conversion des valeurs conservées
- Absence : seuls `""` (CSV vide) et `NULL` SQL comptent comme absents ; `"NA"`, `"0"`, `"NULL"` restent des valeurs présentes

## bronze.telemetry

- Source : `datas\telemetry.csv` (csv)
- Taille : 8 323 471 octets ; encodage : US-ASCII (compatible UTF-8) ; SHA-256 fichier : `68ec8dd09b691e68…`
- Début / fin : 2026-12-10T13:48:44 → 2026-12-10T13:49:22 UTC ; durée : 38,321 s
- Lignes lues : 135 626 ; insérées : 135 626 ; en erreur : 0 ; champs source : 7
- Complétude : 132 798 à 7/7 ; 2 809 à 6/7 ; 19 à 5/7
- Lignes partageant leur empreinte avec une autre (copies potentielles, conservées) : 0

| Colonne | SQL | Orthogonal | Sémantique | Règle | Non vides | Vides `""` | NULL | Distinctes | Non convertibles | Min | Max | Moyenne | Médiane | Exemple |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `machine_id` | TEXT | text | IDENTIFIER | R1 | 135 626 | 0 | 0 | 15 | — | — | — | — | — | `MACH-01` |
| `timestamp` | TEXT | text | DATETIME | R2 | 135 626 | 0 | 0 | 8 952 | — | 2025-06-01 00:00:00 | 2026-06-08 23:00:00 | — | — | `2025-06-01 00:00:00` |
| `temperature_c` | TEXT | float | NUMBER | R5 | 134 732 | 894 | 0 | 18 312 | 0 | 32,000 | 80,000 | 48,183 | 48,055 | `46.348` |
| `pressure_bar` | TEXT | float | NUMBER | R5 | 134 631 | 995 | 0 | 10 708 | 0 | 159,982 | 215,814 | 199,770 | 199,866 | `198.203` |
| `voltage_mean_v` | TEXT | float | NUMBER | R5 | 135 626 | 0 | 0 | 4 392 | 0 | 220,900 | 242,000 | 227,631 | 227,420 | `227.568` |
| `rotation_mean_rpm` | TEXT | float | NUMBER | R5 | 134 668 | 958 | 0 | 27 474 | 0 | 1 100,000 | 1 900,000 | 1 589,205 | 1 590,370 | `1541.787` |
| `pieces_produced` | TEXT | int | NUMBER | R4 | 135 626 | 0 | 0 | 115 | 0 | 0,000 | 114,000 | 49,533 | 49,000 | `4` |

## bronze.releves_incidents

- Source : `datas\releves_incidents.csv` (csv)
- Taille : 137 869 octets ; encodage : UTF-8 ; SHA-256 fichier : `be7204b3320a39fa…`
- Début / fin : 2026-12-10T13:49:23 → 2026-12-10T13:49:23 UTC ; durée : 0,826 s
- Lignes lues : 1 245 ; insérées : 1 245 ; en erreur : 0 ; champs source : 18
- Complétude : 1 245 à 18/18
- Lignes partageant leur empreinte avec une autre (copies potentielles, conservées) : 0

| Colonne | SQL | Orthogonal | Sémantique | Règle | Non vides | Vides `""` | NULL | Distinctes | Non convertibles | Min | Max | Moyenne | Médiane | Exemple |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `incident_id` | TEXT | text | IDENTIFIER | R1 | 1 245 | 0 | 0 | 1 245 | — | — | — | — | — | `INC-000001` |
| `date` | TEXT | text | DATETIME | R2 | 1 245 | 0 | 0 | 353 | — | 2025-06-01 | 2026-06-08 | — | — | `2025-06-01` |
| `time` | TEXT | text | DATETIME | R2 | 1 245 | 0 | 0 | 620 | — | 00:06 | 23:55 | — | — | `05:42` |
| `operator_name` | TEXT | text | CATEGORIAL | R6 | 1 245 | 0 | 0 | 15 | — | — | — | — | — | `***` |
| `machine_id` | TEXT | text | IDENTIFIER | R1 | 1 245 | 0 | 0 | 15 | — | — | — | — | — | `MACH-06` |
| `severity` | TEXT | int | NUMBER | R4 | 1 245 | 0 | 0 | 4 | 0 | 2,000 | 5,000 | 2,925 | 3,000 | `4` |
| `operator_badge` | TEXT | text | IDENTIFIER | R1 | 1 245 | 0 | 0 | 10 | — | — | — | — | — | `***` |
| `comment` | TEXT | text | FREE_TEXT | R7 | 1 245 | 0 | 0 | 46 | — | — | — | — | — | `***` |
| `shift` | TEXT | text | CATEGORIAL | R6 | 1 245 | 0 | 0 | 3 | — | — | — | — | — | `nuit` |
| `type_surchauffe` | TEXT | bool | CATEGORIAL | R3 | 1 245 | 0 | 0 | 2 | — | — | — | — | — | `1` |
| `type_baisse_pression` | TEXT | bool | CATEGORIAL | R3 | 1 245 | 0 | 0 | 2 | — | — | — | — | — | `0` |
| `type_vibration` | TEXT | bool | CATEGORIAL | R3 | 1 245 | 0 | 0 | 2 | — | — | — | — | — | `0` |
| `type_bruit_mecanique` | TEXT | bool | CATEGORIAL | R3 | 1 245 | 0 | 0 | 2 | — | — | — | — | — | `0` |
| `type_surconsommation` | TEXT | bool | CATEGORIAL | R3 | 1 245 | 0 | 0 | 2 | — | — | — | — | — | `0` |
| `type_blocage_mecanique` | TEXT | bool | CATEGORIAL | R3 | 1 245 | 0 | 0 | 2 | — | — | — | — | — | `0` |
| `type_alarme_capteur` | TEXT | bool | CATEGORIAL | R3 | 1 245 | 0 | 0 | 2 | — | — | — | — | — | `0` |
| `type_arret_urgence` | TEXT | bool | CATEGORIAL | R3 | 1 245 | 0 | 0 | 2 | — | — | — | — | — | `0` |
| `type_defaut_qualite` | TEXT | bool | CATEGORIAL | R3 | 1 245 | 0 | 0 | 2 | — | — | — | — | — | `0` |

## bronze.machine

- Source : `datas\machine.sql` (INSERT INTO machine)
- Taille : 22 947 octets ; encodage : UTF-8 ; SHA-256 fichier : `9eb877ae806515e8…`
- Début / fin : 2026-12-10T13:49:23 → 2026-12-10T13:49:23 UTC ; durée : 0,152 s
- Lignes lues : 15 ; insérées : 15 ; en erreur : 0 ; champs source : 8
- Complétude : 15 à 8/8
- Lignes partageant leur empreinte avec une autre (copies potentielles, conservées) : 0

| Colonne | SQL | Orthogonal | Sémantique | Règle | Non vides | Vides `""` | NULL | Distinctes | Non convertibles | Min | Max | Moyenne | Médiane | Exemple |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `machine_code` | TEXT | text | IDENTIFIER | R1 | 15 | 0 | 0 | 15 | — | — | — | — | — | `MACH-01` |
| `commissioning_date` | TEXT | text | DATETIME | R2 | 15 | 0 | 0 | 15 | — | 2019-07-23 | 2025-05-25 | — | — | `2021-05-12` |
| `max_daily_capacity` | TEXT | int | NUMBER | R4 | 15 | 0 | 0 | 15 | 0 | 750,000 | 1 428,000 | 1 054,867 | 1 027,000 | `770` |
| `max_hourly_capacity_pieces` | TEXT | int | NUMBER | R4 | 15 | 0 | 0 | 15 | 0 | 47,000 | 89,000 | 65,867 | 64,000 | `48` |
| `model` | TEXT | text | CATEGORIAL | R6 | 15 | 0 | 0 | 4 | — | — | — | — | — | `InduPress-X2` |
| `production_line` | TEXT | text | CATEGORIAL | R6 | 15 | 0 | 0 | 3 | — | — | — | — | — | `Ligne-A` |
| `location` | TEXT | text | CATEGORIAL | R6 | 15 | 0 | 0 | 3 | — | — | — | — | — | `Atelier-2` |
| `criticality` | TEXT | text | CATEGORIAL | R6 | 15 | 0 | 0 | 3 | — | — | — | — | — | `MEDIUM` |

## bronze.maintenance

- Source : `datas\machine.sql` (INSERT INTO maintenance)
- Taille : 22 947 octets ; encodage : UTF-8 ; SHA-256 fichier : `9eb877ae806515e8…`
- Début / fin : 2026-12-10T13:49:23 → 2026-12-10T13:49:24 UTC ; durée : 0,129 s
- Lignes lues : 115 ; insérées : 115 ; en erreur : 0 ; champs source : 9
- Complétude : 25 à 9/9 ; 90 à 8/9
- Lignes partageant leur empreinte avec une autre (copies potentielles, conservées) : 0

| Colonne | SQL | Orthogonal | Sémantique | Règle | Non vides | Vides `""` | NULL | Distinctes | Non convertibles | Min | Max | Moyenne | Médiane | Exemple |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `maintenance_id` | TEXT | text | IDENTIFIER | R1 | 115 | 0 | 0 | 115 | — | — | — | — | — | `1` |
| `machine_code` | TEXT | text | IDENTIFIER | R1 | 115 | 0 | 0 | 15 | — | — | — | — | — | `MACH-01` |
| `maintenance_at` | TEXT | text | DATETIME | R2 | 115 | 0 | 0 | 49 | — | 2025-06-15 06:00:00+00 | 2026-05-30 22:00:00+00 | — | — | `2025-06-15 10:00:00+00` |
| `maintenance_type` | TEXT | text | CATEGORIAL | R6 | 115 | 0 | 0 | 2 | — | — | — | — | — | `proactive` |
| `action_type` | TEXT | text | CATEGORIAL | R6 | 115 | 0 | 0 | 2 | — | — | — | — | — | `changement_programme` |
| `component` | TEXT | text | CATEGORIAL | R6 | 115 | 0 | 0 | 10 | — | — | — | — | — | `capteur température` |
| `description` | TEXT | text | FREE_TEXT | R7 | 115 | 0 | 0 | 33 | — | — | — | — | — | `Remplacement programmé capteur température` |
| `related_incident_id` | TEXT | text | IDENTIFIER | R1 | 25 | 0 | 90 | 25 | — | — | — | — | — | `INC-000037` |
| `duration_hours` | TEXT | float | NUMBER | R5 | 115 | 0 | 0 | 101 | 0 | 1,000 | 8,000 | 2,943 | 2,640 | `2.24` |

## Contrôles de cohérence

| Table | Lues | Insérées | Erreurs | Lignes en base (ce lot) | lues = insérées + erreurs |
| --- | ---: | ---: | ---: | ---: | --- |
| `bronze.telemetry` | 135 626 | 135 626 | 0 | 135 626 | OK |
| `bronze.releves_incidents` | 1 245 | 1 245 | 0 | 1 245 | OK |
| `bronze.machine` | 15 | 15 | 0 | 15 | OK |
| `bronze.maintenance` | 115 | 115 | 0 | 115 | OK |

Min / max / moyenne / médiane : calculés **à la lecture** sur les valeurs présentes convertibles (`n` = non vides) ; rien n'est converti en base. Pour `DATETIME`, seules les bornes sont données. Exemples masqués (`***`) pour : `comment`, `operator_badge`, `operator_name`.

## Règles de lecture

- CSV : `csv.reader`, `newline=""`, UTF-8 ; en-tête comparé au contrat (ordre, doublons) ; une ligne de largeur incorrecte est journalisée en erreur, jamais corrigée.
- SQL : `sqlglot` (dialecte postgres), seuls les `INSERT INTO t (colonnes) VALUES (...)` à littéraux sont lus ; le SQL source n'est jamais exécuté ; `NULL` SQL → `NULL`, distinct de `"NULL"`.
- Aucune suppression ni déduplication en Bronze ; chaque exécution crée un nouveau `batch_id`.

## Règles de typage

```text
Propose UNE paire (orthogonal, sémantique) pour la colonne, contrôlée sur toutes ses valeurs non vides.

Règles, dans l'ordre (la première qui s'applique gagne) :
  R1 nom en *_id / *_code / *_badge            -> text / IDENTIFIER
  R2 toutes les valeurs date/heure ISO          -> text / DATETIME
  R3 toutes les valeurs dans {0,1,true,false}   -> bool / CATEGORIAL
  R4 toutes entières                            -> int / NUMBER
  R5 toutes décimales (ou entières)             -> float / NUMBER
  R6 texte, <= 20 valeurs distinctes            -> text / CATEGORIAL
  R7 texte avec espaces, > 20 distinctes        -> text / FREE_TEXT
  R8 sinon                                      -> text / UNKNOWN
Une colonne à majorité numérique/date mais avec des valeurs contradictoires tombe en
text / UNKNOWN et est signalée : la majorité ne masque jamais une contradiction.
```

## Points à valider

- `releves_incidents.severity` : proposé `int` / `NUMBER`, mais 4 niveaux d'une échelle ordinale ; à confirmer en `CATEGORIAL` ordonné avec le métier.
- `telemetry.timestamp`, `releves_incidents.date` + `time` : aucun fuseau dans la source ; `maintenance.maintenance_at` porte `+00`. Fuseau commun à fixer en Silver.
- `releves_incidents.operator_name` / `operator_badge` : nombres de valeurs distinctes différents (voir dictionnaire) ; association nom ↔ badge à clarifier. Données personnelles : à pseudonymiser en Silver.
- `releves_incidents.type_*` : drapeaux `0/1` proposés `bool` / `CATEGORIAL`.
- `maintenance.maintenance_id` : uniquement des chiffres, conservé `text` / `IDENTIFIER`.
- `machine.created_at` / `updated_at` existent dans le DDL d'origine mais ne figurent dans aucun `INSERT` : non ingérés (pas de valeur source).
