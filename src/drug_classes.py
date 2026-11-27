"""A fixed list of drug classes for diabetes and cardiometabolic care, mapped from ATC codes.

ATC (Anatomical Therapeutic Chemical, WHO) codes are hierarchical: A10 = drugs used in diabetes,
A10B = blood glucose lowering drugs excluding insulins, A10BA = biguanides (metformin).
RxNav returns level-4 codes (5 characters). Each class below is defined by ATC prefixes; the
longest matching prefix wins, so "A10BA" (biguanides) beats "A10B" (other glucose-lowering).
"""

# class name -> ATC prefixes. Kept short and clinically meaningful: the classes a T2D phenotype
# or a cardiometabolic study would care about, plus a few very common hospital classes so that
# "other" is not most of the data.
CLASSES: dict[str, list[str]] = {
    # Insulins split by action: in hospital, rapid/short-acting insulin is given on a sliding scale
    # to many patients without diabetes (stress hyperglycemia, hyperkalemia), so only basal insulin
    # is treated as evidence of diabetes (see DIABETES_MED_CLASSES).
    "insulin_rapid_short": ["A10AB"],
    "insulin_basal": ["A10AC", "A10AD", "A10AE"],
    "biguanide": ["A10BA"],
    "sulfonylurea": ["A10BB"],
    "thiazolidinedione": ["A10BG"],
    "dpp4_inhibitor": ["A10BH"],
    "glp1_agonist": ["A10BJ"],
    "sglt2_inhibitor": ["A10BK"],
    "other_glucose_lowering": ["A10BD", "A10BF", "A10BX"],
    "statin": ["C10AA"],
    "other_lipid_lowering": ["C10A", "C10B"],
    "ace_inhibitor": ["C09A", "C09B"],
    "arb": ["C09C", "C09D"],
    "beta_blocker": ["C07"],
    "calcium_channel_blocker": ["C08"],
    "diuretic": ["C03"],
    "antiplatelet": ["B01AC"],
    "anticoagulant": ["B01AA", "B01AB", "B01AE", "B01AF"],
    "nitrate_antianginal": ["C01D", "C01E"],
    "antiarrhythmic_cardiac_glycoside": ["C01A", "C01B"],
    "opioid": ["N02A"],
    "proton_pump_inhibitor": ["A02BC"],
    "antibacterial": ["J01"],
}
OTHER = "other"
CLASS_NAMES = list(CLASSES) + [OTHER]

# What counts as "a diabetes medication" in the computable phenotype (definition 2).
DIABETES_MED_CLASSES = {"insulin_basal", "biguanide", "sulfonylurea", "thiazolidinedione",
                        "dpp4_inhibitor", "glp1_agonist", "sglt2_inhibitor", "other_glucose_lowering"}

INSULIN_CLASSES = {"insulin_rapid_short", "insulin_basal"}
# Ingredients that make an insulin product intermediate- or long-acting. Premixed products
# (70/30 = isophane + regular, Humalog Mix = lispro protamine + lispro) count as basal because
# they are taken as background insulin, outside a sliding scale.
BASAL_INSULIN_WORDS = ("glargine", "detemir", "degludec", "isophane", "protamine")


def insulin_action(rxnorm_name: str) -> str:
    """ATC cannot separate insulin action for human insulin: RxNav returns every A10A code
    (A10AB rapid ... A10AE long) for 'insulin, regular, human'. The RxNorm normalized product name
    can: it names the ingredient ('insulin glargine', 'insulin isophane, human', 'insulin lispro')."""
    s = (rxnorm_name or "").lower()
    return "insulin_basal" if any(w in s for w in BASAL_INSULIN_WORDS) else "insulin_rapid_short"


_PREFIXES =sorted(((p, c) for c, ps in CLASSES.items() for p in ps), key=lambda x: -len(x[0]))


def atc_to_class(atc: str) -> str:
    """Map one ATC code to a class name (longest matching prefix), else 'other'."""
    for prefix, cls in _PREFIXES:
        if atc.startswith(prefix):
            return cls
    return OTHER


def atcs_to_classes(atcs: list[str]) -> set[str]:
    """All classes a drug belongs to. Some drugs have several ATC codes (aspirin is both an
    antiplatelet B01AC and an analgesic N02BA), so the gold label is a set. A drug with only
    'other' codes, or none, gets {'other'}."""
    classes = {atc_to_class(a) for a in atcs}
    named = classes - {OTHER}
    return named or {OTHER}
