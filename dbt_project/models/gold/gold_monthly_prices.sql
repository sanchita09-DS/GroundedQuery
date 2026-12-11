-- Business-facing monthly average price by state and commodity.
with daily as (
    select * from {{ ref('silver_mandi_prices') }}
),
bounds as (
    select min(arrival_date) as min_date, max(arrival_date) as max_date from daily
),
monthly as (
    select
        date_trunc('month', arrival_date::timestamp)::date as month_start,
        state,
        commodity,
        round(avg(modal_price), 2) as avg_modal_price,
        round(min(modal_price), 2) as min_modal_price,
        round(max(modal_price), 2) as max_modal_price,
        count(*)::bigint as n_observations,
        count(distinct market)::bigint as n_markets
    from daily
    group by 1, 2, 3
),
with_previous as (
    select m.*,
           lag(avg_modal_price) over (partition by state, commodity order by month_start) as prev_month_avg_price
    from monthly m
)
select
    md5(concat_ws('|', p.month_start::text, p.state, p.commodity)) as month_key,
    p.month_start,
    p.state,
    p.commodity,
    p.avg_modal_price,
    p.min_modal_price,
    p.max_modal_price,
    p.n_observations,
    p.n_markets,
    p.prev_month_avg_price,
    round(100.0 * (p.avg_modal_price - p.prev_month_avg_price)
          / nullif(p.prev_month_avg_price, 0), 2) as mom_pct_change,
    (p.month_start >= b.min_date
       and (p.month_start + interval '1 month' - interval '1 day')::date <= b.max_date) as is_complete_month
from with_previous p
cross join bounds b
