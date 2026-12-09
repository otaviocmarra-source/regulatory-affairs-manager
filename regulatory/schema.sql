CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS manufacturers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    country TEXT NOT NULL,
    identifier TEXT NOT NULL DEFAULT '',
    site TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    risk_class TEXT NOT NULL CHECK (risk_class IN ('III', 'IV')),
    category TEXT NOT NULL,
    manufacturer_id INTEGER NOT NULL REFERENCES manufacturers(id),
    status TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS processes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    subject TEXT NOT NULL,
    process_number TEXT NOT NULL DEFAULT '',
    registration TEXT NOT NULL DEFAULT '',
    expediente TEXT NOT NULL DEFAULT '',
    protocol_date TEXT NOT NULL DEFAULT '',
    registration_expiry TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS anvisa_holders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    cnpj TEXT NOT NULL UNIQUE,
    afe TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    technical_lead TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS anvisa_options (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('technical_name', 'registration_status')),
    label TEXT NOT NULL,
    normalized TEXT NOT NULL,
    UNIQUE (kind, normalized)
);
CREATE TABLE IF NOT EXISTS anvisa_registrations (
    product_id INTEGER PRIMARY KEY REFERENCES products(id),
    holder_id INTEGER REFERENCES anvisa_holders(id),
    technical_name_id INTEGER REFERENCES anvisa_options(id),
    registration_status_id INTEGER REFERENCES anvisa_options(id),
    registration_number TEXT NOT NULL DEFAULT '',
    process_number TEXT NOT NULL DEFAULT '',
    valid_from TEXT NOT NULL DEFAULT '',
    valid_until TEXT NOT NULL DEFAULT '',
    official_url TEXT NOT NULL DEFAULT '',
    models TEXT NOT NULL DEFAULT '',
    ifu_dispatches TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_anvisa_registration_number
    ON anvisa_registrations(registration_number) WHERE registration_number <> '';
CREATE TABLE IF NOT EXISTS anvisa_registration_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    actor TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    source TEXT NOT NULL,
    changes TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS requirements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    process_id INTEGER NOT NULL REFERENCES processes(id),
    title TEXT NOT NULL,
    received TEXT NOT NULL DEFAULT '',
    due TEXT NOT NULL,
    status TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS certificates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    manufacturer_id INTEGER NOT NULL REFERENCES manufacturers(id),
    identifier TEXT NOT NULL,
    scope TEXT NOT NULL,
    issued TEXT NOT NULL DEFAULT '',
    expiry TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS chapters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    position INTEGER NOT NULL CHECK (position > 0),
    name TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    UNIQUE(product_id, position)
);
CREATE TABLE IF NOT EXISTS checklist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chapter_id INTEGER NOT NULL REFERENCES chapters(id),
    title TEXT NOT NULL,
    reference TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pendente',
    reviewer TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    UNIQUE(product_id, kind, title)
);
CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id),
    revision INTEGER NOT NULL CHECK (revision > 0),
    version TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    content BLOB NOT NULL,
    locations TEXT NOT NULL,
    notice TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    UNIQUE(document_id, revision),
    UNIQUE(document_id, version)
);
CREATE TABLE IF NOT EXISTS annexes (
    chapter_id INTEGER NOT NULL REFERENCES chapters(id),
    version_id INTEGER NOT NULL REFERENCES versions(id),
    PRIMARY KEY(chapter_id, version_id)
);
CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    field TEXT NOT NULL,
    severity TEXT NOT NULL,
    suggestion TEXT NOT NULL,
    version_a INTEGER NOT NULL REFERENCES versions(id),
    version_b INTEGER NOT NULL REFERENCES versions(id),
    location_a TEXT NOT NULL,
    location_b TEXT NOT NULL,
    excerpt_a TEXT NOT NULL,
    excerpt_b TEXT NOT NULL,
    fingerprint TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'A revisar',
    reviewer TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT '',
    review_notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS labels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    presentation TEXT NOT NULL,
    market TEXT NOT NULL DEFAULT 'Brasil',
    issuer TEXT NOT NULL DEFAULT '',
    udi_di TEXT NOT NULL DEFAULT '',
    udi_pi TEXT NOT NULL DEFAULT '',
    version_id INTEGER REFERENCES versions(id),
    status TEXT NOT NULL,
    reviewer TEXT NOT NULL DEFAULT '',
    review_date TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    UNIQUE(product_id, presentation, market)
);
CREATE TABLE IF NOT EXISTS laws (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    identifier TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    url TEXT NOT NULL,
    published TEXT NOT NULL DEFAULT '',
    effective TEXT NOT NULL DEFAULT '',
    ended TEXT NOT NULL DEFAULT '',
    verified TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS law_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    law_id INTEGER NOT NULL REFERENCES laws(id),
    captured_at TEXT NOT NULL,
    snapshot TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_process_product ON processes(product_id);
CREATE INDEX IF NOT EXISTS idx_requirements_due ON requirements(due);
CREATE INDEX IF NOT EXISTS idx_versions_document ON versions(document_id);
CREATE INDEX IF NOT EXISTS idx_findings_product ON findings(product_id, status);

CREATE UNIQUE INDEX IF NOT EXISTS idx_products_code_case ON products(lower(code));
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('Administrador', 'Editor', 'Revisor', 'Consulta')),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    session_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS browser_sessions (
    token_hash TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    account_version INTEGER NOT NULL,
    issued BIGINT NOT NULL,
    last_seen BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_limits (
    name TEXT PRIMARY KEY,
    failures INTEGER NOT NULL,
    valid_until INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS account_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER REFERENCES accounts(id),
    actor_id INTEGER REFERENCES accounts(id),
    action TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS product_grants (
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    PRIMARY KEY (account_id, product_id)
);
CREATE TABLE IF NOT EXISTS knowledge (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    applicability TEXT NOT NULL,
    body TEXT NOT NULL,
    law_id INTEGER REFERENCES laws(id),
    source_url TEXT NOT NULL DEFAULT '',
    edition TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    knowledge_id INTEGER NOT NULL REFERENCES knowledge(id),
    snapshot TEXT NOT NULL,
    captured_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analysis_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    mode TEXT NOT NULL,
    instruction TEXT NOT NULL,
    sources TEXT NOT NULL,
    limitations TEXT NOT NULL,
    engine TEXT NOT NULL,
    author_id INTEGER REFERENCES accounts(id),
    analyst TEXT NOT NULL,
    prior_id INTEGER REFERENCES analysis_runs(id),
    process_id INTEGER REFERENCES processes(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analysis_points (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES analysis_runs(id),
    classification TEXT NOT NULL,
    nature TEXT NOT NULL,
    summary TEXT NOT NULL,
    justification TEXT NOT NULL,
    impact TEXT NOT NULL,
    correction TEXT NOT NULL,
    question TEXT NOT NULL,
    norm TEXT NOT NULL,
    evidence TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'A revisar',
    reviewer TEXT NOT NULL DEFAULT '',
    justification_review TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS analysis_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    point_id INTEGER NOT NULL REFERENCES analysis_points(id),
    action TEXT NOT NULL,
    author_id INTEGER REFERENCES accounts(id),
    author TEXT NOT NULL,
    notes TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS communications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    manufacturer_id INTEGER NOT NULL REFERENCES manufacturers(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    process_id INTEGER REFERENCES processes(id),
    direction TEXT NOT NULL,
    purpose TEXT NOT NULL,
    subject TEXT NOT NULL,
    language TEXT NOT NULL,
    tone TEXT NOT NULL,
    message TEXT NOT NULL,
    portuguese TEXT NOT NULL,
    related_points TEXT NOT NULL,
    due TEXT NOT NULL DEFAULT '',
    occurred TEXT NOT NULL,
    author_id INTEGER REFERENCES accounts(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS communication_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    communication_id INTEGER NOT NULL REFERENCES communications(id),
    point_id INTEGER REFERENCES analysis_points(id),
    assessment TEXT NOT NULL,
    notes TEXT NOT NULL,
    author TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    purpose TEXT NOT NULL,
    account_id INTEGER REFERENCES accounts(id),
    day TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS synthetic_versions (
    version_id INTEGER PRIMARY KEY REFERENCES versions(id)
);
CREATE TABLE IF NOT EXISTS demo_records (
    entity TEXT NOT NULL,
    record_id INTEGER NOT NULL,
    PRIMARY KEY (entity, record_id)
);
CREATE TABLE IF NOT EXISTS removed_records (
    entity TEXT NOT NULL,
    record_id INTEGER NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL,
    removed_at TEXT NOT NULL,
    PRIMARY KEY (entity, record_id)
);
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    name TEXT NOT NULL,
    objective TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT '',
    started TEXT NOT NULL DEFAULT '',
    deadline TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS activities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    process_id INTEGER REFERENCES processes(id),
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT '',
    due TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_projects_product ON projects(product_id);
CREATE INDEX IF NOT EXISTS idx_activities_project_due ON activities(project_id, due);
CREATE TABLE IF NOT EXISTS invitations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('Administrador', 'Editor', 'Revisor', 'Consulta')),
    product_ids TEXT NOT NULL,
    code_hash TEXT NOT NULL UNIQUE,
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    accepted_at TEXT NOT NULL DEFAULT '',
    revoked_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS training_assets (
    slug TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    roles TEXT NOT NULL,
    position INTEGER NOT NULL,
    mime TEXT NOT NULL DEFAULT '',
    video BLOB,
    captions TEXT NOT NULL DEFAULT '',
    hidden INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0, 1)),
    updated_by INTEGER REFERENCES accounts(id),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS form_versions (
    module TEXT NOT NULL,
    revision INTEGER NOT NULL,
    structure TEXT NOT NULL,
    actor TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    restored_from INTEGER,
    PRIMARY KEY (module, revision)
);
CREATE TABLE IF NOT EXISTS form_values (
    module TEXT NOT NULL,
    record_id INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    values_json TEXT NOT NULL,
    origins TEXT NOT NULL,
    PRIMARY KEY (module, record_id)
);
CREATE TABLE IF NOT EXISTS form_attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    module TEXT NOT NULL,
    record_id INTEGER NOT NULL,
    criterion TEXT NOT NULL,
    filename TEXT NOT NULL,
    content BLOB NOT NULL,
    saved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS calendar_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER REFERENCES products(id),
    title TEXT NOT NULL,
    due TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS chatgpt_clients (
    client_id TEXT PRIMARY KEY,
    redirect_uri TEXT NOT NULL,
    created_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS chatgpt_grants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    account_version INTEGER NOT NULL,
    client_id TEXT NOT NULL,
    scopes TEXT NOT NULL,
    created_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    revoked_at BIGINT
);
CREATE TABLE IF NOT EXISTS chatgpt_codes (
    code_hash TEXT PRIMARY KEY,
    grant_id INTEGER NOT NULL REFERENCES chatgpt_grants(id),
    redirect_uri TEXT NOT NULL,
    challenge TEXT NOT NULL,
    resource TEXT NOT NULL,
    expires_at BIGINT NOT NULL,
    used_at BIGINT
);
CREATE TABLE IF NOT EXISTS chatgpt_tokens (
    token_hash TEXT PRIMARY KEY,
    grant_id INTEGER NOT NULL REFERENCES chatgpt_grants(id),
    resource TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('access', 'refresh')),
    expires_at BIGINT NOT NULL,
    used_at BIGINT
);
CREATE TABLE IF NOT EXISTS chatgpt_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    grant_id INTEGER REFERENCES chatgpt_grants(id),
    action TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chatgpt_grants_account ON chatgpt_grants(account_id, expires_at);

CREATE TABLE IF NOT EXISTS product_models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    name TEXT NOT NULL,
    code TEXT NOT NULL DEFAULT '',
    presentation TEXT NOT NULL DEFAULT '',
    gtin TEXT NOT NULL DEFAULT '',
    udi TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS manufacturing_sites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    manufacturer_id INTEGER NOT NULL REFERENCES manufacturers(id),
    name TEXT NOT NULL,
    legal_name TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    identifier TEXT NOT NULL DEFAULT '',
    activities TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS site_products (
    site_id INTEGER NOT NULL REFERENCES manufacturing_sites(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    PRIMARY KEY (site_id, product_id)
);
CREATE TABLE IF NOT EXISTS cbpf_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    manufacturer_id INTEGER NOT NULL REFERENCES manufacturers(id),
    site_id INTEGER REFERENCES manufacturing_sites(id),
    process_number TEXT NOT NULL DEFAULT '',
    expediente TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL,
    request_type TEXT NOT NULL DEFAULT '',
    protocol_date TEXT NOT NULL DEFAULT '',
    request_status TEXT NOT NULL DEFAULT '',
    queue_position TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    official_url TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS manufacturer_profiles (
    manufacturer_id INTEGER PRIMARY KEY REFERENCES manufacturers(id),
    city TEXT NOT NULL DEFAULT '',
    province TEXT NOT NULL DEFAULT '',
    postal_code TEXT NOT NULL DEFAULT '',
    website TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS assistant_conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    title TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assistant_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES assistant_conversations(id),
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assistant_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES assistant_conversations(id),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    operation TEXT NOT NULL,
    data_json TEXT NOT NULL,
    baseline_json TEXT NOT NULL,
    state TEXT NOT NULL,
    provider TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT '',
    record_url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE TABLE IF NOT EXISTS assistant_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    conversation_id INTEGER NOT NULL REFERENCES assistant_conversations(id),
    proposal_id INTEGER REFERENCES assistant_proposals(id),
    operation TEXT NOT NULL,
    outcome TEXT NOT NULL,
    provider TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS siwc_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issuer TEXT NOT NULL,
    client_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    verified_email TEXT NOT NULL DEFAULT '',
    linked_at TEXT NOT NULL,
    UNIQUE (issuer, client_id, subject),
    UNIQUE (issuer, client_id, account_id)
);
CREATE TABLE IF NOT EXISTS siwc_sessions (
    token_hash TEXT PRIMARY KEY REFERENCES browser_sessions(token_hash) ON DELETE CASCADE,
    link_id INTEGER NOT NULL REFERENCES siwc_links(id) ON DELETE CASCADE,
    provider_sid TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS siwc_transactions (
    state_hash TEXT PRIMARY KEY,
    browser_hash TEXT NOT NULL,
    session_hash TEXT,
    account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
    client_id TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('login', 'link', 'plan')),
    verifier TEXT NOT NULL,
    nonce TEXT NOT NULL,
    expires_at BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_siwc_transactions_expiry ON siwc_transactions(expires_at);
CREATE TABLE IF NOT EXISTS siwc_confirmations (
    confirmation_hash TEXT PRIMARY KEY,
    browser_hash TEXT NOT NULL,
    session_hash TEXT NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    client_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    verified_email TEXT NOT NULL,
    provider_sid TEXT NOT NULL,
    expires_at BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_siwc_confirmations_expiry ON siwc_confirmations(expires_at);
CREATE TABLE IF NOT EXISTS siwc_plan_grants (
    link_id INTEGER PRIMARY KEY REFERENCES siwc_links(id) ON DELETE CASCADE,
    account_version INTEGER NOT NULL,
    encrypted_tokens TEXT NOT NULL,
    access_expires_at BIGINT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS page_versions (
    route TEXT NOT NULL,
    revision INTEGER NOT NULL,
    content TEXT NOT NULL,
    actor_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    actor_name TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    restored_from INTEGER,
    PRIMARY KEY (route, revision)
);
CREATE TABLE IF NOT EXISTS editor_drafts (
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    subject TEXT NOT NULL,
    payload TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (account_id, subject)
);
CREATE TABLE IF NOT EXISTS record_drafts (
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    subject TEXT NOT NULL,
    payload TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (account_id, subject)
);

CREATE TABLE IF NOT EXISTS tracking_imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    digest TEXT NOT NULL UNIQUE,
    filename TEXT NOT NULL,
    created_at TEXT NOT NULL,
    actor_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    summary TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tracking_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('national','international','materials','requirements','events')),
    payload TEXT NOT NULL,
    provenance TEXT,
    import_id INTEGER REFERENCES tracking_imports(id),
    revision INTEGER NOT NULL DEFAULT 1,
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tracking_records_kind ON tracking_records(kind, archived, id);

CREATE TABLE IF NOT EXISTS tracking_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id INTEGER NOT NULL REFERENCES tracking_records(id),
    revision INTEGER NOT NULL,
    action TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    actor_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    actor_name TEXT NOT NULL,
    before_data TEXT,
    after_data TEXT NOT NULL,
    detail TEXT,
    UNIQUE (record_id, revision)
);
CREATE INDEX IF NOT EXISTS tracking_history_record ON tracking_history(record_id, id DESC);

CREATE TABLE IF NOT EXISTS tracking_configuration (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payload TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    actor_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    actor_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tracking_access (
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    product_key TEXT NOT NULL,
    PRIMARY KEY(account_id, product_key)
);
