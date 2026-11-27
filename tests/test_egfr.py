import math

import pytest

from src.egfr import ckd_epi_2021

# Test cases published by the National Kidney Foundation for labs implementing CKD-EPI 2021
# ("Example request or ticket to the IT team to implement the CKD-EPI 2021 equation"), rounded
# to whole numbers as the NKF reports them. They cover both sexes on both sides of the kappa knot.
NKF_CASES = [
    (18, False, 0.90, 127),
    (18, False, 0.91, 125),
    (18, True, 0.70, 128),
    (18, True, 0.71, 126),
    (90, False, 0.50, 97),
    (90, False, 1.50, 44),
    (90, True, 0.50, 89),
    (90, True, 1.50, 33),
]


@pytest.mark.parametrize("age,female,scr,expected", NKF_CASES)
def test_matches_nkf_published_values(age, female, scr, expected):
    assert round(ckd_epi_2021(scr, age, female)) == expected


def test_under_18_not_calculated():
    assert math.isnan(ckd_epi_2021(1.0, 17, True))


@pytest.mark.parametrize("scr", [None, 0, -1, float("nan")])
def test_missing_or_invalid_creatinine_not_calculated(scr):
    assert math.isnan(ckd_epi_2021(scr, 50, False))


def test_egfr_decreases_with_creatinine_and_age():
    assert ckd_epi_2021(1.0, 50, False) > ckd_epi_2021(2.0, 50, False)
    assert ckd_epi_2021(1.0, 40, False) > ckd_epi_2021(1.0, 70, False)
