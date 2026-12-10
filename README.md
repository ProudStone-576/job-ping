# job-ping

Phone alerts (ntfy) for new IT-support jobs in Canada. Runs hourly on GitHub Actions.

## Sources
1. **Adzuna** (`job_ping.py`), memory in `seen.json`.
2. **Company career boards** (`ats_ping.py`): Greenhouse, Lever and Ashby, memory in `seen_ats.json`.
   Add companies in `companies.yaml` (no code edits). Keeps IT-support titles, Canadian locations,
   posted in the last 24h, and never alerts the same job twice.

```
pip install pyyaml
python ats_ping.py --dry-run         # print matches, send nothing, save nothing
python ats_ping.py --hours 1.1       # tighter recency window
python -m unittest discover tests    # offline tests, no network
```
Needs the `NTFY_TOPIC` secret (same one Adzuna alerts use).
