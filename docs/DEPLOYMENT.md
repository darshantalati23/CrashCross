# Deployment — Vercel Hobby (website) + Render Free (EDAgent API)

Two independent parts. The website is static and works on its own. The API is needed only for the EDAgent tab.
If the API is asleep or missing, the EDAgent tab shows "Connecting… (can take up to a minute if it was asleep)",
then an "unreachable / may be starting up" message with **Try again**. All research pages are unaffected.

**AI is optional.** The Render blueprint names Groq as the default provider but contains no key (`GROQ_API_KEY` is a
secret set in the dashboard), and `ALLOW_BYOK=false`. Without a key, local questions, charts, the automatic analysis and
reports all work, and nothing is sent to any AI provider.

## EDAgent Phase 5 rollout

Deploy the reviewed branch through the existing Render and Vercel projects after merging. Set Render's
`ALLOW_BYOK=false` if the live health endpoint reports `ai.byok_allowed: true`. The production service had
BYOK enabled during the Phase 5 smoke test, while `render.yaml` sets it to false. Keep `DEFAULT_PROVIDER=groq`.
The existing server-side `GROQ_API_KEY` enables optional AI assistance. Keep the API on one worker and retain
its current upload and session budgets.

Vercel uses the existing `VITE_EDAGENT_API_URL`. Confirm `/api/health` reports `limits.projection`, then open a catalogue
dataset, run a chart, download a workflow and open a selected-column CSV session. The frontend build installs the
pinned CSV parser from its lockfile. The existing hosting and build configuration supports the workflow exports.

## Deployment source: use a personal GitHub repository

Vercel's documentation is inconsistent about organization repositories on Hobby. The Hobby plan page
([vercel.com/docs/plans/hobby](https://vercel.com/docs/plans/hobby), checked 2026-11-20) says Hobby
projects **cannot connect to Git repositories owned by a GitHub organization**. Other parts of the Git
integration docs describe importing repositories from any GitHub account you connect. Do not rely on the
organization repo (`ExploratoryDataAnalysis/CrashCross`) for a Git-connected Hobby project. Instead:

1. Create a repository under your **personal** GitHub account (e.g. `<you>/CrashCross`).
2. Push this repository to it: `git remote add personal https://github.com/<you>/CrashCross.git` then `git push personal main`.
3. Connect both Vercel and Render to that personal repo.

Visibility is your choice. Vercel and Render can both read private repos once their GitHub app has access.
`web/public/data` contains only the publishable bundle (see DATA_MAPPING).

## What was checked (2026-11-20)

| Check | Result |
| --- | --- |
| `web/` builds from a fresh clone without `analysis/` (the export is git-ignored) | ✅ `npm ci && npm run build` succeeds; `web/public/data` is committed |
| SPA routing | `web/vercel.json` rewrites every path except `/data/*` and `/assets/*` to `/index.html`; missing data files return 404, never HTML. The loader also rejects HTML responses |
| Render install | ✅ fresh Python 3.13.7 venv: `pip install --no-cache-dir -r requirements.txt` (pinned: fastapi 0.115.6, pandas 2.2.3, numpy 2.2.1, anthropic 2.11.0, …) |
| Python version | `PYTHON_VERSION=3.13.7` in the blueprint and `api/.python-version` |
| Start command | ✅ `uvicorn … --workers 1` started and served `/api/health`; one worker is required because sessions are in process memory |
| Health endpoint | `/api/health` → `{"status":"ok", "ai": {"server_configured": false, …}, "limits": {…}}` |
| CORS | ✅ only `ALLOWED_ORIGINS` (plus optional `ALLOWED_ORIGIN_REGEX`) receive `Access-Control-Allow-Origin`; other origins get none |
| Memory vs 512 MB | Measured on a 10 MB CSV: a 37–55 MB DataFrame; idle process ≈ 70–100 MB; parsing transiently needs ≈ 2× the frame. Safeguards: uploads parsed one at a time, total retained data capped by `SESSION_MEMORY_BUDGET_MB=240` (least-recently-used sessions evicted; a single oversized dataset gets HTTP 413 with a message), `MAX_SESSIONS=8`. Worst case ≈ 100 + 240 + ~110 MB ≈ 450 MB |
| Cold start / expiry messages | Health check timeout 95 s with a waking message; expired sessions show "Your previous session has expired… upload the file again" |

## Render Free — dashboard settings

New → **Blueprint** → select your personal repo (uses `render.yaml`). Or New → **Web Service** with:

| Field | Value |
| --- | --- |
| Repository / Branch | `<you>/CrashCross` · `main` |
| Root Directory | `api` |
| Runtime / Language | Python 3 |
| Build Command | `pip install --no-cache-dir -r requirements.txt` |
| Start Command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1 --proxy-headers --forwarded-allow-ips="*" --no-access-log` |
| Instance Type | Free |
| Health Check Path | `/api/health` |
| Auto-Deploy | On commit (optional) |

Environment variables:

| Key | Value |
| --- | --- |
| `PYTHON_VERSION` | `3.13.7` |
| `ENVIRONMENT` | `production` |
| `ALLOWED_ORIGINS` | your Vercel production URL, e.g. `https://crashcross.vercel.app` (no trailing slash; comma-separate several) |
| `ALLOWED_ORIGIN_REGEX` | *(optional, for preview deploys)* `^https://crashcross-[a-z0-9-]+-<your-vercel-scope>\.vercel\.app$` |
| `ALLOW_BYOK` | `false` |
| `MAX_UPLOAD_MB` | `10` |
| `MAX_SESSIONS` | `8` |
| `SESSION_MEMORY_BUDGET_MB` | `240` |
| `SESSION_TTL_MINUTES` | `60` |
| `UPLOAD_RATE_PER_MIN` / `UPLOAD_RATE_TOTAL_PER_MIN` | *(optional)* 10 per client address and 30 for all visitors together |
| `OPENBLAS_NUM_THREADS` | Not needed: the API sets one maths thread itself unless the host sets a value |
| `CHAT_RATE_PER_MIN` / `PROVIDER_RATE_PER_MIN` | Defaults are 12 per IP and session, and 30 shared AI workflows per API process per minute |
| `REPORT_RATE_PER_MIN` | Default 6 new reports per session per minute |
| `DEFAULT_PROVIDER` / `GROQ_MODEL` | `groq` / `openai/gpt-oss-120b` (the defaults) |
| `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` / `XAI_API_KEY` / `GROQ_API_KEY` | Optional. A configured key enables AI planning with that provider and uses its quota. |

Afterwards open `https://<service>.onrender.com/api/health`.

### Enable or change AI keys on a live deployment

In Render, select the **EDAgent API service → Environment → Add Environment Variable**. Add
`GEMINI_API_KEY` for Gemini, `XAI_API_KEY` for xAI Grok, `GROQ_API_KEY` for GroqCloud, and/or `ANTHROPIC_API_KEY` for Anthropic.
Keep actual key values out of Git, `render.yaml` and Vercel's frontend variables. Key configuration is
independent of commits: deploy the provider-support code, set the key in Render, then **Save and deploy**.
To rotate a key later, edit that variable and select **Save and deploy** again; no code commit is needed.
The restarted backend clears in-memory upload sessions, so re-upload the dataset if necessary.
Rows search, visualisations and the supported local chat prompts remain available without provider quota.

For GroqCloud, set one `GROQ_API_KEY` value. Under **Chat → Chat settings** (beside the question box), choose **Groq → Auto → Check key & model**. A local synthetic smoke test verified Groq. Test a production host separately because regional availability and quotas can differ. With `ALLOW_BYOK=true`, a personal Groq key overrides the server key on individual requests from that tab.

The checked-in blueprint enables auto-deploy (`autoDeploy: true`). Confirm the actual service's linked
branch and **Auto-Deploy: On Commit** setting in Render; pushing backend changes under `api/` triggers
its rebuild. Vercel deploys the website separately. A local commit alone is not a deployment, and neither
host's live deployment success is established by passing local tests. See
[Render environment settings](https://render.com/docs/configure-environment-variables) and
[Render deploys](https://render.com/docs/deploys).

Render Free limits ([docs](https://render.com/docs/free), checked 2026-11-20): 0.1 CPU and 512 MB RAM. The
service sleeps after 15 minutes idle and takes about a minute to wake. There are 750 instance-hours per
month, the filesystem is ephemeral, and Render may restart the service at any time. Render says not to use
it for production. Any sleep, restart or redeploy deletes all EDAgent sessions; the UI explains this.

## Public dataset library

No new environment variables, services or build steps. The API needs outbound HTTPS to `archive.ics.uci.edu` for the four
fetched datasets; the three bundled ones work without it. After deploying, open one bundled and one fetched dataset. A
restart empties the small download cache, and the next choice fetches again.

## Vercel Hobby — dashboard settings

Add New → Project → Import `<you>/CrashCross`:

| Field | Value |
| --- | --- |
| Framework Preset | Vite |
| Root Directory | `web` |
| Install Command | `npm ci` (also in `web/vercel.json`) |
| Build Command | `npm run build` |
| Output Directory | `dist` |
| Node.js Version (Settings → Build & Deployment) | 22.x (`web/.nvmrc`) |
| Environment Variable | `VITE_EDAGENT_API_URL` = `https://<service>.onrender.com` (Production, and Preview if you set the regex above) |

`VITE_EDAGENT_API_URL` is read at build time, so redeploy after changing it. Hobby limits (checked
2026-11-20): 100 GB transfer and 1 M CDN requests per month, 45-minute builds. Going over a limit pauses
the feature rather than billing. Commercial-use terms are in Vercel's Terms of Service and were not
reviewed here.

## After merging EDAgent Phase 5B (audit resolution)

Needs no new settings. `ALLOW_BYOK` must be `false` on Render (the blueprint says so; a dashboard value overrides it):
Render → the web service → **Environment** → set `ALLOW_BYOK` to `false`, keep `GROQ_API_KEY` and `DEFAULT_PROVIDER=groq`
unchanged, **Save, rebuild and deploy**. It was set on 2026-12-06 and `/api/health` then reported `byok_allowed: false`.
After the deploy:

1. `https://crashcross.onrender.com/api/health` shows `"byok_allowed": false`; Chat settings show no API-key field.
2. The homepage reads “387 of 10,228 crash reports had a valid recorded hour (3.78%)”.
3. EDAgent → Select columns from CSV or TSV with the original WPRDC file (SHA-256 `c58a3901…4511`, unmodified): choose
   CRASH_MONTH, DAY_OF_WEEK, TIME_OF_DAY, HOUR_OF_DAY, ILLUMINATION, WEATHER; it prepares 248,810 records (4,223,702-byte
   extract), uploads as 248,810 × 6, December has 24,146 records and ILLUMINATION 10,228 missing. With `_id` added it
   refuses with the 214,285-record limit.
4. Bike Sharing: the six-turn sequence in [Validation](VALIDATION.md#phase-5b-independent-production-audit-resolution-2026-12-06)
   (2,049,576 → seasons → season 1 → 2011 → twelve 2011 monthly totals → line chart). Penguins: “Chunkiest penguin
   species” asks which measurement; choosing body mass gives Gentoo, 5,076.016 g over 123 penguins.
5. With the server Groq key and consent given, repeat steps 4; Groq answers are tagged with the provider.

## After merging EDAgent Phase 4 (cleaning and grouping)

No new dependencies, services or required settings. `CLEANING_RATE_PER_MIN` (default 30) is optional. Render rebuilds
`api/` and Vercel rebuilds `web/` as before; the restart clears open sessions. Deploy the API first: the new website
needs the cleaning routes. **Not verified:** nothing from this change has run on Render, Vercel or Linux; memory and
timing figures come from Windows without a CPU limit.

Check on the live `/edagent`:

1. The large heading and API status stay the same before and after opening a dataset, on a phone and a desktop.
2. Open **Wine Quality** and ask “What is the average alcohol by quality?”: one row per quality from 3 to 8.
3. Under **Quality & Clean**, preview “Remove duplicate rows” (240 rows), apply it, then Undo and Redo.
4. Ask in Chat “Create a new column containing alcohol minus density”; nothing changes until **Apply change**.
5. Generate a report: it lists the changes under Data preparation. Download the cleaned CSV (1,359 rows).
6. Save a copy, delete the session and resume: the change is repeated.
7. With a key, allow Groq assistance and ask for a change in your own words; check the proposal before applying.
8. Open a bundled dataset and a fetched one, and check that `/` and one research chapter look as before.

Frontend and API must be from the same release: the old website works against the new API, but not the reverse for
cleaning.

## After merging the EDAgent upgrade

No new dependencies, database or paid service. The API remains compatible with the previous website, so deploy it first.

1. **Render** rebuilds `api/` from `main` (auto-deploy). Under Environment, confirm `ALLOWED_ORIGINS`, and add
   `GROQ_API_KEY` if AI planning is wanted. `DEFAULT_PROVIDER`, `GROQ_MODEL` and `REPORT_RATE_PER_MIN` have working
   defaults. The restart clears open sessions.
2. Open `https://<service>.onrender.com/api/health`: `status` is `ok`, `ai.default_provider` is `groq`, and Groq reads
   `configured` (or `not_configured` without a key).
3. **Vercel** rebuilds `web/`. `VITE_EDAGENT_API_URL` is unchanged.
4. On the live `/edagent`: upload a small CSV; ask “key insights” and a chart follow-up; generate a report and open the
   print dialog; save a copy, delete the session and resume it; with a key, allow AI planning and ask one unusual
   question. Check that `/` and one research chapter look as before.

## After merging EDAgent Phase 2 (accuracy and production readiness)

No new dependencies, services or required settings, and no data to migrate. **Not verified:** nothing from this change
has run on Render, Vercel or Linux; memory and timing figures come from Windows, partly under a simulated 512 MB and
0.1 CPU limit (see [VALIDATION.md](VALIDATION.md)).

Behaviour that changes on upgrade: Excel workbooks that expand past 50 MB are refused (previously 150 MB); delimited
files with more values in a row than the header names are refused with the row number (previously they could be read
with values in the wrong columns); the web page waits up to six minutes for an upload; an unrecognised or incomplete
question is more often declined or sent to AI planning instead of being half-answered.

Smoke checklist, in order:

1. API: `/api/health` returns `status: ok`; Groq reads `configured` (or `not_configured` without a key).
2. Web: `/` and one research chapter look as before; `/edagent` shows **API connected**.
3. **Explore public datasets → Assessment demo → Analyse**; move between the section tabs with the arrow keys.
4. Chat: “average Total by Section”, then “make it a pie chart”; “compare Maya with the class”; “histogram of Total”.
5. Upload a CSV whose rows end in a comma: columns line up. Add one extra value to a row: refused, naming the row.
6. Generate a quick and a detailed report and open the print dialog.
7. With a key: allow AI planning and ask one unusual question; then also allow AI interpretation. The interpretation
   appears, or a note says why it was withheld.
8. Upload a file near 10 MB and a medium Excel workbook; record how long each takes, and watch the Render memory graph
   for restarts. These are the figures not yet measured on the real host.

## After merging EDAgent Phase 3

Use the existing Render and Vercel configuration. The Render key stays in `GROQ_API_KEY`; the web build uses the existing
`VITE_EDAGENT_API_URL`. Direct chat API clients need `allow_ai: true` to authorise planning.

1. Confirm Groq reads `configured` at `/api/health`. Open Chat with a synthetic upload and confirm it offers first-use consent.
2. Ask for a marks listing locally. Allow Groq assistance and try a question that needs planning. Confirm AI interpretation stays off.
3. Generate Quick and Detailed reports with a named objective, then open the HTML offline and print it from the browser.

Rollback: revert the merge commit on `main` (`git revert -m 1 <merge commit>`) and push; both hosts rebuild from `main`.
Either dashboard can also redeploy an earlier build. A restart clears open sessions; saved browser copies remain and can
be resumed.

## Order of steps (first deployment)

1. Push to your personal repo.
2. Deploy Render with `ALLOWED_ORIGINS` set to a placeholder, and note the service URL.
3. Deploy Vercel with `VITE_EDAGENT_API_URL` set to that URL, and note the site URL.
4. Set Render `ALLOWED_ORIGINS` to the site URL and save. The service restarts.
5. Smoke test:
   - `/`, `/visualization#figure-3-7`, `/report?page=17`, `/resources`, and a direct reload of `/appendices` (SPA routing)
   - `/data/does-not-exist.csv` returns 404
   - EDAgent: upload a small CSV, create a chart, download the HTML report
   - Without a key, Chat reports AI planning as not configured and still answers local questions

## Alternatives

- **Static site:** Cloudflare Pages, Netlify or Render Static Site serve `web/dist` (add an SPA fallback).
- **API:** a paid Render instance (no sleep), Fly.io, Railway, or Cloud Run with max instances = 1.
  Always run one worker.
