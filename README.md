# job-ping

Phone alerts (ntfy) for new IT-support jobs in Canada, checked every hour.

**First-time setup for reliable timing: see [SETUP.md](SETUP.md)** (GitHub's own scheduler skips most runs).

## Sources
1. **Company career boards** (`ats_ping.py`): Greenhouse, Lever, Ashby and SmartRecruiters.
   Checked every run. Companies live in `companies.yaml` (no code edits). Keeps IT-support titles,
   Canadian locations, posted in the last 24h; memory in `seen_ats.json`.
2. **Adzuna** (`job_ping.py`): aggregates many Canadian job sites. Searched three times a day, 7:00, 12:00 and 17:00
   Toronto time (`ADZUNA_TIMES` in the workflow); memory in `seen.json`.

```
pip install pyyaml
python ats_ping.py --dry-run         # print matches, send nothing, save nothing
python ats_ping.py --hours 1.1       # tighter recency window
python -m unittest discover tests    # offline tests, no network
```
Workday career sites (banks, hospitals, universities) are not included: they block automated
requests with a CAPTCHA.
