CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_name TEXT NOT NULL,
    region TEXT,
    year INTEGER,
    serial_no INTEGER,
    list_name TEXT,
    document_basis TEXT,
    source_url TEXT,
    UNIQUE(org_name, region, year, document_basis)
);

CREATE TABLE IF NOT EXISTS records_dedup (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_name TEXT NOT NULL,
    region TEXT,
    year INTEGER,
    serial_no INTEGER,
    list_name TEXT,
    document_basis TEXT,
    source_url TEXT,
    updated_at TEXT DEFAULT (datetime('now', 'localtime')),
    UNIQUE(org_name, year)
);

CREATE TABLE IF NOT EXISTS source_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    region TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    fetched_at TEXT DEFAULT (datetime('now', 'localtime')),
    UNIQUE(region, title, url)
);

CREATE TABLE IF NOT EXISTS update_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT,
    detail TEXT,
    created_at TEXT DEFAULT (datetime('now', 'localtime'))
);
