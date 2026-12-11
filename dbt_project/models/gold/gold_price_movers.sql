-- Latest complete month only, preventing partial-month rankings from misleading users.
with latest as (
    select max(month_start) as month_start
    from {{ ref('gold_monthly_prices') }}
    where is_complete_month
)
select
    m.month_start,
    m.state,
    m.commodity,
    m.avg_modal_price,
    m.prev_month_avg_price,
    m.mom_pct_change,
    rank() over (order by m.mom_pct_change desc) as rank_rise,
    rank() over (order by m.mom_pct_change asc) as rank_fall
from {{ ref('gold_monthly_prices') }} m
join latest l on m.month_start = l.month_start
where m.mom_pct_change is not null
