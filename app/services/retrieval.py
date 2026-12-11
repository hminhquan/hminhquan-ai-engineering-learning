"""Build and search the Week 3 synthetic document index."""

import hashlib
import json
from pathlib import Path

import tiktoken
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
MODEL = "text-embedding-3-small"
TOKENIZER = tiktoken.get_encoding("cl100k_base")
CHUNK_SIZE = 600
OVERLAP = 100
TOP_K = 5


def extract_pages(path):
    if path.suffix.lower() == ".pdf":
        for page in PdfReader(path).pages:
            yield page.extract_text() or ""
    elif path.suffix.lower() in {".md", ".txt"}:
        yield path.read_text(encoding="utf-8")
    else:
        raise ValueError(f"Unsupported document format: {path.suffix}")


def split_page(text):
    tokens = TOKENIZER.encode_ordinary(text)
    if not tokens:
        return
    _, offsets = TOKENIZER.decode_with_offsets(tokens)
    for first in range(0, len(tokens), CHUNK_SIZE - OVERLAP):
        last = min(first + CHUNK_SIZE, len(tokens))
        start = offsets[first]
        end = offsets[last] if last < len(tokens) else len(text)
        if text[start:end].strip():
            yield start, end, text[start:end]
        if last == len(tokens):
            break


def load_chunks():
    manifest = json.loads((ROOT / "data/documents/manifest.json").read_text(encoding="utf-8"))
    seen = set()
    for document in manifest:
        doc_id = document["doc_id"]
        if doc_id in seen:
            raise ValueError(f"Duplicate document ID: {doc_id}")
        seen.add(doc_id)
        source = document["path"]
        found = False
        for page, text in enumerate(extract_pages(ROOT / source), start=1):
            for start, end, content in split_page(text):
                found = True
                key = (doc_id, page, start)
                metadata = (document["project_id"], source, end)
                yield key, metadata, content
        if not found:
            raise ValueError(f"No searchable text in {source}")


def embed(client, texts):
    response = client.embeddings.create(model=MODEL, input=texts, encoding_format="float")
    records = sorted(response.data, key=lambda item: item.index)
    if [item.index for item in records] != list(range(len(texts))):
        raise ValueError("Unexpected number or order of embeddings.")
    return [item.embedding for item in records]


def vector_literal(vector):
    return json.dumps(vector, allow_nan=False, separators=(",", ":"))


def ingest(connection, client):
    chunks = list(load_chunks())
    with connection.transaction():
        # Serialize ingestion while keeping existing search results readable.
        connection.execute("LOCK TABLE w03_chunks IN SHARE ROW EXCLUSIVE MODE")
        existing = {
            (doc_id, page, start): (digest, vector)
            for doc_id, page, start, digest, vector in connection.execute(
                "SELECT doc_id, page, start_offset, content_hash, embedding::text FROM w03_chunks"
            )
        }
        reusable = dict(existing.values())
        pending = {}
        records = []
        for key, metadata, content in chunks:
            digest = hashlib.sha256(content.encode()).hexdigest()
            if digest not in reusable:
                pending[digest] = content
            records.append((key, metadata, content, digest))
        pending_items = list(pending.items())
        for offset in range(0, len(pending_items), 64):
            batch = pending_items[offset:offset + 64]
            vectors = embed(client, [content for _, content in batch])
            reusable.update((digest, vector_literal(vector)) for (digest, _), vector in zip(batch, vectors, strict=True))
        keys = {key for key, _, _, _ in records}
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO w03_chunks
                    (doc_id, page, start_offset, project_id, source, end_offset, content, content_hash, embedding)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
                ON CONFLICT (doc_id, page, start_offset) DO UPDATE SET
                    project_id = EXCLUDED.project_id, source = EXCLUDED.source,
                    end_offset = EXCLUDED.end_offset, content = EXCLUDED.content,
                    content_hash = EXCLUDED.content_hash, embedding = EXCLUDED.embedding
                WHERE (w03_chunks.project_id, w03_chunks.source, w03_chunks.end_offset, w03_chunks.content_hash)
                    IS DISTINCT FROM
                      (EXCLUDED.project_id, EXCLUDED.source, EXCLUDED.end_offset, EXCLUDED.content_hash)
                """,
                [(*key, *metadata, content, digest, reusable[digest]) for key, metadata, content, digest in records],
            )
            cursor.executemany(
                "DELETE FROM w03_chunks WHERE (doc_id, page, start_offset) = (%s, %s, %s)",
                existing.keys() - keys,
            )
    return len({key[0] for key in keys}), len(keys), len(pending)


def search(connection, client, question, project_id, allowed_projects):
    if project_id not in allowed_projects:
        raise PermissionError("Project is outside the configured search scope.")
    if not question.strip():
        raise ValueError("Search question must not be blank.")
    query_vector = vector_literal(embed(client, [question])[0])
    cursor = connection.execute(
        """
        SELECT doc_id, project_id, source, page, start_offset, end_offset, content,
               1 - (embedding <=> %(vector)s::vector) AS similarity
        FROM w03_chunks
        WHERE project_id = %(project)s
        ORDER BY embedding <=> %(vector)s::vector, doc_id, page, start_offset
        LIMIT %(limit)s
        """,
        {"vector": query_vector, "project": project_id, "limit": TOP_K},
    )
    columns = [column.name for column in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor]
