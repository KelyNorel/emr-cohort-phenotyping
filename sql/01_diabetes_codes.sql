-- Diagnosis-code flags per patient.
-- MIMIC stores ICD codes without the dot: ICD-10 E11.9 is 'E119', ICD-9 250.02 is '25002'.
-- Both versions coexist (the hospital switched to ICD-10 in October 2015), so every rule has an
-- ICD-9 and an ICD-10 branch, keyed on icd_version.
--
-- ICD-9 250.xy: x = complication (0 none, 1 ketoacidosis, ... 9 unspecified complication),
--               y = type and control: 0 = type 2 or unspecified, 2 = type 2 uncontrolled,
--                                     1 = type 1,                3 = type 1 uncontrolled.
-- Note: 250.x0 means "type II or unspecified type", so some ICD-9 T2D codes are really
-- "diabetes, type not stated". We follow the common convention of counting them as T2D.

create or replace table dx_flags as
with dx as (
    select subject_id, icd_code, icd_version,
        -- type 2: ICD-10 E11.*, ICD-9 250.x0 / 250.x2
        (icd_version = 10 and icd_code like 'E11%')
          or (icd_version = 9 and regexp_matches(icd_code, '^250[0-9][02]$'))   as is_t2d,
        -- type 1: ICD-10 E10.*, ICD-9 250.x1 / 250.x3
        (icd_version = 10 and icd_code like 'E10%')
          or (icd_version = 9 and regexp_matches(icd_code, '^250[0-9][13]$'))   as is_t1d,
        -- gestational: ICD-10 O24.4*, ICD-9 648.8*
        (icd_version = 10 and icd_code like 'O244%')
          or (icd_version = 9 and icd_code like '6488%')                        as is_gdm,
        -- pregnancy: any ICD-10 chapter O code or Z33/Z34 (pregnant state, supervision of
        -- pregnancy); ICD-9 630-679 or V22/V23
        (icd_version = 10 and (icd_code like 'O%' or icd_code like 'Z33%' or icd_code like 'Z34%'))
          or (icd_version = 9 and (icd_code between '630' and '679z'
                                   or icd_code like 'V22%' or icd_code like 'V23%')) as is_pregnancy,
        -- dialysis or end-stage renal disease: ICD-10 Z99.2 dependence on dialysis, Z49.* dialysis
        -- encounter, N18.6 ESRD; ICD-9 V45.11 dialysis status, V56.* dialysis encounter, 585.6 ESRD
        (icd_version = 10 and (icd_code = 'Z992' or icd_code like 'Z49%' or icd_code = 'N186'))
          or (icd_version = 9 and (icd_code = 'V4511' or icd_code like 'V56%' or icd_code = '5856')) as is_dialysis
    from diagnoses_icd
)
select p.subject_id,
    coalesce(bool_or(is_t2d), false)       as t2d_code,
    coalesce(bool_or(is_t1d), false)       as t1d_code,
    coalesce(bool_or(is_gdm), false)       as gdm_code,
    coalesce(bool_or(is_pregnancy), false) as pregnancy_code,
    coalesce(bool_or(is_dialysis), false)  as dialysis_code,
    string_agg(distinct case when is_t2d or is_t1d or is_gdm then icd_code end, ', ') as diabetes_codes
from patients p
left join dx using (subject_id)
group by p.subject_id;
