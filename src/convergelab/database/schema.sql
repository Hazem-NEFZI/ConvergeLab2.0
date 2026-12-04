-- ConvergeLab local SQLite schema (version 1).  All data stay on the local disk.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- A case = frozen physical model + as-submitted numerical settings.
CREATE TABLE IF NOT EXISTS cases (
    case_id       TEXT PRIMARY KEY,
    family        TEXT NOT NULL,          -- calculation family, e.g. "block", "ring", or user-defined
    group_id      TEXT NOT NULL,          -- base model; all variants of a base model stay in one data split
    solver        TEXT NOT NULL,
    spec_json     TEXT,                   -- benchmark CaseSpec (NULL for imported models)
    deck_path     TEXT,                   -- original input (never modified)
    deck_sha256   TEXT,
    physics_hash  TEXT,                   -- hash of the frozen physics (excludes numerical settings)
    provenance    TEXT NOT NULL,          -- "generated-benchmark" | "imported" | ...
    created_at    TEXT NOT NULL
);

-- One execution (or imported log) for a case.
CREATE TABLE IF NOT EXISTS attempts (
    attempt_id        TEXT PRIMARY KEY,
    case_id           TEXT NOT NULL REFERENCES cases(case_id),
    action_id         TEXT NOT NULL,      -- "baseline", catalogue action, or "reference_fine"/"reference_finer"
    purpose           TEXT NOT NULL,      -- "baseline" | "matrix" | "reference" | "policy" | "import"
    mode              TEXT NOT NULL,      -- "full_rerun" | "restart" | "log_import"
    run_dir           TEXT,
    input_sha256      TEXT,
    process_completed INTEGER NOT NULL,
    solver_converged  INTEGER NOT NULL,
    return_code       INTEGER,
    timed_out         INTEGER NOT NULL DEFAULT 0,
    wall_time_s       REAL,
    cpu_time_s        REAL,
    queue_time_s      REAL,               -- scheduler queue time, never charged as compute
    created_at        TEXT NOT NULL,
    UNIQUE (case_id, action_id, purpose)
);

CREATE TABLE IF NOT EXISTS signatures (
    attempt_id   TEXT PRIMARY KEY REFERENCES attempts(attempt_id),
    category     TEXT NOT NULL,
    signature    TEXT NOT NULL            -- JSON FailureSignature (features with source/missing reason)
);

CREATE TABLE IF NOT EXISTS verifications (
    attempt_id      TEXT PRIMARY KEY REFERENCES attempts(attempt_id),
    state           TEXT NOT NULL,        -- verification_passed | verification_failed |
                                          -- converged_verification_incomplete | not_applicable
    result          TEXT NOT NULL,        -- JSON VerificationResult (all checks)
    tolerances_hash TEXT
);

-- Per-case reference solution (two refined runs) used by verification.
CREATE TABLE IF NOT EXISTS reference_solutions (
    case_id    TEXT PRIMARY KEY REFERENCES cases(case_id),
    reliable   INTEGER NOT NULL,
    data       TEXT NOT NULL              -- JSON: travel/force history, final force/energy, sensitivity
);

CREATE TABLE IF NOT EXISTS experiments (
    experiment_id TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    config        TEXT NOT NULL,
    config_hash   TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    results       TEXT
);

-- Every policy decision, including abstentions and stops, with its rationale.
CREATE TABLE IF NOT EXISTS decisions (
    experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
    policy        TEXT NOT NULL,
    case_id       TEXT NOT NULL REFERENCES cases(case_id),
    seq           INTEGER NOT NULL,
    kind          TEXT NOT NULL,          -- "run" | "abstain" | "stop"
    action_id     TEXT,
    rationale     TEXT NOT NULL,          -- JSON
    outcome       TEXT,                   -- verification state of the resulting attempt
    cost_s        REAL,
    PRIMARY KEY (experiment_id, policy, case_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_attempts_case ON attempts(case_id);
CREATE INDEX IF NOT EXISTS idx_cases_group ON cases(group_id);
