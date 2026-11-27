# How Much Does a Patient Cohort Depend on Its Definition? EMR Phenotyping, Feasibility and LLM Features

**Question:** when you build a patient cohort from electronic medical record (EMR) data, how much does the answer depend on how you define it: diagnosis codes alone, codes confirmed by labs and medications, or clinical evidence with no code? And for a hypothetical clinical study, how many patients survive each inclusion and exclusion step?

Every real-world-data (RWD) study starts with this choice, usually made quickly and rarely revisited. This project builds a type 2 diabetes (T2D) cohort three ways from MIMIC-IV EMR data with SQL, reads the patients where the definitions disagree, runs a protocol feasibility funnel from each definition, and tests whether an LLM can turn messy EMR text (drug names, diagnosis descriptions) into analysis-ready features, validated against official reference mappings.

## In short

- **Codes and clinical evidence disagree for 1 in 6 patients.** Of 34 patients with a T2D code, 7 have no supporting lab or medication; 10 patients without a code have some evidence. Definition 1 (codes only) finds 34 patients, definition 2 (code + evidence) 27, definition 3 (evidence, no code) 5.
- **Reading the disagreements changed the phenotype.** "Evidence without a code" turned out to be mostly ICU care, not hidden diabetes: sliding-scale insulin, insulin for high potassium, and a cardiac-surgery protocol that gives basal insulin (Lantus) to patients with normal HbA1c. "Code without evidence" is mostly ICD-9 `250.00` ("type II *or unspecified*") recorded as history on an unrelated admission where HbA1c was never measured.
- **The reference mapping had a trap too.** ATC classifies drugs per ingredient, so RxNav gives human insulin *every* insulin action code; taken at face value, regular insulin looks like basal insulin. Insulin action is taken from the RxNorm product name instead.
- **The starting definition moved the screening pool by 20% but not the final count.** In a hypothetical T2D study funnel, definitions 1 and 2 start at 35 vs 28 patients and both end at 9 eligible, because the HbA1c 7.0-10.5% entry criterion is itself evidence of diabetes. Screening "code OR evidence" finds one more eligible patient (10, +11%) that a codes-only query misses. The largest attrition is HbA1c *never measured*, not out of range.
- **On drug names, an LLM ties a keyword list; on diagnosis grouping it wins by 42 points.** Mapping 534 free-text drug strings to 23 drug classes, Claude scored 93.8% and a one-hour keyword list 93.4% against RxNav ATC classes; accepting any ATC use of the ingredient, 98.3% vs 95.3%, and the keyword errors are classic substring bugs ("ny*statin*" read as a statin). Mapping 734 ICD-10 descriptions to ~550 AHRQ CCSR categories, Claude scored 80.9% vs 38.7% for TF-IDF.
- **Structured codes beat text understanding when they exist.** Rebuilding the cohort with LLM-normalized drug classes left definition 2 unchanged (27) but cut definition 3 from 5 to 2: the order strings say only "Insulin", and only the NDC reveals it was Lantus.

## Results: three definitions of type 2 diabetes

| Definition | Rule | Patients |
|---|---|---|
| 1. Codes only | ICD-10 `E11.*` or ICD-9 `250.x0` / `250.x2` | 34 |
| 2. Codes + evidence | code **and** (HbA1c >= 6.5% **or** diabetes medication **or** glucose >= 200 mg/dL on 2+ days) | 27 |
| 3. Evidence, no code | (HbA1c >= 6.5% **or** diabetes medication) **and no** T2D code | 5 |

Excluded from all three: any type 1 (`E10.*`, ICD-9 `250.x1` / `250.x3`) or gestational diabetes code (`O24.4*`, ICD-9 `648.8*`): 1 patient. A "diabetes medication" is a non-insulin glucose-lowering drug or basal (intermediate/long-acting) insulin; rapid and short-acting insulin is not counted because hospitals give it on a sliding scale to many patients without diabetes.

**Codes vs evidence** (99 patients after exclusions):

| | Evidence | No evidence | Total |
|---|---|---|---|
| **T2D code** | 27 | 7 | 34 |
| **No T2D code** | 10 | 55 | 65 |

Among the 34 coded patients, 15 had HbA1c >= 6.5%, 24 a diabetes medication, 23 glucose >= 200 on 2+ days, and 15 never had an HbA1c measured.

Lab itemids used (from `d_labitems`, so the choice can be audited): `50852` % Hemoglobin A1c; `50931` Glucose (blood, chemistry); `50809` Glucose (blood gas); `50912` Creatinine (blood, chemistry); `51085` HCG, urine, qualitative.

## What I found reading the disagreements

Every off-diagonal patient is listed with a plain-language reason in [`reports/disagreements.csv`](reports/disagreements.csv); [notebook 1](notebooks/01_cohort_definitions.ipynb) prints the chart of each example.

- **Cardiac surgery puts patients on basal insulin.** 4 of the 5 definition-3 patients are coronary bypass or valve patients whose generic "Insulin" orders carry the NDC of Lantus (glargine); one order string reads "Insulin Glargine (CVICU Protocol)". Three of them have HbA1c 5.4%, 5.5% and 6.1%. Basal insulin, the medication evidence that looked safest, is not specific to diabetes once a unit protocol uses it.
- **The cases a codes-only cohort misses do exist.** A 26-year-old obese trauma patient (open femur fracture, aortic injury) has HbA1c 7.1% and glucose up to 247 mg/dL, with no diabetes code; a 44-year-old obese patient with coronary disease has HbA1c 6.8%. One inpatient HbA1c is not a diagnosis, but these are exactly the patients worth confirming.
- **High glucose alone is mostly something else.** One patient has glucose >= 200 on 8 different days but HbA1c 5.6%, with alcoholic chronic pancreatitis, cirrhosis, sepsis and dialysis: pancreatic damage and critical illness, not type 2 diabetes. This is why definition 3 does not use glucose.
- **"Code but no evidence" is mostly absence of testing.** 6 of the 7 are ICD-9 `25000` recorded on admissions for something else (seizure, appendicitis, ALS); HbA1c was never measured in 6 of them, and the one that was is 6.1-6.4%. These are probably real but mild or diet-controlled diabetics: in inpatient data, "no evidence" often means "not tested or treated here".

## Results: feasibility funnel for a hypothetical study

Protocol: adults with T2D, latest HbA1c 7.0-10.5%, eGFR >= 30 mL/min/1.73 m², no type 1 or gestational diabetes, no dialysis or end-stage renal disease, not pregnant. eGFR uses the CKD-EPI 2021 race-free equation, unit-tested against the 8 test cases the National Kidney Foundation publishes for laboratories.

![Feasibility funnel by starting definition](reports/figures/feasibility_funnel.png)

| Step | Def 1: codes only | Def 2: codes + evidence | Code OR evidence (def 1 + 3) |
|---|---|---|---|
| T2D by definition | 35 | 28 | 40 |
| Adult (age >= 18) | 35 | 28 | 40 |
| No type 1 or gestational diabetes | 34 | 27 | 39 |
| HbA1c 7.0-10.5% (latest) | 12 | 12 | 13 |
| eGFR >= 30 (latest creatinine) | 9 | 9 | 10 |
| No dialysis / ESRD | 9 | 9 | 10 |
| Not pregnant | **9** | **9** | **10** |

**Counts come from 100 demo patients: the method is the point, not the numbers.** What the funnel shows:
- A lab entry criterion that implies the diagnosis (HbA1c >= 7.0%) makes definitions 1 and 2 converge. The definition still changes the screening workload and the attrition a feasibility report shows at each step.
- The definition changes the final count through **who is screened at all**: only a "code OR evidence" query finds the uncoded patient with HbA1c 7.1%.
- Of 34 coded patients, 15 fail the HbA1c step because HbA1c was **never measured** and only 7 because it was out of range. A real feasibility study would add outpatient labs or plan a screening visit.

## Results: LLM feature engineering vs a reference and a baseline

Two tasks where an LLM turns messy EMR text into analysis-ready categories, each scored against an official mapping and compared with a simple non-LLM baseline. Model: Claude (`claude-sonnet-5-5`), 40 strings per call, JSON output with a fixed schema; every reply parsed without failures.

**Privacy by design:** only drug strings and ICD-10 code descriptions are sent to the API, never patient-level records (no subject IDs, dates or values). Strings are deduplicated first and every answer is cached in `data/cache/`.

| Task | Input | Gold standard | LLM | Baseline |
|---|---|---|---|---|
| A. Medication class (strict) | 534 distinct `drug` strings | ATC class via NDC -> RxNav | **93.8%** | keyword list 93.4% |
| A. Medication class (lenient) | same | any ATC use of the ingredient | **98.3%** | keyword list 95.3% |
| A. Diabetes drugs only | 12 strings | same | 100% | 100% |
| B. Diagnosis group (strict) | 734 ICD-10-CM descriptions | AHRQ CCSR default category | **80.9%** | TF-IDF 38.7% |
| B. Diagnosis group (lenient) | same | any CCSR category AHRQ assigns | **86.9%** | TF-IDF 41.7% |

**A. Medication normalization: the baseline is close, and the reference has holes.**
- Most drug strings are generic names spelled out, so a keyword list does as well as the LLM under strict scoring. If the only question were "does the LLM beat keywords here", the answer would be no.
- Two-thirds of the LLM's strict misses (24 of 33) are the reference, not the LLM. ATC is assigned per ingredient, so lidocaine patches and jelly carry the antiarrhythmic code, ibuprofen a cardiac code (it closes a patent ductus in newborns), the B-vitamin Nephrocaps a lipid-lowering code (niacin), and heparin catheter flushes count as anticoagulants. The LLM reads product and route.
- The keyword errors that remain are the ones keyword lists always make: "ny**statin**" matches the statin rule, "lidocaine-**pril**ocaine" the ACE-inhibitor rule, and brand names (Nexium, Tricor, Avapro) and abbreviations ("Digox") are missed. The LLM's 9 remaining errors are defensible: methadone and hydrocodone are opioids that ATC files under addiction and cough medicines.

**Does it change the cohort?** Definition 2 stays at 27 patients with RxNav, LLM or keyword medication classes. Definition 3 drops from 5 to 2 with either text-based source, and the 3 patients who drop are the cardiac-surgery patients on the Lantus protocol: their orders say "Insulin", and only the NDC says Lantus. Here that removes likely false positives, but for the wrong reason. Text normalization is for fields that have no structured code.

**B. Diagnosis grouping: here the LLM earns its cost.** Picking one of ~550 categories needs medical knowledge: TF-IDF sends "cardiac tamponade" to *cardiac cancers*, "amyotrophic lateral sclerosis" to *multiple sclerosis* and "cellulitis of left lower limb" to *fracture of the lower limb*; the LLM gets them right. Of its 140 strict disagreements, 44 are another category AHRQ also assigns and 82 are in the right body system. The diabetes codes show the typical case: CCSR's default groups them by complication (END002/END003), the LLM by type (END005 "Diabetes mellitus, Type 2"), which AHRQ also assigns. Where an official mapping exists, use it; the result matters for vocabularies that have none.

Details: [notebook 3](notebooks/03_llm_features.ipynb), [`reports/llm_drug_errors.csv`](reports/llm_drug_errors.csv), [`reports/llm_ccsr_disagreements.csv`](reports/llm_ccsr_disagreements.csv).

### When is an LLM worth it?

The usual objection is "an LLM is more expensive." On this project the money is the smallest cost:

- **It pays per unique string, not per patient.** 534 drug strings and 734 ICD descriptions, 40 per call, come to 33 API calls for the whole run. Answers are cached, so a rerun costs nothing and a new dataset only pays for strings not seen before. The CCSR category list is sent once as a cached system prompt.
- **Cost follows vocabulary size, not hospital size.** A hospital ten times larger does not have ten times more drug names, so the bill grows slowly while the alternative, a person mapping strings by hand, grows with every new string.
- **The gain depends on the task.** For drug names, which are regular, a keyword list is almost as good (93.4% vs 93.8% strict). For diagnosis groups, which need medical knowledge, the LLM doubles the baseline (80.9% vs 38.7%). The LLM is worth it where the text is varied and the mapping needs knowledge, not everywhere.
- **The best option is an official mapping, when it exists.** NDC -> RxNav and ICD-10 -> AHRQ CCSR are free and exact; they are the gold standards here. The LLM belongs where no lookup exists: free-text orders without an NDC, local hospital codes, abbreviations, misspellings, notes. Testing it where the answer is known is how we know how far to trust it where it isn't.
- **The costs that matter more are not money.** Reproducibility (the model is pinned and every answer cached), validation (it still needs a gold standard to be measured against) and privacy (only strings are sent, never patient records).

| Decision | Why |
|---|---|
| Use the LLM for diagnosis grouping | +42 points over TF-IDF; the task needs medical knowledge |
| Keep official mappings as the first choice | Free, exact and auditable; the LLM is the fallback for text without a code |
| Deduplicate strings and cache every answer | Cost scales with unique strings; reruns are free and reproducible |
| Send only strings, no patient-level data | Privacy by design |

## Data

- **MIMIC-IV Clinical Database Demo v2.2** (Johnson A, Bulgarelli L, Pollard T, Horng S, Celi LA, Mark R. PhysioNet), [physionet.org/content/mimic-iv-demo/2.2](https://physionet.org/content/mimic-iv-demo/2.2/), license: **Open Data Commons Open Database License v1.0**. 100 de-identified patients from Beth Israel Deaconess Medical Center. Tables used: `patients`, `admissions`, `diagnoses_icd`, `d_icd_diagnoses`, `labevents`, `d_labitems`, `prescriptions`. Not committed; download commands below.
- **AHRQ CCSR for ICD-10-CM diagnoses** (DXCCSR v2027.1), Healthcare Cost and Utilization Project, Agency for Healthcare Research and Quality, [hcup-us.ahrq.gov/toolssoftware/ccsr/dxccsr.jsp](https://hcup-us.ahrq.gov/toolssoftware/ccsr/dxccsr.jsp). Not committed; download command below.
- **NLM RxNav APIs** (RxNorm and RxClass, ATC source), [lhncbc.nlm.nih.gov/RxNav](https://lhncbc.nlm.nih.gov/RxNav/APIs/): NDC -> RxNorm concept -> ATC class. Responses cached in `data/cache/` and committed, so the analysis reruns offline.

Things to know about the data:
- **Dates are shifted** per patient into 2100-2200 for privacy; they are only meaningful within a patient.
- **ICD-9 and ICD-10 coexist** (`icd_version`): the US switched in October 2015 and MIMIC-IV spans 2008-2019, so every code rule has both branches.
- **100 patients from one hospital**: this is a methods demonstration, not a clinical finding.

## Methods

- **SQL first.** All cohort logic is in [`sql/`](sql/) and runs on DuckDB directly over the gzipped CSVs: diagnosis flags (`01`), lab and medication evidence (`02`), the three definitions (`03`), feasibility inputs (`04`). Each threshold has a comment explaining the choice.
- **Medication classes** come from the NDC on each prescription via RxNav (ATC level 4), collapsed into 23 cardiometabolic classes plus "other" ([`src/drug_classes.py`](src/drug_classes.py)). Insulin action (rapid/short vs basal) is taken from the RxNorm product name, because ATC assigns human insulin to every action class.
- **Feasibility window:** the whole available record; each lab criterion uses the most recent value, and a missing lab fails the criterion (a site cannot enroll someone whose eligibility it cannot confirm).
- **Tests** (`pytest`, 53 tests): eGFR against the NKF's published values, ICD-9/ICD-10 rules run through the real SQL on fixture tables (E11 vs E10, the ICD-9 5th digit, version matters), funnel monotonicity on random data, LLM reply parsing on malformed input, ATC-to-class mapping, insulin action from RxNorm names, strict vs lenient scoring and the keyword baseline.

## Limitations

- **100 demo patients from a single hospital**, with shifted dates and mostly inpatient data: no outpatient prescriptions or labs, so "no evidence" often means "not measured here".
- **The phenotype is simplified.** The validated eMERGE type 2 diabetes algorithm (Kho AN et al., *JAMIA* 2012;19:212-218; [PheKB](https://phekb.org/phenotype/type-2-diabetes-mellitus)) also uses counts of codes across encounters, outpatient medication history, and type 1 medication patterns; this project uses one code and one piece of evidence.
- **Inpatient HbA1c and glucose are confounded by acute illness**, transfusion and kidney failure; one value is not a diagnosis.
- **The LLM was evaluated on drug strings and code descriptions, not clinical notes.** MIMIC-IV-Note requires credentialed access, and the demo has no notes. The gold standards (RxNav ATC, AHRQ CCSR) are themselves mappings with choices built in, as the insulin case shows.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q

# MIMIC-IV demo hosp tables (ODbL v1.0)
mkdir -p data/raw/hosp && cd data/raw/hosp
for t in patients admissions diagnoses_icd d_icd_diagnoses labevents d_labitems prescriptions; do
  curl -LO https://physionet.org/files/mimic-iv-demo/2.2/hosp/$t.csv.gz
done
cd ../../..

# AHRQ DXCCSR mapping
mkdir -p data/ref && cd data/ref
curl -LO https://hcup-us.ahrq.gov/toolssoftware/ccsr/DXCCSR_v2027-1.zip && unzip DXCCSR_v2027-1.zip
cd ../..

python -m src.run_all                       # rebuilds every table in reports/ and the figure
python notebooks/build_notebooks.py         # regenerates and executes the three notebooks
```

RxNav and LLM answers are cached in `data/cache/`, so everything reruns without network access or an API key. To label new strings with the LLM, put `ANTHROPIC_API_KEY=...` in a `.env` file.

## Repository layout

```
sql/        cohort logic (DuckDB SQL)
src/        loaders, RxNav client, eGFR, funnel, LLM labeling, baselines, run_all
tests/      pytest suite
notebooks/  01 cohort definitions, 02 feasibility funnel, 03 LLM features (executed)
reports/    tables (CSV) and figures
data/cache/ cached RxNav and LLM responses (raw data is not committed)
```
