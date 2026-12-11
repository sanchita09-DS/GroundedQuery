{{ config(severity='warn') }}
-- Data oddity rather than structural corruption: report but do not block the build.
select price_id, min_price, modal_price, max_price
from {{ ref('silver_mandi_prices') }}
where min_price is not null
  and max_price is not null
  and (modal_price < min_price or modal_price > max_price)
