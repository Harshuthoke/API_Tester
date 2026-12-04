-- PostgreSQL Schema Introspection Queries
-- Run these in pgAdmin or psql to inspect the payments_demo database schema

-- ============================================================
-- 1. LIST ALL TABLES
-- ============================================================
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
ORDER BY table_name;

-- ============================================================
-- 2. TABLE COMMENT (for a specific table)
-- ============================================================
-- Replace 'users' with your table name
SELECT obj_description(c.oid) AS comment
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relname = 'users' AND n.nspname = 'public';

-- ============================================================
-- 3. COLUMNS FOR A TABLE
-- ============================================================
-- Replace 'users' with your table name
SELECT
    column_name,
    data_type,
    is_nullable,
    column_default,
    character_maximum_length,
    numeric_precision,
    numeric_scale
FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'users'
ORDER BY ordinal_position;

-- ============================================================
-- 4. PRIMARY KEY FOR A TABLE
-- ============================================================
-- Replace 'users' with your table name
SELECT kcu.column_name
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON tc.constraint_name = kcu.constraint_name
WHERE tc.table_schema = 'public'
    AND tc.table_name = 'users'
    AND tc.constraint_type = 'PRIMARY KEY'
ORDER BY kcu.ordinal_position;

-- ============================================================
-- 5. FOREIGN KEYS FOR A TABLE
-- ============================================================
-- Replace 'users' with your table name
SELECT
    kcu.column_name,
    ccu.table_name AS foreign_table_name,
    ccu.column_name AS foreign_column_name,
    tc.constraint_name
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON tc.constraint_name = kcu.constraint_name
JOIN information_schema.constraint_column_usage ccu
    ON tc.constraint_name = ccu.constraint_name
WHERE tc.table_schema = 'public'
    AND tc.table_name = 'users'
    AND tc.constraint_type = 'FOREIGN KEY';

-- ============================================================
-- 6. UNIQUE CONSTRAINTS FOR A TABLE
-- ============================================================
-- Replace 'users' with your table name
SELECT
    kcu.column_name,
    tc.constraint_name
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON tc.constraint_name = kcu.constraint_name
WHERE tc.table_schema = 'public'
    AND tc.table_name = 'users'
    AND tc.constraint_type = 'UNIQUE'
ORDER BY tc.constraint_name, kcu.ordinal_position;

-- ============================================================
-- 7. COLUMN COMMENTS FOR A TABLE
-- ============================================================
-- Replace 'users' with your table name
SELECT a.attname AS column_name, pg_catalog.col_description(c.oid, a.attnum) AS comment
FROM pg_class c
JOIN pg_attribute a ON a.attrelid = c.oid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relname = 'users' AND n.nspname = 'public' AND a.attnum > 0 AND NOT a.attisdropped;

-- ============================================================
-- 8. ROW COUNT ESTIMATE FOR A TABLE
-- ============================================================
-- Replace 'users' with your table name
SELECT reltuples::bigint AS estimate FROM pg_class WHERE relname = 'users';

-- ============================================================
-- 9. ALL FOREIGN KEYS IN DATABASE (for Relationships section)
-- ============================================================
SELECT
    tc.table_name,
    kcu.column_name,
    ccu.table_name AS foreign_table_name,
    ccu.column_name AS foreign_column_name,
    tc.constraint_name
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON tc.constraint_name = kcu.constraint_name
JOIN information_schema.constraint_column_usage ccu
    ON tc.constraint_name = ccu.constraint_name
WHERE tc.table_schema = 'public'
    AND tc.constraint_type = 'FOREIGN KEY'
ORDER BY tc.table_name, kcu.ordinal_position;

-- ============================================================
-- 10. COMPLETE TABLE INFO (all in one query per table)
-- ============================================================
-- This gives you columns, PK, FK, uniques, comments all at once
-- Replace 'users' with your table name

WITH cols AS (
    SELECT
        c.column_name,
        c.data_type,
        c.is_nullable = 'YES' AS nullable,
        c.column_default,
        c.character_maximum_length,
        c.numeric_precision,
        c.numeric_scale,
        pg_catalog.col_description(pgc.oid, c.ordinal_position) AS comment
    FROM information_schema.columns c
    JOIN pg_class pgc ON pgc.relname = c.table_name
    JOIN pg_namespace pgn ON pgn.oid = pgc.relnamespace
    WHERE c.table_schema = 'public'
        AND c.table_name = 'users'
        AND pgn.nspname = 'public'
),
pk AS (
    SELECT kcu.column_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
        ON tc.constraint_name = kcu.constraint_name
    WHERE tc.table_schema = 'public'
        AND tc.table_name = 'users'
        AND tc.constraint_type = 'PRIMARY KEY'
),
fk AS (
    SELECT
        kcu.column_name,
        ccu.table_name AS foreign_table,
        ccu.column_name AS foreign_column,
        tc.constraint_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
        ON tc.constraint_name = kcu.constraint_name
    JOIN information_schema.constraint_column_usage ccu
        ON tc.constraint_name = ccu.constraint_name
    WHERE tc.table_schema = 'public'
        AND tc.table_name = 'users'
        AND tc.constraint_type = 'FOREIGN KEY'
),
uq AS (
    SELECT
        tc.constraint_name,
        array_agg(kcu.column_name ORDER BY kcu.ordinal_position) AS columns
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
        ON tc.constraint_name = kcu.constraint_name
    WHERE tc.table_schema = 'public'
        AND tc.table_name = 'users'
        AND tc.constraint_type = 'UNIQUE'
    GROUP BY tc.constraint_name
)
SELECT
    cols.*,
    CASE WHEN pk.column_name IS NOT NULL THEN true ELSE false END AS is_primary_key,
    fk.foreign_table,
    fk.foreign_column,
    fk.constraint_name AS fk_constraint,
    uq.constraint_name AS uq_constraint
FROM cols
LEFT JOIN pk ON cols.column_name = pk.column_name
LEFT JOIN fk ON cols.column_name = fk.column_name
LEFT JOIN uq ON cols.column_name = ANY(uq.columns)
ORDER BY cols.ordinal_position;

-- ============================================================
-- 11. TABLE COMMENTS FOR ALL TABLES
-- ============================================================
SELECT
    c.relname AS table_name,
    obj_description(c.oid) AS comment
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
    AND c.relkind = 'r'
ORDER BY c.relname;

-- ============================================================
-- 12. ROW COUNTS FOR ALL TABLES
-- ============================================================
SELECT
    c.relname AS table_name,
    c.reltuples::bigint AS estimated_rows
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
    AND c.relkind = 'r'
ORDER BY c.reltuples DESC;