# Data and API contracts

See [schema.sql](../schema.sql) for keys and types. A firm owns users and clients. Admins see every client in their own firm. Other users need a client assignment. An admin can assign an existing accountant in the firm or create a new client user for one workspace. A password is hashed with scrypt and a random salt. A random session cookie maps to a stored SHA-256 digest and expires server-side in 12 hours. All POST requests require the X-Desk header with value 1. Use HTTPS and secure cookies on a public host.

| Request | Body or result |
|---|---|
| GET /healthz | Database readiness check. Returns status ok or HTTP 503. |
| POST /api/session | JSON email and password. Add a nonempty practice to register a new firm. Returns id and an HTTP-only cookie. |
| POST /api/logout, GET /api/me | End session or retrieve profile and permitted clients. |
| POST /api/clients | JSON name. Returns id. Admin only. |
| GET /api/clients/{client} | Client name, revision, job summaries and last 25 messages for this member and client. |
| POST /api/clients/{client}/members | Email and role (accountant or client). Supply an initial password for new accounts only. |
| POST /api/clients/{client}/upload | Multipart files array. HTTP 202 with per-file id, name, state and duplicate flag or an error. |
| POST /api/clients/{client}/ask | JSON question plus optional document ID. Returns answer, cached and citations with id, name, page, passage and context. |
| GET /api/clients/{client}/documents/{doc} | Returns id, state, name and result containing pages, fields, items, register, warnings and kind. |
| Same document path plus /original or /pages/{page} | GET source bytes or a PNG preview. |
| Same document path plus /retry | POST a failed document to requeue it. HTTP 409 when ineligible. |

Workspace access failures return 403. A document outside the authorized workspace returns 404. Sessions, search history, raw downloads, source pages and JSON pass through the same access checks. The browser discards stale responses after a client switch.

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as FastAPI
    participant D as PostgreSQL
    participant W as Worker
    B->>A: Upload batch
    A->>D: Check membership, lock client, look up digest
    A->>D: Insert new bytes and Queued job if absent
    A-->>B: 202 with stable IDs
    W->>D: Claim oldest job with SKIP LOCKED
    W->>W: Extract each page, map anchors and verify totals
    W->>D: Record indexing stage
    W->>D: Commit result, passages, Ready and revision together
    B->>A: Ask question
    A->>D: Authorize and load revision
    A->>A: Check bounded cache
    A->>D: On miss rank scoped Ready passages
    A-->>B: Answer and cited pages
    B->>A: Open citation and check membership again
```

The document ID doubles as job ID. Client row locking serializes quota and checksum checks. Unique (client, digest) prevents duplicate job records. Identical content in a different client is independent. A failed job retains its original and failing stage. An explicit retry recomputes from the original. Attempts are capped at three including the initial run. Processing jobs whose last stage update is over 20 minutes old can be reclaimed. A worker that lost its attempt cannot publish. Failed indexing rolls back passage inserts. A crash loses in-process work and the in-memory cache. PostgreSQL holds jobs, originals, results, messages and sessions across restarts.

A field or row carries document_id, a one-based page and the source line as anchor. Missing fields are absent and unreadable quantities are null. Amounts are decimal strings and reconciliation uses decimal arithmetic. Blank-page warnings use normalized whole-page bounds. Search groups short passages with clause headings and scores term overlap. Supplier questions match invoice rows and a matching legal name connects the manufacturer to a registration. An in-process 128-entry LRU caches evidence by firm, client, index revision, normalized question, document filter and retrieval version. Access checks precede reuse. Bump the version for a model or ranking change. The prototype serializes searches per web process to attribute cache hits.
