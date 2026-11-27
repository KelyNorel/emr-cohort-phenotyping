"""Write and execute the notebooks (python notebooks/build_notebooks.py [01 02 03])."""
import sys
from pathlib import Path

import nbformat as nbf
from nbclient import NotebookClient

HERE = Path(__file__).parent
md, code = nbf.v4.new_markdown_cell, nbf.v4.new_code_cell

SETUP = """import sys, json
from pathlib import Path
ROOT = Path.cwd().parent
sys.path.insert(0, str(ROOT))
import pandas as pd
pd.set_option("display.max_colwidth", 80); pd.set_option("display.width", 160)
from src.db import connect, REPORTS, FIGURES, CACHE
con = connect()"""


def nb01() -> list:
    C = []
    C += [md("""# 1. Who has type 2 diabetes? Three ways to define a cohort from EMR data

**The question.** A real-world-data (RWD) study starts by deciding *who is in the cohort*. In EMR
(electronic medical record) data there is no column called "has diabetes". There are only traces
of care: diagnosis codes billed at each admission, lab results, and medication orders. A
**phenotype** (or *computable phenotype*) is a rule that turns those traces into a yes/no label.

This notebook builds three type 2 diabetes (T2D) definitions and checks how much they agree:

| Definition | Rule | What it trusts |
|---|---|---|
| **1. Codes only** | any T2D diagnosis code | billing |
| **2. Codes + evidence** | T2D code **and** (HbA1c >= 6.5% **or** a diabetes medication **or** glucose >= 200 mg/dL on 2+ days) | billing confirmed by clinical data |
| **3. Evidence, no code** | (HbA1c >= 6.5% **or** diabetes medication) **and no** T2D code | clinical data the billing missed |

Everyone with a type 1 or gestational diabetes code is excluded from all three.

**Data.** MIMIC-IV Clinical Database Demo v2.2: 100 de-identified patients from Beth Israel
Deaconess Medical Center (Boston), open access under the Open Data Commons Open Database License
v1.0. With 100 patients this is a **methods demonstration**, not a clinical finding.""")]
    C += [code(SETUP)]

    C += [md("""## 1.1 What an EMR extract looks like

MIMIC's `hosp` module is a set of relational tables, one per kind of event. Each row in an event
table belongs to a patient (`subject_id`) and usually to a hospital stay (`hadm_id`). The `d_`
tables are dictionaries that explain the codes.

We load the gzipped CSVs straight into **DuckDB**, an in-process SQL database: no server, it reads
the files where they are, and all the cohort logic is written as plain SQL files in `sql/`.""")]
    C += [code("""tables = ["patients", "admissions", "diagnoses_icd", "d_icd_diagnoses", "labevents", "d_labitems", "prescriptions"]
pd.DataFrame({t: con.execute(f"select count(*) from {t}").fetchall()[0] for t in tables}, index=["rows"]).T""")]
    C += [code("""con.execute("select * from patients limit 5").df()""")]
    C += [md("""Two quirks to know before trusting anything:

- **Dates are shifted** into the future (years 2100-2200) to protect privacy. Each patient has their
  own shift, so dates are only meaningful *within* a patient. `anchor_age` is the age in
  `anchor_year`; we use it as the patient's age.
- **ICD-9 and ICD-10 coexist.** US hospitals switched from ICD-9 to ICD-10 in October 2015, and MIMIC
  covers 2008-2019, so the same disease appears under two coding systems. `icd_version` says which.""")]

    C += [md("""## 1.2 Diagnosis codes

ICD codes are stored without the dot: ICD-10 `E11.9` is `E119`, ICD-9 `250.02` is `25002`.

- **ICD-10:** `E11.*` = type 2 diabetes, `E10.*` = type 1, `O24.4*` = gestational.
- **ICD-9:** `250.xy`, where the **5th digit** carries the type: 0 = type 2 *or unspecified*,
  2 = type 2 uncontrolled, 1 = type 1, 3 = type 1 uncontrolled. So `25000` is "diabetes without
  complication, type II or unspecified type". Counting it as T2D is the usual convention, but it is
  a known source of noise.

Here are all diabetes-related codes in the demo, with their official descriptions:""")]
    C += [code("""con.execute('''
select d.icd_version, d.icd_code, any_value(l.long_title) as description, count(distinct d.subject_id) as patients
from diagnoses_icd d join d_icd_diagnoses l using (icd_code, icd_version)
where (d.icd_version = 10 and (d.icd_code like 'E10%' or d.icd_code like 'E11%' or d.icd_code like 'O24%'))
   or (d.icd_version = 9 and (d.icd_code like '250%' or d.icd_code like '6488%'))
group by all order by patients desc''').df()""")]
    C += [md("""The rules are in `sql/01_diabetes_codes.sql`. The core is two regular expressions on the ICD-9
5th digit (`^250[0-9][02]$` for type 2, `^250[0-9][13]$` for type 1), tested in
`tests/test_icd_rules.py` on a small fixture table.""")]
    C += [code("""print((ROOT / "sql/01_diabetes_codes.sql").read_text()[:2500])""")]

    C += [md("""## 1.3 Lab evidence

Labs live in `labevents`, identified by an `itemid`. The same test can have several itemids
(glucose from the chemistry analyzer vs the blood gas machine), so the first step is always to look
them up in `d_labitems` and **print the ones you use**, so anyone can audit the choice:""")]
    C += [code("""from src.cohort import LAB_ITEMIDS
ids = sorted({i for v in LAB_ITEMIDS.values() for i in v})
labs = con.execute(f'''
select l.itemid, d.label, d.fluid, d.category, count(*) as results, count(distinct l.subject_id) as patients,
       min(l.valuenum) as min, median(l.valuenum) as median, max(l.valuenum) as max, any_value(l.valueuom) as unit
from labevents l join d_labitems d using (itemid)
where l.itemid in ({','.join(map(str, ids))}) group by all order by l.itemid''').df()
labs""")]
    C += [md("""- **HbA1c** (glycated hemoglobin) reflects average glucose over ~3 months. >= 6.5% is the ADA
  diagnostic threshold. Only patients someone thought to test have a value.
- **Glucose** in the hospital is mostly random (non-fasting). The ADA threshold for a random value is
  >= 200 mg/dL, but sick patients spike (stress hyperglycemia), so we require it on 2+ different days.""")]

    C += [md("""## 1.4 Medication evidence, and the insulin problem

Prescriptions have a free-text `drug` name and an **NDC** (National Drug Code, the 11-digit product
code on the package). To get a drug *class* from the NDC we use the free NLM **RxNav** API:

`NDC -> RxNorm concept (RXCUI) -> ATC class`

ATC is the WHO's hierarchical drug classification: `A10` drugs used in diabetes, `A10B` non-insulin
glucose-lowering drugs, `A10BA` biguanides (metformin). We collapse ATC codes into ~23 classes
relevant to cardiometabolic care (`src/drug_classes.py`). All API answers are cached in `data/cache/`.""")]
    C += [code("""from src.cohort import gold_ndc_classes, build_rx_class, build_cohorts
ndc_cls = gold_ndc_classes(con)   # NDC -> set of classes, from cached RxNav answers
rx_gold = build_rx_class(con, ndc_classes=ndc_cls)
n_rx = con.execute("select count(*) from prescriptions").fetchall()[0][0]
n_ndc = con.execute("select count(*) from prescriptions where ndc is not null and ndc <> '0'").fetchall()[0][0]
print(f"{n_rx} prescriptions, {n_ndc} with a usable NDC, {len(ndc_cls)} distinct NDCs with an ATC class")""")]
    C += [md("""Now the catch. The most common diabetes-related order string is just **"Insulin"**. Looking at the
NDCs behind it shows it is not one drug:""")]
    C += [code("""ins = rx_gold[rx_gold.drug.str.contains("insulin", case=False)]
ins.groupby(["drug", "cls"]).subject_id.nunique().rename("patients").reset_index().sort_values("patients", ascending=False)""")]
    C += [md("""In hospital, **rapid/short-acting insulin** is given on a *sliding scale* to almost anyone whose
glucose runs high, diabetic or not, and regular insulin is a standard treatment for high potassium
(hyperkalemia). Counting any insulin as diabetes evidence would label most of the hospital as
diabetic. So the phenotype counts only **basal (long-acting) insulin and non-insulin diabetes
drugs** as evidence. The NDC can tell basal from rapid insulin even when the string says just
"Insulin"; a text-only approach cannot (this comes back in notebook 3).

**A trap in the reference itself.** ATC is assigned per *ingredient*, and "insulin, regular, human"
appears under every insulin action code (A10AB rapid ... A10AE long-acting), because the same
human insulin is sold in all forms. Taking ATC at face value made "Insulin Human Regular" look like
basal insulin. So for insulin products the action comes from the RxNorm product name instead
("insulin glargine", "insulin isophane" = NPH -> basal; "insulin, regular", "insulin lispro" -> rapid):""")]
    C += [code("""names = json.loads((CACHE / "rxnav_rxcui_name.json").read_text())
atc = json.loads((CACHE / "rxnav_rxcui_atc.json").read_text())
from src.drug_classes import insulin_action
pd.DataFrame([{"RxNorm product": n, "ATC codes from RxNav": ", ".join(atc[r]), "our class": insulin_action(n)} for r, n in names.items()])""")]

    C += [md("""## 1.5 Build the three definitions

The SQL runs in order: `01_diabetes_codes.sql` (code flags) -> `02_diabetes_evidence.sql` (lab and
medication evidence) -> `03_t2d_definitions.sql` (the definitions). Result: one row per patient.""")]
    C += [code("""t2d = build_cohorts(con, rx_gold)
from src.cohort import definition_counts
definition_counts(t2d).rename("patients").to_frame()""")]

    C += [md("""## 1.6 Do codes and evidence agree?

The 2x2 table below crosses "has a T2D code" with "has any clinical evidence" (HbA1c >= 6.5%, a
diabetes medication, or glucose >= 200 on 2+ days), after excluding type 1 / gestational.
The diagonal is agreement; the off-diagonal cells are where the definitions disagree.""")]
    C += [code("""from src.cohort import codes_vs_evidence
tab = codes_vs_evidence(t2d)
tab.to_csv(REPORTS / "codes_vs_evidence.csv")
tab""")]
    C += [code("""# Which piece of evidence does the work, among patients with a T2D code?
d = t2d[t2d.def1_codes_only]
pd.Series({"HbA1c >= 6.5%": d.hba1c_ge65.sum(), "diabetes medication": d.diabetes_med.sum(),
           "glucose >= 200 on 2+ days": d.glucose_ge200_x2.sum(), "any of the three": d.any_evidence.sum(),
           "HbA1c never measured": (d.n_hba1c == 0).sum(), "patients with T2D code": len(d)}).rename("patients").to_frame()""")]

    C += [md("""## 1.7 The disagreements, one by one

Each patient off the diagonal, with the reason in plain language:""")]
    C += [code("""from src.cohort import disagreements
dis = disagreements(t2d)
dis.to_csv(REPORTS / "disagreements.csv", index=False)
dis""")]
    C += [md("""To understand a disagreement you have to read the record. This helper prints one patient's
diagnoses, diabetes-relevant labs and diabetes-relevant drug orders:""")]
    C += [code("""def chart(sid):
    # One patient on one screen: main + diabetes-relevant diagnoses, glucose labs, and
    # diabetes-relevant orders with the class their NDC maps to.
    sex, age = con.execute(f"select gender, anchor_age from patients where subject_id={sid}").fetchall()[0]
    n_adm = con.execute(f"select count(*) from admissions where subject_id={sid}").fetchall()[0][0]
    print(f"===== subject {sid}: {sex}, {age} y, {n_adm} admission(s)")
    print(con.execute(f'''select distinct icd_version v, icd_code, left(long_title, 75) as diagnosis
                         from diagnoses_icd join d_icd_diagnoses using (icd_code, icd_version)
                         where subject_id={sid} and (seq_num <= 2 or regexp_matches(lower(long_title),
                         'diab|insulin|glyc|obes|kidney|renal|pancrea|bypass|aortocoronary|valve|cirrh|sepsis'))''').df().to_string(index=False))
    print(con.execute(f'''select itemid, count(*) n, min(valuenum) min, max(valuenum) max from labevents
                         where subject_id={sid} and itemid in (50852, 50931, 50809) group by 1''').df().to_string(index=False))
    r = rx_gold[(rx_gold.subject_id == sid) & rx_gold.drug.str.contains(
        'insulin|metformin|glipizide|glyburide|glimepiride|gliptin|glutide|gliflozin|glitazone', case=False, na=False)]
    print(r[["drug", "cls"]].drop_duplicates().rename(columns={"cls": "class from NDC"}).to_string(index=False))
    print()""")]

    C += [md("""### Code but no evidence

Patients billed for T2D with no HbA1c >= 6.5%, no diabetes drug, and glucose >= 200 on fewer than
2 days. Two examples:""")]
    C += [code("""chart(10024043); chart(10016810)""")]
    C += [md("""What these look like:
- **Almost all are ICD-9 `25000`**, "type II *or unspecified* type, without complication", coded as
  a comorbidity on an admission for something else (seizure, appendicitis, ALS). The code records
  that the patient *has a history* of diabetes; nothing in this hospital stay treats it.
- **HbA1c was never measured** in most of them, so the absence of evidence is mostly absence of
  testing, not evidence of absence. One patient (10024043) has HbA1c 6.1-6.4%: diet-controlled or
  well-controlled diabetes, or prediabetes coded loosely.
- The ones flagged "sliding-scale insulin only" got rapid insulin, which the phenotype does not
  count: consistent with diabetes managed with diet or oral drugs at home that were held in hospital.

**Takeaway:** definition 2 is stricter, but these are probably real (mild or controlled) diabetics. In
an inpatient-only extract, "no evidence" often just means "not tested or not treated here".""")]

    C += [md("""### Evidence but no code

Patients with HbA1c >= 6.5% or a diabetes drug but no T2D code (definition 3), plus patients
whose only evidence is high glucose (not in definition 3, shown for completeness).""")]
    C += [code("""chart(10004457); chart(10019385); chart(10008454)""")]
    C += [md("""What these look like:
- **The cardiac surgery insulin protocol.** 4 of the 5 definition-3 patients are cardiac patients
  (coronary bypass, valve replacement) whose generic "Insulin" orders include the NDC of **Lantus
  (glargine)**: the cardiac ICU's glucose protocol (one order string literally says "Insulin Glargine
  (CVICU Protocol)"). Three of them have a normal or prediabetic HbA1c (5.4%, 5.5%, 6.1%):
  **basal insulin is not specific to diabetes either** once a protocol uses it.
- **Possibly undiagnosed or uncoded diabetes.** Two patients have HbA1c in the diabetic range with no
  code: 10019385 (6.8%, obese, coronary disease, also on the CVICU glargine protocol) and 10008454
  (7.1%, a 26-year-old obese trauma patient with glucose up to 247). These are the cases a
  codes-only cohort misses. A single HbA1c in an acute admission still needs confirmation.
- **High glucose alone is mostly stress or another disease.** 10039708 has glucose >= 200 on 8 days
  but HbA1c 5.6%, with alcoholic pancreatitis, cirrhosis, sepsis and dialysis: pancreatic damage and
  critical illness, not type 2 diabetes (and HbA1c is unreliable with kidney failure and anemia).
  This is why definition 3 does not use glucose.

**Takeaway:** "evidence without a code" is mostly ICU care, not hidden diabetes. Medication evidence
needs context (which unit, which protocol), and labs need the right test (HbA1c, not glucose).""")]
    return C


GOLD_SETUP = """from src.cohort import gold_ndc_classes, build_rx_class, build_cohorts
t2d = build_cohorts(con, build_rx_class(con, ndc_classes=gold_ndc_classes(con)))"""


def nb02() -> list:
    C = []
    C += [md("""# 2. Feasibility: how many patients would a study actually get?

Before a sponsor commits to a clinical study, someone asks: *how many eligible patients does this
site (or this database) have?* That is a **feasibility** analysis. It takes the protocol's
inclusion and exclusion criteria, applies them one at a time, and reports how many patients
survive each step: a **funnel** (or "attrition table"; in published studies it becomes the
CONSORT-style flow diagram).

**Hypothetical protocol** (a typical glucose-lowering drug study):

| # | Criterion | Why trials use it |
|---|---|---|
| 1 | Type 2 diabetes | the target population |
| 2 | Adult (age >= 18) | consent and dosing |
| 3 | No type 1 or gestational diabetes | different disease mechanism |
| 4 | HbA1c 7.0-10.5% | above target (room to show an effect) but not so high that the patient needs rescue therapy |
| 5 | eGFR >= 30 mL/min/1.73 m^2 | below that, kidney function limits many diabetes drugs |
| 6 | No dialysis / end-stage renal disease | same reason, and very different patients |
| 7 | Not pregnant | safety |

The funnel is run from three starting points: definition 1 (codes only), definition 2 (codes +
evidence) and "code OR evidence" (definition 1 plus definition 3 from notebook 1, i.e. also
screening patients nobody coded). The question: does the starting definition change the final count?

**Counts are from 100 demo patients. The method is what matters, not the numbers.**""")]
    C += [code(SETUP)]
    C += [code(GOLD_SETUP)]

    C += [md("""## 2.1 Kidney function: eGFR from creatinine

Labs report **creatinine**, a muscle waste product the kidneys clear. Protocols ask for **eGFR**
(estimated glomerular filtration rate): how much blood the kidneys filter per minute. eGFR is
*estimated* from creatinine, age and sex with the **CKD-EPI 2021** equation, which since 2021 no
longer uses race:

    eGFR = 142 x min(Scr/k, 1)^a x max(Scr/k, 1)^-1.200 x 0.9938^age x 1.012 [if female]
    k = 0.7 (F) or 0.9 (M);  a = -0.241 (F) or -0.302 (M)

The function is in `src/egfr.py` and is unit-tested against the 8 test cases the National Kidney
Foundation publishes for labs implementing the equation:""")]
    C += [code("""from src.egfr import ckd_epi_2021
cases = [(18, "M", 0.90, 127), (18, "M", 0.91, 125), (18, "F", 0.70, 128), (18, "F", 0.71, 126),
         (90, "M", 0.50, 97), (90, "M", 1.50, 44), (90, "F", 0.50, 89), (90, "F", 1.50, 33)]
pd.DataFrame([{"age": a, "sex": s, "creatinine": c, "NKF expected": e, "ours": round(ckd_epi_2021(c, a, s == "F"))}
              for a, s, c, e in cases])""")]

    C += [md("""## 2.2 The screening window

Dates are shifted per patient and most patients have 1-3 admissions, so the window is the whole
available record, and each lab criterion uses the patient's **most recent** value, as a site would
at screening. (Using the maximum ever would qualify someone on an old HbA1c that has since been
treated down.) A patient with no HbA1c or no creatinine **fails** that criterion: a site cannot
enroll someone whose eligibility it cannot confirm. The SQL is `sql/04_feasibility.sql`.""")]
    C += [code("""from src.feasibility import patient_inputs, criteria, funnel, compare_funnels, plot_funnels
df = patient_inputs(con, t2d)
df.loc[df.t2d_code, ["subject_id", "anchor_age", "gender", "latest_hba1c", "latest_creatinine", "egfr",
                     "dialysis_code", "pregnancy_code", "positive_hcg", "any_evidence"]].round(1).head(10)""")]

    C += [md("""## 2.3 The funnel, step by step

Definition 1 first, with how many patients each step removes:""")]
    C += [code("""funnel(criteria(df, "def1"))""")]
    C += [code("""funnel(criteria(df, "def2"))""")]

    C += [md("""## 2.4 Three starting definitions side by side""")]
    C += [code("""cmp = compare_funnels(df)
cmp.to_csv(REPORTS / "feasibility_funnel.csv", index=False)
plot_funnels(cmp, FIGURES / "feasibility_funnel.png");
cmp""")]
    C += [md("""**Reading the funnel.**

- **Definitions 1 and 2 start 20% apart (35 vs 28) and end at the same number.** That is not a
  bug: the HbA1c 7.0-10.5% criterion *is* lab evidence of diabetes, so everyone who passes it
  already satisfies definition 2's evidence requirement. Once a protocol has a lab entry
  criterion that implies the diagnosis, the code-vs-evidence choice stops mattering for the final
  count. It still matters for everything before that step: the screening workload (how many charts
  a site reviews) and the reported attrition at each step, which reviewers of a feasibility report
  read closely.
- **Where the definition does change the final count is in who gets screened at all.** Starting
  from "code OR evidence" adds patients with a diabetic HbA1c but no diabetes code. Here one of
  them survives every criterion (10 eligible instead of 9, +11%): the 26-year-old trauma patient
  with HbA1c 7.1% from notebook 1. A codes-only site query would never find her. (One HbA1c during
  an acute admission is not a diagnosis, so in a real study she would be a "confirm at screening"
  candidate, not an enrollee.)
- **The HbA1c step removes the most people**, and mostly because HbA1c was **never measured**
  (next table). In inpatient data, missing tests are the main reason for attrition, not values out
  of range. A real feasibility study would pull outpatient labs or plan a screening visit.
- **eGFR >= 30 removes the dialysis patients before the dialysis step does**, so the dialysis
  criterion removes nobody: the order of criteria changes the "removed" column, never the final count.""")]
    C += [md("""## 2.5 Which criterion bites hardest?

Among patients with a T2D code, why do people fail the HbA1c step? (missing vs out of range)""")]
    C += [code("""d = df[df.t2d_code & ~df.excluded]
pd.Series({
    "HbA1c never measured": d.latest_hba1c.isna().sum(),
    "latest HbA1c < 7.0 (at target)": (d.latest_hba1c < 7.0).sum(),
    "latest HbA1c 7.0-10.5 (eligible)": d.latest_hba1c.between(7.0, 10.5).sum(),
    "latest HbA1c > 10.5": (d.latest_hba1c > 10.5).sum(),
    "eGFR < 30 among them": (d.egfr < 30).sum(),
}).rename("patients").to_frame()""")]
    C += [md("""Who are the patients that only the "code OR evidence" start finds?""")]
    C += [code("""steps_any = criteria(df, "any")
keep = pd.concat([m.fillna(False).astype(bool) for _, m in steps_any], axis=1).all(axis=1)
df.loc[keep & ~df.t2d_code, ["subject_id", "anchor_age", "gender", "latest_hba1c", "egfr", "diabetes_drugs"]].round(1)""")]
    return C


def nb03() -> list:
    C = []
    C += [md("""# 3. LLM feature engineering, checked against a reference

EMR data is full of messy text that has to become clean categories before analysis: drug names
typed or picked from a pharmacy system, diagnosis descriptions, units. The classic fix is a
mapping table or a pile of keyword rules. An LLM can do the mapping directly, but **only a
comparison against a trusted reference tells you whether to trust it**.

Two tasks, each with a gold standard and a simple baseline the LLM must beat:

| Task | Input (text) | Output | Gold standard | Baseline |
|---|---|---|---|---|
| **A. Medication normalization** | free-text `drug` string from `prescriptions` | one of 23 drug classes + "other" | ATC class from **RxNav**, via the NDC on the same order | keyword matching on generic and brand names |
| **B. Diagnosis grouping** | ICD-10-CM long description | AHRQ **CCSR** category (~550) | AHRQ's official DXCCSR mapping | TF-IDF similarity to the category names |

**Privacy by design.** Only drug strings and code descriptions are sent to the API, never anything
patient-level (no subject_id, dates or values). Each distinct string is sent once and every answer
is cached in `data/cache/`, so the notebook reruns without API calls.

**Model.** Claude (`claude-sonnet-5-5`) via the Anthropic API, 40 strings per call, JSON output with
a fixed schema, and a parser (`parse_items`) that never crashes: a missing or invalid label becomes
`None` and counts as an error.""")]
    C += [code(SETUP)]
    C += [code("""from src.cohort import gold_ndc_classes, build_rx_class, build_cohorts
from src.drug_classes import CLASS_NAMES, DIABETES_MED_CLASSES
from src.baselines import keyword_drug_class, tfidf_ccsr, load_ccsr, ccsr_categories
from src.llm_features import llm_drug_classes, llm_ccsr
from src.db import REF
ndc_cls = gold_ndc_classes(con)""")]

    C += [md("""## A. Medication normalization

**Gold label per drug string.** One string can sit on many orders with different NDCs (different
manufacturers, strengths, or, as seen in notebook 1, different insulins). The gold label for a string
is the **set** of classes its NDCs map to. The LLM (or baseline) is correct if its answer is in that
set. Strings whose NDCs RxNav could not classify (IV bags, supplies, NDC missing) have no gold label
and are left out of the scoring.

**Strict and lenient.** ATC codes are assigned per *ingredient*, not per product or route, and many
ingredients have several: lidocaine is a local anesthetic (N01BB) *and* an IV antiarrhythmic (C01BB),
ibuprofen is an analgesic (M01AE) *and* a cardiac drug for newborns (C01EB). The strict gold keeps
the named (cardiometabolic) class, which suits the phenotype but turns a lidocaine patch into an
"antiarrhythmic". The lenient gold also accepts any other ATC use of the same ingredient.""")]
    C += [code("""from src.llm_eval import drug_gold_table
gold = drug_gold_table(con, ndc_cls, gold_ndc_classes(con, all_uses=True))
print(len(gold), "distinct drug strings with a gold class;",
      (gold.gold.map(len) > 1).sum(), "with several strict classes,",
      (gold.lenient.map(len) > 1).sum(), "with several ATC uses")
gold.head(8)""")]
    C += [code("""llm = llm_drug_classes(gold.drug.tolist())   # cached after the first run
gold["llm"] = gold.drug.map(llm)
gold["keyword"] = gold.drug.map(keyword_drug_class)
from src.llm_eval import score_drugs
acc = score_drugs(gold)
acc.to_csv(REPORTS / "llm_drug_accuracy.csv")
acc""")]
    C += [md("""**Strict scoring: a tie.** The LLM and a keyword list written in an hour score the same
(~93-94%), and both get all 12 diabetes-drug strings right. Most strings are easy: generic names
spelled out in full. If the question were only "can an LLM beat keywords on this data", the
answer would be **no**.

**What the strict misses are.** Look at the strings the LLM "got wrong" under strict scoring but
that match another ATC use of the same ingredient:""")]
    C += [code("""from src.llm_eval import reference_artifacts
art = reference_artifacts(gold)
art""")]
    C += [md("""These are the reference, not the LLM, being wrong *for this purpose*: topical lidocaine (jelly,
patch, PICC insertion) is not an antiarrhythmic; ibuprofen and indomethacin carry a cardiac code
because they close a patent ductus in newborns; Nephrocaps (a B-vitamin) becomes "lipid lowering"
through niacin; heparin flushes keep catheters open rather than anticoagulate the patient. The LLM
reads the product and route; ATC only knows the ingredient.

**Lenient scoring: the LLM pulls ahead** (98% vs 95%), and the errors that remain are different in kind:""")]
    C += [code("""from src.llm_eval import errors
err = errors(gold)
err.to_csv(REPORTS / "llm_drug_errors.csv", index=False)
err""")]
    C += [md("""- **The keyword baseline fails the way keyword lists always fail.** "Ny**statin**" (an antifungal)
  matches the statin rule; "lidocaine-**pril**ocaine" matches the ACE-inhibitor rule ("-pril");
  brand names (Nexium, Tricor, Avapro) and abbreviations ("Digox", "Sulfameth/Trimethoprim") are
  missed. Each fix is easy, but you only find them by checking against a reference.
- **The LLM's remaining "errors" are defensible.** Methadone and hydrocodone-acetaminophen are
  opioids; ATC files methadone under addiction treatment (N07BC) and hydrocodone combinations under
  cough medicines (R05DA). Rifaximin is an antibiotic that ATC files as an intestinal anti-infective.
  Sotalol is both a beta blocker and an antiarrhythmic.

Confusion table of the LLM against the strict gold (rows: gold, columns: LLM answer):""")]
    C += [code("""from src.llm_eval import confusion
confusion(gold, "llm")""")]

    C += [md("""## Does it change the cohort?

The real test of a feature is whether the analysis built on it changes. Rebuild definition 2
from notebook 1 with medication classes from (a) RxNav gold via NDC, (b) the LLM reading the
drug string, (c) the keyword baseline:""")]
    C += [code("""from src.llm_eval import cohort_with
rows = {}
for name, kwargs in {"RxNav gold (NDC)": dict(ndc_classes=ndc_cls),
                     "LLM (drug string)": dict(drug_classes={d: c for d, c in llm.items() if c}),
                     "keyword baseline": dict(drug_classes={d: keyword_drug_class(d) for d in con.execute("select distinct drug from prescriptions").df().drug.dropna()})}.items():
    rows[name] = cohort_with(con, **kwargs)
cohorts = pd.DataFrame({k: v[0] for k, v in rows.items()}).T
cohorts.to_csv(REPORTS / "cohort_by_med_source.csv")
cohorts""")]
    C += [code("""gold_t2d = rows["RxNav gold (NDC)"][1]
for name in ["LLM (drug string)", "keyword baseline"]:
    other = rows[name][1]
    m = gold_t2d.merge(other, on="subject_id", suffixes=("_gold", "_x"))
    diff = m[(m.def2_codes_evidence_gold != m.def2_codes_evidence_x) | (m.def3_evidence_no_code_gold != m.def3_evidence_no_code_x)]
    print(name, "- patients whose def 2 or def 3 label changes:", len(diff))
    if len(diff):
        print(diff[["subject_id", "def2_codes_evidence_gold", "def2_codes_evidence_x", "def3_evidence_no_code_gold",
                    "def3_evidence_no_code_x", "diabetes_drugs_gold", "diabetes_drugs_x"]].to_string(index=False))""")]
    C += [md("""**Definition 2 does not move (27 with every source). Definition 3 drops from 5 to 2**, and the
three patients who drop are exactly the cardiac-surgery patients from notebook 1: their orders say
just "Insulin", and only the NDC reveals it was Lantus. Neither the LLM nor the keywords can see
that, so both call it rapid-acting insulin.

Here that happens to *remove* three likely false positives (their HbA1c is 5.4-6.1%), so the
text-based cohort looks "better". It is better for the wrong reason: the same blindness would also
drop a real diabetic whose basal insulin was ordered as "Insulin". **When a structured code (NDC)
exists, it carries information no amount of text understanding can recover**; the LLM is the tool
for the fields that have no code.""")]

    C += [md("""## B. Diagnosis grouping (ICD-10 -> CCSR)

AHRQ's **CCSR** (Clinical Classifications Software Refined) groups ~75,000 ICD-10-CM codes into
~550 clinically meaningful categories (e.g. `END005` "Diabetes mellitus, Type 2"), the standard way
to turn diagnoses into analysis features. Here the LLM sees only the code's text description and
must pick the category. Gold = AHRQ's default inpatient category (or the first category when the
code has no default). "Lenient" also accepts any of the up-to-6 categories AHRQ assigns the code.""")]
    C += [code("""ccsr = load_ccsr(REF / "DXCCSR_v2027-1.csv")
cats = ccsr_categories(ccsr)
codes = con.execute("select distinct icd_code from diagnoses_icd where icd_version = 10").df().icd_code
dx = ccsr[ccsr.icd_code.isin(codes)].copy()
dx["llm"] = dx.description.map(llm_ccsr(dx.description.tolist(), cats))
dx["tfidf"] = dx.description.map(tfidf_ccsr(dx.description.tolist(), cats))
from src.llm_eval import score_ccsr
sc = score_ccsr(dx)
sc.to_csv(REPORTS / "llm_ccsr_accuracy.csv")
sc""")]
    C += [md("""**Here the LLM wins clearly: about 81% vs 39%.** Picking one of ~550 categories from a text
description takes medical knowledge that word overlap cannot supply. TF-IDF sends "cardiac
tamponade" to *cardiac cancers*, "amyotrophic lateral sclerosis" to *multiple sclerosis*,
"cellulitis of left lower limb" to *fracture of the lower limb* and "anorexia nervosa" to
*diabetes mellitus, type 1*; the LLM gets all four right. Unlike the drug task, this is where an LLM
earns its cost.

What kind of disagreements are left?""")]
    C += [code("""from src.llm_eval import ccsr_disagreements
cd = ccsr_disagreements(dx, cats)
cd.to_csv(REPORTS / "llm_ccsr_disagreements.csv", index=False)
same_system = cd.llm.str[:3] == cd.ccsr_gold.str[:3]
pd.Series({
    "LLM disagrees with the default category": len(cd),
    "... but picked another category AHRQ also assigns (lenient match)": int(cd.lenient_ok.sum()),
    "... same body system (first 3 letters of the code)": int(same_system.sum()),
    "... different body system": int((~same_system).sum()),
}).rename("ICD-10 codes").to_frame()""")]
    C += [md("""The diabetes codes, the ones this project cares about, show the most common pattern:""")]
    C += [code("""cd[cd.icd_code.str.startswith(("E10", "E11"))][["icd_code", "description", "ccsr_gold", "gold_desc", "llm", "llm_desc", "lenient_ok"]]""")]
    C += [md("""CCSR's default groups diabetes **by complication** (END002 "without complication", END003 "with
complication"); the LLM groups it **by type** (END005 "Type 2"). AHRQ assigns both to every one of
these codes, so all are lenient matches. For a T2D phenotype the LLM's choice is arguably the more
useful one. Other strict misses follow CCSR-specific conventions, for example bleeding ulcers go to
"GI hemorrhage" rather than "ulcer", and stroke after-effects to "sequela of cerebral infarction".

Codes where the LLM chose a category AHRQ does not assign at all:""")]
    C += [code("""cd[~cd.lenient_ok][["icd_code", "description", "gold_desc", "llm_desc"]].head(20)""")]
    C += [md("""Many of these are boundary calls rather than mistakes. Hepatorenal syndrome is kidney failure
caused by liver disease: CCSR files it under liver, the LLM under kidney. Symptom codes (R codes:
tachycardia, hypoxemia, splenomegaly) go to CCSR's "signs and symptoms" buckets, while the LLM
tends to pick the organ-specific condition. A study that uses CCSR should use AHRQ's file directly,
since it is free and exact; the LLM result matters for the many vocabularies that have **no**
official grouping file.""")]
    C += [code("""# By body system (first 3 letters of the CCSR code): where does the LLM disagree most?
dx["system"] = dx.ccsr_gold.str[:3]
dx["llm_ok"] = dx.llm == dx.ccsr_gold
dx.groupby("system").agg(codes=("llm_ok", "size"), llm_accuracy=("llm_ok", "mean")).sort_values("codes", ascending=False).round(2).head(15)""")]
    C += [md("""## Summary

| Task | LLM | Baseline | Verdict |
|---|---|---|---|
| Drug string -> class (strict) | ~94% | keywords ~93% | tie: most drug strings are easy |
| Drug string -> class (lenient) | ~98% | keywords ~95% | LLM ahead; keyword errors are substring and brand-name bugs |
| ICD-10 description -> CCSR (strict) | ~81% | TF-IDF ~39% | LLM clearly better: needs medical knowledge |
| Cohort (definition 2) | 27 | 27 (gold 27) | unchanged |
| Cohort (definition 3) | 2 | 2 (gold 5) | text cannot see the NDC that says "Lantus" |

1. **Validate against a reference, then read the disagreements.** Half of what looked like LLM
   errors on drugs were the reference being coarse (ATC is per ingredient, not per product).
2. **Beat a baseline before claiming a win.** On drug names, keywords tie; on diagnosis grouping the
   LLM wins by 40 points.
3. **Prefer structured codes when they exist.** Text normalization is for the fields that have none.""")]
    return C


BUILDERS = {"01": ("01_cohort_definitions.ipynb", nb01), "02": ("02_feasibility_funnel.ipynb", nb02),
            "03": ("03_llm_features.ipynb", nb03)}


def build(key: str) -> None:
    name, fn = BUILDERS[key]
    nb = nbf.v4.new_notebook()
    nb.cells = fn()
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    NotebookClient(nb, timeout=600, kernel_name="python3", resources={"metadata": {"path": str(HERE)}}).execute()
    nbf.write(nb, HERE / name)
    print("wrote", name)


if __name__ == "__main__":
    for k in sys.argv[1:] or list(BUILDERS):
        build(k)
