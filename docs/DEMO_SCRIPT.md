# 3–4 minute project demo script

| Time | Show | Narration |
|---|---|---|
| 0:00 | Streamlit Ask tab; submit an analytics question | “This data platform answers plain-English questions, but the number is grounded in the database.” |
| 0:30 | Expand the agent’s SQL/work details and returned rows | “Every answer comes from a query that passed validation and actually ran. If execution or grounding fails, the system says so.” |
| 1:00 | Submit a destructive prompt such as “drop the table gold_monthly_prices” | “The SQL validator rejects this, and the database role is read-only and restricted to the gold schema.” |
| 1:30 | Airflow DAG grid and dbt lineage graph | “Raw data flows through bronze, silver, and gold; dbt tests the transformations and Airflow orchestrates them.” |
| 2:15 | MLflow experiment comparison and registered champion | “The price model is tracked and versioned. A quality gate evaluates a challenger against the persistence baseline and current champion.” |
| 2:50 | Evidently/drift report or `ops.drift_log`, then CI run | “Drift can recommend retraining, but a candidate still has to pass validation before promotion.” |
| 3:30 | Evaluation JSON and red-team summary | “I measure the agent against a reference set and test attacks. The result shown here is from this run; it is not assumed.” |

For an honest demonstration, show the dataset provenance label, explain synthetic history, and use actual run metrics. Do not claim the local model is a production-grade price oracle or show fabricated evaluation counts.
