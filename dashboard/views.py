from __future__ import annotations

import csv
import io
import json
import logging
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import pandas as pd
from django.conf import settings
from django.core.cache import cache
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.urls import reverse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods
from openai import OpenAI

from fraud_llm import format_plan, llm_explain, load_llm_config

from .forms import TransactionUploadForm
from .scoring import (
    MAX_TRANSACTIONS,
    RAW_TEMPLATE_COLUMNS,
    UploadError,
    parse_transaction_file,
)

RESULT_TIMEOUT = 60 * 30
logger = logging.getLogger(__name__)
JOB_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fraud-review")


def _result_key(owner: str, result_id: uuid.UUID) -> str:
    return f"fraud-dashboard:{owner}:{result_id}"


def _job_key(owner: str, job_id: uuid.UUID) -> str:
    return f"fraud-dashboard-job:{owner}:{job_id}"


def _owner_token(request) -> str:
    owner = request.session.get("dashboard_owner")
    if owner is None:
        owner = secrets.token_urlsafe(32)
        request.session["dashboard_owner"] = owner
    return owner


def _get_result(request, result_id: uuid.UUID) -> dict:
    owner = request.session.get("dashboard_owner")
    if owner is None:
        raise Http404("Results expired or unavailable.")
    records = cache.get(_result_key(owner, result_id))
    if records is None:
        raise Http404("Results expired or unavailable.")
    return json.loads(records)


def _get_job(request, job_id: uuid.UUID) -> dict:
    owner = request.session.get("dashboard_owner")
    if owner is None:
        raise Http404("Job expired or unavailable.")
    job = cache.get(_job_key(owner, job_id))
    if job is None:
        raise Http404("Job expired or unavailable.")
    return json.loads(job)


def _update_job(
    owner: str,
    job_id: uuid.UUID,
    *,
    status: str | None = None,
    phase: str | None = None,
    progress: float | None = None,
    message: str | None = None,
    log_message: str | None = None,
) -> None:
    key = _job_key(owner, job_id)
    cached_job = cache.get(key)
    if cached_job is None:
        return
    job = json.loads(cached_job)
    if status is not None:
        job["status"] = status
    if phase is not None:
        job["phase"] = phase
    if progress is not None:
        job["progress"] = round(progress)
    if message is not None:
        job["message"] = message
    if log_message is not None:
        timestamp = timezone.now().strftime("%H:%M:%S UTC")
        job["logs"].append(f"{timestamp} — {log_message}")
        job["logs"] = job["logs"][-100:]
        logger.info("Review job %s: %s", job_id, log_message)
    cache.set(key, json.dumps(job), timeout=RESULT_TIMEOUT)


def _enrich_with_llm(
    frame: pd.DataFrame,
    llm_config: tuple[str, str, str],
    progress_callback: Callable[[int, int, str], None],
) -> int:
    api_key, base_url, model = llm_config
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=30, max_retries=0)
    errors = 0
    try:
        narrations = []
        action_plans = []
        for index, row in enumerate(frame.to_dict(orient="records"), start=1):
            progress_callback(
                index - 1,
                len(frame),
                f"Requesting cloud narrative {index} of {len(frame)}",
            )
            prompt_row = row.copy()
            prompt_row["transaction_id"] = f"upload-row-{index}"
            result = llm_explain(client, model, prompt_row)
            narrations.append(result["narration"])
            action_plans.append(format_plan(result["action_plan"]))
            errors += result["narration"].startswith("[LLM error:")
            progress_callback(
                index,
                len(frame),
                f"Processed cloud narrative {index} of {len(frame)}",
            )
        frame["narration"] = narrations
        frame["action_plan"] = action_plans
    finally:
        client.close()
    return errors


def _process_upload(
    contents: bytes,
    filename: str,
    owner: str,
    job_id: uuid.UUID,
    llm_config: tuple[str, str, str] | None,
) -> None:
    try:
        _update_job(
            owner,
            job_id,
            status="processing",
            phase="reading",
            progress=2,
            message="Reading and validating the uploaded file.",
            log_message="Started reading and validating the upload.",
        )

        def scoring_progress(completed: int, total: int) -> None:
            log_message = None
            if completed == 1 or completed % 10 == 0 or completed == total:
                log_message = f"Applied screening rules to {completed} of {total} rows."
            _update_job(
                owner,
                job_id,
                phase="scoring",
                progress=5 + 25 * completed / total,
                message=f"Scoring transactions ({completed} of {total}).",
                log_message=log_message,
            )

        frame, mode = parse_transaction_file(
            contents,
            filename,
            progress_callback=scoring_progress,
        )
        total = len(frame)
        _update_job(
            owner,
            job_id,
            phase="scoring",
            progress=30,
            message=f"Validated {total} transactions; preparing results.",
            log_message=f"Validated {total} rows using the {mode} upload path.",
        )

        narrative_errors = 0
        if llm_config is not None:
            progress_start = 30

            def narrative_progress(completed: int, count: int, message: str) -> None:
                progress = progress_start + (95 - progress_start) * completed / count
                log_message = None
                if completed == 0 or completed % 10 == 0 or completed == count:
                    log_message = message
                _update_job(
                    owner,
                    job_id,
                    phase="cloud_narratives",
                    progress=progress,
                    message=message,
                    log_message=log_message,
                )

            _update_job(
                owner,
                job_id,
                phase="cloud_narratives",
                progress=progress_start,
                message=f"Generating cloud narratives for {total} transactions.",
                log_message=f"Started cloud narrative generation for {total} rows.",
            )
            narrative_errors = _enrich_with_llm(
                frame, llm_config, narrative_progress
            )
            if narrative_errors:
                _update_job(
                    owner,
                    job_id,
                    message=f"Finished with {narrative_errors} narrative request errors.",
                    log_message=f"{narrative_errors} cloud narrative request(s) failed.",
                )
        else:
            _update_job(
                owner,
                job_id,
                message="Cloud AI is not configured; keeping this upload local.",
                log_message="Skipped cloud narratives; no provider is configured.",
            )

        records = json.loads(frame.to_json(orient="records", date_format="iso"))
        result = {
            "records": records,
            "mode": mode,
            "narrative_errors": narrative_errors,
        }
        cache.set(
            _result_key(owner, job_id),
            json.dumps(result, ensure_ascii=True),
            timeout=RESULT_TIMEOUT,
        )
        _update_job(
            owner,
            job_id,
            status="completed",
            phase="complete",
            progress=100,
            message="Processing complete. Opening your results.",
            log_message="Processing complete; results are ready.",
        )
    except UploadError as error:
        _update_job(
            owner,
            job_id,
            status="failed",
            phase="failed",
            message=str(error),
            log_message="Upload rejected because its format or values were invalid.",
        )
        logger.warning("Review job %s rejected an invalid upload.", job_id)
    except Exception:
        logger.exception("Unexpected failure while processing review job %s.", job_id)
        _update_job(
            owner,
            job_id,
            status="failed",
            phase="failed",
            message="Processing failed unexpectedly. Check the local server console.",
            log_message="Processing failed unexpectedly; see the local server console.",
        )


@require_http_methods(["GET", "POST"])
@never_cache
def home(request):
    llm_config = load_llm_config(required=False)
    form = TransactionUploadForm(
        request.POST or None,
        request.FILES or None,
        cloud_enabled=llm_config is not None,
    )
    if request.method == "POST" and form.is_valid():
        uploaded_file = form.cleaned_data["file"]
        contents = uploaded_file.read()
        job_id = uuid.uuid4()
        owner = _owner_token(request)
        cache.set(
            _job_key(owner, job_id),
            json.dumps(
                {
                    "status": "queued",
                    "phase": "queued",
                    "progress": 0,
                    "message": "Upload queued for processing.",
                    "logs": [
                        f"{timezone.now().strftime('%H:%M:%S UTC')} — Upload received and queued."
                    ],
                }
            ),
            timeout=RESULT_TIMEOUT,
        )
        logger.info(
            "Review job %s queued (.%s upload).",
            job_id,
            Path(uploaded_file.name).suffix.lower().lstrip("."),
        )
        try:
            JOB_EXECUTOR.submit(
                _process_upload,
                contents,
                uploaded_file.name,
                owner,
                job_id,
                llm_config,
            )
        except RuntimeError:
            cache.delete(_job_key(owner, job_id))
            form.add_error(None, "The local processing queue is unavailable. Try again.")
        else:
            return redirect("job_page", job_id=job_id)

    return render(
        request,
        "dashboard/home.html",
        {
            "form": form,
            "llm_configured": llm_config is not None,
            "max_transactions": MAX_TRANSACTIONS,
        },
    )


@require_GET
@never_cache
def job_page(request, job_id: uuid.UUID):
    job = _get_job(request, job_id)
    return render(
        request,
        "dashboard/job.html",
        {
            "job_id": job_id,
            "job_status_url": reverse("job_status", kwargs={"job_id": job_id}),
            "job": job,
        },
    )


@require_GET
@never_cache
def job_status(request, job_id: uuid.UUID):
    job = _get_job(request, job_id)
    results_url = (
        reverse("results", kwargs={"result_id": job_id})
        if job["status"] == "completed"
        else None
    )
    return JsonResponse(
        {
            "status": job["status"],
            "phase": job["phase"],
            "progress": job["progress"],
            "message": job["message"],
            "logs": job["logs"],
            "results_url": results_url,
        }
    )


@require_GET
@never_cache
def results(request, result_id: uuid.UUID):
    saved_result = _get_result(request, result_id)
    records = saved_result["records"]
    scores = [float(row["risk_score"]) for row in records]
    bands = [str(row.get("risk_band", "")).lower() for row in records]
    mode = saved_result["mode"]
    return render(
        request,
        "dashboard/results.html",
        {
            "result_id": result_id,
            "records": records,
            "record_count": len(records),
            "high_count": bands.count("high"),
            "medium_count": bands.count("medium"),
            "low_count": bands.count("low"),
            "average_score": round(sum(scores) / len(scores), 1) if scores else 0,
            "mode": mode,
            "narrative_errors": saved_result["narrative_errors"],
            "heuristic_notice": mode == "raw",
        },
    )


@require_GET
@never_cache
def download_results(request, result_id: uuid.UUID):
    records = _get_result(request, result_id)["records"]
    frame = pd.DataFrame(records)
    for column in frame.select_dtypes(include=["object", "string"]):
        frame[column] = frame[column].map(_safe_csv_cell)
    response = HttpResponse(frame.to_csv(index=False), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="fraud-risk-results-{result_id}.csv"'
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _safe_csv_cell(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


@require_GET
def download_template(request):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(RAW_TEMPLATE_COLUMNS)
    response = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="raw-transactions-template.csv"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_GET
def download_example_input(request):
    example_file = Path(settings.BASE_DIR) / "example_input" / "fraud_detection_data_model-1.xlsx"
    if not example_file.is_file():
        raise Http404("Example workbook not found.")
    response = FileResponse(
        example_file.open("rb"),
        as_attachment=True,
        filename="fraud-detection-example.xlsx",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response
