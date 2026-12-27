# Product Requirements Document

## Product
Enterprise Customer Retention Decision Intelligence System

## Problem
Customer-success teams often receive churn scores without a defensible explanation, historical context, or a coordinated action plan. Analysts manually join CRM, usage, support, billing, and playbook information, which delays intervention and creates inconsistent recommendations.

## Users
- Customer Success Manager: needs a prioritized account action plan.
- Account Executive: needs renewal risk and commercial guardrails.
- Support Lead: needs evidence for escalation.
- Data Scientist / ML Engineer: needs reproducible scoring and monitoring.
- AI Engineer: needs grounded agent execution, tracing, and evaluation.

## Primary workflow
1. A user selects a customer.
2. The system retrieves the customer feature record and segment benchmark.
3. The ML model predicts churn probability and calculates counterfactual drivers.
4. Memory retrieves previous analyses and interventions.
5. RAG retrieves approved retention playbooks.
6. The recommendation agent produces an action plan.
7. The reviewer agent enforces deterministic quality and safety checks.
8. The report agent creates an executive report.
9. On request, the plan is sent for approval; an approver decides it and the outcome is recorded.
10. Feedback and execution traces are stored for evaluation.

## Functional requirements
- Reproducible ETL with schema and range validation.
- Supervised binary classifier with versioned artifacts and metrics.
- Explainability at the customer level.
- Read-only SQL tools and approved playbook retrieval.
- Short-term session memory and long-term customer memory.
- Local deterministic mode and Microsoft Agent Framework + Ollama mode.
- Golden-dataset regression evaluation.
- API, UI, tests, CI and containerization.

## Non-functional requirements
- Paid cloud services are not required for local development.
- CI must not depend on an LLM endpoint.
- LLM failures must fall back to a deterministic plan.
- Customer facts and predictions must remain authoritative over generated text.
- Actions that change external systems require explicit approval.
- Secrets are supplied through environment variables, never committed.

## Success metrics
- ETL validation pass rate.
- Model ROC-AUC, average precision, balanced accuracy, and F1.
- Golden-case risk-band accuracy.
- Required-action keyword coverage.
- Reviewer pass rate and evidence rate.
- P50/P95 workflow latency.
- Human rating and recommendation acceptance rate.
