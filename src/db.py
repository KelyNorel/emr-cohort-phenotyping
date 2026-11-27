"""Load the MIMIC-IV demo hosp/ tables into DuckDB and run the SQL files in sql/."""
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "hosp"
SQL = ROOT / "sql"
CACHE = ROOT / "data" / "cache"
REF = ROOT / "data" / "ref"
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"

TABLES = ["patients", "admissions", "diagnoses_icd", "d_icd_diagnoses",
          "labevents", "d_labitems", "prescriptions"]

# Columns DuckDB would guess wrong. NDCs are 11-digit codes with leading zeros, so they must
# stay text; letting DuckDB infer them as integers drops the zeros and breaks the RxNav lookup.
TYPES = {"prescriptions": {"ndc": "VARCHAR", "gsn": "VARCHAR"},
         "diagnoses_icd": {"icd_code": "VARCHAR"},
         "d_icd_diagnoses": {"icd_code": "VARCHAR"}}


def connect(raw_dir: Path = RAW) -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB with one view per raw CSV (the gzipped files are read in place)."""
    con = duckdb.connect()
    for t in TABLES:
        types = TYPES.get(t)
        opts = f", types={types}" if types else ""
        con.execute(f"create view {t} as select * from read_csv('{raw_dir / (t + '.csv.gz')}'{opts})")
    return con


def run_sql(con: duckdb.DuckDBPyConnection, name: str) -> None:
    """Execute every statement in sql/<name>."""
    con.execute((SQL / name).read_text())
