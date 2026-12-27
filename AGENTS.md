# Agent Instructions

## Goal
Maintain a local-first customer-retention decision-support stack. Every change should preserve the complete path from ETL to ML to agent evaluation, and the rule-based default must keep working without the optional extras.

## Architecture boundaries
- `pipelines/` owns offline ETL, training, inference, and evaluation.
- `app/repositories/` owns persistence.
- `app/services/` owns business logic.
- `app/tools/` exposes narrow, documented capabilities to agents.
- `app/agents/providers/` is the only layer that may import an LLM framework, and only lazily: the core install has none.
- `app/workflows/` coordinates the request lifecycle.
- LLM-generated text must not overwrite authoritative database facts or model outputs.

## Required checks
Run these after behavioral changes:

```bash
ruff check .
pytest -q
python -m scripts.run_evaluation
```

For data/model changes, first run:

```bash
python -m scripts.bootstrap --rows 1200 --max-iter 1000
```

## Safety and quality rules
- Keep CI independent of Ollama and paid cloud APIs.
- Preserve the deterministic fallback.
- Do not add arbitrary SQL execution tools.
- External side effects require an explicit approval boundary.
- Every `/v1` route except sign-in requires a signed-in user; routes that write require the editor role.
- Customer writes go through `CustomerService`, so they are validated and leave a change-history row.
- Approval status changes go through `ApprovalService`: one transaction writes the new status, the event and the notifications.
- Text that leaves the system (the chat webhook) carries IDs only, never plan text, notes or customer details.
- Update golden cases or evaluation criteria when intended behavior changes.
- Do not claim causal impact from churn correlations or ROI scenarios.
