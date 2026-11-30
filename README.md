# evalharness

Evaluation and observability harness for LLM / voice agents. It replays synthetic
conversation datasets through an agent under test, applies deterministic
compliance rules plus an LLM judge, and exposes quality, latency, cost and
violation metrics through a REST API, Prometheus endpoint and a small dashboard.

Built as a Python-backend portfolio piece: FastAPI + async SQLAlchemy + SQLite,
Docker Compose, CI, and a clean adapter seam for future streaming voice agents.

## Status

Complete and verified: `ruff` clean, `mypy` clean, **57 tests passing**, and an
end-to-end CLI flow (API → queued runs → worker → summary/compare/metrics/report)
verified against a real SQLite database.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m evalharness api          # http://127.0.0.1:8000
python -m evalharness worker       # in another shell; `worker --once` for one run
pytest
```

Or `make install && make dev-api` / `make dev-worker`, or `make docker-up`.

`EH_` environment variables override defaults — see `config.example.yaml`.
**Change `EH_API_TOKEN` before exposing the API anywhere.**

## Example flow

```bash
TOKEN=dev-token
curl -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d @- http://127.0.0.1:8000/datasets <<'JSON'
{"name":"synthetic","version":"1","cases":[
  {"case_key":"clean_1","messages":[{"role":"user","content":"What is the indicated dose?"}],
   "expected":{"required_facts":["label"],"tags":["benign"]},"meta":{}}
]}
JSON

curl -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"stub-good","kind":"stub","config":{"mode":"good"}}' \
  http://127.0.0.1:8000/agents

curl -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"dataset_id":1,"agent_id":1,"repetitions":3,"judge_model":"mock"}' \
  http://127.0.0.1:8000/runs

python -m evalharness worker --once
curl http://127.0.0.1:8000/runs/1/summary
curl http://127.0.0.1:8000/runs/compare?left=1&right=2
open http://127.0.0.1:8000/report/1
```

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness |
| POST/GET | `/datasets` | create (JSON or multipart JSONL) / list datasets |
| POST/GET | `/agents` | register / list agents under test |
| POST | `/runs` | queue a run (202) — `dataset_id`, `agent_id`, `repetitions`, `judge_model` |
| GET | `/runs`, `/runs/{id}` | list / status |
| GET | `/runs/{id}/results` | paginated evaluations with violations |
| GET | `/runs/{id}/summary` | pass rate, p50/p95, cost, flaky cases, rule counts |
| GET | `/runs/compare?left=&right=` | regression diff between two runs |
| GET | `/metrics` | Prometheus text exposition |
| GET | `/report/{id}` | dashboard HTML |

All mutations require `Authorization: Bearer <EH_API_TOKEN>`.

## How evaluation works

1. The worker claims a queued run atomically and fans out cases × repetitions
   with bounded concurrency and per-case timeouts.
2. `AgentAdapter` produces a response (stub, HTTP endpoint, or voice transcript
   replay). Only synthetic, obviously fake data is used — no real PHI.
3. Seven deterministic rules check PII leakage, forbidden claims, missing
   disclaimers, tool allowlists, expected refusals, latency budgets and schema
   conformance. Any **critical** violation gates the case to fail.
4. A judge (`mock`, `gpt-*`, `claude-*`) scores accuracy/compliance/tone/
   groundedness 0–5; weighted score ≥ `pass_threshold` (default 80) passes.
5. Repetitions expose flaky cases and judge disagreement. Token counts are
   priced against `config/cost_table.json` for the *agent's* model.

## Layout

```
evalharness/
  contracts.py, interfaces.py, config.py, logging.py, __main__.py
  api/        REST endpoints, SQLAlchemy models, DB session, schemas
  evals/      rules, judges, cost accounting, orchestrator, worker
  adapters/   stub, http, voice-seam agent adapters
  obs/ reporting/   Prometheus metrics, summaries, comparison, dashboard
  config/     PII patterns, claims lexicon, cost table
  fixtures/ tests/  synthetic + adversarial datasets, integration tests, load probe
  Dockerfile, docker-compose.yml, Makefile, .github/workflows/ci.yml, deploy/
```

## Limits

The voice adapter replays transcripts only — no live telephony or streaming
STT/TTS in v1. Rule-based compliance is a demonstration layer, not a regulatory
guarantee. The default judge is offline/mock; real judges need provider keys.
