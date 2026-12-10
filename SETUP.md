# Make Job Ping run every hour (5-minute setup)

GitHub's built-in scheduler skips most runs: from Dec 2 to Dec 9, 2026 it ran Job Ping
17 times instead of ~190. A free outside timer fixes that by starting the workflow itself.

## 1. Create a GitHub token that can only start this workflow
1. GitHub → your photo → **Settings → Developer settings → Personal access tokens →
   Fine-grained tokens → Generate new token**.
2. Name: `job-ping timer`. Expiration: the longest offered (put a reminder in your calendar).
3. Repository access: **Only select repositories → job-ping**.
4. Permissions → Repository permissions → **Actions: Read and write**. Leave everything else as is.
5. Generate, and copy the token (starts with `github_pat_`). Don't paste it anywhere else.

## 2. Create the timer on cron-job.org (free)
1. Sign up at https://cron-job.org and click **Create cronjob**.
2. URL:
   `https://api.github.com/repos/proudstone-576/job-ping/actions/workflows/job-ping.yml/dispatches`
3. Schedule: **Every hour** (e.g. at minute 5).
4. Open **Advanced**:
   - Request method: **POST**
   - Headers:
     - `Authorization`: `Bearer <your token>`
     - `Accept`: `application/vnd.github+json`
     - `Content-Type`: `application/json`
   - Request body: `{"ref":"main"}`
5. Save, then press **Test run**. GitHub answers **204** when it works, and a new run appears
   under the repo's **Actions** tab within seconds.

## Cost
The repo is private, so GitHub gives 2,000 free Actions minutes a month and bills each run as at
least one minute. Hourly ≈ 720 minutes a month, plus GitHub's own hourly backup runs.
Every 30 minutes would also fit (~1,500); every 15 would not.

## What runs each time
- **Company career boards** (`companies.yaml`): every run, so within about an hour of posting.
- **Adzuna**: three times a day, on the first run after 7:00, 12:00 and 17:00 Toronto time
  (`ADZUNA_TIMES` in the workflow). Each search pages back until it reaches jobs it already saw,
  so nothing posted in between is lost; it just arrives later. Add times to search more often.
