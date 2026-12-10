# Make Job Ping run every 30 minutes (5-minute setup)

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
3. Schedule: **Every 30 minutes**.
4. Open **Advanced**:
   - Request method: **POST**
   - Headers:
     - `Authorization`: `Bearer <your token>`
     - `Accept`: `application/vnd.github+json`
     - `Content-Type`: `application/json`
   - Request body: `{"ref":"main"}`
5. Save, then press **Test run**. GitHub answers **204** when it works, and a new run appears
   under the repo's **Actions** tab within seconds.

## Why every 30 minutes (and not 10)
The repo is private, so GitHub gives 2,000 free Actions minutes a month and bills each run as at
least one minute. Every 30 minutes ≈ 1,440 minutes plus the hourly backup ≈ 1,500. Every 15
minutes would need ~2,900 and stop working partway through the month.
If you make the repo public, minutes are unlimited and you can set the timer to every 10 minutes.
**Before going public**, remove your real ntfy topic name from any comments in the code, since
anyone who knows it can read your alerts.

## What runs each time
- **Company career boards** (`companies.yaml`): every run. A new posting reaches your phone
  within about 30 minutes of the company publishing it.
- **Adzuna**: at most once every 50 minutes, to stay inside its free API limit (~2,500 calls a month).
