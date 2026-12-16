"""Vérifier que le Gold est exploitable SANS toucher au test : pipelines ajustés sur le train, mesurés sur la validation.

Tout `fit` (imputation, encodeur, scaler, modèle) voit uniquement le train. Pas de SMOTE (voir docs/GOLD.md §6).
"""

import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from gold.rules import CAT_FEATURES, NUM_FEATURES

ALERT_RATE = 0.005  # budget d'alertes : 0,5 % des heures-machine de validation (~ la prévalence du train)


def logistic() -> Pipeline:
    prep = ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=True)),
                          ("scale", StandardScaler())]), NUM_FEATURES),
        ("cat", OneHotEncoder(handle_unknown="ignore"), CAT_FEATURES),
    ])
    return Pipeline([("prepare", prep), ("model", LogisticRegression(class_weight="balanced", max_iter=2000))])


def compare(df: pd.DataFrame) -> tuple[pd.DataFrame, Pipeline]:
    """df : gold.observation + colonne `partition`. Retourne le tableau de validation et le pipeline ajusté."""
    if (df["partition"] == "test").any():
        raise ValueError("le test reste gelé : ne pas le passer à compare()")
    used = df[df["label"].notna()]
    tr, va = used[used.partition == "train"], used[used.partition == "validation"]
    y_tr, y_va = tr["label"].astype(int), va["label"].astype(int)
    X = NUM_FEATURES + CAT_FEATURES
    pipe = logistic().fit(tr[X], y_tr)
    scores = {
        "Dummy (prévalence du train)": DummyClassifier(strategy="prior").fit(tr[X], y_tr).predict_proba(va[X])[:, 1],
        "Règle : hausse de température sur 6 h": va["temperature_c_trend_6h"].fillna(-1e9).to_numpy(),
        "Régression logistique pondérée": pipe.predict_proba(va[X])[:, 1],
    }
    rows = []
    for name, s in scores.items():
        s = pd.Series(s, index=va.index)
        alert = s >= s.quantile(1 - ALERT_RATE)  # seuil choisi sur la validation, jamais sur le test
        tp = int((alert & (y_va == 1)).sum())
        found = va.loc[alert & (y_va == 1), "label_event_id"].nunique()
        rows.append({"modèle": name, "PR-AUC": round(average_precision_score(y_va, s), 4),
                     "alertes": int(alert.sum()), "précision": round(tp / max(int(alert.sum()), 1), 3),
                     "rappel (lignes)": round(tp / max(int(y_va.sum()), 1), 3),
                     "pannes détectées": f"{found} / {va.loc[y_va == 1, 'label_event_id'].nunique()}"})
    return pd.DataFrame(rows), pipe
