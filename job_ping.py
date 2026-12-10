"""Job Ping: push a phone notification for every new IT support job in Canada.

Source: Adzuna job search API (aggregates many Canadian job boards and company sites).
Alerts: ntfy (free push-notification app).
Runs hourly on GitHub Actions; remembers jobs it has already seen in seen.json.
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

APP_ID = os.environ["ADZUNA_APP_ID"]
APP_KEY = os.environ["ADZUNA_APP_KEY"]
NTFY_TOPIC = os.environ["NTFY_TOPIC"]          # e.g. my-it-jobs-4821 (keep it hard to guess)
SHOW_LATEST = int(os.environ.get("SHOW_LATEST") or 0)  # manual run: send the N newest matches now
DRY_RUN = os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes")  # print only: no alerts, no memory saved

WHERE = ""                                     # "" = all of Canada; or e.g. "British Columbia"
RESULTS_PER_PAGE = 50

# Each run makes these Adzuna searches (newest first). A search keeps fetching more pages
# until it reaches jobs already seen in an earlier run, so a burst of new postings is not missed.
SEARCHES = [
    # (name, Adzuna parameters, max pages per run)
    # Broad on purpose (any of these words anywhere in an IT-category posting); the title filter narrows it.
    ("IT category", {"what_or": "support helpdesk desktop servicedesk technician", "category": "it-jobs"}, 8),
    # IT support jobs that Adzuna files under other categories (finance, customer service, ...).
    ("'support' in title", {"title_only": "support"}, 6),
]

# Set to True to also get French-titled jobs (mostly Quebec; they usually require working in French).
INCLUDE_FRENCH = False

# A title must contain one of these to be sent...
_IT = r"(?:it|i\.t\.|information technology)"
TITLE_MUST_MATCH = re.compile(
    rf"\b{_IT} (?:support|technician|tech|specialist|analyst|coordinator|administrator|assistant"
    r"|associate|generalist|helpdesk|help desk|service desk)\b"
    r"|\bhelp ?desk\b|\bservice ?desk\b|\bdeskside\b"
    r"|\b(?:desktop|workstation|computer|end[- ]?user|user|technical|tech|technology|pc|onsite|on-site"
    r"|remote|field|network|noc) (?:support|technician|tech|specialist|analyst)\b"
    r"|\bsupport (?:technician|analyst|specialist)\b"
    r"|\b(?:tier|level) ?(?:1|2|i|ii|one|two)\b|\bl[12]\b"                 # Tier 1, Level 2, L1
    r"|\bfield (?:service )?technician\b"
    r"|\b(?:junior|jr\.?) (?:system|systems|network) administrator\b"
    r"|\bnoc (?:technician|analyst|operator)\b"
    + (
        r"|\btechnicien(?:ne|\(ne\))?s? (?:en |de )?(?:informatique|soutien|support)\b"
        r"|\b(?:soutien|support|assistance) (?:technique|informatique|aux utilisateurs|à distance)\b"
        r"|\bagent(?:e)? (?:de |du )?(?:soutien|support|centre de services)\b|\bcentre de services\b"
        if INCLUDE_FRENCH else ""
    ),
    re.I,
)
# ...and none of these (too senior, or "support" jobs that aren't IT).
TITLE_SKIP = re.compile(
    r"\b(?:senior|sr\.?|lead|manager|director|principal|architect|supervisor|head|vp|chief"
    r"|(?:tier|level) ?(?:3|iii|three)|l3|iii|iv"
    r"|developer|full[- ]?stack|customer|personal support|support worker|pharmacy|facilit(?:y|ies)|dental)\b",
    re.I,
)

# Skip jobs that came from Job Bank (you check those in the Job Bank app).
JOB_BANK = re.compile(r"job ?bank|jobbank\.gc\.ca|guichet[- ]emplois", re.I)


def clean_title(job):
    return re.sub(r"<[^>]+>", "", job.get("title", ""))


def from_job_bank(job):
    text = " ".join(str(job.get(k, "")) for k in ("redirect_url", "description", "title"))
    return bool(JOB_BANK.search(text))


def is_match(job):
    title = clean_title(job)
    return bool(TITLE_MUST_MATCH.search(title)) and not TITLE_SKIP.search(title) and not from_job_bank(job)


SEEN_FILE = Path(__file__).with_name("seen.json")
MAX_SEEN = 5000

# The workflow runs every hour for the company boards. Adzuna is searched less often:
#   ADZUNA_TIMES="08:00,16:00"  -> once after each of these local times (ADZUNA_TZ, default Toronto);
#                                  if that hour's run is skipped, the next run catches up.
#   ADZUNA_MIN_GAP_MINUTES="50" -> or: at most once per this many minutes.
# Neither set = every run.
LAST_RUN_FILE = Path(__file__).with_name("adzuna_last_run.txt")
MIN_GAP_MINUTES = float(os.environ.get("ADZUNA_MIN_GAP_MINUTES") or 0)
TIMES = [t.strip() for t in (os.environ.get("ADZUNA_TIMES") or "").split(",") if t.strip()]
TZ_NAME = os.environ.get("ADZUNA_TZ") or "America/Toronto"


def last_slot(now):
    """The most recent ADZUNA_TIMES moment at or before now (UTC), or None."""
    from zoneinfo import ZoneInfo
    local = now.astimezone(ZoneInfo(TZ_NAME))
    slots = []
    for days_back in (0, 1):
        day = (local - timedelta(days=days_back)).date()
        for t in TIMES:
            h, m = (int(x) for x in t.split(":"))
            slot = datetime(day.year, day.month, day.day, h, m, tzinfo=ZoneInfo(TZ_NAME))
            if slot <= local:
                slots.append(slot)
    return max(slots).astimezone(timezone.utc) if slots else None


def too_soon(now=None):
    """True if Adzuna should not be searched on this run."""
    now = now or datetime.now(timezone.utc)
    if not LAST_RUN_FILE.exists():
        return False
    try:
        last = datetime.fromisoformat(LAST_RUN_FILE.read_text().strip())
    except ValueError:
        return False
    if TIMES:
        return last >= last_slot(now)          # already searched since the latest scheduled time
    return bool(MIN_GAP_MINUTES) and (now - last).total_seconds() < MIN_GAP_MINUTES * 60


def search(params, page):
    params = {
        "app_id": APP_ID,
        "app_key": APP_KEY,
        "results_per_page": RESULTS_PER_PAGE,
        "sort_by": "date",
        "max_days_old": 1,
        "content-type": "application/json",
        **params,
    }
    if WHERE:
        params["where"] = WHERE
    url = f"https://api.adzuna.com/v1/api/jobs/ca/search/{page}?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r).get("results", [])


def fetch_jobs(seen_ids=frozenset()):
    """All jobs from every search, newest first, without duplicates.

    With no memory (first run, show_latest) only the first page of each search is fetched.
    """
    jobs, got_ids, failures = [], set(), 0
    for name, params, max_pages in SEARCHES:
        for page in range(1, max_pages + 1):
            try:
                results = search(params, page)
            except Exception as e:  # don't print the URL: it contains the API key
                print(f"[{name}] page {page} failed: {type(e).__name__}: {getattr(e, 'code', '')} {getattr(e, 'reason', e)}")
                failures += 1
                break
            new = [j for j in results if str(j.get("id")) not in seen_ids]
            print(f"[{name}] page {page}: {len(results)} jobs, {len(new)} not seen before")
            for job in results:
                jid = str(job.get("id"))
                if jid not in got_ids:
                    got_ids.add(jid)
                    jobs.append(job)
            if not seen_ids or len(results) < RESULTS_PER_PAGE or len(new) < len(results):
                break  # no memory yet, no more results, or caught up with an earlier run
    if failures and not jobs:
        raise RuntimeError("Every Adzuna search failed (see above)")
    jobs.sort(key=lambda j: j.get("created", ""), reverse=True)
    return jobs


# Clearly entry-level titles get a high-priority alert (louder, shown first) and a star.
ENTRY_LEVEL = re.compile(
    r"\b(?:junior|jr\.?|entry[- ]level|new grad|graduate|(?:tier|level) ?(?:1|i|one)|l1|co-?op|intern(?:ship)?)\b",
    re.I,
)


def salary_text(job):
    lo, hi = job.get("salary_min"), job.get("salary_max")
    if not lo and not hi:
        return ""
    fmt = lambda v: f"${v / 1000:.0f}k" if v >= 1000 else f"${v:g}/h"
    lo, hi = lo or hi, hi or lo
    text = fmt(lo) if fmt(lo) == fmt(hi) else f"{fmt(lo)}–{fmt(hi)}"
    return ("est. " if str(job.get("salary_is_predicted")) == "1" else "") + text


def age_text(job):
    try:
        created = datetime.fromisoformat(job["created"].replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return ""
    minutes = max(0, (datetime.now(timezone.utc) - created).total_seconds() // 60)
    if minutes < 60:
        return f"posted {minutes:.0f}m ago"
    if minutes < 48 * 60:
        return f"posted {minutes // 60:.0f}h ago"
    return f"posted {minutes // 1440:.0f}d ago"


def notify(job):
    title = clean_title(job) or "New job"
    company = (job.get("company") or {}).get("display_name", "Unknown company")
    place = (job.get("location") or {}).get("display_name", "Canada")
    terms = {"full_time": "Full-time", "part_time": "Part-time", "permanent": "Permanent", "contract": "Contract"}
    details = [salary_text(job), terms.get(job.get("contract_time")), terms.get(job.get("contract_type")), age_text(job)]
    body = f"{company} · {place}\n" + " · ".join(d for d in details if d)
    entry = bool(ENTRY_LEVEL.search(title))
    if DRY_RUN:
        print(f"  would send{' (HIGH)' if entry else ''}: {title} | {body.replace(chr(10), ' | ')}")
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=body.strip().encode("utf-8"),
        headers={
            "Title": f"New: {title}"[:200].encode("utf-8"),
            "Click": job.get("redirect_url", ""),
            "Tags": "computer,star" if entry else "computer",
            "Priority": "high" if entry else "default",
        },
        method="POST",
    )
    urllib.request.urlopen(req, timeout=30).read()


def show_latest(n):
    matches = [job for job in fetch_jobs() if is_match(job)][:n]
    for job in reversed(matches):  # oldest first, so the newest ends up on top of the phone's list
        notify(job)
    print(f"Sent the {len(matches)} newest matching jobs")


def main():
    if SHOW_LATEST:
        return show_latest(SHOW_LATEST)
    if too_soon() and not DRY_RUN:
        when = f"at {', '.join(TIMES)} ({TZ_NAME})" if TIMES else f"every {MIN_GAP_MINUTES:g} min"
        print(f"Adzuna is searched {when}; not due on this run, skipping")
        return
    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else []
    seen_set = set(seen)
    first_run = not seen
    jobs = fetch_jobs(seen_set)
    new_jobs = [j for j in jobs if str(j.get("id")) not in seen_set]
    matches = [j for j in new_jobs if is_match(j)]
    print(f"{len(jobs)} jobs fetched, {len(new_jobs)} new, {len(matches)} new matches")
    if not first_run:  # first run only fills memory, so you are not flooded
        failed = set()
        for job in reversed(matches):  # oldest first, so the newest ends up on top of the phone's list
            try:
                notify(job)
            except Exception as e:  # keep going; this job stays unseen so the next run retries it
                print(f"ntfy failed for {clean_title(job)}: {e}")
                failed.add(str(job.get("id")))
        new_jobs = [j for j in new_jobs if str(j.get("id")) not in failed]
    seen.extend(str(j.get("id")) for j in reversed(new_jobs))
    if DRY_RUN:
        print("Dry run: nothing sent, memory not saved")
        return
    SEEN_FILE.write_text(json.dumps(seen[-MAX_SEEN:]))
    LAST_RUN_FILE.write_text(datetime.now(timezone.utc).isoformat(timespec="seconds"))
    print(f"Sent {len(matches) if not first_run else 0} notifications"
          + (" (first run: memory filled, nothing sent)" if first_run else ""))


if __name__ == "__main__":
    sys.exit(main())
