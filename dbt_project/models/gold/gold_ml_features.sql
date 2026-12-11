-- One row per (state, commodity, complete week). Features use current/past
-- weeks only; target_next_week is strictly one week in the future.
with weekly as (
    select * from {{ ref('gold_weekly_prices') }} where is_complete_week
),
bounds as (
    select min(week_start) as min_week, max(week_start) as max_week from weekly
),
series as (
    select distinct state, commodity from weekly
),
spine as (
    select s.state, s.commodity, generated_week::date as week_start
    from series s
    cross join bounds b
    cross join lateral generate_series(
        b.min_week::timestamp, b.max_week::timestamp, interval '7 days'
    ) as generated_week
),
joined as (
    select s.state, s.commodity, s.week_start,
           w.avg_modal_price as price_t,
           w.n_observations as n_obs_t
    from spine s
    left join weekly w
      on w.state = s.state and w.commodity = s.commodity and w.week_start = s.week_start
),
features as (
    select
        j.*,
        lag(price_t, 1) over series_window as price_lag1,
        lag(price_t, 2) over series_window as price_lag2,
        lag(price_t, 3) over series_window as price_lag3,
        lag(price_t, 4) over series_window as price_lag4,
        avg(price_t) over (series_window rows between 3 preceding and current row) as roll4_mean,
        stddev_samp(price_t) over (series_window rows between 3 preceding and current row) as roll4_std,
        lead(price_t, 1) over series_window as target_next_week
    from joined j
    window series_window as (partition by state, commodity order by week_start)
)
select
    md5(concat_ws('|', state, commodity, week_start::text)) as feature_id,
    state,
    commodity,
    week_start,
    price_t,
    price_lag1,
    price_lag2,
    price_lag3,
    price_lag4,
    round(roll4_mean, 2) as roll4_mean,
    round(coalesce(roll4_std, 0), 2) as roll4_std,
    round((price_t - price_lag1) / nullif(price_lag1, 0), 4) as pct_change_1w,
    extract(week from week_start)::int as week_of_year,
    extract(month from week_start)::int as month_of_year,
    n_obs_t,
    target_next_week,
    (target_next_week is not null) as is_labelled
from features
where price_t is not null
