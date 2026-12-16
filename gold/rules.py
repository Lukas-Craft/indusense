"""Contrat Gold : configuration versionnée + fonctions pures (pandas, sans base de données).

Une ligne Gold = (machine, instant de décision t). Les features n'utilisent que des relevés horodatés STRICTEMENT avant
t ; le label regarde (t, t + H] et n'est final qu'après la consolidation C. Tout ce qui est appris sur des lignes
(imputation, encodage, scaler, poids) n'est PAS ici : il appartient au pipeline d'entraînement, ajusté sur le train.
"""

import pandas as pd

GOLD_RULES_VERSION = "gold-rules-v1"

HORIZON_H = 24          # H : panne confirmée dans (t, t + H]
CONSOLIDATION_H = 48    # C : le label n'est final qu'à t + H + C
PRE_EVENT_EXCL_H = 6    # la panne a déjà eu lieu 0-3 h avant maintenance_at (18 cas sur 25) : lignes exclues
LAST_MAX_AGE_H = 6      # une "dernière valeur" plus vieille que 6 h n'est pas reprise
MIN_POINTS_6H, MIN_POINTS_24H = 3, 12

# Découpage chronologique (bornes exclusives, heure locale) et purge H + C avant chaque frontière.
SPLIT_VERSION = "split-v1"
SPLIT_BOUNDS = {"train": "2025-12-01", "validation": "2026-04-01"}  # test = le reste
PURGE_H = HORIZON_H + CONSOLIDATION_H

MESURES = ["temperature_c", "pressure_bar", "voltage_mean_v", "rotation_mean_rpm"]
NUM_FEATURES = (
    [f"{x}_{s}" for x in MESURES for s in ("last", "mean_6h", "std_6h", "trend_6h", "mean_24h", "n_missing_6h")]
    + ["pieces_sum_6h", "machine_age_days", "hours_since_maintenance", "hours_since_reactive",
       "incidents_24h", "incidents_7d", "max_severity_24h"]
)
CAT_FEATURES = ["model", "criticality"]
# Jamais en entrée du modèle : clés, traçabilité, informations postérieures à t.
NOT_FEATURES = ["machine_code", "prediction_at", "label", "label_status", "label_event_id", "horizon_end",
                "label_mature_at", "gold_run_id"]

LABEL_STATUSES = {
    "positif": "panne confirmée (maintenance reactive) dans (t, t+H]",
    "negatif": "aucune panne ni intervention dans (t, t+H], label consolidé",
    "non_mur": "t + H + C dépasse la date d'arrêté des données : label inconnu, hors entraînement",
    "exclu_intervention_en_cours": "la machine est en intervention à t",
    "exclu_panne_en_cours": "t est dans les 6 h qui précèdent une maintenance reactive : la panne a déjà eu lieu",
    "censure_maintenance_planifiee": "maintenance proactive dans (t, t+H] : elle a pu empêcher la panne, pas de 0 forcé",
}

H = pd.Timedelta(hours=1)


def build_features(tel: pd.DataFrame, machines: pd.DataFrame, maint: pd.DataFrame,
                   incidents: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par relevé horaire = un instant de décision t ; fenêtres [t-W, t) : le relevé daté t est exclu.

    Hypothèse de disponibilité (GLD-AV) : un relevé horaire daté h n'est connu qu'à h + 1 h (agrégat de l'heure).
    tel : machine_code, observed_at_local, MESURES, pieces_produced (grille horaire complète par machine).
    maint : machine_code, maintenance_at (naïf, même horloge), maintenance_type.
    incidents : machine_code, occurred_at_local, severity.
    """
    out = []
    for code, g in tel.sort_values(["machine_code", "observed_at_local"]).groupby("machine_code", sort=True):
        g = g.set_index("observed_at_local")
        steps = g.index.to_series().diff().dropna()
        if not (steps == H).all():  # shift(k) = k heures seulement sur une grille régulière
            raise ValueError(f"{code} : grille horaire irrégulière")
        f = pd.DataFrame(index=g.index)
        for x in MESURES:
            s = g[x].astype(float)
            f[f"{x}_last"] = s.shift(1).ffill(limit=LAST_MAX_AGE_H - 1)
            f[f"{x}_mean_6h"] = s.rolling("6h", closed="left", min_periods=MIN_POINTS_6H).mean()
            f[f"{x}_std_6h"] = s.rolling("6h", closed="left", min_periods=MIN_POINTS_6H).std()
            f[f"{x}_trend_6h"] = s.shift(1) - s.shift(6)  # relevé t-1 h moins relevé t-6 h
            f[f"{x}_mean_24h"] = s.rolling("24h", closed="left", min_periods=MIN_POINTS_24H).mean()
            f[f"{x}_n_missing_6h"] = s.isna().astype(float).rolling("6h", closed="left").sum()
        f["pieces_sum_6h"] = g["pieces_produced"].astype(float).rolling("6h", closed="left",
                                                                         min_periods=MIN_POINTS_6H).sum()
        t = f.index
        m = machines.loc[code]
        f["machine_age_days"] = (t - pd.Timestamp(m["commissioning_date"])).days.astype(float)
        f["model"], f["criticality"] = m["model"], m["criticality"]
        mt = maint[maint.machine_code == code]
        f["hours_since_maintenance"] = _hours_since(t, mt["maintenance_at"])
        f["hours_since_reactive"] = _hours_since(t, mt.loc[mt.maintenance_type == "reactive", "maintenance_at"])
        inc = incidents[incidents.machine_code == code].sort_values("occurred_at_local")
        f["incidents_24h"] = _count_in(t, inc["occurred_at_local"], pd.Timedelta(hours=24))
        f["incidents_7d"] = _count_in(t, inc["occurred_at_local"], pd.Timedelta(days=7))
        f["max_severity_24h"] = [
            inc.loc[(inc.occurred_at_local >= ti - pd.Timedelta(hours=24)) & (inc.occurred_at_local < ti),
                    "severity"].max() if n else 0.0
            for ti, n in zip(t, f["incidents_24h"])]
        f.insert(0, "machine_code", code)
        out.append(f.rename_axis("prediction_at").reset_index())
    return pd.concat(out, ignore_index=True)


def _hours_since(t: pd.DatetimeIndex, events: pd.Series) -> pd.Series:
    """Heures depuis le dernier événement STRICTEMENT avant t (NaN s'il n'y en a pas encore)."""
    ev = events.sort_values().to_numpy()
    i = ev.searchsorted(t.to_numpy(), side="left") - 1
    last = pd.Series(pd.NaT, index=t, dtype="datetime64[ns]")
    ok = i >= 0
    last[ok] = ev[i[ok]]
    return ((t - pd.DatetimeIndex(last)) / H).to_numpy()


def _count_in(t: pd.DatetimeIndex, events: pd.Series, w: pd.Timedelta):
    """Nombre d'événements dans [t - w, t)."""
    ev = events.to_numpy()
    return (ev.searchsorted(t.to_numpy(), "left") - ev.searchsorted((t - w).to_numpy(), "left")).astype(float)


def build_labels(rows: pd.DataFrame, maint: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    """label_status, label (1/0 seulement si final), label_event_id, horizon_end, label_mature_at.

    Priorité : non_mur > intervention en cours > panne en cours > positif > censure > négatif.
    maint : machine_code, maintenance_id, maintenance_at (naïf), maintenance_type, duration_hours.
    """
    hz, c, pre = pd.Timedelta(hours=HORIZON_H), pd.Timedelta(hours=CONSOLIDATION_H), pd.Timedelta(hours=PRE_EVENT_EXCL_H)
    res = []
    for code, g in rows.groupby("machine_code", sort=False):
        t = g["prediction_at"]
        mt = maint[maint.machine_code == code]
        react = mt[mt.maintenance_type == "reactive"].sort_values("maintenance_at")
        plan = mt[mt.maintenance_type != "reactive"]["maintenance_at"].sort_values().to_numpy()
        e = react["maintenance_at"].to_numpy()
        # prochaine panne strictement après t
        j = e.searchsorted(t.to_numpy(), side="right")
        has_next = j < len(e)
        nxt = pd.Series(pd.NaT, index=g.index, dtype="datetime64[ns]")
        nxt[has_next] = e[j[has_next]]
        nxt_id = pd.Series(pd.NA, index=g.index, dtype="Int64")
        nxt_id[has_next] = react["maintenance_id"].to_numpy()[j[has_next]]
        # panne exactement à t ou dans les 6 h qui suivent t (panne déjà survenue)
        k = e.searchsorted(t.to_numpy(), side="left")
        at_or_after = pd.Series(pd.NaT, index=g.index, dtype="datetime64[ns]")
        ok = k < len(e)
        at_or_after[ok] = e[k[ok]]
        in_progress = (at_or_after - t) <= pre
        planned = (plan.searchsorted((t + hz).to_numpy(), "right") - plan.searchsorted(t.to_numpy(), "right")) > 0
        busy = pd.Series(False, index=g.index)
        for start, dur in zip(mt["maintenance_at"], mt["duration_hours"].astype(float)):
            busy |= (t >= start) & (t < start + pd.Timedelta(hours=dur))

        status = pd.Series("negatif", index=g.index)
        status[planned] = "censure_maintenance_planifiee"
        positive = (nxt - t) <= hz
        status[positive] = "positif"
        status[in_progress.fillna(False)] = "exclu_panne_en_cours"
        status[busy] = "exclu_intervention_en_cours"
        status[t + hz + c > cutoff] = "non_mur"
        res.append(pd.DataFrame({
            "label_status": status,
            "label": status.map({"positif": 1, "negatif": 0}).astype("Int64"),
            "label_event_id": nxt_id.where(status == "positif"),
            "horizon_end": t + hz,
            "label_mature_at": t + hz + c,
        }, index=g.index))
    return pd.concat(res).loc[rows.index]


def assign_split(prediction_at: pd.Series) -> pd.Series:
    """train / validation / test par date, et 'purge' dans les H + C heures avant chaque frontière."""
    b1, b2 = (pd.Timestamp(SPLIT_BOUNDS[k]) for k in ("train", "validation"))
    p = pd.Series("test", index=prediction_at.index)
    p[prediction_at < b2] = "validation"
    p[prediction_at < b1] = "train"
    purge = pd.Timedelta(hours=PURGE_H)
    p[((prediction_at >= b1 - purge) & (prediction_at < b1)) | ((prediction_at >= b2 - purge) & (prediction_at < b2))] = "purge"
    return p
