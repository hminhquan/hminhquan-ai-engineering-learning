CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS w03_chunks (
    doc_id text NOT NULL,
    project_id text NOT NULL,
    source text NOT NULL,
    page integer NOT NULL CHECK (page > 0),
    start_offset integer NOT NULL CHECK (start_offset >= 0),
    end_offset integer NOT NULL CHECK (end_offset > start_offset),
    content text NOT NULL,
    content_hash text NOT NULL,
    embedding vector(1536) NOT NULL,
    PRIMARY KEY (doc_id, page, start_offset)
);

CREATE INDEX IF NOT EXISTS w03_chunks_project_idx ON w03_chunks (project_id);
