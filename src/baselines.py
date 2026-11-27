"""Simple non-LLM baselines the LLM has to beat.

Drugs: keyword matching on generic and common brand names (what an analyst would write in an hour).
CCSR: TF-IDF similarity between the ICD-10 description and each CCSR category description.
"""
import re

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from .drug_classes import OTHER

# Order matters only for insulin: basal names are checked before the generic word "insulin".
DRUG_KEYWORDS: list[tuple[str, list[str]]] = [
    ("insulin_basal", ["glargine", "lantus", "detemir", "levemir", "degludec", "tresiba", "nph", "humulin n",
                       "70/30", "75/25", "toujeo", "basaglar"]),
    ("insulin_rapid_short", ["insulin", "humalog", "lispro", "novolog", "aspart", "glulisine", "regular"]),
    ("biguanide", ["metformin", "glucophage"]),
    ("sulfonylurea", ["glipizide", "glyburide", "glimepiride", "glucotrol"]),
    ("thiazolidinedione", ["pioglitazone", "rosiglitazone", "actos"]),
    ("dpp4_inhibitor", ["sitagliptin", "linagliptin", "saxagliptin", "alogliptin", "januvia", "tradjenta"]),
    ("glp1_agonist", ["liraglutide", "semaglutide", "dulaglutide", "exenatide", "victoza", "ozempic", "trulicity"]),
    ("sglt2_inhibitor", ["empagliflozin", "dapagliflozin", "canagliflozin", "jardiance", "farxiga"]),
    ("statin", ["statin"]),
    ("other_lipid_lowering", ["ezetimibe", "fenofibrate", "gemfibrozil", "niacin", "colesevelam"]),
    ("ace_inhibitor", ["pril"]),
    ("arb", ["sartan"]),
    ("beta_blocker", ["olol", "carvedilol", "labetalol"]),
    ("calcium_channel_blocker", ["dipine", "diltiazem", "verapamil"]),
    ("diuretic", ["furosemide", "lasix", "torsemide", "bumetanide", "thiazide", "chlorthalidone",
                  "spironolactone", "metolazone", "acetazolamide", "eplerenone", "amiloride", "triamterene"]),
    ("antiplatelet", ["aspirin", "clopidogrel", "plavix", "ticagrelor", "prasugrel", "dipyridamole"]),
    ("anticoagulant", ["heparin", "enoxaparin", "lovenox", "warfarin", "coumadin", "apixaban", "eliquis",
                       "rivaroxaban", "xarelto", "dabigatran", "argatroban", "bivalirudin", "fondaparinux"]),
    ("nitrate_antianginal", ["nitroglycerin", "isosorbide", "ranolazine"]),
    ("antiarrhythmic_cardiac_glycoside", ["amiodarone", "digoxin", "lidocaine", "procainamide", "sotalol", "flecainide"]),
    ("opioid", ["oxycodone", "morphine", "hydromorphone", "dilaudid", "fentanyl", "tramadol", "methadone",
                "hydrocodone", "codeine", "percocet", "meperidine", "buprenorphine"]),
    ("proton_pump_inhibitor", ["prazole"]),
    ("antibacterial", ["cillin", "cef", "vancomycin", "mycin", "floxacin", "metronidazole", "penem",
                       "sulfamethoxazole", "bactrim", "doxycycline", "linezolid", "daptomycin", "tazobactam",
                       "aztreonam", "nitrofurantoin", "tetracycline"]),
]


def keyword_drug_class(drug: str) -> str:
    s = (drug or "").lower()
    for cls, words in DRUG_KEYWORDS:
        if any(w in s for w in words):
            return cls
    return OTHER


def _clean(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", s.lower())


def tfidf_ccsr(descriptions: list[str], categories: dict[str, str]) -> dict[str, str]:
    """Nearest CCSR category description by TF-IDF cosine (word 1-2 grams)."""
    codes = list(categories)
    vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english")
    vec.fit([_clean(x) for x in list(categories.values()) + descriptions])
    sim = linear_kernel(vec.transform([_clean(d) for d in descriptions]),
                        vec.transform([_clean(categories[c]) for c in codes]))
    return {d: codes[i] for d, i in zip(descriptions, sim.argmax(axis=1))}


def load_ccsr(path) -> pd.DataFrame:
    """AHRQ DXCCSR CSV -> one row per ICD-10-CM code: default inpatient category and all categories."""
    df = pd.read_csv(path, dtype=str, quotechar='"')
    df.columns = [c.strip("'") for c in df.columns]
    df = df.apply(lambda col: col.str.strip().str.strip("'").str.strip())
    cat_cols = [f"CCSR CATEGORY {i}" for i in range(1, 7)]
    out = pd.DataFrame({
        "icd_code": df["ICD-10-CM CODE"],
        "description": df["ICD-10-CM CODE DESCRIPTION"],
        "ccsr_default": df["Default CCSR CATEGORY IP"],
        "ccsr_default_desc": df["Default CCSR CATEGORY DESCRIPTION IP"],
    })
    out["ccsr_all"] = df[cat_cols].apply(lambda r: sorted({x for x in r if isinstance(x, str) and x}), axis=1)
    # Gold label: the default inpatient category. About 1 in 5 demo codes (mostly Z codes such as
    # "long-term use of insulin") have the placeholder XXX000 = "not acceptable as a principal
    # diagnosis"; for those the first clinical category (CCSR CATEGORY 1) is the gold label.
    out["ccsr_gold"] = out.ccsr_default.where(out.ccsr_default != "XXX000", df["CCSR CATEGORY 1"])
    cats = {}
    for i in range(1, 7):
        for code, desc in zip(df[f"CCSR CATEGORY {i}"], df[f"CCSR CATEGORY {i} DESCRIPTION"]):
            if isinstance(code, str) and len(code) == 6 and isinstance(desc, str):
                cats[code] = desc
    out.attrs["categories"] = cats
    return out


def ccsr_categories(ccsr: pd.DataFrame) -> dict[str, str]:
    """All CCSR clinical categories (code -> description), from every CCSR CATEGORY column."""
    return dict(ccsr.attrs["categories"])
