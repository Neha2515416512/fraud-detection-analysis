from __future__ import annotations

import io
import math
from collections.abc import Callable
from zipfile import BadZipFile

import pandas as pd
from openpyxl.utils.exceptions import InvalidFileException

SCORED_COLUMNS = {
    "transaction_id",
    "amount",
    "is_international",
    "velocity_24h",
    "fraud_probability",
    "risk_score",
    "risk_band",
    "recommended_action",
}
RAW_REQUIRED_COLUMNS = {
    "transaction_id",
    "amount",
    "is_international",
    "velocity_24h",
}
RAW_TEMPLATE_COLUMNS = [
    "transaction_id",
    "transaction_ts",
    "amount",
    "currency_code",
    "merchant_category",
    "merchant_country",
    "customer_age",
    "account_tenure_days",
    "credit_limit",
    "available_credit",
    "txn_hour",
    "is_international",
    "velocity_1h",
    "velocity_24h",
    "channel",
    "is_fraud",
]
MAX_TRANSACTIONS = 100


class UploadError(ValueError):
    pass


def parse_transaction_file(
    contents: bytes,
    filename: str,
    progress_callback: Callable[[int, int], None] | None = None,
) -> tuple[pd.DataFrame, str]:
    if filename.lower().endswith(".xlsx"):
        return _parse_transaction_excel(contents, progress_callback)
    if not filename.lower().endswith(".csv"):
        raise UploadError("Upload a .csv or .xlsx file.")

    try:
        frame = pd.read_csv(io.BytesIO(contents), dtype={"transaction_id": "string"})
    except (pd.errors.ParserError, UnicodeDecodeError, ValueError) as error:
        raise UploadError(f"Could not read the CSV: {error}") from error

    return _classify_transaction_frame(frame, progress_callback)


def _parse_transaction_excel(
    contents: bytes,
    progress_callback: Callable[[int, int], None] | None = None,
) -> tuple[pd.DataFrame, str]:
    try:
        workbook = pd.ExcelFile(io.BytesIO(contents))
    except (BadZipFile, ImportError, InvalidFileException, OSError, ValueError) as error:
        raise UploadError(f"Could not read the Excel workbook: {error}") from error

    sheet_names = list(workbook.sheet_names)
    if "Sample Data" in sheet_names:
        sheet_names.remove("Sample Data")
        sheet_names.insert(0, "Sample Data")

    for sheet_name in sheet_names:
        for header_row in (1, 0):
            try:
                frame = pd.read_excel(
                    workbook,
                    sheet_name=sheet_name,
                    header=header_row,
                    dtype={"transaction_id": "string"},
                )
            except (ImportError, InvalidFileException, OSError, ValueError):
                continue
            columns = {str(column).strip() for column in frame.columns}
            if SCORED_COLUMNS.issubset(columns) or RAW_REQUIRED_COLUMNS.issubset(columns):
                return _classify_transaction_frame(frame, progress_callback)

    raise UploadError(
        "No worksheet contains transaction columns. Add a header row with "
        "transaction_id, amount, is_international, and velocity_24h."
    )


def _classify_transaction_frame(
    frame: pd.DataFrame,
    progress_callback: Callable[[int, int], None] | None = None,
) -> tuple[pd.DataFrame, str]:
    frame.columns = [str(column).strip() for column in frame.columns]
    if frame.columns.has_duplicates:
        raise UploadError("The CSV contains duplicate column names.")
    if frame.empty:
        raise UploadError("The CSV contains no transaction rows.")
    if len(frame) > MAX_TRANSACTIONS:
        raise UploadError(f"Upload no more than {MAX_TRANSACTIONS} transactions at a time.")

    columns = set(frame.columns)
    if (
        "scoring_method" in frame
        and frame["scoring_method"].eq("experimental_rule_based").all()
    ):
        return score_raw_transactions(frame, progress_callback), "raw"
    if SCORED_COLUMNS.issubset(columns):
        return validate_scored_transactions(frame), "scored"
    if RAW_REQUIRED_COLUMNS.issubset(columns):
        return score_raw_transactions(frame, progress_callback), "raw"

    raise UploadError(
        "Columns do not match a supported format. Include either the scored "
        "columns shown on the page, or the required raw columns: "
        + ", ".join(sorted(RAW_REQUIRED_COLUMNS))
        + "."
    )


def _validate_common_fields(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame["transaction_id"] = frame["transaction_id"].astype("string").str.strip()
    if frame["transaction_id"].isna().any() or frame["transaction_id"].eq("").any():
        raise UploadError("Every transaction must have a transaction_id.")
    if frame["transaction_id"].duplicated().any():
        raise UploadError("transaction_id values must be unique in each upload.")

    frame["amount"] = pd.to_numeric(frame["amount"], errors="coerce")
    if frame["amount"].isna().any() or not frame["amount"].map(math.isfinite).all():
        raise UploadError("amount must contain finite numeric values.")
    if frame["amount"].le(0).any():
        raise UploadError("amount must be greater than zero.")

    frame["is_international"] = _parse_boolean_column(frame["is_international"])
    frame["velocity_24h"] = _numeric_column(frame, "velocity_24h", minimum=0)
    return frame


def _numeric_column(
    frame: pd.DataFrame, name: str, *, minimum: float | None = None
) -> pd.Series:
    values = pd.to_numeric(frame[name], errors="coerce")
    if values.isna().any() or not values.map(math.isfinite).all():
        raise UploadError(f"{name} must contain finite numeric values.")
    if minimum is not None and values.lt(minimum).any():
        raise UploadError(f"{name} must be at least {minimum}.")
    return values


def _parse_boolean_column(values: pd.Series) -> pd.Series:
    mapping = {
        "1": 1,
        "true": 1,
        "yes": 1,
        "y": 1,
        "0": 0,
        "false": 0,
        "no": 0,
        "n": 0,
    }
    parsed = values.astype("string").str.strip().str.lower().map(mapping)
    if parsed.isna().any():
        raise UploadError("is_international must use Yes/No, True/False, or 1/0.")
    return parsed.astype("int64")


def validate_scored_transactions(frame: pd.DataFrame) -> pd.DataFrame:
    frame = _validate_common_fields(frame)
    frame["fraud_probability"] = _numeric_column(frame, "fraud_probability")
    if frame["fraud_probability"].lt(0).any() or frame["fraud_probability"].gt(1).any():
        raise UploadError("fraud_probability must be between 0 and 1.")
    frame["risk_score"] = _numeric_column(frame, "risk_score")
    if frame["risk_score"].lt(0).any() or frame["risk_score"].gt(100).any():
        raise UploadError("risk_score must be between 0 and 100.")
    for column in ("risk_band", "recommended_action"):
        if frame[column].isna().any() or frame[column].astype("string").str.strip().eq("").any():
            raise UploadError(f"{column} cannot be blank.")
    frame["scoring_method"] = frame.get("scoring_method", "uploaded_scored_data")
    if "narration" not in frame:
        frame["narration"] = ""
    if "action_plan" not in frame:
        frame["action_plan"] = ""
    return frame


def score_raw_transactions(
    frame: pd.DataFrame,
    progress_callback: Callable[[int, int], None] | None = None,
) -> pd.DataFrame:
    frame = _validate_common_fields(frame)
    for optional, minimum in (
        ("velocity_1h", 0),
        ("account_tenure_days", 0),
        ("txn_hour", 0),
        ("credit_limit", 0),
    ):
        if optional in frame:
            original = frame[optional]
            parsed = pd.to_numeric(original, errors="coerce")
            invalid_text = original.notna() & original.astype("string").str.strip().ne("") & parsed.isna()
            invalid = parsed.notna() & ~parsed.map(
                lambda value: math.isfinite(value) if pd.notna(value) else True
            )
            if invalid_text.any() or invalid.any() or (parsed.dropna() < minimum).any():
                raise UploadError(f"{optional} contains invalid values.")
            frame[optional] = parsed
    if "txn_hour" in frame and frame["txn_hour"].dropna().gt(23).any():
        raise UploadError("txn_hour must be between 0 and 23.")
    if "txn_hour" in frame and frame["txn_hour"].dropna().mod(1).ne(0).any():
        raise UploadError("txn_hour must contain whole numbers.")

    scores = []
    reasons = []
    for index, (_, row) in enumerate(frame.iterrows(), start=1):
        score = 0
        factors = []
        velocity_1h = row.get("velocity_1h")
        if pd.notna(velocity_1h):
            if velocity_1h >= 5:
                score += 25
                factors.append("very high 1-hour transaction velocity")
            elif velocity_1h >= 3:
                score += 15
                factors.append("elevated 1-hour transaction velocity")

        if row["velocity_24h"] >= 10:
            score += 20
            factors.append("very high 24-hour transaction velocity")
        elif row["velocity_24h"] >= 5:
            score += 10
            factors.append("elevated 24-hour transaction velocity")

        if row["is_international"]:
            score += 15
            factors.append("international transaction")

        credit_limit = row.get("credit_limit")
        if pd.notna(credit_limit) and credit_limit > 0:
            amount_ratio = row["amount"] / credit_limit
            if amount_ratio >= 0.8:
                score += 25
                factors.append("amount uses at least 80% of credit limit")
            elif amount_ratio >= 0.5:
                score += 15
                factors.append("amount uses at least 50% of credit limit")

        tenure = row.get("account_tenure_days")
        if pd.notna(tenure) and tenure <= 30:
            score += 10
            factors.append("account tenure is 30 days or less")

        hour = row.get("txn_hour")
        if pd.notna(hour) and int(hour) in {22, 23, 0, 1, 2, 3, 4}:
            score += 5
            factors.append("transaction occurred overnight")

        scores.append(min(score, 100))
        reasons.append("; ".join(factors) if factors else "No configured heuristic signals")
        if progress_callback is not None:
            progress_callback(index, len(frame))

    frame["fraud_probability"] = None
    frame["risk_score"] = scores
    frame["risk_band"] = [
        "High" if score >= 60 else "Medium" if score >= 30 else "Low"
        for score in scores
    ]
    frame["recommended_action"] = [
        "Priority manual review"
        if score >= 60
        else "Manual review recommended"
        if score >= 30
        else "No additional review suggested"
        for score in scores
    ]
    frame["risk_factors"] = reasons
    frame["scoring_method"] = "experimental_rule_based"
    frame["narration"] = ""
    frame["action_plan"] = ""
    return frame
