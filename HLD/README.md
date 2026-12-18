# Practice Desk system design

```mermaid
flowchart LR
  B[Browser] -->|Session cookie| A[FastAPI]
  A --> G{Firm and client access}
  G -->|Upload and job ID| D[(PostgreSQL documents and jobs)]
  W[Worker] -->|Claim one job| D
  W --> E[PDF text or Tesseract]
  E --> P[Fields, anchors and passages]
  P -->|Atomic publish| D
  G -->|Question and optional document| S[Search scoped to authorized workspace]
  S -->|Revision plus ready documents| D
  S --> C[Bounded result cache]
  S -->|Answer and citations| B
  G -->|Authorized original or page| D
```

## Prototype

The web service and the worker share PostgreSQL. Each user belongs to one firm. The client record determines the firm of its documents, jobs and passages. The server checks the session and membership for every workspace route. Only the worker accesses the queue across firms. A single database transaction publishes all passages, extracted data, Ready status and the new workspace revision. Clients poll while work is pending. Queries read previously published data during OCR.

Storing bytes in PostgreSQL keeps upload and queue creation atomic and simplifies local recovery. Large uploads increase database storage, WAL and backup volume. At scale use private object storage with a staged upload, checksum verification, a transactional job record and cleanup for unreferenced objects. Serve short-lived links only after rechecking membership.

## Capacity planning assumptions

Plan for 5,000 accountants across 800 firms, 500 active at peak, one question per active user per 30 seconds (about 17 queries/s) and a burst target of 50 queries/s. Assume 6,000 files per 10-hour day at four pages each. With 30% scanned, that is 7,200 OCR pages daily. A 10× burst is two OCR pages/s. At an assumed 4 CPU seconds per scan allow 12 OCR cores for bursts and headroom. Benchmark these estimates against real traffic before sizing. At 2 MB per file the originals alone consume about 12 GB/day.

Scale stateless web replicas, document parsing, CPU-heavy OCR and retrieval separately. Replace the prototype FIFO queue with fair queues by firm, round-robin dispatch, a two-job per-firm OCR cap, page budgets and reserved text-only capacity. Reclaim expired leases, use bounded exponential backoff for temporary failures and quarantine permanent failures. A slow OCR process times out. Existing indexes stay online. This version has no remote model dependency. If adding model reranking, impose a short timeout and use lexical retrieval during outages.

Track oldest queued age, documents and pages per minute by stage, failed attempts, lease expiries, OCR duration, database connection wait, query p95, cache hits and no-answer rates. Investigate sustained queue age above two minutes or p95 above two seconds. Scale workers on age plus arrival rate, protect DB connections with pooling and bound query fanout. PostgreSQL term indexes keep costs predictable. Semantic indexing could improve paraphrase recall at additional inference, evaluation and reindexing cost.
