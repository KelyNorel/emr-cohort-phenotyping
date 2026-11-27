-- The three type 2 diabetes cohort definitions.
--   def1_codes_only      : any T2D code
--   def2_codes_evidence  : T2D code AND (HbA1c >= 6.5% OR diabetes med OR glucose >= 200 on 2+ days)
--   def3_evidence_no_code: (HbA1c >= 6.5% OR diabetes med) AND no T2D code
-- Exclusions applied to all three: any type 1 code, any gestational diabetes code.
-- (A patient with both E10 and E11 codes is excluded: type 1 codes are the stronger signal of
-- misclassification, and eMERGE-style algorithms do the same. In this demo it affects few people.)
-- Definition 3 uses only HbA1c and medications, per the protocol; glucose alone is too often
-- stress hyperglycemia in hospitalized patients.

create or replace table t2d as
select d.*, e.* exclude (subject_id),
    (d.t1d_code or d.gdm_code) as excluded,
    (e.hba1c_ge65 or e.diabetes_med or e.glucose_ge200_x2) as any_evidence,
    (d.t2d_code and not (d.t1d_code or d.gdm_code)) as def1_codes_only,
    (d.t2d_code and not (d.t1d_code or d.gdm_code)
        and (e.hba1c_ge65 or e.diabetes_med or e.glucose_ge200_x2)) as def2_codes_evidence,
    (not d.t2d_code and not (d.t1d_code or d.gdm_code)
        and (e.hba1c_ge65 or e.diabetes_med)) as def3_evidence_no_code
from dx_flags d
join evidence e using (subject_id);
