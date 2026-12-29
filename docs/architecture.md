# Architecture

![CRM Agent Stack on one page: facts built offline, the console and API, and the agents of one analysis](overview.svg)

## Layers

```text
web console / API clients
        │
     FastAPI                    app/api
        │
     workflow                   app/workflows     one request, start to finish
        │
     agents                     app/agents        SQL · ML · knowledge · memory →
        │                                         recommendation → reviewer → report
     tools                      app/tools         narrow, read-only capabilities
        │
     services                   app/services      business logic
        │
     repositories               app/repositories  the only layer that talks to the database
        │
     SQLite + model artifact    artifacts/        built by pipelines/ (ETL, training, inference)
```

Three rules hold the layers together:

- **Facts beat generated text.** Database rows and model outputs are authoritative; an
  LLM may summarise and prioritise them but never overwrite them.
- **The rule-based path always works.** The default provider is deterministic. LLM
  providers are optional and fall back to it.
- **Side effects need an explicit request.** Agents get read-only tools; creating a
  ticket is a request parameter, never something an agent decides.

## The data foundation

![System architecture: an ETL command and synthetic sources, the ETL pipeline, and a SQLite feature store with typed access](architecture.svg)

`python -m scripts.run_etl` runs this layer on its own. More detail:
[docs/data_contract.md](data_contract.md),
[docs/model_card.md](model_card.md), [docs/evaluation_plan.md](evaluation_plan.md).

## Runtime request path

```text
Historical labeled customer data ----> Training pipeline ----> sklearn artifact
Current customer snapshot -----------> Current customer table --+
                                                            |
Streamlit / Client
        |
      FastAPI
        |
CustomerRetentionWorkflow
        |
  +-----+-------------------+
  |                         |
SQL Agent                ML Agent
  |                         |
CustomerRepository       MLService
  |                         |
SQLite current/history tables  sklearn artifact
  +------------+------------+
               |
        Knowledge Agent ---- Chroma / playbook index
               |
          Memory Service --- SQLite session + long-term memory
               |
      Recommendation Agent
        |             |
Deterministic policy   Microsoft Agent Framework + Ollama
        +-------------+
               |
          Reviewer Agent
               |
           Report Agent
               |
   Prediction / feedback / approval request storage
```

## Design decisions

### Provider isolation
Microsoft Agent Framework is intentionally restricted to `app/agents/providers`. ETL, ML, services, repositories, evaluation, and API code do not import the framework. This reduces migration cost when provider APIs change.

Formal Agent Skills live in `skills/` as self-contained `SKILL.md` packages. The Microsoft
provider attaches them through `SkillsProvider`, which advertises metadata first and loads
instructions or references only when needed. `AgentSkillService` provides the same safe,
read-only discovery boundary to non-Microsoft adapters. Specialist roles are business ownership
metadata and intentionally live in `specialist_catalog.py`, not in the Agent Skills namespace.

### Deterministic core, probabilistic edge
Database facts, model outputs, business rules, and safety checks are deterministic. The LLM can synthesize and prioritize but cannot silently replace authoritative facts.

### Tools versus services
Agent tools are narrow, documented interfaces. Services contain reusable business logic. Repositories own persistence. This prevents agents from receiving unrestricted database or filesystem access.

### Memory
Session messages support continuity during one analysis session. Long-term memory stores compact, high-value summaries, not full raw conversations. Memory is retrieved with limits and included as evidence rather than treated as unquestionable truth.

### Human approval
Sending a plan for approval is an explicit request parameter. The request then waits until an approver, who is not the person who asked, approves or rejects it; an approved plan is marked carried out when the work is done. Each step records who did it. Approval only records the decision: sending email, issuing discounts, or changing customer records are still done by people.
