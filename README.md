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

## Run the demo

Requires Python 3.11, 3.12 or 3.13.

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
| Customer Analysis | One customer: risk, drivers, action plan, reviewer verdict, evidence, and a human decision |
| Retention Assistant | Questions about customers or the portfolio, answered from read-only tools |
| Agent Evaluation | Golden-case results and model metrics |
| System Trace | Recent analyses, tickets, feedback and memory |
| Users | Accounts and roles (administrators only) |

The first screen is a sign-in page. A local run has the demo account on, so "Enter the demo"
gets you in without a password.

## How it works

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

### The data foundation

![System architecture: an ETL command and synthetic sources, the ETL pipeline, and a SQLite feature store with typed access](docs/architecture.svg)

`python -m scripts.run_etl` runs this layer on its own. More detail:
[docs/architecture.md](docs/architecture.md), [docs/data_contract.md](docs/data_contract.md),
[docs/model_card.md](docs/model_card.md), [docs/evaluation_plan.md](docs/evaluation_plan.md).

## Sign-in and roles

Every API route except `/health` and sign-in needs a session token.

| Role | Can do |
| --- | --- |
| viewer | Read everything, run analyses, ask the assistant |
| editor | Also add, edit and import customers, keep contacts and follow-ups, record decisions |
| admin | Also manage users |

```bash
python -m scripts.manage_users create alice --name "Alice Chen" --role admin   # asks for a password
python -m scripts.manage_users list
```

Or set `ADMIN_USERNAME` and `ADMIN_PASSWORD` before the first start, and add the rest on the
Users page. Passwords are stored as salted scrypt hashes, sessions as token hashes, and five
wrong passwords lock an account for five minutes.

**Before loading real data, set `AUTH_DEMO_ACCOUNT=false`.** `configs/local.yaml` turns the demo
account on, and with it anyone who can reach the console can read and change records.

## How records are kept

- A customer write, from the form or from a file, passes the same validation as the ETL
  pipeline, and its derived features are recomputed.
- Each change adds a row to the change history: who, when, and the old and new value of
  every field that changed. Records are not deleted.
- A CSV import is checked first and loaded only if every row is valid. The uploaded file is
  stored with the import batch, and each change it caused points back to that batch.
- `GET /v1/customers/import-template` returns a file to start from; `data/raw/current_customers.csv`
  from a bootstrap run is also a valid import file.

## Running the parts separately

```bash
python -m scripts.bootstrap                 # data + model + golden cases (resets runtime records)
uvicorn app.api.main:app --reload           # API on :8000, docs at /docs
API_URL=http://localhost:8000 streamlit run app/ui/streamlit_app.py
```

With `API_URL` set, the console talks to that API instead of starting its own.

`docker compose up --build` runs the same two services in containers; the image on its
own (`infra/docker/Dockerfile`) is the single-process demo on port 8501.

## Optional extras

The core install is the rule-based path. Everything else is opt-in:

| Extra | Adds | Switch |
| --- | --- | --- |
| `llm` | Local LLM providers through Ollama | `AGENT_PROVIDER=microsoft_ollama` or `langgraph_ollama` |
| `vector` | Chroma vector index for the playbooks | `RETRIEVAL_BACKEND=chroma` |
| `tuning` | XGBoost in the model search | `python -m scripts.tune_hyperparams` |
| `observability` | MLflow tracking, model registry and traces | `ENABLE_MLFLOW=true`, `MLFLOW_*` |

```bash
pip install --pre -c constraints.txt -e ".[dev,ui,llm]"
```

The `llm` extra is tested on Python 3.11 only.

Settings are read from environment variables, then `configs/<env>.yaml`, then
`configs/base.yaml`. [.env.example](.env.example) lists all of them.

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
- A human decision is stored as feedback; tickets do not change state and nothing is sent.
- Follow-ups are records for people; the agents do not read them yet.
- Users cannot change their own password; an administrator does it. A page refresh signs the
  console out.
- Storage is a local SQLite file. `scripts.bootstrap` rebuilds the demo data and clears customer
  records, contacts and follow-ups (user accounts are kept), so do not run it on real data.

## Layout

```text
app/api/             FastAPI routes
app/ui/              Streamlit console, its record pages and its built-in API launcher
app/workflows/       request lifecycle
app/agents/          agents and providers (deterministic, Ollama, Azure OpenAI)
app/tools/           read-only tools exposed to agents
app/services/        business logic: sign-in, customer records, scoring, playbooks, memory, ROI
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
