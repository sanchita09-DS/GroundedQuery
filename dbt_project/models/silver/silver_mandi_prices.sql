{{ config(materialized='table') }}

-- Silver: cleaned, typed, standardized and deduplicated; one row per
-- (date, state, market, commodity, variety, grade).
with src as (
    select * from {{ source('bronze', 'mandi_prices_raw') }}
),

normalized as (
    select
        lower(regexp_replace(trim(state), '\s+', '', 'g')) as state_key,
        nullif(trim(state), '') as state_raw,
        nullif(initcap(trim(district)), '') as district,
        nullif(initcap(trim(market)), '') as market,
        nullif(initcap(trim(commodity)), '') as commodity,
        coalesce(nullif(initcap(trim(variety)), ''), 'Unknown') as variety,
        coalesce(nullif(upper(trim(grade)), ''), 'Unknown') as grade,
        case
            when trim(arrival_date) ~ '^\d{2}/\d{2}/\d{4}$' then
                case
                    when split_part(trim(arrival_date), '/', 1)::int between 1 and 31
                     and split_part(trim(arrival_date), '/', 2)::int between 1 and 12
                     and split_part(trim(arrival_date), '/', 3)::int between 1 and 9999
                    then case
                        when to_char(to_date(trim(arrival_date), 'DD/MM/YYYY'), 'DD/MM/YYYY') = trim(arrival_date)
                        then to_date(trim(arrival_date), 'DD/MM/YYYY')
                    end
                end
            when trim(arrival_date) ~ '^\d{4}-\d{2}-\d{2}$' then
                case
                    when split_part(trim(arrival_date), '-', 1)::int between 1 and 9999
                     and split_part(trim(arrival_date), '-', 2)::int between 1 and 12
                     and split_part(trim(arrival_date), '-', 3)::int between 1 and 31
                    then case
                        when to_char(to_date(trim(arrival_date), 'YYYY-MM-DD'), 'YYYY-MM-DD') = trim(arrival_date)
                        then to_date(trim(arrival_date), 'YYYY-MM-DD')
                    end
                end
            else null
        end as arrival_date,
        case when regexp_replace(trim(min_price), ',', '', 'g') ~ '^\d+(\.\d+)?$'
             then regexp_replace(trim(min_price), ',', '', 'g')::numeric end as min_price,
        case when regexp_replace(trim(max_price), ',', '', 'g') ~ '^\d+(\.\d+)?$'
             then regexp_replace(trim(max_price), ',', '', 'g')::numeric end as max_price,
        case when regexp_replace(trim(modal_price), ',', '', 'g') ~ '^\d+(\.\d+)?$'
             then regexp_replace(trim(modal_price), ',', '', 'g')::numeric end as modal_price,
        _source,
        _ingested_at
    from src
),
standardized as (
    select
        n.*,
        coalesce(a.standard_name, initcap(n.state_raw)) as state
    from normalized n
    left join {{ ref('state_aliases') }} a on n.state_key = a.alias_key
),
deduped as (
    select
        *,
        row_number() over (
            partition by arrival_date, state, market, commodity, variety, grade
            order by _ingested_at desc nulls last, _source asc
        ) as row_num
    from standardized
)
select
    md5(concat_ws('|', arrival_date::text, state, market, commodity, variety, grade)) as price_id,
    arrival_date,
    state,
    district,
    market,
    commodity,
    variety,
    grade,
    min_price,
    max_price,
    modal_price,
    _source,
    _ingested_at
from deduped
where row_num = 1
  and arrival_date is not null
  and state is not null
  and market is not null
  and commodity is not null
  and modal_price is not null
  and modal_price > 0
  and modal_price < 200000
