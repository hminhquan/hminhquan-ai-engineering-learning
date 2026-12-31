CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS w7_chunks(
 project text, doc text, page int, pos int, source text NOT NULL, content text NOT NULL,
 embedding vector(1536) NOT NULL, mode text, PRIMARY KEY(project,doc,page,pos,mode));
CREATE TABLE IF NOT EXISTS w7_reports(
 id uuid PRIMARY KEY, project text NOT NULL, run_id uuid UNIQUE NOT NULL,
 version int NOT NULL CHECK(version>0), body jsonb NOT NULL,
 state text NOT NULL CHECK(state IN ('draft','awaiting_review','approved','rejected')),
 reviewer text, UNIQUE(id,version), CHECK((state IN ('approved','rejected'))=(reviewer IS NOT NULL)));
CREATE TABLE IF NOT EXISTS w7_events(
 seq bigserial PRIMARY KEY, report uuid REFERENCES w7_reports, actor text NOT NULL,
 step text NOT NULL, trace uuid NOT NULL, at timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS w7_inbox(
 report uuid PRIMARY KEY, version int NOT NULL, payload jsonb NOT NULL,
 FOREIGN KEY(report,version) REFERENCES w7_reports(id,version));
ALTER TABLE w7_reports ADD COLUMN IF NOT EXISTS sprint integer;
ALTER TABLE w7_events ADD COLUMN IF NOT EXISTS detail jsonb;
ALTER TABLE w7_events ADD COLUMN IF NOT EXISTS state text;
