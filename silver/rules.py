"""Contrat de transformation Bronze -> Silver : règles versionnées + fonctions pures de conversion.

Une conversion ne devine jamais : "" devient None (absence), une valeur illisible lève `ConversionError`
(cas à examiner, jamais remplacé par zéro). "NA", "0", "NULL" ne sont PAS des absences.
"""

import datetime as dt
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

RULES_VERSION = "silver-rules-v1"

A_VALIDER = "hypothèse — à valider par le métier"
VERIFIE = "vérifié sur les données (contrôle bloquant dans le build)"

# id -> (nature, source Bronze, cible Silver, description, justification, statut de validation)
RULES: dict[str, tuple[str, str, str, str, str, str]] = {
    "ABS-01": ("absence", "toutes colonnes", "toutes colonnes",
               "Chaîne vide '' -> NULL dans Silver uniquement",
               "Une cellule vide du CSV n'est pas une valeur ; la chaîne vide reste intacte en Bronze.", VERIFIE),
    "TYP-01": ("typage", "bronze.telemetry.{mesure}", "silver.telemetry.{mesure} NUMERIC(10,3)",
               "Texte décimal -> NUMERIC(10,3)",
               "Les mesures ont au plus 3 décimales ; NUMERIC évite les erreurs d'arrondi binaires.", VERIFIE),
    "TYP-02": ("typage", "pieces_produced, capacités, maintenance_id, severity", "INTEGER / SMALLINT",
               "Texte entier -> entier (refus d'un décimal)", "Ce sont des comptes ou des codes entiers.", VERIFIE),
    "TYP-03": ("typage", "bronze.maintenance.duration_hours", "silver.maintenance.duration_hours NUMERIC(6,2)",
               "Texte décimal -> NUMERIC(6,2)", "Durée en heures à 2 décimales dans la source.", VERIFIE),
    "TYP-04": ("typage", "bronze.machine.commissioning_date", "silver.machine.commissioning_date DATE",
               "AAAA-MM-JJ -> DATE", "Date sans heure.", VERIFIE),
    "TPS-01": ("temps", "bronze.telemetry.timestamp", "silver.telemetry.observed_at_local TIMESTAMP",
               "Horodatage sans fuseau -> TIMESTAMP sans fuseau",
               "La source ne porte aucun fuseau : on n'attribue pas UTC arbitrairement.", A_VALIDER),
    "TPS-02": ("temps", "bronze.releves_incidents.date + time", "silver.incident.occurred_at_local TIMESTAMP",
               "Fusion date (AAAA-MM-JJ) + heure (HH:MM) -> TIMESTAMP sans fuseau",
               "Deux champs pour un seul instant ; même absence de fuseau que la télémétrie.", A_VALIDER),
    "TPS-03": ("temps", "bronze.maintenance.maintenance_at", "silver.maintenance.maintenance_at TIMESTAMPTZ",
               "Horodatage avec décalage '+00' -> TIMESTAMPTZ",
               "Le décalage est explicite ; ne pas le comparer aux heures locales avant la règle de fuseau.", VERIFIE),
    "IDN-01": ("identifiant", "bronze.telemetry.machine_id, bronze.releves_incidents.machine_id",
               "machine_code (FK -> silver.machine)", "Renommage machine_id -> machine_code après contrôle",
               "Toute valeur orpheline arrête le build : aucune ligne ne disparaît par une jointure.", VERIFIE),
    "CAT-01": ("normalisation_valeur", "bronze.machine.criticality", "silver.machine.criticality",
               "trim + MAJUSCULES, domaine LOW / MEDIUM / HIGH", "Même code quelle que soit l'écriture.", VERIFIE),
    "CAT-02": ("normalisation_valeur", "bronze.maintenance.maintenance_type", "silver.maintenance.maintenance_type",
               "trim + minuscules", "Même code quelle que soit l'écriture.", VERIFIE),
    "NRM-01": ("3FN", "bronze.maintenance.action_type", "silver.maintenance_type.action_type",
               "action_type sorti dans silver.maintenance_type",
               "DF maintenance_type -> action_type : la garder sur chaque intervention serait une dépendance "
               "transitive (maintenance_id -> maintenance_type -> action_type).", VERIFIE),
    "NRM-02": ("suppression_colonne", "bronze.maintenance.description", "(non reprise)",
               "description non recopiée : 'Remplacement programmé <component>' ou "
               "'Intervention corrective après <related_incident_id>'",
               "Entièrement dérivable de colonnes conservées (dépendance transitive) ; reconstructible, reste en Bronze.",
               VERIFIE),
    "NRM-03": ("suppression_colonne", "bronze.releves_incidents.shift", "silver.shift (référence)",
               "shift non recopié : matin 6-13 h, après-midi 14-21 h, nuit 22-5 h",
               "DF heure -> équipe vérifiée ; recopier shift créerait une dépendance transitive.", VERIFIE),
    "NRM-04": ("3FN", "bronze.releves_incidents.type_* (9 colonnes 0/1)", "silver.incident_type",
               "Une ligne par type vrai (multi-étiquettes)",
               "9 drapeaux forment un groupe répété ; 15 incidents ont 2 types. Un nouveau type = une ligne de "
               "référence, pas une migration.", VERIFIE),
    "RGPD-01": ("suppression_colonne", "bronze.releves_incidents.operator_name, operator_badge, comment",
                "(non reprises)", "Données personnelles et texte libre non recopiés dans Silver",
                "Minimisation : aucun besoin démontré pour la prédiction ; badges partagés (5 badges pour 2 personnes) "
                "donc pas d'identifiant fiable. Restent en Bronze, accès restreint.", A_VALIDER),
    "LNK-01": ("identifiant", "bronze.maintenance.related_incident_id", "silver.maintenance.related_incident_id (FK)",
               "FK vers silver.incident après contrôle d'existence",
               "Les 25 identifiants existent. Anomalie conservée et signalée : la plupart visent une autre machine.",
               VERIFIE),
    "DED-02": ("dedup", "bronze.telemetry (même machine, heure ET checksum)", "silver.telemetry",
               "Copies strictes : une seule observation, toutes les lignes Bronze liées",
               "Même empreinte de valeurs = même livraison répétée ; la compter deux fois fausserait les statistiques.",
               VERIFIE),
    "DED-01": ("dedup", "bronze.telemetry (même machine_id + timestamp, valeurs différentes)", "silver.telemetry",
               "Consolidation : moyenne des valeurs présentes par mesure, arrondi 0,001 ; pieces_produced doit être "
               "identique (sinon NULL + conflit)",
               "Relevés quasi identiques (écart max < 0,1) : la moyenne ne change pas le signal et rend la clé "
               "(machine, heure) unique. Toutes les lignes sources restent liées (telemetry_source).", A_VALIDER),
    "IMP-00": ("imputation", "mesures NULL de silver.telemetry", "silver.missing_value",
               "Aucune imputation : chaque absence est enregistrée avec sa cause et la longueur de sa séquence",
               "Les trous durent 3 à 15 h (capteur ou collecte en panne) : les combler effacerait un signal possible "
               "de panne. L'imputation éventuelle se décide par usage (temps B) et en Gold.", VERIFIE),
}

Q3 = Decimal("0.001")


class ConversionError(ValueError):
    pass


def _absent(v: str | None) -> bool:
    return v is None or v == ""


def to_decimal(v: str | None, places: Decimal = Q3) -> Decimal | None:
    if _absent(v):
        return None
    try:
        d = Decimal(v.strip())
    except InvalidOperation as e:
        raise ConversionError(f"décimal illisible : {v!r}") from e
    if not d.is_finite():
        raise ConversionError(f"décimal non fini : {v!r}")
    return d.quantize(places, ROUND_HALF_EVEN)


def to_int(v: str | None) -> int | None:
    if _absent(v):
        return None
    s = v.strip()
    if not s.lstrip("-").isdigit():
        raise ConversionError(f"entier illisible : {v!r}")
    return int(s)


def to_date(v: str | None) -> dt.date | None:
    if _absent(v):
        return None
    try:
        return dt.date.fromisoformat(v.strip())
    except ValueError as e:
        raise ConversionError(f"date illisible : {v!r}") from e


def to_local_timestamp(v: str | None) -> dt.datetime | None:
    """Horodatage SANS fuseau ; un fuseau présent est refusé (il changerait la règle TPS-01)."""
    if _absent(v):
        return None
    try:
        t = dt.datetime.fromisoformat(v.strip())
    except ValueError as e:
        raise ConversionError(f"horodatage illisible : {v!r}") from e
    if t.tzinfo is not None:
        raise ConversionError(f"fuseau inattendu : {v!r}")
    return t


def to_aware_timestamp(v: str | None) -> dt.datetime | None:
    """Horodatage AVEC décalage explicite ; sans décalage, refus (on ne suppose pas UTC)."""
    if _absent(v):
        return None
    s = v.strip()
    if s[-3:-2] in ("+", "-") and s[-2:].isdigit():  # '+00' -> '+00:00' : forme courte normalisée avant analyse
        s += ":00"
    try:
        t = dt.datetime.fromisoformat(s)
    except ValueError as e:
        raise ConversionError(f"horodatage illisible : {v!r}") from e
    if t.tzinfo is None:
        raise ConversionError(f"décalage absent : {v!r}")
    return t


def merge_date_time(d: str | None, t: str | None) -> dt.datetime | None:
    if _absent(d) or _absent(t):
        return None
    return to_local_timestamp(f"{d.strip()} {t.strip()}")


def to_flag(v: str | None) -> bool | None:
    if _absent(v):
        return None
    if v.strip() not in ("0", "1"):
        raise ConversionError(f"drapeau illisible : {v!r}")
    return v.strip() == "1"


def norm_code(v: str | None, upper: bool) -> str | None:
    if _absent(v):
        return None
    s = v.strip()
    return s.upper() if upper else s.lower()


SHIFTS = {"matin": (6, 13), "apres-midi": (14, 21), "nuit": (22, 5)}


def shift_of(hour: int) -> str:
    for code, (start, end) in SHIFTS.items():
        if (start <= hour <= end) if start <= end else (hour >= start or hour <= end):
            return code
    raise AssertionError(hour)


def expected_description(maintenance_type: str, component: str | None, related_incident_id: str | None) -> str:
    if maintenance_type == "proactive":
        return f"Remplacement programmé {component}"
    return f"Intervention corrective après {related_incident_id}"


def consolidate(values: list[Decimal | None]) -> Decimal | None:
    """DED-01 : moyenne des valeurs présentes, arrondie au millième. Toutes absentes -> None."""
    present = [v for v in values if v is not None]
    if not present:
        return None
    return (sum(present) / len(present)).quantize(Q3, ROUND_HALF_EVEN)
