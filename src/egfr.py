"""Estimated glomerular filtration rate (eGFR) with the CKD-EPI 2021 race-free creatinine equation.

Inker LA et al. New creatinine- and cystatin C-based equations to estimate GFR without race.
N Engl J Med 2021;385:1737-49.

    eGFR = 142 x min(Scr/k, 1)^a x max(Scr/k, 1)^-1.200 x 0.9938^age x 1.012 [if female]
    k = 0.7 (female) or 0.9 (male); a = -0.241 (female) or -0.302 (male)

Scr is serum creatinine in mg/dL; eGFR is in mL/min/1.73 m^2. Defined for adults (age >= 18).
"""
import math


def ckd_epi_2021(scr_mg_dl: float, age: float, female: bool) -> float:
    """eGFR in mL/min/1.73 m^2, unrounded. Returns NaN when the inputs make no sense
    (missing, non-positive creatinine, age < 18), matching the NKF 'do not calculate' rule."""
    if scr_mg_dl is None or age is None or female is None:
        return math.nan
    if not (scr_mg_dl > 0) or not (age >= 18):  # also catches NaN
        return math.nan
    k, a = (0.7, -0.241) if female else (0.9, -0.302)
    ratio = scr_mg_dl / k
    egfr = 142 * min(ratio, 1) ** a * max(ratio, 1) ** -1.200 * 0.9938 ** age
    return egfr * 1.012 if female else egfr
