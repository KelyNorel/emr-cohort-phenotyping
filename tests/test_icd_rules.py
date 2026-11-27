"""Run the real sql/01_diabetes_codes.sql on a tiny fixture so the tests check the SQL itself."""
import duckdb
import pandas as pd
import pytest

from src.db import run_sql


def flags_for(codes: list[tuple[str, int]]) -> pd.Series:
    con = duckdb.connect()
    con.execute("create table patients as select 1 as subject_id")
    df = pd.DataFrame({"subject_id": 1, "icd_code": [c for c, _ in codes], "icd_version": [v for _, v in codes]})
    con.register("dx", df)
    con.execute("create table diagnoses_icd as select * from dx")
    run_sql(con, "01_diabetes_codes.sql")
    return con.execute("select * from dx_flags").df().iloc[0]


@pytest.mark.parametrize("code,version", [("E119", 10), ("E1165", 10), ("25000", 9), ("25002", 9), ("25062", 9)])
def test_type2_codes(code, version):
    f = flags_for([(code, version)])
    assert f.t2d_code and not f.t1d_code


@pytest.mark.parametrize("code,version", [("E1010", 10), ("E109", 10), ("25001", 9), ("25013", 9)])
def test_type1_codes_are_not_type2(code, version):
    f = flags_for([(code, version)])
    assert f.t1d_code and not f.t2d_code


def test_icd9_fifth_digit_decides_type():
    # Same 4 leading characters, only the 5th digit differs.
    assert flags_for([("25040", 9)]).t2d_code
    assert flags_for([("25041", 9)]).t1d_code


def test_version_matters():
    # 'E119' is only a diabetes code in ICD-10; ICD-9 E-codes are external causes of injury.
    assert not flags_for([("E119", 9)]).t2d_code


def test_other_diabetes_types_are_not_type2():
    # E13 other specified diabetes, E08 diabetes due to underlying condition, E16.2 hypoglycemia
    for code in ["E139", "E0800", "E162"]:
        f = flags_for([(code, 10)])
        assert not f.t2d_code and not f.t1d_code


def test_gestational_and_dialysis():
    assert flags_for([("O2441", 10)]).gdm_code
    assert flags_for([("64880", 9)]).gdm_code
    assert flags_for([("Z992", 10)]).dialysis_code
    assert flags_for([("V4511", 9)]).dialysis_code


def test_patient_without_diagnoses_gets_false_flags():
    con = duckdb.connect()
    con.execute("create table patients as select 1 as subject_id")
    con.execute("create table diagnoses_icd (subject_id int, icd_code varchar, icd_version int)")
    run_sql(con, "01_diabetes_codes.sql")
    f = con.execute("select * from dx_flags").df().iloc[0]
    assert not (f.t2d_code or f.t1d_code or f.gdm_code or f.dialysis_code)
