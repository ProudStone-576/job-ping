"""Offline tests for job_ping (Adzuna): pacing and failed alerts. No network."""
import importlib
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update(ADZUNA_APP_ID="x", ADZUNA_APP_KEY="x", NTFY_TOPIC="t")


def load(**env):
    with mock.patch.dict(os.environ, env):
        import job_ping
        return importlib.reload(job_ping)


def adz(i, title):
    return {"id": i, "title": title, "created": "2026-12-10T11:00:00Z", "redirect_url": f"https://a/{i}",
            "company": {"display_name": "Co"}, "location": {"display_name": "Toronto"}}


class Pacing(unittest.TestCase):
    def test_too_soon(self):
        jp = load(ADZUNA_MIN_GAP_MINUTES="50", ADZUNA_TIMES="")
        with tempfile.TemporaryDirectory() as d:
            jp.LAST_RUN_FILE = Path(d) / "last.txt"
            now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
            self.assertFalse(jp.too_soon(now))                        # never ran
            jp.LAST_RUN_FILE.write_text((now - timedelta(minutes=30)).isoformat())
            self.assertTrue(jp.too_soon(now))
            jp.LAST_RUN_FILE.write_text((now - timedelta(minutes=55)).isoformat())
            self.assertFalse(jp.too_soon(now))

    def test_fixed_times(self):
        jp = load(ADZUNA_MIN_GAP_MINUTES="", ADZUNA_TIMES="08:00,16:00", ADZUNA_TZ="America/Toronto")
        with tempfile.TemporaryDirectory() as d:
            jp.LAST_RUN_FILE = Path(d) / "last.txt"
            utc = lambda h, m=5, day=10: datetime(2026, 12, day, h, m, tzinfo=timezone.utc)  # Toronto = UTC-5
            jp.LAST_RUN_FILE.write_text(utc(4, 42).isoformat())    # 23:42 Toronto on Dec 9
            self.assertTrue(jp.too_soon(utc(12)))                  # 07:05 Toronto: not yet
            self.assertFalse(jp.too_soon(utc(13)))                 # 08:05: due
            jp.LAST_RUN_FILE.write_text(utc(13).isoformat())
            self.assertTrue(jp.too_soon(utc(14)))                  # 09:05: already done
            self.assertFalse(jp.too_soon(utc(23)))                 # 18:05 (16:00 run was skipped): catch up

    def test_no_gap_configured_never_skips(self):
        jp = load(ADZUNA_MIN_GAP_MINUTES="", ADZUNA_TIMES="")
        self.assertFalse(jp.too_soon())


class FailedAlert(unittest.TestCase):
    def test_failed_alert_stays_unseen(self):
        jp = load(ADZUNA_MIN_GAP_MINUTES="", ADZUNA_TIMES="")
        with tempfile.TemporaryDirectory() as d:
            jp.SEEN_FILE, jp.LAST_RUN_FILE = Path(d) / "seen.json", Path(d) / "last.txt"
            jp.SEEN_FILE.write_text('["old"]')
            jobs = [adz(1, "IT Support Technician"), adz(2, "Help Desk Analyst")]
            calls = []

            def notify(job):
                calls.append(job["id"])
                if job["id"] == 1:
                    raise OSError("ntfy down")

            with mock.patch.object(jp, "fetch_jobs", return_value=jobs), mock.patch.object(jp, "notify", notify):
                jp.main()
            seen = jp.json.loads(jp.SEEN_FILE.read_text())
            self.assertEqual(sorted(calls), [1, 2])
            self.assertIn("2", seen)
            self.assertNotIn("1", seen)                               # retried next run
            self.assertTrue(jp.LAST_RUN_FILE.exists())


if __name__ == "__main__":
    unittest.main()
