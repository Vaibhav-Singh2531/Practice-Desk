# Practice Desk

Practice Desk helps accountants inspect invoices, review scanned documents and answer questions using cited source pages. Each practice has its own users and client workspaces.

[Open the live application](https://practice-desk-ten.vercel.app/) · [Check database health](https://practice-desk-ten.vercel.app/healthz) · [API reference](https://practice-desk-ten.vercel.app/docs)

## Try the application

1. Sign in with your reviewer account or choose **Create a new practice** to register as an administrator.
2. Select **Create your first client** or the **+** beside **Clients**. Enter a name such as **Juniper Transit** and select **Create workspace**.
3. Choose **Upload**, select a PDF, PNG or JPEG and click **Upload files**. Use synthetic or redacted documents for the public demo.
4. Watch the file move from **Queued** to **Processing** to **Ready**. Open it to compare the original pages against the transcription, invoice fields, line items and review flags. Select **Export JSON** to download the extraction.
5. In **Ask Desk**, choose one ready file or **All ready documents**. Ask a question such as “Who supplied our steel?” Click a citation to open the supporting page. Repeat the question to check for a cache hit.
6. To grant access, select **Assign member** in the relevant workspace. Accountants can switch between assigned clients. Client users have access to their own workspace.

## How it works

| Service | Responsibility |
| --- | --- |
| Vercel · FastAPI and browser UI | Serves the interface, checks sessions and workspace permissions, accepts uploads and answers questions. |
| Neon · PostgreSQL | Stores accounts, original files, job status, extracted data, searchable passages and chat history. |
| Railway · Python worker | Claims queued jobs, reads PDF text with PyMuPDF, runs Tesseract on scans and publishes the results. |

The web app returns a document ID as soon as the upload is queued. The worker publishes the extraction, index and **Ready** status in one transaction. Previously indexed documents stay searchable during processing. Uploading identical bytes to the same workspace reuses the original document ID.

Search uses the selected workspace, document filter and index revision to scope cached results. New ready documents change the revision. If a question lacks supporting evidence, the app can return “Not found in the indexed documents.”

[High-level design](HLD/README.md) · [Data model and API contracts](LLD/README.md) · [Upload-to-search sequence](LLD/practice_desk_sequence_diagram.png)

## Run locally

Use Python 3.12, PostgreSQL and Tesseract with English data. Make `tesseract` available on PATH or set `TESSERACT` to its executable path. Node.js is only needed for the offline UI tests.

### Windows setup

Run these commands once from the repository root in PowerShell. The database helper expects PostgreSQL 18 under `C:\Program Files\PostgreSQL\18`.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

**Terminal 1 — database and web app**

```powershell
.\.venv\Scripts\Activate.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\local-db.ps1
python run.py web
```

**Terminal 2 — background worker**

Open another PowerShell window in the repository root.

```powershell
.\.venv\Scripts\Activate.ps1
python run.py worker
```

Open [Practice Desk locally](http://127.0.0.1:8000). Keep both terminals running. The helper starts the project database on port 55438 and stores its settings in `.local/postgres`. After a reboot, repeat the two terminal steps.

### Using an existing PostgreSQL database

Skip the Windows database helper when using your own database. Install the Python dependencies, then set `DATABASE_URL` in **both** terminals before starting the web app and worker. On macOS or Linux use `source .venv/bin/activate` to activate the virtual environment. The database role needs permission to create tables and indexes on first use.

Use [.env.example](.env.example) as a reference. The application reads process environment variables directly. Copying the example to `.env` alone does not load it. Local and hosted databases have separate accounts and documents.

### Local credentials and restart

Practice Desk uses local OCR and search. No external API key is required. Keep the following files private and out of Git.

- `.local/postgres/url` contains the database connection string and password used automatically by the local setup.
- `.local/postgres/db` holds the PostgreSQL data, including user accounts, files and job history.
- `.local/demo.json` holds the example logins when you have seeded the demo.

If the worker reports that PostgreSQL is unavailable, run `powershell -NoProfile -ExecutionPolicy Bypass -File .\local-db.ps1` in a separate terminal. The worker checks again every five seconds. If you stopped the worker with Ctrl+C, restart it with `python run.py worker`. Start the web service with `python run.py web` if needed and check `Invoke-RestMethod http://127.0.0.1:8000/healthz` for status `ok`. When shutting down, stop the worker and web service before stopping PostgreSQL.

## Optional demo with the assignment files

For the optional local demo, unpack the assignment fixtures at the repository root with their original 01 through 04 directory names. Those inputs and the assignment brief are excluded from version control. Run `python run.py demo` once from the source checkout on a fresh development database. It generates a random password in .local/demo.json. Keep that file private.

- Sign in as admin@harbour.example for Juniper, Meridian and Cedar. Select a document to inspect fields, source pages, warnings and the JSON download.
- Ask “Who supplied our steel?” in Juniper and Meridian. In Meridian ask “Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?” Open both sources.
- In Cedar ask “What is the claim deadline for a delayed temperature-controlled shipment?” Check clause 13.2 and the notice. Ask again to see a cache hit. Try “Who supplied diamonds?” to check abstention.
- Open a second browser profile with accountant@harbour.example or client@harbour.example. They only have Juniper access. Copy a Meridian original link and verify denial there and in the independent admin@aspen.example session.
- Aspen starts with the recovery text invoice and a deliberately damaged PDF. Upload the PNG and JPEG examples while asking about cable trays or querying Harbour. Wait for Ready, open the scan, then upload the identical bytes again. The rotated JPEG has its own checksum. The persistent damaged file is expected to fail on retry. The test suite demonstrates a recoverable failure separately.

## Verification and troubleshooting

| Check | Expected result |
| --- | --- |
| Open `/healthz` | HTTP 200 and `{"status":"ok"}` confirm the web app can query PostgreSQL. |
| Upload a scanned invoice | The file reaches **Ready**, and the page transcription shows OCR output. This checks the worker as well as the web app. |
| Upload the same file twice | The second upload reports **Already uploaded**. |
| Ask the steel question in Juniper and Meridian with the supplied fixtures | Juniper cites Northforge Steelworks. Meridian cites Rivetlane Metals Distribution. |
| Open the timber scan | A review flag reports a difference of 75.00 between the printed and calculated totals. |
| Upload the deliberately damaged PDF | Its status becomes **Failed** while other ready files remain searchable. |

If the health endpoint returns **503**, check the database connection settings and permissions. If it returns **200** but uploads stay **Queued**, check the worker logs for `Practice Desk worker started.` and confirm both services use the same database and branch. If a scan fails during extraction, run `tesseract --list-langs` in the worker environment and check for `eng`. After fixing the cause, select **Retry** on the failed document.

### Automated checks

Run `npm ci --ignore-scripts` and `npm test` with Node 22 for offline interface tests. These use jsdom with in-memory API responses. Node is only needed for tests.

The [API smoke test](tests/smoke.py) generates a PDF and PNG, waits for processing and checks duplicates, search, citations and logout. It creates a practice and documents, so start the web service and worker with a disposable database before running `python tests/smoke.py` locally.

Run `python checks.py` with the assignment fixtures present, Tesseract installed and permission to create PostgreSQL schemas. It tests the API and worker in a temporary schema and removes it afterwards. For manual API calls, keep the session cookie and send the header `X-Desk: 1` on POST requests. See the [local API reference](http://127.0.0.1:8000/docs).

## Public demo deployment

### Vercel web service

1. Connect a hosted PostgreSQL database such as Neon to this Vercel project. In **Settings → Environment Variables**, confirm that Production has `DATABASE_URL` or `POSTGRES_URL` with the provider's PostgreSQL connection string. The app prefers `DATABASE_URL` when both are set. Set `SECURE_COOKIE=1`. Keep the connection string in server-side environment settings.
2. Redeploy after changing environment variables. Vercel imports the FastAPI instance in `app.py`. The first database request creates missing tables using `schema.sql`, so the database role needs schema creation privileges for initial setup. You can also apply that file through your database provider's SQL editor.
3. Check `/healthz` for `{"status":"ok"}`. A signed-out request to `/api/me` should return HTTP 401. Select **Create a new practice** on a fresh database. Accounts and documents on your laptop are separate from the hosted database.

### Railway background worker

1. Create a Railway service from the same GitHub repository and branch as Vercel. Use the repository root and the Railpack builder.
2. Under **Variables**, set `DATABASE_URL` to the connection string for the same Neon production branch and database used by Vercel. Keep the provider's TLS options. Set `PYTHONUNBUFFERED=1` for immediate log output.
3. Deploy the service. [railpack.json](railpack.json) selects Python 3.12, installs Tesseract with English language data and starts `python run.py worker`. Remove any conflicting start command override. The worker polls PostgreSQL directly and needs no public domain or HTTP health check.
4. Open the deployment logs and check for `Practice Desk worker started.` Upload a scanned document through the Vercel site and confirm that it reaches **Ready**. Keep the worker running while the demo is in use.

### Standalone web service and worker

1. Choose the revision to deploy and record it with `git rev-parse HEAD`.
2. Provision a private PostgreSQL database and two Python 3.12 services from the same revision. Install dependencies on both with `python -m pip install -r requirements.txt`. Install Tesseract and its English language data on the worker. Set the same private `DATABASE_URL` on both services. They initialize the schema automatically.
3. Start the web service with `python run.py web` and the persistent background worker with `python run.py worker`. Expose the web service over HTTPS, set `HOST=0.0.0.0`, `SECURE_COOKIE=1` and use the hosting provider's `PORT`. Configure `GET /healthz` for database readiness. Upload a scanned document and verify it reaches Ready to check the worker.
4. Register two practices using separate browser profiles. Create Juniper, Meridian and Cedar as separate clients in the first firm and a recovery workspace in the second. Assign an accountant only to Juniper. Upload the matching synthetic files and repeat the demo checks above. Record the working public URL and share temporary credentials privately through the invitation form.

## Processing choices and limits

- Upload up to 50 files per request, 20 MiB per file and 50 distinct PDFs per workspace. The PDF quota includes failed jobs. PDFs must be unlocked, 1–60 pages and have a readable end marker. PNG and JPEG images have a 30 megapixel limit. Unsupported files return per-file errors. Damaged PDFs can fail during asynchronous extraction.
- PyMuPDF extracts positioned text in reading order. Pages with large embedded images or no text invoke English Tesseract OCR through a local subprocess with a 40-second timeout per call. Pillow handles orientation, resizing and color separation for ink notes. OCR confidence, ambiguous quantities, verification of identifiers and unmatched table rows produce review flags. Compare to the source before relying on a scan.
- The parser handles common labelled fields, simple item tables and detailed tax rows. The register preserves individual tax lines with header context. Totals use printed rows plus detected tax and handling. Differences are reported without modifying source amounts. Unusual column layouts, partial pages, faint handwriting and unfamiliar currency or tax formats may need manual review.
- Search is local and extractive. It matches normalized words and related terms against clause passages and item descriptions. The result shows evidence excerpts and surrounding headings when available. Query wording affects recall. Conflicts and amendments need human review. There is no hosted inference API, GPU or external document transmission.
- The worker retries expired leases and permits manual retries up to three attempts total. A new version of extraction or passage splitting requires reprocessing previously indexed files. Restart both services after code changes.

## Tools

Implementation used Codex, Python, FastAPI, Uvicorn, psycopg, PostgreSQL, PyMuPDF, Tesseract, Pillow, python-multipart, HTTPX and the browser platform. The assignment was read with Windows PDF rendering and Tesseract. Review package licenses for your distribution. No external AI service is called by the running app.
