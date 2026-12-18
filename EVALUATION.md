# Practice Desk evaluation

**18 December 2026 · Application revision `8a1fc172147ef181e8155121aa2712c3cbf5e255`**

The local evaluation passed **33 backend checks and 7 offline interface tests**. The results below group related assertions by scenario. They cover extraction, evidence retrieval, access control and recovery using the supplied synthetic documents.

## Reproduce the checks

1. Follow the [local setup instructions](README.md#run-locally). Use Python 3.12, a local PostgreSQL database with permission to create schemas, and Tesseract with English language data.
2. Unpack the assignment fixtures into the repository root. Keep the original folder names `01_Juniper_Transit`, `02_Meridian_Venue_Works`, `03_Cedar_Fulfilment` and `04_OCR_And_Recovery`. The assignment files are distributed separately.
3. Activate the Python environment and run the commands below from the repository root. The UI tests use Node.js 22 and run independently of the fixtures.

```sh
python checks.py
npm ci --ignore-scripts
npm test
```

[checks.py](checks.py) creates a temporary PostgreSQL schema, calls the FastAPI application through TestClient and invokes the worker directly. It removes the test schema on exit. Only PostgreSQL needs to be running separately. The [UI suite](tests/ui.test.cjs) uses jsdom and simulated API responses. It checks interactions without measuring browser rendering or hosting performance.

## Extraction and traceability

| Input | Expected result | Observed result |
| --- | --- | --- |
| Juniper steel invoice | Extract 30 rows, preserve the printed total and open the source | 30 rows, INR 112,406.80 and a PNG preview of page 1 |
| Juniper handwritten timber invoice | Preserve 24 rows, surface the discrepancy and cite the printed total | 24 rows. The answer cited page 2, reported INR 273,877.48 and flagged a difference of INR 75.00 |
| Recovery folder's scanned PNG | Read the handwritten note and flag the mismatch | Transcription contained “Recheck freight”. The warning reported INR 10.00 |
| Rotated timber JPEG | Correct orientation and avoid presenting a misread identifier | Applied a quarter turn. The structured GSTIN passed the check allowing only the expected value or an absent field |
| Cedar mixed receiving packet | Use embedded text for the cover and recognize a handwritten entry | Page 1 used text extraction. Page 2 contained “Hold 2 for check”. The packet included review warnings |
| Meridian GST register and credit note | Retain all 173 tax lines, section labels and the original invoice reference | 173 entries. Row 126 was CREDIT and row 151 was AMEND. The credit note referenced RM-071 |

## Search, access and reuse

| Input or action | Expected result | Observed result |
| --- | --- | --- |
| Ask Juniper “Who supplied our steel?” | Identify the supplier from Juniper's invoice | Answer included Northforge |
| Ask Meridian who supplied and manufactured the steel and request the manufacturer's GSTIN | Distinguish seller and manufacturer using separate sources | Answer included Rivetlane, Arcbeam and 05DEMOX0105A1ZX, with citations to two documents |
| Ask Cedar “What is the claim deadline for a delayed temperature-controlled shipment?” | Find the specific rule deep in the agreement despite the earlier general rule | Answer included 14 calendar days. The first citation pointed to page 13 and the excerpt retained the reference to Section 01 |
| Repeat the Cedar question with only the agreement selected | Restrict citations to the agreement | All returned citations passed the document filter |
| Ask Juniper “Who supplied our diamonds?” | Abstain when the documents lack evidence | No citations returned |
| Repeat the steel question, index the timber invoice, then ask again | Reuse the first result until the workspace index changes | The repeat returned a cache hit. The first query after indexing returned a cache miss |
| Open a Meridian page as an unassigned colleague and as another firm's admin | Deny both requests. Grant access after explicit assignment | Both received HTTP 403. Substituting the Juniper workspace returned 404. After assignment the colleague received 200 |
| Read Juniper chat history in separate sessions | Show the assigned member's history and deny the other firm | The member received messages. The other firm could not open the workspace |

## Processing and recovery

| Input or action | Expected result | Observed result |
| --- | --- | --- |
| Start without a hosted database URL, then use an empty local schema | Report the configuration error and initialize missing tables on first use | Missing configuration returned 503. The fresh database returned 401 for a signed-out session and then passed the health check |
| Upload steel, rename identical bytes, then reuse the original filename for timber | Return a job immediately and deduplicate by content within the client | HTTP 202 with Queued status. Identical bytes reused the ID. Different bytes received a new ID |
| Query Juniper while timber is queued, then pause extraction in another firm | Keep existing documents searchable and hide incomplete work | Northforge remained available in both cases. The unfinished cable-tray invoice produced no citations |
| Upload the deliberately corrupted PDF | Isolate the broken file and continue processing other jobs | The PDF entered Failed. Subsequent jobs ran |
| Simulate an indexing failure after inserting passages, then retry the same job | Roll back partial results and publish evidence only after successful retry | The failed job returned no cable-tray evidence. One retry returned Northbay |

The missing configuration, damaged PDF and injected indexing failure deliberately produce error or warning logs. Their checks pass when the application handles those conditions as described.

## Implementation decisions

- **Extraction.** PyMuPDF reads positioned text. The worker uses Tesseract for scanned content and retains page references and review flags. Decimal arithmetic compares extracted rows and detected charges with the printed total.
- **Retrieval.** The application ranks short passages and uses structured invoice fields for party and total questions. The in-process cache holds up to 128 results. Its key includes firm, client, index revision, document filter, normalized question and retrieval version. A new revision prevents reuse of stale evidence.
- **Recovery.** PostgreSQL commits the index, extraction, Ready status and workspace revision together. The worker limits jobs to three attempts including the first. See the [low-level design](LLD/README.md) for lease recovery and retry rules.

## Limitations and next improvement

The rotated scan exposed a zero-versus-letter ambiguity. A structural check can reject malformed GSTINs, but a plausible substitution can still pass. The next improvement is to read the identifier crop independently and flag disagreements for manual review. The register checks verify row count and selected labels. Full cell accuracy, arbitrary contract amendments and production concurrency remain unmeasured.
