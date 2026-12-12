import contextlib
import io
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse


NOW = datetime(2026, 11, 20, 2, 30, tzinfo=UTC)
START = int(datetime(2026, 10, 21, tzinfo=UTC).timestamp())
END = int(datetime(2026, 11, 20, tzinfo=UTC).timestamp())
ENV = {"OPENAI_ADMIN_KEY": "test-admin-secret", "OPENAI_PROJECT_ID": "proj_test"}


def bucket(start, inputs, outputs, cached=0):
    return {
        "start_time": start,
        "end_time": start + 86400,
        "results": [{"input_tokens": inputs, "output_tokens": outputs,
                     "input_cached_tokens": cached, "project_id": ENV["OPENAI_PROJECT_ID"],
                     "api_key_id": "private-id"}],
    }


def page(buckets, cursor=None):
    return {"data": buckets, "has_more": cursor is not None, "next_page": cursor}


class OpenAIUsageTests(unittest.TestCase):
    @staticmethod
    def run_cli(root, responses, env=ENV):
        try:
            from scripts import collect_openai_usage
        except ImportError as exc:
            raise AssertionError("OpenAI usage collector is missing") from exc

        requests = []
        responses = iter(responses)

        def opener(request, *, timeout):
            requests.append(request)
            response = next(responses)
            if isinstance(response, Exception):
                raise response
            return io.BytesIO(json.dumps(response).encode())

        output = io.StringIO()
        with contextlib.redirect_stderr(output), contextlib.redirect_stdout(output):
            result = collect_openai_usage.main(
                ["--output-root", str(root)], environ=env, now=NOW, opener=opener,
            )
        return result, requests, output.getvalue()

    def test_project_and_pagination_count_cached_only_once(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            status, requests, log = self.run_cli(root, [
                page([bucket(START, 100, 20, 80)], "cursor+=/"),
                page([bucket(END - 86400, 70, 30, 40)]),
            ])
            self.assertEqual(status, 0, log)
            parsed = [urlparse(r.full_url) for r in requests]
            self.assertEqual([r.method for r in requests], ["GET", "GET"])
            for request, url in zip(requests, parsed):
                self.assertEqual((url.scheme, url.netloc, url.path), (
                    "https", "api.openai.com", "/v1/organization/usage/completions",
                ))
                self.assertEqual(request.get_header("Authorization"), "Bearer " + ENV["OPENAI_ADMIN_KEY"])
                query = parse_qs(url.query)
                self.assertEqual(query["project_ids[]"], ["proj_test"])
                self.assertEqual(query["group_by[]"], ["project_id"])
                self.assertEqual(query["start_time"], [str(START)])
                self.assertEqual(query["end_time"], [str(END)])
                self.assertEqual(query["bucket_width"], ["1d"])
            self.assertNotIn("page", parse_qs(parsed[0].query))
            self.assertEqual(parse_qs(parsed[1].query)["page"], ["cursor+=/"])
            snapshot = (root / "data/openai-usage.json").read_text(encoding="utf-8")
            self.assertEqual(json.loads(snapshot), {
                "schema_version": 1, "timezone": "UTC",
                "start_date": "2026-10-21", "end_date_exclusive": "2026-11-20",
                "input_tokens": 170, "output_tokens": 50, "total_tokens": 220,
            })
            badge = json.loads((root / "data/badges/openai-tokens.json").read_text(encoding="utf-8"))
            self.assertEqual(badge["schemaVersion"], 1)
            self.assertEqual(badge["label"], "OpenAI API (30d)")
            self.assertEqual(badge["message"], "220 tokens")
            for forbidden in ("private-id", "proj_test", ENV["OPENAI_ADMIN_KEY"], "cursor+=/"):
                self.assertNotIn(forbidden, snapshot + json.dumps(badge) + log)

    def test_valid_empty_usage_is_zero(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            status, _, log = self.run_cli(root, [page([])])
            self.assertEqual(status, 0, log)
            self.assertEqual(json.loads((root / "data/openai-usage.json").read_text())["total_tokens"], 0)

    def test_missing_project_makes_no_request_or_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            status, requests, log = self.run_cli(root, [], {"OPENAI_ADMIN_KEY": ENV["OPENAI_ADMIN_KEY"]})
            self.assertNotEqual(status, 0)
            self.assertIn("OPENAI_PROJECT_ID", log)
            self.assertNotIn(ENV["OPENAI_ADMIN_KEY"], log)
            self.assertEqual(requests, [])
            self.assertFalse((root / "data").exists())

    def test_bad_page_or_http_error_preserves_existing_artifacts(self):
        wrong_project = bucket(START + 86400, 90, 100)
        wrong_project["results"][0]["project_id"] = "proj_unexpected"
        for second_page, message in (
            (HTTPError("https://api.openai.com/", 401, ENV["OPENAI_ADMIN_KEY"], {}, io.BytesIO()), "HTTP 401"),
            (page([bucket(START + 86400, True, 100)]), "input_tokens"),
            (page([wrong_project]), "project scope"),
            (page([], "next"), "pagination"),
        ):
            with self.subTest(message=message), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                badge = root / "data/badges/openai-tokens.json"
                snapshot = root / "data/openai-usage.json"
                badge.parent.mkdir(parents=True)
                snapshot.write_bytes(b"previous summary")
                badge.write_bytes(b"previous badge")
                status, requests, log = self.run_cli(root, [
                    page([bucket(START, 30, 50)], "next"), second_page,
                ])
                self.assertEqual(len(requests), 2)
                self.assertNotEqual(status, 0)
                self.assertIn(message, log)
                self.assertNotIn(ENV["OPENAI_ADMIN_KEY"], log)
                self.assertEqual(snapshot.read_bytes(), b"previous summary")
                self.assertEqual(badge.read_bytes(), b"previous badge")


if __name__ == "__main__":
    unittest.main()
