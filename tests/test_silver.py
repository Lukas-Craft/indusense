"""Règles Silver : fonctions pures, sans base de données."""

import datetime as dt
from decimal import Decimal

import pytest

from silver.rules import (
    RULES, ConversionError, consolidate, expected_description, merge_date_time, shift_of, to_aware_timestamp,
    to_decimal, to_flag, to_int, to_local_timestamp,
)


def test_mesure_texte_devient_numerique():
    assert to_decimal("46.348") == Decimal("46.348")


def test_vide_devient_none_mais_pas_les_codes():
    assert to_decimal("") is None and to_decimal(None) is None
    for code in ("NA", "NULL", "abc"):
        with pytest.raises(ConversionError):
            to_decimal(code)
    assert to_decimal("0") == Decimal("0")  # "0" est une mesure, pas une absence


def test_entier_refuse_un_decimal():
    assert to_int("42") == 42
    with pytest.raises(ConversionError):
        to_int("4.2")


def test_fuseaux():
    assert to_local_timestamp("2025-06-01 00:00:00") == dt.datetime(2025, 6, 1)
    with pytest.raises(ConversionError):
        to_local_timestamp("2025-06-01 00:00:00+00")  # TPS-01 : pas de fuseau attendu
    assert to_aware_timestamp("2025-06-15 10:00:00+00").utcoffset() == dt.timedelta(0)
    with pytest.raises(ConversionError):
        to_aware_timestamp("2025-06-15 10:00:00")  # TPS-03 : on ne suppose pas UTC


def test_fusion_date_heure():
    assert merge_date_time("2025-06-01", "05:42") == dt.datetime(2025, 6, 1, 5, 42)
    assert merge_date_time("2025-06-01", "") is None


def test_drapeau():
    assert to_flag("1") is True and to_flag("0") is False
    with pytest.raises(ConversionError):
        to_flag("2")


def test_equipe_deduite_de_l_heure():
    assert [shift_of(h) for h in (5, 6, 13, 14, 21, 22, 0)] == [
        "nuit", "matin", "matin", "apres-midi", "apres-midi", "nuit", "nuit"]


def test_description_derivable():
    assert expected_description("proactive", "courroie moteur", None) == "Remplacement programmé courroie moteur"
    assert expected_description("reactive", "x", "INC-000037") == "Intervention corrective après INC-000037"


def test_consolidation_moyenne_des_valeurs_presentes():
    assert consolidate([Decimal("46.348"), Decimal("46.332")]) == Decimal("46.340")
    assert consolidate([Decimal("10"), None]) == Decimal("10.000")  # l'absence ne compte pas comme 0
    assert consolidate([None, None]) is None


def test_chaque_regle_est_justifiee():
    for rule_id, (kind, src, tgt, desc, justification, validation) in RULES.items():
        assert all((kind, src, tgt, desc, justification, validation)), rule_id
