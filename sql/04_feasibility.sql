-- Per-patient inputs for the feasibility funnel (Part 2).
-- "The window": the demo has few admissions per patient and its dates are shifted, so the
-- screening window is the whole available record and each lab criterion uses the MOST RECENT
-- value, as a site would at screening. Using the latest value (not the max) avoids qualifying a
-- patient on an old HbA1c that has since been treated down.
--   HbA1c:      itemid 50852 (% Hemoglobin A1c)
--   Creatinine: itemid 50912 (Creatinine, Blood, Chemistry) -> eGFR in Python (src/egfr.py)
--   hCG:        itemids 51085, 52720 (urine qualitative), 51637 (serum qualitative); positive = 'POS'

create or replace table feasibility_inputs as
with latest as (
    select subject_id, itemid, valuenum, value,
        row_number() over (partition by subject_id, itemid order by charttime desc) as rn
    from labevents
    where itemid in (50852, 50912) and valuenum is not null
),
hcg as (
    select subject_id, bool_or(upper(trim(value)) like 'POS%') as positive_hcg
    from labevents
    where itemid in (51085, 52720, 51637)
    group by subject_id
)
select p.subject_id, p.gender, p.anchor_age,
    max(case when l.itemid = 50852 then l.valuenum end) as latest_hba1c,
    max(case when l.itemid = 50912 then l.valuenum end) as latest_creatinine,
    coalesce(any_value(hcg.positive_hcg), false) as positive_hcg
from patients p
left join latest l on l.subject_id = p.subject_id and l.rn = 1
left join hcg on hcg.subject_id = p.subject_id
group by p.subject_id, p.gender, p.anchor_age;
