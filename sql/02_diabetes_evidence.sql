-- Clinical evidence of diabetes per patient: labs and medications.
-- Expects a table rx_class(subject_id, drug, ndc, cls) built in Python: one row per prescription
-- and drug class. Swapping how cls is assigned (RxNav gold vs LLM) is how Part 3 tests whether
-- LLM-normalized medications change the cohort.
--
-- Lab itemids (from d_labitems, printed in the report so they are auditable):
--   50852  % Hemoglobin A1c          (Blood, Chemistry)
--   50931  Glucose                    (Blood, Chemistry)  serum/plasma glucose, main chemistry panel
--   50809  Glucose                    (Blood, Blood Gas)  glucose measured on the blood gas analyzer
-- Glucose in MIMIC is mostly a random (non-fasting) inpatient value, so the ADA threshold used is
-- the random-glucose one: >= 200 mg/dL. Requiring 2+ occasions on different days reduces
-- single stress-hyperglycemia spikes (the ADA requires confirmation in the absence of symptoms).

create or replace table evidence as
with a1c as (
    select subject_id, max(valuenum) as max_hba1c, count(*) as n_hba1c
    from labevents
    where itemid = 50852 and valuenum is not null
    group by subject_id
),
glu as (
    select subject_id,
        count(distinct cast(charttime as date)) filter (where valuenum >= 200) as days_glucose_ge200,
        max(valuenum) as max_glucose
    from labevents
    where itemid in (50931, 50809) and valuenum is not null
    group by subject_id
),
med as (
    select subject_id,
        bool_or(is_dm_med) as diabetes_med,
        string_agg(distinct case when is_dm_med then drug end, '; ') as diabetes_drugs,
        bool_or(cls = 'insulin_rapid_short') as got_rapid_insulin
    from (select *, cls in (select cls from diabetes_med_classes) as is_dm_med from rx_class)
    group by subject_id
)
select p.subject_id,
    a1c.max_hba1c, coalesce(a1c.n_hba1c, 0) as n_hba1c,
    glu.max_glucose, coalesce(glu.days_glucose_ge200, 0) as days_glucose_ge200,
    coalesce(med.diabetes_med, false) as diabetes_med,
    med.diabetes_drugs,
    coalesce(med.got_rapid_insulin, false) as got_rapid_insulin,
    coalesce(a1c.max_hba1c >= 6.5, false) as hba1c_ge65,
    coalesce(glu.days_glucose_ge200 >= 2, false) as glucose_ge200_x2
from patients p
left join a1c using (subject_id)
left join glu using (subject_id)
left join med using (subject_id);
