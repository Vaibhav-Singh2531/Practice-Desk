CREATE TABLE IF NOT EXISTS firms (
    id serial PRIMARY KEY, name text NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id serial PRIMARY KEY, firm int NOT NULL REFERENCES firms,
    email text UNIQUE NOT NULL, password text NOT NULL,
    role text NOT NULL CHECK(role IN ('admin','accountant','client'))
);
CREATE TABLE IF NOT EXISTS sessions (
    token text PRIMARY KEY, member int NOT NULL REFERENCES users,
    expires timestamptz DEFAULT now() + interval '12 hours'
);
CREATE TABLE IF NOT EXISTS clients (
    id serial PRIMARY KEY, firm int NOT NULL REFERENCES firms,
    name text NOT NULL, revision int DEFAULT 0, UNIQUE(firm,name)
);
CREATE TABLE IF NOT EXISTS assignments (
    member int REFERENCES users, client int REFERENCES clients, PRIMARY KEY(member,client)
);
CREATE TABLE IF NOT EXISTS documents (
    id serial PRIMARY KEY, client int NOT NULL REFERENCES clients,
    name text NOT NULL, mime text NOT NULL, digest text NOT NULL,
    original bytea NOT NULL, created timestamptz DEFAULT now(),
    state text DEFAULT 'Queued', stage text DEFAULT 'extraction',
    attempts int DEFAULT 0, modified timestamptz DEFAULT now(),
    error text, result jsonb, pages int, warnings int,
    UNIQUE(client,digest)
);
CREATE INDEX IF NOT EXISTS queue ON documents(state,modified);
CREATE TABLE IF NOT EXISTS passages (
    doc int REFERENCES documents ON DELETE CASCADE,
    page int NOT NULL, section text, body text NOT NULL, terms text[] NOT NULL
);
CREATE INDEX IF NOT EXISTS passage_doc ON passages(doc);
CREATE INDEX IF NOT EXISTS passage_terms ON passages USING gin(terms);
CREATE TABLE IF NOT EXISTS messages (
    id serial PRIMARY KEY, member int REFERENCES users, client int REFERENCES clients,
    question text, response jsonb
);
