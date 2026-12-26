# AGENTS.md

Guidance for AI coding agents (GitHub Copilot, Claude, Codex and similar) working in this repository. Read this before making changes.

## Project overview

The local Django app supports scored-CSV review, an experimental rule-based screen for raw transaction CSVs, and optional cloud narratives:

1. Upload pre-scored data or raw CSVs (`dashboard/scoring.py`).
2. Add narratives with the configurable OpenAI-compatible API (`fraud_llm.py`) only when configured and consented.

The raw-data baseline is not a trained or validated fraud model. Never represent its score as a calibrated probability or use it to automatically approve or decline payments.

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r Requirements.txt
python manage.py runserver 127.0.0.1:8000
```

Set `LLM_API_KEY`, `LLM_MODEL`, and optionally `LLM_BASE_URL` in the root `.env` to enable cloud narratives. Each upload requires explicit consent before transaction features are sent to the provider.

Python 3.10+ is required; Python 3.12 is recommended.

## Commands

| Task | Command |
|---|---|
| Run the local web app | `python manage.py runserver 127.0.0.1:8000` |
| Run Django checks | `python manage.py check` |
| Run app tests | `python manage.py test dashboard` |
| Add GenAI narratives to the scored CSV | `python fraud_llm.py` |

`Fraud_Detection.py` remains an ML dependency/import stub. The web app's transparent experimental heuristic is in `dashboard/scoring.py`.
The example Excel workbook is copied to `example_input/fraud_detection_data_model-1.xlsx`; its `Sample Data` sheet is the raw-upload fixture.
Uploads run in a local thread pool and publish progress/activity state through the local cache. Keep transaction values and provider credentials out of logs.

## Data contract between the stages

`fraud_llm.py` stops if any of these columns are missing from `fraud_risk_scores.csv`:

`transaction_id, amount, is_international, velocity_24h, fraud_probability, risk_score, risk_band, recommended_action`

`is_fraud` is also present in the sample data. Keep column names stable; if you rename one, update the `required` set in `fraud_llm.py` in the same change.

## Conventions for the LLM stage

- Keep `response_format={"type": "json_object"}` and the two output keys `narration` (string, 2-3 sentences) and `action_plan` (list of 3-5 short steps).
- Keep `TEMPERATURE` low (currently 0.2) so outputs stay consistent and auditable.
- The system prompt tells the model to use only the values provided. Do not add instructions that invite the model to guess missing data.
- On failure the script retries with increasing delay and then writes a clear `[LLM error: ...]` value instead of crashing. Preserve this so one bad call does not lose a whole batch.
- Model, endpoint, and key are configured with `LLM_MODEL`, `LLM_BASE_URL`, and `LLM_API_KEY`; temperature, token limit, and retry count are constants at the top of `fraud_llm.py`.

## Security and data

- Never hard-code provider credentials or commit `.env` (it is in `.gitignore`; use `.env.example` for placeholders).
- Do not add real cardholder or transaction data to this repository.
- The app binds to loopback and keeps uploaded results in process memory for 30 minutes. Do not expose it publicly without authentication, deployment hardening, and data-retention controls.

## Before you open a pull request

1. Run `python fraud_llm.py` on the sample CSV and check one High and one Low example in the printed output.
2. Confirm the output CSV still has the original columns plus `narration` and `action_plan`.
3. Keep changes small and describe the effect on the output in the PR description.
