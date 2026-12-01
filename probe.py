"""TEMPORARY: compare Adzuna search queries. Prints only; sends nothing, saves nothing."""
import json
import urllib.parse
import urllib.request
from collections import Counter

from job_ping import APP_ID, APP_KEY, TITLE_MUST_MATCH, TITLE_SKIP, from_job_bank, re


def call(extra, page=1):
    params = {"app_id": APP_ID, "app_key": APP_KEY, "results_per_page": 50,
              "sort_by": "date", "max_days_old": 1, "content-type": "application/json", **extra}
    url = f"https://api.adzuna.com/v1/api/jobs/ca/search/{page}?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.load(r)
    except Exception as e:  # never print the URL (it holds the key)
        return {"error": f"{type(e).__name__}: {getattr(e, 'code', '')} {getattr(e, 'reason', '')}"}


def ok(j):
    t = re.sub(r"<[^>]+>", "", j.get("title", ""))
    return bool(TITLE_MUST_MATCH.search(t)) and not TITLE_SKIP.search(t) and not from_job_bank(j)


def clean(j):
    return re.sub(r"<[^>]+>", "", j.get("title", ""))


IT = {"category": "it-jobs"}
BROAD = {"what_or": "support helpdesk desktop servicedesk technician"}
queries = {
    "base_p1": (dict(BROAD, **IT), 1),
    "base_p2": (dict(BROAD, **IT), 2),
    "base_p3": (dict(BROAD, **IT), 3),
    "t_support_it": ({"title_only": "support", **IT}, 1),
    "t_support_all": ({"title_only": "support"}, 1),
    "t_technician_all": ({"title_only": "technician"}, 1),
    "t_support_technician_all": ({"title_only": "support technician"}, 1),
    "t_helpdesk_all": ({"title_only": "helpdesk"}, 1),
    "t_help_desk_all": ({"title_only": "help desk"}, 1),
    "or_titleonly_mix": ({"what_or": "helpdesk servicedesk", "title_only": "support"}, 1),
}
res = {}
for name, (extra, page) in queries.items():
    d = call(extra, page)
    res[name] = d
    if "error" in d:
        print(f"\n## {name}: {d['error']}")
        continue
    jobs = d.get("results", [])
    m = [j for j in jobs if ok(j)]
    oldest = min((j.get("created", "") for j in jobs), default="")
    newest = max((j.get("created", "") for j in jobs), default="")
    print(f"\n## {name}: total count={d.get('count')} got={len(jobs)} title-matches={len(m)} span={oldest}..{newest}")
    print("  match categories:", Counter((j.get("category") or {}).get("tag") for j in m).most_common())
    for j in m:
        print("  +", clean(j), "|", (j.get("category") or {}).get("tag"), "|", j.get("created"),
              "| sal:", j.get("salary_min"), j.get("salary_max"), j.get("salary_is_predicted"))
    if not name.startswith("base"):
        for j in jobs:
            if not ok(j):
                print("  -", clean(j), "|", (j.get("category") or {}).get("tag"))

# Recall check: matches the broad query finds in its window, are they also in each narrow query?
base_jobs = [j for k in ("base_p1", "base_p2", "base_p3") for j in res[k].get("results", [])]
if base_jobs:
    window_start = min(j.get("created", "") for j in base_jobs)
    base_m = {str(j["id"]): clean(j) for j in base_jobs if ok(j)}
    print(f"\n## recall in window since {window_start}: broad query matches = {len(base_m)}")
    for name in queries:
        if name.startswith("base") or "error" in res[name]:
            continue
        jobs = res[name].get("results", [])
        if not jobs:
            continue
        cover_from = max(window_start, min(j.get("created", "") for j in jobs))
        want = {i for i, j in ((str(j["id"]), j) for j in base_jobs) if i in base_m and j.get("created", "") >= cover_from}
        have = {str(j["id"]) for j in jobs}
        extra_m = [clean(j) for j in jobs if ok(j) and j.get("created", "") >= window_start and str(j["id"]) not in base_m]
        print(f"  {name}: covers since {cover_from}; has {len(want & have)}/{len(want)} broad matches; "
              f"missing={[base_m[i] for i in want - have]}; extra matches broad missed={extra_m}")
