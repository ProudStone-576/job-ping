"""Offline tests for ats_ping: fake board data, no network.  Run: python -m unittest discover tests"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ats_ping as a  # noqa: E402

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def job(i, title, loc, hours_ago, company="Acme"):
    return {"id": str(i), "company": company, "title": title, "location": loc,
            "url": f"https://x/{i}", "posted": NOW - timedelta(hours=hours_ago)}


FAKE = [
    job(1, "IT Support Technician", "Toronto, ON", 0.5),                 # match
    job(2, "Help Desk Analyst", "Remote - Canada", 0.2),                 # match
    job(3, "IT Support Specialist", "San Francisco, CA", 0.1),           # California, not Canada
    job(4, "Senior IT Support Engineer", "Toronto, ON", 0.1),            # senior
    job(5, "Desktop Support Technician", "Vancouver, BC", 30),           # too old
    job(6, "IT Support Specialist", "Amsterdam, NL", 0.1),               # Netherlands
    job(7, "Sales Development Rep", "Toronto, ON", 0.1),                 # wrong title
    job(8, "Systems Administrator", "Richmond, VA", 0.1),                # US Richmond
    job(9, "Technicien soutien TI", "Montréal, QC", 1),                  # French match
    job(10, "IT Support Technician", "Victoria, BC", 2),                 # match (qualified)
    job(11, "IT Support Technician", "Victoria, Australia", 2),          # not Canada
    job(12, "Users Support Lead", "Toronto", 1),                         # lead
]


class Matching(unittest.TestCase):
    def test_title_and_location_and_time(self):
        cutoff = NOW - timedelta(hours=24)
        ids = {j["id"] for j in FAKE if a.is_match(j, cutoff)}
        self.assertEqual(ids, {"1", "2", "9", "10"})

    def test_ca_is_not_canada(self):
        self.assertFalse(a.is_canada("Austin, TX / San Jose, CA"))
        self.assertTrue(a.is_canada("Calgary, AB"))
        self.assertTrue(a.is_canada("Remote (US or Canada)"))

    def test_exclude_uses_word_boundaries(self):
        self.assertTrue(a.title_ok("IT Support Analyst"))
        self.assertTrue(a.title_ok("Staffing Systems Administrator"))   # 'staffing' != 'staff'
        self.assertFalse(a.title_ok("Sr. IT Support"))

    def test_customer_support_is_not_it_support(self):
        for bad in ("Support Specialist, Premium", "Product Support Analyst", "Customer Support Specialist, Clerky",
                    "Cloud Support Engineer - Japanese Speaking"):
            self.assertFalse(a.title_ok(bad), bad)
        for good in ("IT Support Specialist", "Technical Support Analyst", "Desktop Support Technician",
                     "Network Administrator", "NOC Analyst", "Technology Support Specialist I"):
            self.assertTrue(a.title_ok(good), good)

    def test_titles_from_live_audit(self):
        # Real Canadian titles seen on the watched boards, Dec 10 2026
        it_jobs = ["Administrateur réseaux", "Administrateur(trice) réseau", "Administrateur·trice réseau",
                   "Administrateur·trice du stockage", "Administrateur.trice JIRA (Rainbow Six)",
                   "Storage Administrator", "Jira Administrator (Rainbow Six)", "SOC Analyst, Junior",
                   "Intermediate Network Consultant", "NOC Analyst", "Cloud Technician", "Technicien(ne) Cloud",
                   "Level 2 IT Support Technician", "Infra-Cloud Support Technician", "Technician, IT assistance",
                   "System Administrator, IT Experience", "Service Desk Consultant - Spanish Bilingual Overnight"]
        not_it = ["Backend Engineer, Developer & End-user Experience Platform",
                  "Spécialiste du soutien technique à la clientèle – Niveau 2",
                  "Ai Solution Engineer - (Technology Support)", "Technician, Product administration",
                  "Cloud Support Engineer - Japanese Speaking", "Support Specialist, Premium",
                  "Senior Infra-Cloud Support Technician", "Deskside Team Lead", "Deal Desk Analyst",
                  "Technical Writer", "Revenue Operations Analyst"]
        for t in it_jobs:
            self.assertTrue(a.title_ok(t), t)
        for t in not_it:
            self.assertFalse(a.title_ok(t), t)

    def test_age_text(self):
        self.assertEqual(a.age_text(NOW - timedelta(minutes=23), NOW), "posted 23 min ago")
        self.assertEqual(a.age_text(NOW - timedelta(hours=5), NOW), "posted 5h ago")

    def test_parse_time(self):
        self.assertEqual(a.parse_time(1765368000000), datetime(2025, 12, 10, 12, 0, tzinfo=timezone.utc))
        self.assertEqual(a.parse_time("2026-12-10T07:00:00-05:00").utcoffset(), timedelta(-1 / 24 * 5))
        self.assertIsNone(a.parse_time("garbage"))
        self.assertEqual(a.parse_time("2026-12-10T07:00:00").tzinfo, timezone.utc)


class Readers(unittest.TestCase):
    def setUp(self):
        self._f = a.fetch_json

    def tearDown(self):
        a.fetch_json = self._f

    def test_greenhouse_lever_ashby_shapes(self):
        gh = {"jobs": [{"id": 1, "title": "IT Support", "location": {"name": "Toronto, ON"},
                        "absolute_url": "u", "first_published": "2026-12-10T10:00:00-05:00"}]}
        lv = [{"id": "l1", "text": "IT Support", "hostedUrl": "u", "createdAt": 1765368000000,
               "categories": {"allLocations": ["Ottawa"]}}]
        ab = {"jobs": [{"id": "a1", "title": "IT Support", "jobUrl": "u", "location": "Remote",
                        "publishedAt": "2026-12-10T10:00:00Z",
                        "address": {"postalAddress": {"addressCountry": "Canada"}}}]}
        sr = {"totalFound": 1, "content": [{"id": "s1", "name": "IT Support", "releasedDate": "2026-12-10T10:00:00Z",
                                            "location": {"city": "Montreal", "region": "QC", "country": "ca"}}]}
        a.fetch_json = lambda url: (gh if "greenhouse" in url else lv if "lever" in url
                                    else sr if "smartrecruiters" in url else ab)
        for reader in a.READERS.values():
            (j,) = reader("tok")
            self.assertTrue(a.is_canada(j["location"]), j)
            self.assertIsNotNone(j["posted"])


class FullRun(unittest.TestCase):
    def run_once(self, tmp, dry=False, readers=None, sent=None):
        readers = readers or {"greenhouse": lambda t: FAKE if t == "good" else (_ for _ in ()).throw(OSError("404"))}
        return a.run(24, dry, companies={"greenhouse": ["good", "dead"], "lever": [], "ashby": []},
                     readers=readers, now=NOW, seen_path=tmp / "seen.json",
                     send=(sent.append if sent is not None else None))

    def test_dead_token_skipped_and_no_duplicate_alerts(self):
        with tempfile.TemporaryDirectory() as d:
            tmp, sent = Path(d), []
            r = self.run_once(tmp, sent=sent)
            self.assertEqual((r["sent"], r["failed_boards"]), (4, 1))
            self.assertEqual(sent[0]["title"], "Help Desk Analyst")       # newest first
            self.run_once(tmp, sent=sent)                                 # next hour: nothing new
            self.assertEqual(len(sent), 4)
            self.assertEqual(len(json.loads((tmp / "seen.json").read_text())), 4)

    def test_dry_run_sends_and_saves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            sent = []
            r = self.run_once(Path(d), dry=True, sent=sent)
            self.assertEqual((len(r["matches"]), sent), (4, []))
            self.assertFalse((Path(d) / "seen.json").exists())

    def test_failed_alert_is_retried_next_run(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            def boom(_): raise OSError("ntfy down")
            r = a.run(24, False, companies={"greenhouse": ["good"]}, readers={"greenhouse": lambda t: FAKE},
                      now=NOW, seen_path=tmp / "s.json", send=boom)
            self.assertEqual((r["sent"], r["errors"]), (0, 4))
            sent = []
            r = a.run(24, False, companies={"greenhouse": ["good"]}, readers={"greenhouse": lambda t: FAKE},
                      now=NOW, seen_path=tmp / "s.json", send=sent.append)
            self.assertEqual(r["sent"], 4)


class Config(unittest.TestCase):
    def test_companies_yaml_loads(self):
        c = a.load_companies()
        self.assertIn("workleap", c["greenhouse"])
        self.assertEqual(set(c), set(a.READERS))
        self.assertTrue(all(isinstance(t, str) for toks in c.values() for t in toks))


if __name__ == "__main__":
    unittest.main()
