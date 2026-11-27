import numpy as np
import pandas as pd
import pytest

from src.feasibility import criteria, funnel


def fake_patients(n: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "t2d_code": rng.random(n) < 0.4,
        "any_evidence": rng.random(n) < 0.5,
        "anchor_age": rng.integers(15, 95, n),
        "excluded": rng.random(n) < 0.05,
        "latest_hba1c": np.where(rng.random(n) < 0.3, np.nan, rng.uniform(5, 12, n)),
        "egfr": np.where(rng.random(n) < 0.1, np.nan, rng.uniform(10, 120, n)),
        "dialysis_code": rng.random(n) < 0.05,
        "pregnancy_code": rng.random(n) < 0.02,
        "positive_hcg": rng.random(n) < 0.01,
    })


@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize("definition", ["def1", "def2"])
def test_counts_never_increase(seed, definition):
    f = funnel(criteria(fake_patients(200, seed), definition))
    assert (f.remaining.diff().dropna() <= 0).all()
    assert f.remaining.iloc[0] == 200
    assert (f.removed >= 0).all()


def test_removed_adds_up():
    f = funnel(criteria(fake_patients(300, 7), "def1"))
    assert f.removed.sum() == f.remaining.iloc[0] - f.remaining.iloc[-1]


def test_def2_never_larger_than_def1():
    df = fake_patients(500, 3)
    a, b = funnel(criteria(df, "def1")), funnel(criteria(df, "def2"))
    assert (b.remaining.values <= a.remaining.values).all()


def test_missing_lab_fails_the_criterion():
    df = fake_patients(1, 0).assign(t2d_code=True, any_evidence=True, anchor_age=50, excluded=False,
                                    latest_hba1c=np.nan, egfr=90.0, dialysis_code=False,
                                    pregnancy_code=False, positive_hcg=False)
    f = funnel(criteria(df, "def2"))
    assert f.remaining.iloc[-1] == 0
    assert f.set_index("step").loc["HbA1c 7.0-10.5% (latest)", "removed"] == 1


def test_hba1c_bounds_are_inclusive():
    df = fake_patients(2, 0).assign(t2d_code=True, any_evidence=True, anchor_age=50, excluded=False,
                                    latest_hba1c=[7.0, 10.5], egfr=90.0, dialysis_code=False,
                                    pregnancy_code=False, positive_hcg=False)
    assert funnel(criteria(df, "def1")).remaining.iloc[-1] == 2
