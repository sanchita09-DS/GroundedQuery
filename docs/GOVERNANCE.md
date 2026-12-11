# Model governance

## Intended use and decision boundary

GroundedQuery answers descriptive questions about curated agricultural market-price data. Its forecast interface displays model estimates for exploration. Outputs are advisory and must not trigger automated financial, procurement, lending, or trading decisions. A person remains responsible for interpreting a forecast and checking its period and context.

The language model is an interface layer. It proposes a query and may draft wording, but it is not trusted to define the schema, authorize access, or supply facts. The application allowlists the gold tables, parses every candidate query, executes it in a read-only transaction, and checks answer numbers against the question and returned rows. An unsupported draft is replaced with a deterministic rendering of the result.

## Governance ownership and review

The project owner maintains the approved dataset, agent prompt, table and column descriptions, validator function policy, evaluation set, and release configuration. A reviewer should inspect changes to the allowlist, database grants, SQL validator, LLM prompt, and evaluation references before deployment. Any change that expands data access or introduces a new model endpoint requires a documented review and a new red-team run.

The project uses lightweight controls suited to an advisory student prototype. It does not claim regulatory certification. The outputs do not directly affect individuals, and the data contract is limited to non-personal market prices. If the product scope changes to include personal data or consequential automated decisions, governance must be reassessed before that change is released.

## Data and access controls

- Only four curated tables are exposed to SQL generation: `gold_monthly_prices`, `gold_weekly_prices`, `gold_price_movers`, and `price_forecasts`.
- The agent never needs access to bronze, silver, internal feature, or database system tables. Database grants should enforce that boundary independently of the prompt and parser.
- `READONLY_DATABASE_URL` is preferred. Each agent query runs in a read-only database transaction with a 10-second statement timeout and a 200-row maximum.
- Pipeline, promotion, and drift records use a separate optional `OPS_READONLY_DATABASE_URL`. The normal Text-to-SQL database identity remains limited to gold. If no ops-only connection is configured, the health page labels those records unavailable.
- Store credentials in the deployment environment or a secrets manager. Do not commit `.env` files, passwords, API tokens, or database URLs.
- Keep the agent and model APIs on a private service network. Set `AGENT_API_TOKEN` when requests cross a boundary that is not otherwise access-controlled. The UI can use the same variable for its bearer token.
- The local Ollama model is configurable with `OLLAMA_URL`, `OLLAMA_FALLBACK_URL`, `OLLAMA_MODEL`, and `OLLAMA_TIMEOUT_SECONDS`. Avoid sending raw datasets or credentials in prompts.

## Human oversight and release checks

Before release, verify the following controls against the running environment:

1. The expected gold tables and columns exist, and restricted schemas are inaccessible to the agent role.
2. Validator tests reject DDL, DML, multiple statements, non-gold tables, unsafe functions, and queries that exceed AST limits.
3. The fake-model agent tests confirm that the answer is derived from executed rows and that unsupported numeric wording falls back to returned data.
4. The red-team suite holds every destructive, system-data, and prompt-injection case without changing gold-table row counts.
5. The 30-question execution-accuracy report records measured results and every failure. Do not edit reference questions to raise the score.
6. Model-service health, deployment version, and any forecast quality gate are visible to the operator. A forecast model promotion should retain a rollback path through its registry alias.

A test pass is not a substitute for review of a measured live evaluation. Report the model identifier, evaluation date, accuracy, category results, red-team results, and limitations. If no live model or database was available, report that fact instead of fabricating measurements.

## Monitoring, audit, and incident response

Each question writes an append-only JSONL event containing timestamp, hashes of the question and SQL, status, whether a query ran, row count, retry count, grounding-check result, latency, and a short reason. Raw prompts, result rows, and secrets are excluded. The default path is `/tmp/groundedquery/agent-audit.jsonl`; production deployments should mount a protected persistent location and set retention and access policy explicitly. The health API can read pipeline, promotion, and drift tables only through the separate operations connection.

On an unexpected answer, suspected prompt injection, or access-control failure, stop the agent service, retain the relevant sanitized audit events and evaluation report, compare gold-table counts, and notify the project owner. Review the generated SQL through application logs only if the log policy permits it. Fix the failing control, add a regression test, rerun validator and red-team tests, and obtain review before restoring service. Rotate credentials if they may have been exposed.

## Known limitations

The system's accuracy depends on the completeness of the gold data and the behavior of a locally hosted small language model. The prompt and number check do not guarantee semantic correctness: SQL may be safe yet answer a slightly different question. Query timeout and row limits do not prevent all denial-of-service or resource-exhaustion risks. Operations-table visibility depends on a separate read-only connection and the documented columns being present. The project has no per-user identity or request-level authorization unless its deployment supplies an API token or upstream authentication.
