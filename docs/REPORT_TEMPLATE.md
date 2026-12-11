# GroundedQuery + MLOps — Academic Project Report Template

**Student:** Sanchita S R · **USN:** 1AT24CD067 · **Programme:** B.E. CSE (Data Science)  
**Course:** Data Engineering & MLOps (BDEMH515A) · **Semester:** V · **Institute:** Atria Institute of Technology (VTU)

> Complete this template in your own words. Replace every bracketed field with measured evidence and add the institution’s required declaration, formatting, guide approval, and references. Never claim a test or deployment was performed unless you ran it.

## Abstract

[Summarize the mandi-price data problem, medallion lakehouse, weekly price forecasting, lifecycle controls, text-to-SQL safety controls, measured results, and limitations in 150–250 words.]

## 1. Introduction

Describe the problem, the business/academic objective, scope, project outcomes, constraints, and why the work combines data engineering with MLOps. State clearly that the model is advisory and the initial historical dataset is synthetic.

### Objectives

1. Build a reprocessable raw-to-curated data pipeline with quality tests.
2. Train and compare weekly price forecasters against a persistence baseline.
3. Track, validate, promote, serve, monitor, and retrain models reproducibly.
4. Let users query curated data using a grounded, read-only natural-language interface.
5. Package the system for local repeatable deployment and automated testing.

## 2. Background

Explain the data engineering lifecycle, medallion architecture, orchestration, MLOps lifecycle, temporal validation, model/input drift, delayed ground truth, and grounded LLM agents. Cite textbooks and official tool documentation.

## 3. Requirements and technology choices

List functional/non-functional requirements, security/privacy assumptions, service boundaries, runtime/resource assumptions, and the technology-choice rationale from the project guide. Discuss total cost of ownership, interoperability, open standards, and local/cloud mapping.

## 4. System design

Include `docs/ARCHITECTURE.md`’s diagram and explain source, ingestion, bronze/silver/gold schemas, feature definitions, Airflow DAGs, MLflow registry, APIs, agent guardrails, audit tables, CI, and UI. Add data model/ER and deployment diagrams if required by the rubric.

## 5. Implementation

Describe phases 0–10: setup; append-only ingestion; dbt cleaning and tests; gold marts/feature engineering; orchestration; temporal training and MLflow; promotion/serving; drift/feedback/retraining; CI; SQL agent/evaluation/red-team; UI/packaging/demo. Include concise code excerpts and screenshots, not entire source files.

## 6. Testing and results

Record commands, date/environment, and evidence for each result.

| Evidence | Result / screenshot reference |
|---|---|
| Bronze records and synthetic/real split | `[measured]` |
| dbt models and tests | `[measured]` |
| pytest unit/integration tests | `[measured]` |
| Ruff / CI | `[measured]` |
| Model metrics vs persistence | `[measured; see ASSIGNMENTS.md]` |
| Quality gate accepted/rejected case | `[measured]` |
| Drift injection and detection | `[measured]` |
| Agent evaluation/red-team | `[measured]` |
| API/UI health and demo | `[evidence]` |

Discuss failures and limitations honestly. Separate synthetic-data performance from evaluation on genuine mandi history.

## 7. Governance and risk

Include `docs/RISK_REGISTER.md`, explain why the advisory use case is low-to-medium risk, and map controls to data integrity, model quality, access, auditability, drift, privacy, and prompt injection. Mention that GDPR/CCPA/GxP/financial model regulations are discussed for syllabus context but applicability requires context-specific legal review. Avoid claims of legal compliance.

## 8. Conclusion and future work

Summarize what was implemented and demonstrated. Discuss accumulating real history, historical Agmarknet imports, deeper model validation, canary/shadow deployment, authentication, rate limits, cloud warehouse/feature store, and scalable orchestration as future work.

## References

Use the citation style required by the institute. Include official docs for PostgreSQL, dbt, Airflow, scikit-learn, MLflow, Evidently, FastAPI, Streamlit, Ollama, and sqlglot; cite books listed in the syllabus. Record access dates where appropriate.

## Appendix checklist

- [ ] Architecture diagram and deployment overview
- [ ] Environment/runtime versions and reproducible command sequence
- [ ] Database schema and dbt test evidence
- [ ] MLflow runs, registry, quality-gate, API screenshots
- [ ] Drift/retraining and audit-log evidence
- [ ] Agent evaluation and red-team evidence
- [ ] Demo link/video or recording reference
- [ ] Source repository URL and commit hash
- [ ] Limitations and synthetic-data disclosure
