from pathlib import Path
import time
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, SimpleTestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from .scoring import UploadError, parse_transaction_file

EXAMPLE_WORKBOOK = (
    Path(__file__).resolve().parents[1]
    / "example_input"
    / "fraud_detection_data_model-1.xlsx"
)


class ScoringTests(SimpleTestCase):
    def test_raw_scores_do_not_use_label_and_are_not_probabilities(self):
        fraud = (
            b"transaction_id,amount,is_international,velocity_24h,velocity_1h,"
            b"credit_limit,account_tenure_days,txn_hour,is_fraud\n"
            b"txn-a,900,1,12,5,1000,10,2,1\n"
        )
        legitimate = fraud.replace(b",1\n", b",0\n")
        scored_fraud, mode = parse_transaction_file(fraud, "input.csv")
        scored_legitimate, _ = parse_transaction_file(legitimate, "input.csv")

        self.assertEqual(mode, "raw")
        self.assertEqual(
            scored_fraud.loc[0, "risk_score"],
            scored_legitimate.loc[0, "risk_score"],
        )
        self.assertIsNone(scored_fraud.loc[0, "fraud_probability"])
        self.assertEqual(scored_fraud.loc[0, "risk_band"], "High")

    def test_scored_upload_validates_probability_and_risk_ranges(self):
        contents = (
            b"transaction_id,amount,is_international,velocity_24h,"
            b"fraud_probability,risk_score,risk_band,recommended_action\n"
            b"txn-a,50,0,1,0.25,25,Low,Review\n"
        )
        frame, mode = parse_transaction_file(contents, "input.csv")
        self.assertEqual(mode, "scored")
        self.assertEqual(float(frame.loc[0, "risk_score"]), 25)

        with self.assertRaises(UploadError):
            parse_transaction_file(
                contents.replace(b",0.25,25,", b",1.25,25,"), "input.csv"
            )

    def test_duplicate_transaction_ids_are_rejected(self):
        contents = (
            b"transaction_id,amount,is_international,velocity_24h\n"
            b"txn-a,50,0,1\ntxn-a,60,0,2\n"
        )
        with self.assertRaisesRegex(UploadError, "unique"):
            parse_transaction_file(contents, "input.csv")

    def test_example_workbook_reads_its_sample_data_sheet(self):
        frame, mode = parse_transaction_file(
            EXAMPLE_WORKBOOK.read_bytes(), EXAMPLE_WORKBOOK.name
        )
        self.assertEqual(mode, "raw")
        self.assertEqual(len(frame), 20)
        self.assertIn("risk_factors", frame.columns)


class DashboardTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()

    @patch("dashboard.views.load_llm_config", return_value=None)
    def test_raw_csv_upload_scores_and_exports_results(self, _load_config):
        upload = (
            b"transaction_id,amount,is_international,velocity_24h\n"
            b"txn-a,200,1,12\n"
        )
        response = self.client.post(
            "/",
            {"file": self._uploaded_csv(upload)},
        )
        self.assertEqual(response.status_code, 302)
        job_page = self.client.get(response["Location"])
        self.assertContains(job_page, "Activity log")
        self.assertContains(job_page, "<progress")
        job = self._wait_for_job(response["Location"])
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["progress"], 100)
        self.assertTrue(any("Processing complete" in entry for entry in job["logs"]))

        results = self.client.get(job["results_url"])
        self.assertEqual(results.status_code, 200)
        self.assertContains(results, "experimental rule-based baseline")
        self.assertContains(results, "Manual review recommended")

        result_id = response["Location"].split("/")[-2]
        download = self.client.get(f"/results/{result_id}/download/")
        self.assertEqual(download.status_code, 200)
        self.assertIn(b"scoring_method", download.content)

    @patch(
        "dashboard.views.load_llm_config",
        return_value=("test-key", "https://provider.test/v1", "test-model"),
    )
    def test_cloud_processing_requires_explicit_consent(self, _load_config):
        upload = (
            b"transaction_id,amount,is_international,velocity_24h\n"
            b"txn-a,200,1,12\n"
        )
        response = self.client.post(
            "/",
            {"file": self._uploaded_csv(upload)},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "agree to send transaction features")

    @patch("dashboard.views.load_llm_config", return_value=None)
    def test_example_excel_workbook_upload_renders_results(self, _load_config):
        upload = SimpleUploadedFile(
            EXAMPLE_WORKBOOK.name,
            EXAMPLE_WORKBOOK.read_bytes(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response = self.client.post("/", {"file": upload})
        self.assertEqual(response.status_code, 302)
        job = self._wait_for_job(response["Location"])
        self.assertEqual(job["status"], "completed")
        results = self.client.get(job["results_url"])
        self.assertContains(results, "20")
        self.assertContains(results, "experimental rule-based baseline")

    @patch("dashboard.views.load_llm_config", return_value=None)
    def test_invalid_upload_shows_failure_in_job_log(self, _load_config):
        response = self.client.post(
            "/",
            {"file": self._uploaded_csv(b"not,a,transaction\n1,2,3\n")},
        )
        job = self._wait_for_job(response["Location"])
        self.assertEqual(job["status"], "failed")
        self.assertIn("Columns do not match", job["message"])
        self.assertTrue(any("invalid" in entry.lower() for entry in job["logs"]))

    def _wait_for_job(self, job_url):
        job_id = job_url.rstrip("/").split("/")[-1]
        status_url = reverse("job_status", kwargs={"job_id": job_id})
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            response = self.client.get(status_url)
            self.assertEqual(response.status_code, 200)
            job = response.json()
            if job["status"] in {"completed", "failed"}:
                return job
            time.sleep(0.01)
        self.fail("Background upload job did not finish within 5 seconds.")

    @patch("dashboard.views.llm_explain", return_value={
        "narration": "Review the high-velocity transaction.",
        "action_plan": ["Verify transaction"],
    })
    @patch(
        "dashboard.views.load_llm_config",
        return_value=("test-key", "https://provider.test/v1", "test-model"),
    )
    def test_consented_upload_generates_narratives_without_sending_original_id(
        self, _load_config, explain
    ):
        upload = (
            b"transaction_id,amount,is_international,velocity_24h,"
            b"fraud_probability,risk_score,risk_band,recommended_action\n"
            b"private-original-id,200,1,12,0.8,80,High,Review\n"
        )
        response = self.client.post(
            "/",
            {
                "file": self._uploaded_csv(upload),
                "confirm_cloud_processing": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        job = self._wait_for_job(response["Location"])
        self.assertEqual(job["status"], "completed")
        prompt_row = explain.call_args.args[2]
        self.assertEqual(prompt_row["transaction_id"], "upload-row-1")
        self.assertNotEqual(prompt_row["transaction_id"], "private-original-id")
        results = self.client.get(job["results_url"])
        self.assertContains(results, "Review the high-velocity transaction.")

    @staticmethod
    def _uploaded_csv(contents):
        return SimpleUploadedFile("transactions.csv", contents, content_type="text/csv")
