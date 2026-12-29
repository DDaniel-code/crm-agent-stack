# Running and operating

The short version is the [README](../README.md).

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
accounts on, and with them anyone who can reach the console can read and change records.

## Approvals and notifications

Tick "Send the plan for approval" when running an analysis and the plan becomes a request:

```text
waiting for a decision ──> approved ──> carried out
                      ├──> rejected   (a reason is required)
                      └──> withdrawn  (by the person who asked, or an administrator)
```

- Each step records who did it and when, in an append-only trail. A status never moves twice:
  if two people decide at the same moment, the second is told it was already decided.
- Only one plan per customer waits at a time.
- Nobody decides a request they made themselves, unless `APPROVAL_ALLOW_SELF=true`.
- `APPROVER_ROLE` is the lowest role that may decide: `admin` by default, `editor` in
  `configs/local.yaml` so the two demo people can approve each other's requests.
- A decision is kept with the customer, so later analyses see it.

People are told in the Inbox: approvers when a plan needs a decision, the person who asked when
it is approved or rejected, and both when it is carried out. The person who did something is
not told about it.

To also post to a chat group, set `NOTIFY_WEBHOOK_URL` to the group robot's webhook address and
`NOTIFY_WEBHOOK_FORMAT` to `text` (Slack-compatible), `feishu`, or `wecom` (WeCom and DingTalk).
The message is one line with the plan number and customer ID; the plan text and notes are never
sent. The address must be `https`. A failed send is recorded (administrators see it at the
bottom of the Inbox) and never undoes a decision. The three formats are tested against a local
stand-in, not against the real services.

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
`configs/base.yaml`. [.env.example](../.env.example) lists all of them.
