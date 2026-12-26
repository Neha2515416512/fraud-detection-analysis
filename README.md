# Credit Card Fraud Review: Risk Screening + Cloud Analyst Narratives

This project provides a local Django review app with two input paths:

1. Upload transactions that already have risk scores, or upload raw transactions for an experimental, transparent rule-based risk screen.
2. Optionally generate analyst narratives through a configurable OpenAI-compatible cloud API.

The app is local-only and intended to support human review. The raw-data rules are not a trained, calibrated, or validated fraud model and must not be used to automatically authorize or block payments.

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

## Raw transaction screening

`Fraud_Detection.py` is currently only an ML-library setup stub; no trained model or validated prediction pipeline is included. The Django app's raw CSV path therefore uses a clearly labeled experimental rules baseline. It considers transaction velocity, international status, credit-limit utilization, account tenure, and transaction hour when those columns are present. It does not use `is_fraud` labels when calculating a score, and it leaves `fraud_probability` blank rather than presenting the heuristic score as a probability.

Use the app to prioritize human review, not to make payment decisions. Before production use, replace the baseline with a model trained and independently validated on representative, appropriately governed data.

## Stage 2: GenAI analyst narratives (`fraud_llm.py`)

The standalone script reads `fraud_risk_scores.csv`; the Django app can also generate narratives automatically when cloud configuration is present and you consent for that upload. Configure any provider that supports the OpenAI-compatible Chat Completions API and JSON mode using `LLM_API_KEY`, `LLM_MODEL`, and optionally `LLM_BASE_URL`.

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
| Web application | Django |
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
├── Fraud_Detection.py                # Stage 1: environment and library setup
├── fraud_llm.py                      # Stage 2: GenAI narration and action plans
├── fraud_detection_data_model-1.xlsx # Input transaction data
├── fraud_risk_scores.csv             # Stage 1 output
├── fraud_risk_scores_llm.csv         # Stage 2 output
└── Requirements.txt
```

---

## Run the web app (macOS)

Run these steps in Terminal, in order, from the project directory.

### 1. Install prerequisites

This is a one-time setup. If Homebrew or these packages are already installed, Homebrew will leave them in place.

```bash
brew install python@3.12 libomp
```

### 2. Open the project and install Python packages

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r Requirements.txt
```

If `.venv` already exists and uses Python 3.12, you can skip the `python3.12 -m venv .venv` line. Run the activation and package-install commands whenever you set up a new environment or update dependencies.

### 3. (Optional) Configure cloud narratives

The app works locally without cloud credentials. To enable automatic narratives, edit the root `.env` file and add your provider's settings. Do not replace existing credentials:

```dotenv
LLM_API_KEY=your_provider_api_key
LLM_MODEL=your_provider_model_name
LLM_BASE_URL=https://api.openai.com/v1
```

`LLM_BASE_URL` is optional for OpenAI; set it to your provider's OpenAI-compatible endpoint for other providers. The app asks for consent on each upload before sending transaction features to that provider.

### 4. (Optional) Check the app

With `.venv` activated and your current directory set to the project folder:

```bash
python manage.py check
python manage.py test dashboard
```

### 5. Start the app

```bash
source .venv/bin/activate
python manage.py runserver 127.0.0.1:8000
```

Open **http://127.0.0.1:8000/** in your browser. Keep the Terminal window open while using the app; press **Ctrl+C** there to stop the server. If port 8000 is already in use, stop the other local server before starting another one.

### 6. Test with the example workbook

On the home page, upload [`example_input/fraud_detection_data_model-1.xlsx`](./example_input/fraud_detection_data_model-1.xlsx). The app reads its `Sample Data` worksheet, then displays a job page with live progress and an activity log. When processing finishes, select **View results** or download the results CSV. You can also upload a scored CSV or download the app's blank CSV template.

Uploads are limited to 100 transactions. Results remain in local process memory for 30 minutes. The raw-data scoring rules are experimental and not a validated fraud model; use results only to support human review, never to automatically approve or block payments.

---

## Author

**Neha Gowda**, AI Engineer, Dublin
[LinkedIn](https://www.linkedin.com/in/nehagowda2001) · [GitHub](https://github.com/Neha2515416512)
