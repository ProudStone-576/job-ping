#!/usr/bin/env python3
"""ats_ping.py - Job Ping source #2: company career boards (Greenhouse, Lever, Ashby, SmartRecruiters).

Reads the public job list of every company in companies.yaml, keeps IT-support
style jobs located in Canada that were posted within the last N hours, skips
jobs already alerted (seen_ats.json) and pushes the rest to ntfy.
No API keys needed.

    python ats_ping.py --dry-run          # print matches, send nothing, save nothing
    python ats_ping.py                    # normal hourly run
    python ats_ping.py --hours 1.1        # strict recency window instead of 24h

Environment: NTFY_TOPIC (required unless --dry-run), NTFY_SERVER (default https://ntfy.sh)
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMPANIES_FILE = HERE / "companies.yaml"
SEEN_FILE = HERE / "seen_ats.json"
MAX_SEEN = 5000
UA = {"User-Agent": "job-ping-ats/1.0"}

# --------------------------------------------------------------------------
# What counts as a match
# --------------------------------------------------------------------------
TITLE_INCLUDE = re.compile(
    r"\bit\b|\bti\b|help ?desk|service ?desk|desktop|deskside|technical support|technology support|"
    r"support technician|technician|"
    r"\bsys ?admins?\b|system(s)? admin|"
    r"\b(network|storage|server|backup|windows|linux|jira|identity|endpoint|m365|o365) "
    r"(admin\w*|technician|analyst|specialist|consultant|operator)\b|"
    r"\bnoc\b|\bsoc analyst|end[- ]user (support|computing|services|technician|specialist|analyst)|"
    r"workplace (tech|experience)|\bmdm\b|intune|m365|microsoft 365|"
    # French: technicien(ne), soutien technique / informatique, administrateur·trice réseau / stockage / JIRA
    r"technicien|soutien technique|support informatique|"
    r"administrat\S*\s+(du |de |des )?(r[ée]seaux?|stockage|syst[èe]mes?|jira)",
    re.I,
)
TITLE_EXCLUDE = re.compile(
    r"\b(senior|sr|staff|principal|lead|manager|director|head of|architect|"
    r"vp|vice president|sales|account executive|marketing|recruit\w*)\b|"
    # customer-facing support at SaaS companies is not IT support
    r"\b(customer|product|client|merchant|member|guest|premium|safety|"
    r"billing|payments?|partner|developer)\b.*\bsupport|"
    r"\bsupport\b.*\b(customer|guest|merchant)\b|client[eè]le|cloud support engineer|"
    r"solutions? engineer|product administration",
    re.I,
)

_PROVINCES = (
    "canada|ontario|british columbia|alberta|quebec|québec|manitoba|saskatchewan|"
    "nova scotia|new brunswick|newfoundland|prince edward island|yukon|nunavut|"
    "northwest territories"
)
# City names that are (almost) only ever Canadian. Ambiguous ones (Victoria,
# Richmond, Surrey, Hamilton, London, Regina, Halifax, Waterloo) are NOT here;
# they only count with a province/"Canada" next to them.
_CITIES = (
    "toronto|vancouver|montr[eé]al|calgary|edmonton|ottawa|winnipeg|mississauga|"
    "brampton|burnaby|kitchener|saskatoon|gatineau|laval|oakville|markham|"
    "kelowna|abbotsford|quebec city"
)
# Province codes only in "City, ON" style positions. "CA" (California), "NL"
# (Netherlands), "SK" (Slovakia), "PE" (Peru) are deliberately left out.
_CODES = r"(?:^|[,/(|\-–—]\s*)(?:on|bc|ab|qc|mb|ns|nb)\b"
CANADA = re.compile(rf"\b(?:{_PROVINCES}|{_CITIES})\b|{_CODES}", re.I)


def is_canada(location):
    return bool(CANADA.search(location or ""))


def title_ok(title):
    return bool(TITLE_INCLUDE.search(title)) and not TITLE_EXCLUDE.search(title)


# --------------------------------------------------------------------------
# Board readers: each returns a list of plain dicts
# --------------------------------------------------------------------------
def fetch_json(url, retries=3):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                raise  # 404 = wrong token; retrying will not help
            last = e
        except Exception as e:  # network blip, bad JSON
            last = e
        time.sleep(1.5 * (attempt + 1))
    raise last


def parse_time(value):
    """ISO string or epoch milliseconds -> aware UTC datetime (None if unusable)."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return None


def read_greenhouse(token):
    data = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs")
    return [{
        "id": str(j.get("id")),
        "company": j.get("company_name") or token,
        "title": j.get("title") or "",
        "location": (j.get("location") or {}).get("name") or "",
        "url": j.get("absolute_url") or "",
        "posted": parse_time(j.get("first_published") or j.get("updated_at")),
    } for j in data.get("jobs", [])]


def read_lever(token):
    data = fetch_json(f"https://api.lever.co/v0/postings/{token}?mode=json")
    out = []
    for j in data:
        cats = j.get("categories") or {}
        locs = list(cats.get("allLocations") or [cats.get("location")])
        if j.get("country") == "CA":      # Lever's country is an ISO code, so CA = Canada here
            locs.append("Canada")
        out.append({
            "id": str(j.get("id")),
            "company": token,
            "title": j.get("text") or "",
            "location": " / ".join(l for l in locs if l),
            "url": j.get("hostedUrl") or "",
            "posted": parse_time(j.get("createdAt")),
        })
    return out


def read_ashby(token):
    data = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{token}")
    out = []
    for j in data.get("jobs", []):
        locs = [j.get("location")] + [
            s.get("location") if isinstance(s, dict) else s
            for s in (j.get("secondaryLocations") or [])
        ]
        country = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        locs.append(country)
        out.append({
            "id": str(j.get("id") or j.get("jobUrl")),
            "company": token,
            "title": j.get("title") or "",
            "location": " / ".join(l for l in locs if l),
            "url": j.get("jobUrl") or "",
            "posted": parse_time(j.get("publishedAt")),
        })
    return out


def read_smartrecruiters(token):
    out, offset = [], 0
    while True:  # Canadian postings only, 100 per page
        data = fetch_json(f"https://api.smartrecruiters.com/v1/companies/{token}/postings"
                          f"?country=ca&limit=100&offset={offset}")
        for j in data.get("content", []):
            loc = j.get("location") or {}
            place = loc.get("fullLocation") or ", ".join(
                x for x in (loc.get("city"), loc.get("region"), "Canada") if x)
            if loc.get("remote"):
                place += " (Remote)"
            out.append({
                "id": str(j.get("id")),
                "company": (j.get("company") or {}).get("name") or token,
                "title": j.get("name") or "",
                "location": place,
                "url": f"https://jobs.smartrecruiters.com/{token}/{j.get('id')}",
                "posted": parse_time(j.get("releasedDate")),
            })
        offset += 100
        if offset >= data.get("totalFound", 0) or not data.get("content"):
            return out


READERS = {"greenhouse": read_greenhouse, "lever": read_lever, "ashby": read_ashby,
           "smartrecruiters": read_smartrecruiters}


# --------------------------------------------------------------------------
# Config, memory, alerts
# --------------------------------------------------------------------------
def load_companies(path=COMPANIES_FILE):
    import yaml
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    unknown = set(data) - set(READERS)
    if unknown:
        print(f"! companies file: ignoring unknown board type(s) {sorted(unknown)}", file=sys.stderr)
    return {b: [str(t).strip() for t in (data.get(b) or []) if str(t).strip()] for b in READERS}


def load_seen(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return []


def age_text(posted, now=None):
    minutes = max(0, ((now or datetime.now(timezone.utc)) - posted).total_seconds() // 60)
    if minutes < 60:
        return f"posted {minutes:.0f} min ago"
    if minutes < 48 * 60:
        return f"posted {minutes // 60:.0f}h ago"
    return f"posted {minutes // 1440:.0f} days ago"


def notify(job, topic, server="https://ntfy.sh"):
    """Publish via ntfy's JSON API (handles accents; tap opens the apply URL)."""
    payload = {
        "topic": topic,
        "title": job["title"][:200],
        "message": f"{job['company']} · {job['location']}\n{age_text(job['posted'])} · company career site",
        "click": job["url"],
        "tags": ["office"],
        "priority": 4,
    }
    req = urllib.request.Request(
        server.rstrip("/") + "/", data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **UA}, method="POST")
    urllib.request.urlopen(req, timeout=20).read()


def job_key(board, token, job):
    return f"{board}:{token}:{job['id']}"


def is_match(job, cutoff):
    return (title_ok(job["title"]) and is_canada(job["location"])
            and job["posted"] is not None and job["posted"] >= cutoff)


def run(hours=24, dry_run=False, companies=None, readers=READERS, now=None,
        seen_path=SEEN_FILE, send=None):
    companies = load_companies() if companies is None else companies
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=hours)
    seen = load_seen(seen_path)
    seen_set = set(seen)

    work = [(b, t) for b, toks in companies.items() for t in toks]

    def fetch(item):
        board, token = item
        try:
            return board, token, readers[board](token), None
        except Exception as e:  # wrong token, board down, etc.
            return board, token, [], e

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(fetch, work))

    matches, failed, total = [], 0, 0
    for board, token, jobs, err in results:
        if err:
            failed += 1
            print(f"! skipped {board}/{token}: {err}", file=sys.stderr)
            continue
        total += len(jobs)
        for j in jobs:
            if is_match(j, cutoff):
                matches.append((job_key(board, token, j), j))
    matches.sort(key=lambda m: m[1]["posted"], reverse=True)

    topic = os.environ.get("NTFY_TOPIC")
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
    if send is None:
        if not dry_run and not topic and any(k not in seen_set for k, _ in matches):
            raise SystemExit("NTFY_TOPIC is not set")
        send = lambda job: notify(job, topic, server)

    sent = errors = 0
    for key, j in matches:
        already = key in seen_set
        flag = "seen" if already else "NEW "
        print(f"[{flag}] {j['posted']:%Y-%m-%d %H:%M}Z | {j['title']} | {j['company']} | {j['location']}\n        {j['url']}")
        if dry_run or already:
            continue
        try:
            send(j)
        except Exception as e:  # leave unseen so the next run retries it
            errors += 1
            print(f"! ntfy failed for {j['title']}: {e}", file=sys.stderr)
            continue
        seen.append(key)
        seen_set.add(key)
        sent += 1

    if not dry_run:
        Path(seen_path).write_text(json.dumps(seen[-MAX_SEEN:]))
    print(f"\nChecked {len(work) - failed}/{len(work)} boards ({total} open jobs); "
          f"{len(matches)} match in the last {hours:g}h; "
          + ("dry run, nothing sent." if dry_run else f"{sent} sent, {errors} failed."))
    return {"matches": [j for _, j in matches], "sent": sent, "errors": errors, "failed_boards": failed}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hours", type=float, default=24, help="only jobs posted within this window (default 24)")
    ap.add_argument("--dry-run", action="store_true", help="print matches; no alerts, memory untouched")
    ap.add_argument("--companies", default=str(COMPANIES_FILE), help="company list (default companies.yaml)")
    ap.add_argument("--seen", default=str(SEEN_FILE), help="memory file (default seen_ats.json)")
    a = ap.parse_args(argv)
    res = run(a.hours, a.dry_run, companies=load_companies(a.companies), seen_path=a.seen)
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
