from src.baselines import keyword_drug_class
from src.drug_classes import atc_to_class, atcs_to_classes
from src.llm_features import parse_items

ALLOWED = {"biguanide", "statin", "other"}


def test_parse_good_reply():
    text = '{"items": [{"i": 1, "class": "biguanide"}, {"i": 2, "class": "statin"}]}'
    assert parse_items(text, 2, "class", ALLOWED) == ["biguanide", "statin"]


def test_parse_reply_with_prose_and_code_fence():
    text = 'Here you go:\n```json\n{"items": [{"i": 1, "class": "statin"}]}\n```'
    assert parse_items(text, 1, "class", ALLOWED) == ["statin"]


def test_parse_out_of_order_and_missing_items():
    text = '{"items": [{"i": 3, "class": "other"}, {"i": 1, "class": "statin"}]}'
    assert parse_items(text, 3, "class", ALLOWED) == ["statin", None, "other"]


def test_parse_never_crashes_on_garbage():
    for text in [None, "", "no json here", "{not valid json}", '{"items": "oops"}', "[1, 2]",
                 '{"items": [null, 5, {"i": "x", "class": "statin"}, {"i": 99, "class": "statin"}]}']:
        assert parse_items(text, 2, "class", ALLOWED) == [None, None]


def test_parse_rejects_labels_outside_the_schema():
    text = '{"items": [{"i": 1, "class": "Statins"}, {"i": 2, "class": 7}]}'
    assert parse_items(text, 2, "class", ALLOWED) == [None, None]


def test_atc_longest_prefix_wins():
    assert atc_to_class("A10BA") == "biguanide"
    assert atc_to_class("A10BD") == "other_glucose_lowering"
    assert atc_to_class("C10AA") == "statin"
    assert atc_to_class("C10AX") == "other_lipid_lowering"
    assert atc_to_class("N05BA") == "other"


def test_multi_class_drug_keeps_named_classes_only():
    # aspirin: antiplatelet (B01AC) and analgesic (N02BA -> other)
    assert atcs_to_classes(["B01AC", "N02BA"]) == {"antiplatelet"}
    assert atcs_to_classes([]) == {"other"}


def test_keyword_baseline():
    assert keyword_drug_class("MetFORMIN XR (Glucophage XR)") == "biguanide"
    assert keyword_drug_class("Insulin Glargine  (CVICU Protocol)") == "insulin_basal"
    assert keyword_drug_class("Insulin") == "insulin_rapid_short"
    assert keyword_drug_class("Atorvastatin") == "statin"
    assert keyword_drug_class("Sodium Chloride 0.9%  Flush") == "other"
