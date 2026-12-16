"""Règles Gold : fenêtres « as of t », statuts de label, découpage avec purge. Sans base de données."""

import pandas as pd
import pytest

from gold import rules as r

T0 = pd.Timestamp("2025-06-01 00:00")


def tel(hours=48, temp=50.0):
    t = pd.date_range(T0, periods=hours, freq="h")
    return pd.DataFrame({"machine_code": "M1", "observed_at_local": t, "temperature_c": temp,
                         "pressure_bar": 200.0, "voltage_mean_v": 230.0, "rotation_mean_rpm": 1600.0,
                         "pieces_produced": 10})


MACH = pd.DataFrame({"commissioning_date": [pd.Timestamp("2020-01-01")], "model": ["X"], "criticality": ["LOW"]},
                    index=pd.Index(["M1"], name="machine_code"))
NO_MAINT = pd.DataFrame({"maintenance_id": pd.Series([], dtype=int), "machine_code": [], "maintenance_at": pd.Series([], dtype="datetime64[ns]"),
                         "maintenance_type": [], "duration_hours": []})
NO_INC = pd.DataFrame({"machine_code": [], "occurred_at_local": pd.Series([], dtype="datetime64[ns]"), "severity": []})


def feats(df):
    return r.build_features(df, MACH, NO_MAINT, NO_INC).set_index("prediction_at")


def test_le_releve_date_t_n_entre_pas_dans_la_ligne_t():
    df = tel()
    df.loc[df.observed_at_local == T0 + pd.Timedelta(hours=10), "temperature_c"] = 110.0
    f = feats(df)
    at = T0 + pd.Timedelta(hours=10)
    assert f.loc[at, "temperature_c_mean_6h"] == 50.0 and f.loc[at, "temperature_c_last"] == 50.0
    after = at + pd.Timedelta(hours=1)
    assert f.loc[after, "temperature_c_last"] == 110.0
    assert f.loc[after, "temperature_c_mean_6h"] == pytest.approx((5 * 50 + 110) / 6)


def test_tendance_et_absences_sur_le_passe():
    df = tel()
    df["temperature_c"] = range(48)  # +1 °C par heure
    df.loc[3, "pressure_bar"] = None
    f = feats(df)
    assert f.loc[T0 + pd.Timedelta(hours=10), "temperature_c_trend_6h"] == 5  # relevé t-1 h moins relevé t-6 h
    assert f.loc[T0 + pd.Timedelta(hours=5), "pressure_bar_n_missing_6h"] == 1


def test_pas_assez_de_points_donne_nan_pas_zero():
    f = feats(tel())
    assert pd.isna(f.loc[T0 + pd.Timedelta(hours=2), "temperature_c_mean_6h"])


def test_grille_irreguliere_refusee():
    with pytest.raises(ValueError):
        feats(tel().drop(index=5))


def labels(maint, hours=200, cutoff_h=200):
    rows = pd.DataFrame({"machine_code": "M1", "prediction_at": pd.date_range(T0, periods=hours, freq="h")})
    return r.build_labels(rows, maint, T0 + pd.Timedelta(hours=cutoff_h)).set_index(rows.prediction_at)


def maint(*events):
    return pd.DataFrame([{"maintenance_id": i, "machine_code": "M1", "maintenance_at": T0 + pd.Timedelta(hours=h),
                          "maintenance_type": typ, "duration_hours": 2.0} for i, (h, typ) in enumerate(events, 1)])


def status(lab, h):
    return lab.loc[T0 + pd.Timedelta(hours=h), "label_status"]


def test_statuts_autour_d_une_panne():
    lab = labels(maint((50, "reactive")))
    assert status(lab, 20) == "negatif"                    # panne à 30 h : hors (t, t+24]
    assert status(lab, 26) == "positif" and lab.loc[T0 + pd.Timedelta(hours=26), "label"] == 1
    assert lab.loc[T0 + pd.Timedelta(hours=26), "label_event_id"] == 1
    assert status(lab, 44) == "exclu_panne_en_cours"       # 6 h avant : panne déjà survenue
    assert status(lab, 51) == "exclu_intervention_en_cours"
    assert status(lab, 52) == "negatif"
    assert pd.isna(lab.loc[T0 + pd.Timedelta(hours=44), "label"])


def test_maintenance_planifiee_censure_au_lieu_de_zero():
    lab = labels(maint((50, "proactive")))
    assert status(lab, 30) == "censure_maintenance_planifiee"
    assert pd.isna(lab.loc[T0 + pd.Timedelta(hours=30), "label"])


def test_label_non_mur_avant_consolidation():
    lab = labels(NO_MAINT, cutoff_h=200)
    assert status(lab, 128) == "negatif"                   # 128 + 24 + 48 = 200
    assert status(lab, 129) == "non_mur"


def test_decoupage_chronologique_avec_purge():
    b1 = pd.Timestamp(r.SPLIT_BOUNDS["train"])
    t = pd.Series([b1 - pd.Timedelta(hours=r.PURGE_H + 1), b1 - pd.Timedelta(hours=r.PURGE_H), b1,
                   pd.Timestamp(r.SPLIT_BOUNDS["validation"])])
    assert list(r.assign_split(t)) == ["train", "purge", "validation", "test"]


def test_aucune_cle_ni_label_parmi_les_features():
    assert not set(r.NOT_FEATURES) & set(r.NUM_FEATURES + r.CAT_FEATURES)


def test_snapshot_parquet_type_ordre_stable_et_relu(tmp_path):
    from gold.build import write_snapshot
    df = pd.DataFrame({"machine_code": ["M2", "M1"], "prediction_at": [T0, T0], "label_status": ["negatif", "non_mur"],
                       "partition": ["train", "test"], "model": ["X", "Y"], "criticality": ["LOW", "HIGH"],
                       "label": pd.array([0, pd.NA], dtype="Int64"), "temperature_c_mean_6h": [50.0, None]})
    a, b = write_snapshot(df, tmp_path / "a.parquet"), write_snapshot(df[::-1], tmp_path / "b.parquet")
    assert a.read_bytes() == b.read_bytes()  # même contenu, même ordre d'entrée ou non : mêmes octets
    back = pd.read_parquet(a)
    assert list(back.machine_code) == ["M1", "M2"] and back.label.dtype == "Int64" and pd.isna(back.label[0])
