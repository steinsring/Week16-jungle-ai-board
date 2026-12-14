-- Enable this on every application connection, before opening a transaction.
PRAGMA foreign_keys = ON;

BEGIN;

CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
    body TEXT NOT NULL CHECK (length(trim(body)) > 0),
    author TEXT NOT NULL CHECK (length(trim(author)) > 0),
    fen TEXT CHECK (fen IS NULL OR length(trim(fen)) > 0),
    played_move_uci TEXT,
    is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- python-chess validates the position and the legality of the move.
    CHECK (played_move_uci IS NULL OR (
        fen IS NOT NULL AND (
            played_move_uci GLOB '[a-h][1-8][a-h][1-8]'
            OR played_move_uci GLOB '[a-h][1-8][a-h][1-8][qrbn]'
        )
    ))
);

CREATE INDEX IF NOT EXISTS posts_latest ON posts(created_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY,
    post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    author TEXT NOT NULL CHECK (length(trim(author)) > 0),
    body TEXT NOT NULL CHECK (length(trim(body)) > 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS comments_by_post ON comments(post_id, created_at, id);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (name = trim(name) AND name <> '')
);

CREATE TABLE IF NOT EXISTS post_tags (
    post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (post_id, tag_id)
);

CREATE INDEX IF NOT EXISTS posts_by_tag ON post_tags(tag_id, post_id);

-- Only successful analyses are cached. References capture the sources at generation time.
CREATE TABLE IF NOT EXISTS ai_analyses (
    id INTEGER PRIMARY KEY,
    post_id INTEGER NOT NULL UNIQUE REFERENCES posts(id) ON DELETE CASCADE,
    analysis_type TEXT NOT NULL CHECK (analysis_type IN ('rag', 'stockfish', 'hybrid')),
    engine_result TEXT CHECK (engine_result IS NULL OR json_valid(engine_result)),
    llm_result TEXT NOT NULL CHECK (json_valid(llm_result)),
    references_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(references_json)),
    model_name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK ((analysis_type = 'rag') = (engine_result IS NULL)),
    CHECK (json_type(references_json) = 'array'),
    CHECK ((analysis_type = 'stockfish') = (json_array_length(references_json) = 0))
);

CREATE TABLE IF NOT EXISTS rag_chunks (
    -- Never reuse a deleted FAISS vector ID when rebuilding chunks.
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    content TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (post_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY,
    post_id INTEGER REFERENCES posts(id) ON DELETE SET NULL,
    user_query TEXT NOT NULL,
    intent TEXT,
    final_answer TEXT,
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'success', 'failed', 'limit_reached')),
    stop_reason TEXT,
    duration_ms INTEGER CHECK (duration_ms >= 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS runs_by_post ON agent_runs(post_id, created_at);

CREATE TABLE IF NOT EXISTS agent_tool_calls (
    id INTEGER PRIMARY KEY,
    -- Direct MCP calls have no agent run. The call ID identifies each one.
    run_id INTEGER REFERENCES agent_runs(id) ON DELETE CASCADE,
    step INTEGER CHECK (step > 0),
    tool_name TEXT NOT NULL,
    arguments_json TEXT NOT NULL CHECK (json_valid(arguments_json)),
    result_json TEXT CHECK (result_json IS NULL OR json_valid(result_json)),
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'failed', 'blocked')),
    error_message TEXT,
    duration_ms INTEGER CHECK (duration_ms >= 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK ((run_id IS NULL) = (step IS NULL)),
    UNIQUE (run_id, step)
);

CREATE INDEX IF NOT EXISTS calls_by_tool ON agent_tool_calls(tool_name, status, created_at);

COMMIT;
