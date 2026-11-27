import pandas as pd

from src.drug_classes import insulin_action
from src.llm_eval import reference_artifacts, score_drugs


def toy():
    return pd.DataFrame({
        "drug": ["Lidocaine 5% Patch", "Metformin", "Nystatin Cream"],
        "gold": [{"antiarrhythmic_cardiac_glycoside"}, {"biguanide"}, {"other"}],
        "lenient": [{"antiarrhythmic_cardiac_glycoside", "other"}, {"biguanide"}, {"other"}],
        "n_orders": [10, 5, 1],
        "llm": ["other", "biguanide", "other"],
        "keyword": ["other", "biguanide", "statin"],
    })


def test_lenient_accepts_other_uses_of_the_ingredient():
    acc = score_drugs(toy())
    assert acc.loc["llm", "errors (strict / lenient)"] == "1 / 0"
    assert acc.loc["keyword", "errors (strict / lenient)"] == "2 / 1"


def test_reference_artifacts_are_strict_misses_that_match_leniently():
    art = reference_artifacts(toy())
    assert art.drug.tolist() == ["Lidocaine 5% Patch"]


def test_insulin_action_from_rxnorm_name():
    assert insulin_action("insulin glargine 100 UNT/ML Injectable Solution [Lantus]") == "insulin_basal"
    assert insulin_action("insulin isophane, human 70 UNT/ML / insulin, regular, human 30 UNT/ML [Humulin]") == "insulin_basal"
    assert insulin_action("insulin, regular, human 100 UNT/ML Injectable Solution [Humulin R]") == "insulin_rapid_short"
    assert insulin_action("insulin lispro 100 UNT/ML Injectable Solution [Humalog]") == "insulin_rapid_short"
