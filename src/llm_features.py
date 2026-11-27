"""Part 3: an LLM turns messy text into analysis-ready features, checked against a reference.

A. Medication normalization: free-text `drug` string from prescriptions -> one of ~23 drug classes.
   Gold: ATC class from RxNav via the NDC on the same prescription (src/rxnav.py).
B. Diagnosis grouping: ICD-10-CM long description -> AHRQ CCSR category. Gold: AHRQ DXCCSR file.

Privacy by design: only drug strings and code descriptions are sent to the API. No subject_id,
date, lab value or any patient-level record leaves the machine. Strings are deduplicated first,
so each distinct string is sent once, and every answer is cached in data/cache/.
"""
import json
import os
import re
from pathlib import Path

from .db import CACHE, ROOT
from .drug_classes import CLASS_NAMES

MODEL = "claude-sonnet-5-5"

DRUG_CLASS_HELP = {
    "insulin_rapid_short": "rapid- or short-acting insulin (lispro/Humalog, aspart/Novolog, regular/Humulin R)",
    "insulin_basal": "intermediate or long-acting insulin (glargine/Lantus, detemir, degludec, NPH, 70/30 mixes)",
    "biguanide": "metformin", "sulfonylurea": "glipizide, glyburide, glimepiride",
    "thiazolidinedione": "pioglitazone, rosiglitazone", "dpp4_inhibitor": "sitagliptin, linagliptin, saxagliptin",
    "glp1_agonist": "liraglutide, semaglutide, dulaglutide, exenatide",
    "sglt2_inhibitor": "empagliflozin, dapagliflozin, canagliflozin",
    "other_glucose_lowering": "other non-insulin glucose-lowering drugs or combinations",
    "statin": "atorvastatin, simvastatin, rosuvastatin, pravastatin", "other_lipid_lowering": "ezetimibe, fenofibrate, gemfibrozil, niacin",
    "ace_inhibitor": "lisinopril, enalapril, captopril", "arb": "losartan, valsartan, irbesartan",
    "beta_blocker": "metoprolol, carvedilol, atenolol, labetalol", "calcium_channel_blocker": "amlodipine, diltiazem, nifedipine, verapamil",
    "diuretic": "furosemide, hydrochlorothiazide, spironolactone, bumetanide", "antiplatelet": "aspirin, clopidogrel, ticagrelor",
    "anticoagulant": "heparin, enoxaparin, warfarin, apixaban, rivaroxaban", "nitrate_antianginal": "nitroglycerin, isosorbide, ranolazine",
    "antiarrhythmic_cardiac_glycoside": "amiodarone, digoxin, lidocaine (IV antiarrhythmic)", "opioid": "oxycodone, morphine, hydromorphone, fentanyl, tramadol",
    "proton_pump_inhibitor": "pantoprazole, omeprazole", "antibacterial": "systemic antibiotics (vancomycin, cefazolin, piperacillin-tazobactam, ...)",
    "other": "anything else: fluids, electrolytes, vitamins, supplies, other drug classes",
}

DRUG_PROMPT = """You normalize hospital medication order strings into drug classes for a research data set.
Each string is the free-text drug name from an EHR order: it may use abbreviations, brand names,
mixed case, doses, or protocol notes.

Allowed classes (use the exact class name):
{classes}

Rules:
- Pick the single best class for the drug itself. If a drug belongs to several classes (aspirin is
  an antiplatelet and an analgesic), prefer the cardiometabolic class.
- If the string does not say which insulin it is (e.g. just "Insulin"), use insulin_rapid_short.
- Non-drug items (bags, syringes, flushes, IV fluids) are "other".

Strings:
{items}

Reply with JSON only, no prose: {{"items": [{{"i": 1, "class": "<class>"}}, ...]}} with one entry per string."""

CCSR_PROMPT = """You assign ICD-10-CM diagnosis descriptions to AHRQ CCSR (Clinical Classifications Software
Refined) categories. For each description pick the single category a health services researcher
would use as the default inpatient category.

Descriptions:
{items}

Reply with JSON only, no prose: {{"items": [{{"i": 1, "ccsr": "<6-character CCSR code, e.g. END005>"}}, ...]}} with one entry per description."""


def parse_items(text: str | None, n: int, key: str, allowed: set[str]) -> list[str | None]:
    """Parse a batch reply into n labels. Never raises: anything missing, malformed or not in
    `allowed` becomes None (counted as an error downstream, not silently dropped)."""
    out: list[str | None] = [None] * n
    if not text:
        return out
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return out
    try:
        data = json.loads(m.group(0))
    except (json.JSONDecodeError, ValueError):
        return out
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        try:
            i = int(it.get("i")) - 1
        except (TypeError, ValueError):
            continue
        label = it.get(key)
        if 0 <= i < n and isinstance(label, str) and label.strip() in allowed:
            out[i] = label.strip()
    return out


def _client():
    import anthropic
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    return anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])


def call_claude(prompt: str, client=None, system: list | None = None, max_tokens: int = 4000) -> str:
    """One message, text blocks only. Newer models reject `temperature` and may return a thinking
    block before the answer, so no temperature is sent and non-text blocks are skipped."""
    client = client or _client()
    kwargs = {"system": system} if system else {}
    msg = client.messages.create(model=MODEL, max_tokens=max_tokens,
                                 messages=[{"role": "user", "content": prompt}], **kwargs)
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _batched_label(strings: list[str], cache_file: str, build_prompt, key: str, allowed: set[str],
                   batch: int, system=None, client=None) -> dict[str, str | None]:
    path = CACHE / cache_file
    cache = json.loads(path.read_text()) if path.exists() else {}
    todo = sorted(set(strings) - set(cache))
    for start in range(0, len(todo), batch):
        chunk = todo[start:start + batch]
        try:
            text = call_claude(build_prompt(chunk), client=client, system=system)
        except Exception as e:  # network or API error: record nothing, retry on the next run
            print(f"API error on batch {start}: {e}")
            continue
        for s, label in zip(chunk, parse_items(text, len(chunk), key, allowed)):
            cache[s] = label
        path.write_text(json.dumps(cache, indent=1, sort_keys=True))
        print(f"{min(start + batch, len(todo))}/{len(todo)}")
    return {s: cache.get(s) for s in strings}


def _numbered(chunk: list[str]) -> str:
    return "\n".join(f"{i}. {s}" for i, s in enumerate(chunk, 1))


def llm_drug_classes(drugs: list[str], client=None, batch: int = 40) -> dict[str, str | None]:
    classes = "\n".join(f"- {c}: {DRUG_CLASS_HELP[c]}" for c in CLASS_NAMES)
    build = lambda chunk: DRUG_PROMPT.format(classes=classes, items=_numbered(chunk))
    return _batched_label(drugs, "llm_drug_class.json", build, "class", set(CLASS_NAMES), batch, client=client)


def llm_ccsr(descriptions: list[str], categories: dict[str, str], client=None, batch: int = 40) -> dict[str, str | None]:
    """The ~540 CCSR categories go in a cached system prompt so each batch only pays for its items."""
    cat_list = "\n".join(f"{k}: {v}" for k, v in sorted(categories.items()))
    system = [{"type": "text", "text": "CCSR categories (code: description):\n" + cat_list,
               "cache_control": {"type": "ephemeral"}}]
    build = lambda chunk: CCSR_PROMPT.format(items=_numbered(chunk))
    return _batched_label(descriptions, "llm_ccsr.json", build, "ccsr", set(categories), batch, system=system, client=client)
