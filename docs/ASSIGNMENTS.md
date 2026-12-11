# Syllabus assignment drafts

> Draft for student revision. Add your own run results, screenshots, and citations before submission; do not present placeholder or synthetic-data results as real-world validation.

## Assignment 1: MLOps pipeline design for a simple ML use case

### Problem statement and business objective

Wholesale mandi prices of vegetables and grains fluctuate with season, supply, location, and other market conditions. This project forecasts next week's average modal price (₹ per quintal) for each state and commodity. The objective is to reduce forecast error relative to a persistence baseline (“next week equals this week”), measured with MAE and MAPE, while maintaining performance through drift monitoring and gated retraining. It is an advisory demonstration and does not make automated trading or procurement decisions.

### Data sources and exploratory analysis

The primary source is the Agmarknet current daily mandi-price resource published on data.gov.in. Fields include state, district, market, commodity, variety, grade, arrival date, and minimum, maximum, and modal price. The API provides recent snapshots rather than a multi-year historical series, so a deterministic synthetic backfill is included for pipeline development. Synthetic rows are explicitly tagged in bronze. Daily real snapshots may be appended after configuring an API key. The raw data includes realistic spelling variation, duplicates, missing observations, zeroes, and invalid prices; silver models standardize and filter these cases, and dbt tests document expectations.

**EDA findings to complete from your own run:** number of rows and date coverage: `[measure]`; missing/invalid rates: `[measure]`; median/range and trends by commodity/state: `[measure]`; comparison of persistence baseline against learned models: `[measure]`. Do not copy theoretical patterns as measured results.

### Feature engineering and selection

The gold weekly feature model uses current weekly average price, prior-week price lags, rolling means/standard deviations, one-week percentage change, calendar fields, and observation counts; state and commodity are categorical predictors. Lags and rolling statistics model momentum; calendar fields capture seasonality; observation counts indicate thin groups. The temporal split trains on earlier weeks and holds the latest window out without shuffling. Features are derived as of the forecast origin to avoid future leakage. Training and inference use the same gold feature table to reduce training-serving skew.

### Training and evaluation plan

Compare Ridge regression, Random Forest regression, and Histogram Gradient Boosting. Report MAE, RMSE, MAPE (with explicit handling of near-zero actuals), and improvement over the naive baseline on the same chronological holdout. MLflow logs model parameters, metrics, artifacts, data fingerprint, Git revision, and reference data. The promotion gate requires the candidate to outperform the persistence baseline, satisfy the configured MAPE ceiling, and equal or beat the current champion on the same holdout. Use actual output below:

| Model | MAE (₹/quintal) | RMSE | MAPE (%) | Baseline improvement |
|---|---:|---:|---:|---:|
| Persistence baseline | `[run]` | `[run]` | `[run]` | — |
| Ridge | `[run]` | `[run]` | `[run]` | `[run]` |
| Random Forest | `[run]` | `[run]` | `[run]` | `[run]` |
| HistGradientBoosting | `[run]` | `[run]` | `[run]` | `[run]` |

### Reproducibility, deployment, and monitoring

Code, dbt SQL, DAGs, and tests are versioned in Git; library versions are pinned and services run in Docker. Fixed seeds, a training-data fingerprint, Git revision, and MLflow run metadata support reproducibility. The candidate is registered separately from the champion. On gate approval, the champion alias switches and the FastAPI service reloads it; rollback is an alias change plus reload. Predictions record model version, feature/target period, and predicted value. Evidently input drift and delayed realised prediction error are logged; drift or degraded error recommends retraining, but the same quality gate controls release. Airflow orchestrates ingestion, transformations, training, and monitoring.

## Assignment 2: Study of an open-source MLOps tool (MLflow)

### Overview and components

MLflow is an open-source ML lifecycle platform. Tracking stores run parameters, metrics, tags, and artifacts for comparison. Models define packaging/signature conventions for consistent loading and inference. Model Registry versions named models and associates them with their originating runs, tags, and aliases. MLflow Projects can package reproducible code/environment execution. This project uses Tracking, Models, and Registry.

### MLflow and CI/CD

MLflow is not itself a CI/CD orchestrator. GitHub Actions runs automated checks and training; MLflow stores the resulting candidate and metrics; a promotion script evaluates release conditions and updates the registry alias. The serving API loads a stable champion alias, so the deployment can switch or roll back without changing inference code.

### Validation and deployment strategy

Each training run records model and evaluation artifacts. The quality gate compares candidate and champion on the same temporal holdout and compares with a naive persistence baseline. The gate refuses promotion if thresholds fail and writes the decision to `ops.model_promotion_log`. Champion/challenger deployment is a lightweight blue/green-style switch: retain the old version, move the alias after approval, reload serving, and restore the alias if issues are found.

### Benefits, limitations, and comparison

Benefits include open-source portability, cross-library model support, run comparison, lineage, and convenient registry aliases. Trade-offs include operating the tracking database/artifact store, securing access, matching client/server versions, and integrating orchestration and deployment separately. MLflow is comparatively lightweight for a laptop-scale student project; Kubeflow adds Kubernetes-native pipeline capabilities, while TFX has deeper TensorFlow-oriented components. The right choice depends on platform, scale, skills, and operational cost.

**Screenshots/evidence to collect:** MLflow experiment run table; one run’s parameters/metrics/artifacts; registered model version and aliases; accepted/rejected quality-gate output; CI run; prediction API response.
