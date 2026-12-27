# Credit Card Fraud Review

Fraud Review Desk is a local Django application for screening transaction data and reviewing optional AI-generated analyst narratives.

The app supports two upload modes:

- **Raw transactions:** Applies an experimental, transparent rule-based score.
- **Pre-scored transactions:** Validates supplied fraud probabilities and risk outputs.

An OpenAI-compatible API can optionally turn the review results into concise narratives and action plans. The app is intended for human review only. Raw-data scores are not calibrated probabilities and must not be used to approve or decline payments automatically.

---

## Pipeline

```mermaid
flowchart LR
    A[(Raw transactions CSV)] --> B[Experimental transparent<br/>rule-based screen]
    C[(Already-scored CSV)] --> D[Validate existing scores]
    B --> E[Risk band + review factors]
    D --> E
    E --> F{Cloud provider configured<br/>and upload consented?}
    F -->|Yes| G[Cloud narrative]
    F -->|No| H[Local results only]
    G --> I[Review results + CSV export]
    H --> I
```

---

## Risk screening

`Fraud_Detection.py` is an environment and library setup stub. It does not contain a trained or validated fraud model.

The Django app's raw-data baseline uses these factors when present:

- 1-hour and 24-hour transaction velocity
- International transaction status
- Amount as a percentage of credit limit
- Account tenure
- Overnight transaction hour

The rules ignore `is_fraud` labels and return `fraud_probability = null`. The resulting score is only a prioritization aid and must not be described as a calibrated fraud probability.

## AI narratives

The standalone script in `fraud_llm.py` reads `fraud_risk_scores.csv`. The web app can also generate narratives after an upload when cloud settings are configured and the user gives explicit consent.

Configure a provider that supports the OpenAI-compatible Chat Completions API and JSON mode:

```dotenv
LLM_API_KEY=your_provider_api_key
LLM_MODEL=your_provider_model_name
LLM_BASE_URL=https://provider.example/v1
```

`LLM_API_KEY` and `LLM_MODEL` are required. `LLM_BASE_URL` is optional and defaults to `https://api.openai.com/v1`.

> Never commit real credentials. If an API key is exposed in a terminal, chat, version control, or another public location, revoke it and create a replacement key.

| Column | Content |
|---|---|
| `narration` | 2-3 sentence plain-English explanation that references the actual values |
| `action_plan` | 3-5 numbered next steps for the operations team |

**Reliability and hallucination control:**
- **JSON mode** (`response_format={"type": "json_object"}`) for structured, parseable output
- **Low temperature (0.2)** for consistent answers across runs
- **Grounded system prompt:** the model acts as a senior fraud analyst and is told not to invent data that wasn't provided
- **Input schema validation:** the script stops with a clear message if required columns are missing
- **Retry with back-off** on API errors, and a safe fallback value if a call still fails

---

## Sample output

From `fraud_risk_scores_llm.csv`:

| transaction_id | amount | international | velocity_24h | risk_score | risk_band | action |
|---|---|---|---|---|---|---|
| TXN000001 | 321.52 | No | 1 | 9.6 | Low | Approve |

Narrative content is generated from the fields sent to the configured provider. Treat it as an aid for human review, not as a payment decision.

---

## Tech stack

| Area | Tools |
|---|---|
| Data | Python, Pandas, NumPy, OpenPyXL |
| Web application | Django 5.2 |
| Raw-data screening | Experimental transparent rules (not a trained model) |
| Visualisation | Matplotlib, Seaborn |
| Generative AI | Configurable OpenAI-compatible cloud API |

---

## Project structure

```
fraud-detection-analysis/
├── manage.py                         # Django local app entry point
├── dashboard/                        # Upload, scoring, results, and CSV export
├── fraud_web/                        # Local-only Django project settings
├── example_input/                    # Example Excel workbook for app testing
├── Fraud_Detection.py                # ML environment/library setup stub
├── fraud_llm.py                      # GenAI narration and action-plan script
├── fraud_detection_data_model-1.xlsx # Input transaction data
├── fraud_risk_scores.csv             # Stage 1 output
├── fraud_risk_scores_llm.csv         # Stage 2 output
└── Requirements.txt
```

---

## macOS setup

From the project directory:

```bash
brew install python@3.12 libomp
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r Requirements.txt
```

Python 3.10 or newer is supported; Python 3.12 is recommended.

### Optional: configure cloud narratives

Create a `.env` file in the project root:

```dotenv
LLM_API_KEY=your_provider_api_key
LLM_MODEL=your_provider_model_name
LLM_BASE_URL=https://provider.example/v1
```

The app works without cloud credentials. When credentials are configured, every upload requires consent before transaction features are sent to the provider. The app replaces the supplied transaction identifier with a temporary row reference in cloud prompts.

### Run validation checks

```bash
python manage.py check
python manage.py test dashboard
```

### Start the app

```bash
source .venv/bin/activate
python manage.py runserver 127.0.0.1:8000
```

Open **http://127.0.0.1:8000/**. Keep the terminal open while using the app and press **Ctrl+C** to stop it.

## Test the app

1. Open the home page.
2. Upload [`example_input/fraud_detection_data_model-1.xlsx`](./example_input/fraud_detection_data_model-1.xlsx).
3. The app reads the workbook's `Sample Data` worksheet and displays live job progress.
4. Review the results or download the results CSV.

You can also upload a `.csv` file or download the blank raw-transaction template from the home page.

### Upload limits and data contract

- Maximum 100 transactions per upload
- Maximum file size of 5 MB
- Results remain in local process memory for 30 minutes
- Raw CSV/Excel uploads require `transaction_id`, `amount`, `is_international`, and `velocity_24h`
- Optional raw-data fields: `velocity_1h`, `credit_limit`, `account_tenure_days`, and `txn_hour`
- Pre-scored CSV/Excel uploads require `fraud_probability`, `risk_score`, `risk_band`, and `recommended_action` in addition to the four raw fields

## Standalone LLM stage

After creating `fraud_risk_scores.csv`, run:

```bash
python fraud_llm.py
```

The script validates required columns, retries failed provider requests, and writes `fraud_risk_scores_llm.csv` with `narration` and `action_plan` columns.

## Docker

The included Docker setup runs the app on port 8000:

```bash
docker build -t fraud-review-desk .
docker run --rm -p 8000:8000 --env-file .env fraud-review-desk
```

Open **http://127.0.0.1:8000/**. Bind the container to loopback for local use only.

---

## Author

**Neha Gowda**, AI Engineer, Dublin
[LinkedIn](https://www.linkedin.com/in/nehagowda2001) · [GitHub](https://github.com/Neha2515416512)
