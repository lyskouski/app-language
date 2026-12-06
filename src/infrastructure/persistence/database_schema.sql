-- Tlum Application Database Schema
-- SQLite database for vocabulary learning app

-- Language pairs and learning paths
CREATE TABLE IF NOT EXISTS language_pairs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    locale_from TEXT NOT NULL,
    locale_to TEXT NOT NULL,
    name TEXT NOT NULL,
    logo_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(locale_from, locale_to)
);

-- Vocabulary items for each language pair
CREATE TABLE IF NOT EXISTS vocabulary_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    language_pair_id INTEGER NOT NULL,
    origin TEXT NOT NULL,
    translation TEXT NOT NULL,
    sound_path TEXT,
    image_path TEXT,
    category TEXT,
    difficulty_level INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (language_pair_id) REFERENCES language_pairs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_vocab_language_pair ON vocabulary_items(language_pair_id);
CREATE INDEX IF NOT EXISTS idx_vocab_origin ON vocabulary_items(origin);

-- User learning progress for each vocabulary item
CREATE TABLE IF NOT EXISTS learning_progress (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vocabulary_item_id INTEGER NOT NULL,
    user_id TEXT DEFAULT 'default',  -- For future multi-user support
    correct_count INTEGER DEFAULT 0,
    incorrect_count INTEGER DEFAULT 0,
    difficulty_score REAL DEFAULT 0.5,  -- 0.0 (easy) to 1.0 (hard)
    last_studied_at TIMESTAMP,
    study_count INTEGER DEFAULT 0,
    mastery_level INTEGER DEFAULT 0,  -- 0-5 scale
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (vocabulary_item_id) REFERENCES vocabulary_items(id) ON DELETE CASCADE,
    UNIQUE(vocabulary_item_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_progress_vocab ON learning_progress(vocabulary_item_id);
CREATE INDEX IF NOT EXISTS idx_progress_difficulty ON learning_progress(difficulty_score);
CREATE INDEX IF NOT EXISTS idx_progress_last_studied ON learning_progress(last_studied_at);

-- ML character embeddings cache (for vocabulary profiler)
CREATE TABLE IF NOT EXISTS ml_embeddings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    character TEXT UNIQUE NOT NULL,
    embedding_vector BLOB NOT NULL,  -- Serialized numpy array
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Available languages
CREATE TABLE IF NOT EXISTS languages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    locale TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    logo_path TEXT,
    is_active INTEGER DEFAULT 1,
    display_order INTEGER DEFAULT 0
);

-- Game configurations
CREATE TABLE IF NOT EXISTS game_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    language_pair_id INTEGER NOT NULL,
    category_name TEXT NOT NULL,
    vocabulary_source TEXT NOT NULL,  -- Vocabulary category for games (e.g., 'verbs', 'dictionary', 'numbers', 'articulation')
    icon_path TEXT,
    display_order INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    FOREIGN KEY (language_pair_id) REFERENCES language_pairs(id) ON DELETE CASCADE,
    UNIQUE(language_pair_id, category_name)
);

-- Texts imported for reading practice (game "Reading"), scoped to a category
CREATE TABLE IF NOT EXISTS reading_texts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    format TEXT NOT NULL,             -- Source document format (e.g., 'txt')
    source_name TEXT,                 -- Original file name
    content TEXT NOT NULL,            -- Extracted plain text
    position INTEGER DEFAULT 0,       -- Last opened page
    page_count INTEGER DEFAULT 0,     -- Number of reader pages
    pages_read INTEGER DEFAULT 0,     -- Furthest page reached (1-based, 0 = never opened)
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (category_id) REFERENCES game_categories(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_reading_texts_category ON reading_texts(category_id);


-- Database metadata and versioning
CREATE TABLE IF NOT EXISTS db_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Insert initial metadata
INSERT OR REPLACE INTO db_metadata (key, value) VALUES ('schema_version', '1.0');
INSERT OR REPLACE INTO db_metadata (key, value) VALUES ('created_at', datetime('now'));

-- Seed default languages
INSERT OR REPLACE INTO languages (locale, name, logo_path, is_active, display_order) VALUES
    ('EN', 'English', 'assets/images/language/en.png', 1, 1),
    ('DE', 'Deutsch', 'assets/images/language/de.png', 1, 2),
    ('FR', 'Français', 'assets/images/language/fr.png', 1, 3),
    ('BE', 'Беларуская', 'assets/images/language/be.png', 1, 4),
    ('RU', 'Русский', 'assets/images/language/ru.png', 1, 5),
    ('UK', 'Українська', 'assets/images/language/uk.png', 1, 6),
    ('PL', 'Polski', 'assets/images/language/pl.png', 1, 7),
    ('PT-PT', 'Português (Portugal)', 'assets/images/language/pt_pt.png', 1, 8),
    ('PT-BR', 'Português (Brasil)', 'assets/images/language/pt_br.png', 1, 9),
    ('ES', 'Español', 'assets/images/language/es.png', 1, 10),
    ('IT', 'Italiano', 'assets/images/language/it.png', 1, 11),
    ('NL', 'Nederlands', 'assets/images/language/nl.png', 1, 12),
    ('CS', 'Čeština', 'assets/images/language/cs.png', 1, 13),
    ('RO', 'Română', 'assets/images/language/ro.png', 1, 14),
    ('TR', 'Türkçe', 'assets/images/language/tr.png', 1, 15),
    ('AZ', 'Azərbaycan dili', 'assets/images/language/az.png', 1, 16),
    ('UZ', 'Oʻzbekcha', 'assets/images/language/uz.png', 1, 17),
    ('ID', 'Bahasa Indonesia', 'assets/images/language/id.png', 1, 18),
    ('ZH-CN', '简体中文', 'assets/images/language/zh_cn.png', 1, 19),
    ('ZH-TW', '繁體中文', 'assets/images/language/zh_tw.png', 1, 20),
    ('JA', '日本語', 'assets/images/language/ja.png', 1, 21),
    ('KO', '한국어', 'assets/images/language/ko.png', 1, 22),
    ('HI', 'हिन्दी', 'assets/images/language/hi.png', 1, 23),
    ('FA', 'فارسی', 'assets/images/language/fa.png', 1, 24),
    ('AR', 'العربية', 'assets/images/language/ar.png', 1, 25),
    ('KA', 'ქართული', 'assets/images/language/ka.png', 1, 26);

-- Seed demo content (fresh installations only, once)
-- Existing installations with own language pairs are marked as seeded and skipped;
-- a deleted demo pair is not recreated on the next start.
INSERT OR IGNORE INTO db_metadata (key, value)
    SELECT 'demo_seeded', 'skipped' WHERE EXISTS (SELECT 1 FROM language_pairs);

INSERT INTO language_pairs (locale_from, locale_to, name, logo_path)
    SELECT 'EN', 'PL', 'EN-PL (English - Polski)', ''
    WHERE NOT EXISTS (SELECT 1 FROM db_metadata WHERE key = 'demo_seeded');

INSERT INTO game_categories (language_pair_id, category_name, vocabulary_source, display_order, is_active)
    SELECT id, 'Demo', 'Demo', 0, 1 FROM language_pairs
    WHERE locale_from = 'EN' AND locale_to = 'PL'
      AND NOT EXISTS (SELECT 1 FROM db_metadata WHERE key = 'demo_seeded');

-- 10 long Polish words (origin: target language, translation: native language)
INSERT INTO vocabulary_items (language_pair_id, origin, translation, category)
    SELECT lp.id, w.origin, w.translation, 'Demo'
    FROM language_pairs lp, (
        SELECT 'rzeczywistość' AS origin, 'reality' AS translation
        UNION ALL SELECT 'przedsiębiorstwo', 'enterprise'
        UNION ALL SELECT 'odpowiedzialność', 'responsibility'
        UNION ALL SELECT 'bezpieczeństwo', 'safety'
        UNION ALL SELECT 'społeczeństwo', 'society'
        UNION ALL SELECT 'zainteresowanie', 'interest'
        UNION ALL SELECT 'przyzwyczajenie', 'habit'
        UNION ALL SELECT 'wykształcenie', 'education'
        UNION ALL SELECT 'niespodziewanie', 'unexpectedly'
        UNION ALL SELECT 'nieprawdopodobny', 'improbable'
    ) w
    WHERE lp.locale_from = 'EN' AND lp.locale_to = 'PL'
      AND NOT EXISTS (SELECT 1 FROM db_metadata WHERE key = 'demo_seeded');

INSERT OR IGNORE INTO db_metadata (key, value) VALUES ('demo_seeded', 'done');
