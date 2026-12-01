"""Job Ping: push a phone notification for every new IT support job in Canada.

Source: Adzuna job search API (aggregates many Canadian job boards and company sites).
Alerts: ntfy (free push-notification app).
Runs hourly on GitHub Actions; remembers jobs it has already sent in seen.json.
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

APP_ID = os.environ["ADZUNA_APP_ID"]
APP_KEY = os.environ["ADZUNA_APP_KEY"]
NTFY_TOPIC = os.environ["NTFY_TOPIC"]          # e.g. taran-it-jobs-7391 (keep it hard to guess)
SHOW_LATEST = int(os.environ.get("SHOW_LATEST") or 0)  # manual run: send the N newest matches now

# Any of these words in the search (broad on purpose; the title filter below narrows it).
SEARCH_WORDS = "support helpdesk desktop servicedesk technician"
WHERE = ""                                     # "" = all of Canada; or e.g. "British Columbia"

# A title must contain one of these to be sent...
TITLE_MUST_MATCH = re.compile(
    r"\b(it support|help ?desk|desktop support|service ?desk|technical support|"
    r"user support|it technician|support technician|support analyst|it analyst|field technician|"
    r"computer technician|network technician|it specialist|it coordinator|tier ?[12])\b",
    re.I,
)
# ...and none of these.
TITLE_SKIP = re.compile(r"\b(senior|sr\.?|lead|manager|director|principal|architect|tier ?3)\b", re.I)

# Skip jobs that came from Job Bank (you check those in the Job Bank app).
JOB_BANK = re.compile(r"job ?bank|jobbank\.gc\.ca|guichet[- ]emplois", re.I)


def from_job_bank(job):
    text = " ".join(str(job.get(k, "")) for k in ("redirect_url", "description", "title"))
    return bool(JOB_BANK.search(text))


SEEN_FILE = Path(__file__).with_name("seen.json")
MAX_SEEN = 3000


def fetch_jobs():
    """One API call per run: the 50 newest matching jobs posted in the last day."""
    params = {
        "app_id": APP_ID,
        "app_key": APP_KEY,
        "results_per_page": 50,
        "what_or": SEARCH_WORDS,
        "category": "it-jobs",            # only Adzuna's IT category, so non-IT "support" jobs don't crowd out IT ones
        "sort_by": "date",
        "max_days_old": 1,
        "content-type": "application/json",
    }
    if WHERE:
        params["where"] = WHERE
    url = "https://api.adzuna.com/v1/api/jobs/ca/search/1?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as r:
        jobs = json.load(r).get("results", [])
    print(f"Adzuna returned {len(jobs)} jobs; newest titles: {[j.get('title') for j in jobs[:8]]}")
    return jobs


def notify(job):
    title = job.get("title", "New job")
    title = re.sub(r"<[^>]+>", "", title)
    company = (job.get("company") or {}).get("display_name", "Unknown company")
    place = (job.get("location") or {}).get("display_name", "Canada")
    req = urllib.request.Request(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=f"{company} · {place}".encode("utf-8"),
        headers={
            "Title": f"New: {title}"[:200].encode("utf-8"),
            "Click": job.get("redirect_url", ""),
            "Tags": "computer",
        },
        method="POST",
    )
    urllib.request.urlopen(req, timeout=30).read()


def show_latest(n):
    sent = 0
    for job in fetch_jobs():
        title = re.sub(r"<[^>]+>", "", job.get("title", ""))
        if not TITLE_MUST_MATCH.search(title) or TITLE_SKIP.search(title) or from_job_bank(job):
            continue
        notify(job)
        sent += 1
        if sent >= n:
            break
    print(f"Sent the {sent} newest matching jobs")


def main():
    if SHOW_LATEST:
        return show_latest(SHOW_LATEST)
    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else []
    seen_set = set(seen)
    first_run = not seen
    sent = 0
    for job in fetch_jobs():
        jid = str(job.get("id"))
        title = re.sub(r"<[^>]+>", "", job.get("title", ""))
        if jid in seen_set:
            continue
        seen.append(jid)
        seen_set.add(jid)
        if not TITLE_MUST_MATCH.search(title) or TITLE_SKIP.search(title) or from_job_bank(job):
            continue
        if first_run:
            continue  # first run only fills memory, so you are not flooded
        notify(job)
        sent += 1
    SEEN_FILE.write_text(json.dumps(seen[-MAX_SEEN:]))
    print(f"Sent {sent} notifications" + (" (first run: memory filled, nothing sent)" if first_run else ""))


if __name__ == "__main__":
    sys.exit(main())
