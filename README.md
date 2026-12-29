# CRM Agent Stack

A layered, local-first decision-support stack for customer relationship work: reliable
data first, then a risk model, then agents that turn both into a reviewed action plan,
with an API and a web console on top.

一个分层、本地优先的 CRM 决策支持项目：先把数据做可靠，再加风险模型，再由 agent 把两者
变成经过复核的行动方案，最上面是 API 和网页控制台。

**Live demo / 在线演示：<https://crm-agent-stack.streamlit.app>** (click "Enter the demo";
synthetic data, rule-based mode; it sleeps when idle and takes a moment to wake up, and its
records reset on restart, so do not type real personal data there)

The example scenario is B2B subscription retention. The data is synthetic and generated
locally, so the demo needs no credentials, no Docker, no paid API and no LLM.

- **Facts beat generated text.** Database rows and model outputs are authoritative; an
  LLM may summarise and prioritise them but never overwrite them.
- **The rule-based path always works.** The default provider is deterministic. LLM
  providers are optional and fall back to it.
- **Side effects need an explicit request.** Agents get read-only tools; creating a
  ticket is a request parameter, never something an agent decides.
- **A plan waits for a second person.** Nobody decides a request they made themselves, and
  approving records the decision; it does not contact the customer or change their record.

![CRM Agent Stack on one page: facts built offline (ETL, SQLite, a churn model, playbooks), the console and API, and the agents of one analysis ending in a reviewed report that a second person approves](docs/overview.svg)

## Run the demo

Requires Python 3.11 to 3.14.

```bash
python3.11 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app/ui/streamlit_app.py
```

Open http://localhost:8501. The first start takes a few seconds longer: it generates the
synthetic data, loads the database, trains the churn model and scores the golden cases.
The console starts its own API in the same process, so this one command is the whole demo.

| Page | What it shows |
| --- | --- |
| Risk Dashboard | Portfolio ranked by churn risk, renewal urgency and revenue exposure |
| Customers | Search, add, edit and CSV-import customers; contacts, follow-ups and change history per customer |
| Follow-ups | Open next steps across all customers, soonest due first |
| Approvals | Plans waiting for a decision, approved plans to carry out, and closed ones with who decided |
| Inbox | What happened to approval requests that involve you |
| Customer Analysis | One customer: risk, drivers, action plan, reviewer verdict and evidence; the plan can be sent for approval |
| Retention Assistant | Questions about customers or the portfolio, answered from read-only tools |
| Agent Evaluation | Golden-case results and model metrics |
| System Trace | Recent analyses, approval requests, feedback and memory |
| Users | Accounts and roles (administrators only) |

The first screen is a sign-in page. A local run has the demo on, so "Enter the demo" gets you
in without a password. "Enter as the team lead" is a second demo person, so you can send a plan
for approval as one and decide it as the other.

## Read more

| Read | For |
| --- | --- |
| [Architecture](docs/architecture.md) | the layers and their folders, the path of one request, the design decisions |
| [Running and operating](docs/operations.md) | sign-in and roles, approvals and notifications, how records are kept, running the parts separately, optional extras |
| [Data contract](docs/data_contract.md) | what the ETL pipeline accepts and rejects |
| [Model card](docs/model_card.md) | the churn model: data, training, limits |
| [Evaluation plan](docs/evaluation_plan.md) | golden cases and the quality gates CI enforces |
| [Product notes](docs/prd.md) | who it is for and what it should do |

## Checks

```bash
ruff check .
python -m scripts.bootstrap --rows 350 --max-iter 1000
pytest -q -m ""                    # unit, integration and golden-case tests
python -m scripts.run_evaluation   # fails if quality drops below the gates
```

CI runs these on the core install, runs the provider tests with the `llm` extra, and
starts the containers.

## Current limits

- The seeded data is synthetic and the model is trained on synthetic labels.
- Approving a plan records the decision; it does not contact the customer or change their record.
- Notifications cover approvals only. There is no email, and no reminder for an overdue next step.
- The chat webhook has not been run against a real Slack, Feishu, WeCom or DingTalk group.
- Follow-ups are records for people; the agents do not read them yet.
- Users cannot change their own password; an administrator does it. A page refresh signs the
  console out.
- Storage is a local SQLite file. `scripts.bootstrap` rebuilds the demo data and clears customer
  records, contacts and follow-ups (user accounts are kept), so do not run it on real data.

## Layout

```text
app/api/             FastAPI routes
app/ui/              Streamlit console, its record and approval pages, the built-in API launcher
app/workflows/       request lifecycle
app/agents/          agents and providers (deterministic, Ollama, Azure OpenAI)
app/tools/           read-only tools exposed to agents
app/services/        business logic: sign-in, records, approvals, notifications, scoring, memory
app/repositories/    the only layer that talks to the database
app/models/          typed domain and API records
app/core/            settings, wiring, exceptions
pipelines/           ETL, training, inference, evaluation
skills/              agent skill packages
data/knowledge/      retention playbooks
scripts/             command-line entry points
tests/               unit, integration, smoke and golden-case tests
```

## License and attribution

MIT. This project is adapted from MIT-licensed teaching material; the original copyright
notice is kept in [LICENSE](LICENSE) as that license requires.
