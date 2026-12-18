# Practice Desk

A FastAPI application for reviewing accounting documents in client workspaces. It uses PostgreSQL for durable files, jobs, authorization, search passages and history. A separate Python process handles PDF extraction and local OCR. The browser uses plain HTML, CSS and JavaScript.

## Run locally

Use Python 3.12, PostgreSQL and Tesseract with English data. Make tesseract available on PATH or set TESSERACT to its executable path. The included Windows helper expects PostgreSQL 18 at its standard installation location.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
powershell -NoProfile -ExecutionPolicy Bypass -File .\local-db.ps1
python run.py web
```

Start a second terminal in this directory and run the worker.

```powershell
.\.venv\Scripts\Activate.ps1
python run.py worker
```

Open [Practice Desk](http://127.0.0.1:8000). The helper initializes an independent localhost cluster on port 55438 in .local/postgres. Reuse the same helper to start it after a reboot. Alternatively provide DATABASE_URL for an existing empty database to both processes and skip the helper. See [.env.example](.env.example) for environment variable names. Set them in the shell or deployment environment. The application does not automatically read dotenv files.

Select **Create a new practice**, create a client and upload files. Keep both terminals running so the worker can process uploads.

### Local credentials and restart

Practice Desk uses local OCR and search. No external API key is required. Keep the following files private and out of Git.

- `.local/postgres/url` contains the database connection string and password used automatically by the local setup.
- `.local/postgres/db` holds the PostgreSQL data, including user accounts, files and job history.
- `.local/demo.json` holds the example logins when you have seeded the demo.

If the worker reports that PostgreSQL is unavailable, run `powershell -NoProfile -ExecutionPolicy Bypass -File .\local-db.ps1` in a separate terminal. The worker checks again every five seconds. If you stopped the worker with Ctrl+C, restart it with `python run.py worker`. Start the web service with `python run.py web` if needed and check `Invoke-RestMethod http://127.0.0.1:8000/healthz` for status `ok`. When shutting down, stop the worker and web service before stopping PostgreSQL.

## Demo

For the optional local demo, unpack the assignment fixtures at the repository root with their original 01 through 04 directory names. Those inputs and the assignment brief are excluded from version control. Run `python run.py demo` once from the source checkout on a fresh development database. It generates a random password in .local/demo.json. Keep that file private.

- Sign in as admin@harbour.example for Juniper, Meridian and Cedar. Select a document to inspect fields, source pages, warnings and the JSON download.
- Ask “Who supplied our steel?” in Juniper and Meridian. In Meridian ask “Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?” Open both sources.
- In Cedar ask “What is the claim deadline for a delayed temperature-controlled shipment?” Check clause 13.2 and the notice. Ask again to see a cache hit. Try “Who supplied diamonds?” to check abstention.
- Open a second browser profile with accountant@harbour.example or client@harbour.example. They only have Juniper access. Copy a Meridian original link and verify denial there and in the independent admin@aspen.example session.
- Aspen starts with the recovery text invoice and a deliberately damaged PDF. Upload the PNG and JPEG examples while asking about cable trays or querying Harbour. Wait for Ready, open the scan, then upload the identical bytes again. The rotated JPEG has its own checksum. The persistent damaged file is expected to fail on retry. The test suite demonstrates a recoverable failure separately.

## Evaluation and operation

Run `npm ci --ignore-scripts` and `npm test` with Node 22 for offline interface tests. These use jsdom with in-memory API responses. Node is only needed for tests.

The [API smoke test](tests/smoke.py) generates a PDF and PNG, waits for processing and checks duplicates, search, citations and logout. It creates a practice and documents, so start the web service and worker with a disposable database before running `python tests/smoke.py` locally.

Run `python checks.py` from this folder with the fixtures present, Tesseract installed and database schema creation permission. It uses a randomly named temporary schema, calls the API through FastAPI TestClient, runs the worker directly and drops only the schema created for that run. See [observations](EVALUATION.md), [system design](HLD/README.md), [contracts and sequence diagram](LLD/README.md) and the running server's [/docs](http://127.0.0.1:8000/docs). Set X-Desk to 1 for POST requests from API clients.

## Public demo deployment

### Vercel web service

1. Connect a hosted PostgreSQL database such as Neon to this Vercel project. In **Settings → Environment Variables**, confirm that Production has `DATABASE_URL` or `POSTGRES_URL` with the provider's PostgreSQL connection string. The app prefers `DATABASE_URL` when both are set. Set `SECURE_COOKIE=1`. Keep the connection string in server-side environment settings.
2. Redeploy after changing environment variables. Vercel imports the FastAPI instance in `app.py`. The first database request creates missing tables using `schema.sql`, so the database role needs schema creation privileges for initial setup. You can also apply that file through your database provider's SQL editor.
3. Check `/healthz` for `{"status":"ok"}`. A signed-out request to `/api/me` should return HTTP 401. Select **Create a new practice** on a fresh database. Accounts and documents on your laptop are separate from the hosted database.
4. Run `python run.py worker` on a persistent Python service with the same hosted database URL, the dependencies in `requirements.txt`, and Tesseract with English data. Vercel runs the web app only. A healthy web service can still show queued jobs until this worker is running. Verify a scanned invoice reaches Ready. Keep upload requests below the hosting provider's request size limit.

### Standalone web service and worker

1. When ready to publish, initialize a new repository, review the files, create the first commit and push it to a public repository. Record the exact revision with `git rev-parse HEAD`.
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
