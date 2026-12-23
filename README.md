# CRM Agent Stack

A layered, local-first decision-support stack for customer relationship work: reliable
data first, models and AI agents on top. The code is published in stages as each layer
is studied, tested and cleaned up.

一个分层、本地优先的 CRM 决策支持项目：先把数据做可靠，再在上面加模型和 AI agent。
代码按阶段逐步公开，每个阶段都能独立运行并带测试。

## What is here now: stage 1, the data foundation

![System architecture: an ETL command and synthetic sources, the ETL pipeline, a SQLite feature store with typed access, and the planned later stages](docs/architecture.svg)

Solid boxes are built and tested. The dashed lane is the roadmap below: later stages will read these facts and never
overwrite them.

The example scenario is B2B subscription retention. The data is synthetic and generated
locally, so nothing here needs credentials, Docker or a paid API.

## Quick start

Requires Python 3.11.

```bash
python3.11 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m scripts.run_etl
```

`run_etl` generates the two raw files under `data/raw/` on first use, validates and
transforms them, loads `artifacts/crm.db`, and prints a run report. Pass `--regenerate`
to rebuild the synthetic inputs and `--rows N` to change their size.

Run the checks:

```bash
ruff check .
pytest -q
```

## Layout

```text
app/core/            settings (env vars > configs/<env>.yaml > configs/base.yaml), exceptions
app/models/          typed domain records
app/repositories/    the only layer that talks to the database
pipelines/etl/       extract → validate → transform → load, plus the synthetic data generator
scripts/             command-line entry points
tests/               unit tests for validation/transform, integration tests for the pipeline
docs/                data contract
```

The rule the layout enforces: pipelines and repositories own facts; anything added later
(models, agents, UI) reads those facts and never overwrites them.

## Roadmap

Later stages are planned, not yet published:

1. **Data foundation** — this stage.
2. **Risk model** — training, batch scoring, per-customer explanations.
3. **API and rule-based recommendations** — FastAPI service, deterministic policy, reviewer guardrails.
4. **Agent layer** — pluggable LLM providers behind a deterministic fallback, retrieval, memory.
5. **Evaluation and delivery** — golden-case regression suite, UI, containers.

## License and attribution

MIT. This project is adapted from MIT-licensed teaching material; the original copyright
notice is kept in [LICENSE](LICENSE) as that license requires.
