-- A canonicalized state key must map to exactly one displayed state name.
select lower(regexp_replace(state, '\s+', '', 'g')) as state_key,
       count(distinct state) as spellings
from {{ ref('silver_mandi_prices') }}
group by 1
having count(distinct state) > 1
