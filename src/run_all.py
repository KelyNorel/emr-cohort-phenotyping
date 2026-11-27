"""Rebuild every table and figure from the raw data: python -m src.run_all

Uses the cached RxNav and LLM answers in data/cache/; anything not cached is fetched (RxNav is
free; the LLM step needs ANTHROPIC_API_KEY in .env and is skipped without it).
"""
import json
import os

from dotenv import load_dotenv

from .baselines import ccsr_categories, keyword_drug_class, load_ccsr, tfidf_ccsr
from .cohort import (build_cohorts, build_rx_class, codes_vs_evidence, definition_counts,
                     disagreements, gold_ndc_classes)
from .db import CACHE, FIGURES, REF, REPORTS, ROOT, connect
from .feasibility import compare_funnels, patient_inputs, plot_funnels
from .llm_eval import ccsr_disagreements, cohort_with, drug_gold_table, errors, score_ccsr, score_drugs


def main() -> None:
    REPORTS.mkdir(exist_ok=True)
    FIGURES.mkdir(exist_ok=True)
    con = connect()

    # Part 1
    ndc_cls = gold_ndc_classes(con)
    t2d = build_cohorts(con, build_rx_class(con, ndc_classes=ndc_cls))
    print(definition_counts(t2d).to_string(), "\n")
    codes_vs_evidence(t2d).to_csv(REPORTS / "codes_vs_evidence.csv")
    disagreements(t2d).to_csv(REPORTS / "disagreements.csv", index=False)

    # Part 2
    cmp = compare_funnels(patient_inputs(con, t2d))
    cmp.to_csv(REPORTS / "feasibility_funnel.csv", index=False)
    plot_funnels(cmp, FIGURES / "feasibility_funnel.png")
    print(cmp.to_string(index=False), "\n")

    # Part 3
    load_dotenv(ROOT / ".env")
    have_cache = (CACHE / "llm_drug_class.json").exists() and (CACHE / "llm_ccsr.json").exists()
    if not (os.environ.get("ANTHROPIC_API_KEY") or have_cache):
        print("No ANTHROPIC_API_KEY and no LLM cache: skipping Part 3.")
        return
    from .llm_features import llm_ccsr, llm_drug_classes
    gold = drug_gold_table(con, ndc_cls, gold_ndc_classes(con, all_uses=True))
    llm = llm_drug_classes(gold.drug.tolist())
    gold["llm"], gold["keyword"] = gold.drug.map(llm), gold.drug.map(keyword_drug_class)
    acc = score_drugs(gold)
    acc.to_csv(REPORTS / "llm_drug_accuracy.csv")
    errors(gold).to_csv(REPORTS / "llm_drug_errors.csv", index=False)
    print(acc.to_string(), "\n")

    all_drugs = con.execute("select distinct drug from prescriptions where drug is not null").df().drug
    counts = {
        "RxNav gold (NDC)": cohort_with(con, ndc_classes=ndc_cls)[0],
        "LLM (drug string)": cohort_with(con, drug_classes={d: c for d, c in llm.items() if c})[0],
        "keyword baseline": cohort_with(con, drug_classes={d: keyword_drug_class(d) for d in all_drugs})[0],
    }
    import pandas as pd
    pd.DataFrame(counts).T.to_csv(REPORTS / "cohort_by_med_source.csv")

    ccsr = load_ccsr(REF / "DXCCSR_v2027-1.csv")
    cats = ccsr_categories(ccsr)
    codes = con.execute("select distinct icd_code from diagnoses_icd where icd_version = 10").df().icd_code
    dx = ccsr[ccsr.icd_code.isin(codes)].copy()
    dx["llm"] = dx.description.map(llm_ccsr(dx.description.tolist(), cats))
    dx["tfidf"] = dx.description.map(tfidf_ccsr(dx.description.tolist(), cats))
    sc = score_ccsr(dx)
    sc.to_csv(REPORTS / "llm_ccsr_accuracy.csv")
    ccsr_disagreements(dx, cats).to_csv(REPORTS / "llm_ccsr_disagreements.csv", index=False)
    print(sc.to_string())


if __name__ == "__main__":
    main()
