# Weekly Submission – W03 / Member hminhquan

**Feature (F01–F04 or Foundation)**

F01 — Project-scoped semantic document search.

**What I studied (2–3 concepts)**

- Token-based chunking and deterministic source offsets.
- OpenAI embeddings and exact cosine search with pgvector.
- Project-scoped retrieval and document-level Recall@5.

**What I built (summary + key modules)**

- `app/services/retrieval.py` extracts PDF, TXT and Markdown, creates chunks,
  reuses unchanged embeddings, and implements filtered similarity search.
- `scripts/week-03/schema.sql` defines the PostgreSQL and pgvector index.
- `scripts/week-03/retrieval.py` provides ingestion, search, and evaluation
  commands. See the [README](../../README.md#week-3-semantic-search).

**How to run**

Start the training database and configure the local OpenAI key as described in
the README. Then run `ingest`, a scoped `search`, and `evaluate`.

**Results**

| Check | Result |
|---|---:|
| Documents and chunks indexed | 15/15 documents, 15 chunks |
| New embeddings on unchanged re-ingestion | 0 |
| Recall@5 on the 20 supplied queries | 100% |
| Expected document at rank 1 | 4/20 |
| Results from outside the requested project | 0/100 |
| Local repository test suite | 13 passed |

The live run used `text-embedding-3-small` and the original relevance labels.
For each query, Recall@5 is the fraction of distinct relevant document IDs
retrieved in the first five chunks. The report averages that fraction over the
20 queries. See the [per-query evidence](retrieval-eval.json).

Integration checks used pgvector through PGlite over a local PostgreSQL
connection because Docker was unavailable. A BETA request denied by the operator
scope did not reach OpenAI. A BETA embedding used as a query in the ALPHA scope
returned only ALPHA chunks.

**Known failures / trade-offs**

Each project has five chunks, so top five can include the full scoped corpus.
The 100% Recall@5 meets the fixture threshold. The 4/20 rank-one result shows how
much harder top-rank ordering is on these near-duplicate documents. A larger
corpus is needed to evaluate the trade-offs more meaningfully.

The 600-token chunk size preserves context, and the 100-token overlap helps
retain facts across boundaries in longer documents. Overlap increases embedding
and storage volume. Exact cosine ranking is straightforward on a small corpus
and scans the eligible vectors. The CLI expects a trusted operator setting for
scope. An HTTP deployment would derive scope from authenticated identity.

**Demo link**

Pending. Run ingest twice and show zero new embeddings. Search for the ALPHA UAT
date, then request BETA using an ALPHA-only scope. Show the returned source and
page alongside the Recall@5 and rank-one results.

**PR link**

Pending submission.

**Next action**

Open the PR and obtain AI Lead review after the demo.
