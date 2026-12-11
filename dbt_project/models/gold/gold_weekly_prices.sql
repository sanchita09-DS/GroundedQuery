-- Weekly average modal price per state and commodity; weeks start on Monday.
with daily as (
    select * from {{ ref('silver_mandi_prices') }}
),
bounds as (
    select min(arrival_date) as min_date, max(arrival_date) as max_date from daily
),
weekly as (
    select
        date_trunc('week', arrival_date::timestamp)::date as week_start,
        state,
        commodity,
        round(avg(modal_price), 2) as avg_modal_price,
        count(*)::bigint as n_observations
    from daily
    group by 1, 2, 3
)
select
    md5(concat_ws('|', w.week_start::text, w.state, w.commodity)) as week_key,
    w.week_start,
    w.state,
    w.commodity,
    w.avg_modal_price,
    w.n_observations,
    (w.week_start >= b.min_date and (w.week_start + 6) <= b.max_date) as is_complete_week
from weekly w
cross join bounds b
