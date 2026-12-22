"""Read a consistent data-only snapshot. Load only into an empty staging DB."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re

from psycopg import sql

from scripts.profile_delivery import DeliveryError, line
from scripts.seed_layout import BUDGET, TABLES

STAGE_NAME = re.compile(r"spyboxd_stage_[0-9a-f]{16}")
SEED_ROLE = "spyboxd_seed"


def _layout(conn):
    conn.execute("SET LOCAL search_path = pg_catalog, public")
    conn.execute("SET LOCAL TIME ZONE 'UTC'")
    conn.execute("SET LOCAL DateStyle TO 'ISO, YMD'")
    conn.execute("SET LOCAL extra_float_digits = 3")
    conn.execute("SET LOCAL row_security = off")
    if conn.execute("SHOW client_encoding").fetchone()[0] != "UTF8":
        raise DeliveryError("UTF-8 database connection required.")
    tables = conn.execute("""
        SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace
        AND relkind IN ('r','p','m','f')
    """).fetchall()
    if {t for t, in tables} != set(TABLES):
        raise DeliveryError("Unexpected database tables; check migrations.")
    description = conn.execute("""
        SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod),
               a.attnotnull, a.attidentity::text, a.attgenerated::text,
               a.attnum = ANY(i.indkey),
               pg_get_serial_sequence('public.' || quote_ident(c.relname), a.attname)
        FROM pg_class c JOIN pg_attribute a ON c.oid = a.attrelid
        JOIN pg_index i ON i.indrelid = c.oid AND i.indisprimary
        WHERE c.relnamespace = 'public'::regnamespace
          AND a.attnum > 0 AND NOT a.attisdropped AND c.relkind = 'r'
        ORDER BY c.relname COLLATE "C", a.attname COLLATE "C"
    """).fetchall()
    cols, keys, sequences = {}, {}, {}
    for table, field, _, _, _, generated, pk, seq in description:
        if table not in TABLES or generated:
            raise DeliveryError("Unexpected generated column.")
        cols.setdefault(table, []).append(field)
        if pk:
            keys.setdefault(table, []).append(field)
        if seq:
            if table in sequences or not re.fullmatch(r"public\.[a-z_0-9]+", seq):
                raise DeliveryError("Unexpected ID allocator.")
            sequences[table] = (seq[7:], field)
    if set(keys) != set(TABLES):
        raise DeliveryError("Expected primary key on every table.")
    version = conn.execute("SELECT version_num FROM public.alembic_version").fetchall()
    if len(version) != 1:
        raise DeliveryError("Expected a single migrated revision.")
    digest = hashlib.sha256(line({"version": version}))
    for row in description:
        digest.update(line({"column": row}))
    return digest.hexdigest(), cols, keys, sequences


def _fields(names):
    return sql.SQL(", ").join(map(sql.Identifier, names))


def _export_table(conn, table, columns, keys, dest=None):
    query = sql.SQL("COPY (SELECT {} FROM {} ORDER BY {}) TO STDOUT").format(
        _fields(columns), sql.Identifier("public", table), _fields(keys))
    size, rows, digest = 0, 0, hashlib.sha256()
    with conn.cursor().copy(query) as stream:
        for chunk in stream:
            size += len(chunk)
            if size > BUDGET:
                raise DeliveryError("Snapshot exceeds limits.")
            rows += bytes(chunk).count(b"\n")
            digest.update(chunk)
            if dest is not None:
                dest.write(chunk)
    return [size, digest.hexdigest(), rows]


def export_database(conn, root: Path) -> dict:
    """Caller supplies an idle local connection. Never changes the source."""
    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    schema, cols, keys, sequences = _layout(conn)
    files, states, size = {}, {}, 0
    for table in TABLES:
        filename = table + ".copy"
        with (root / filename).open("xb") as dest:
            files[filename] = _export_table(conn, table, cols[table], keys[table], dest)
        size += files[filename][0]
        if size > BUDGET:
            raise DeliveryError("Snapshot exceeds limits.")
    for table, (sequence, _) in sequences.items():
        states[table] = list(conn.execute(sql.SQL("SELECT last_value, is_called FROM {}").format(
            sql.Identifier("public", sequence))).fetchone())
    return {"schema": schema, "sequences": states, "files": files}


def _copy_table(conn, table, fields, source):
    dest = sql.Identifier("pg_temp", "seed_profiles") if table == "profiles" else sql.Identifier("public", table)
    query = sql.SQL("COPY {} ({}) FROM STDIN").format(dest, _fields(fields))
    with conn.cursor().copy(query) as stream:
        while chunk := source.read(1024**2):
            stream.write(chunk)


def load_empty(conn, root: Path, header: dict):
    """Data only. SQL comes exclusively from this module and the local schema."""
    name, user, admin, local = conn.execute("""
        SELECT current_database(), current_user, rolsuper OR rolcreatedb OR rolcreaterole,
               inet_server_addr() IS NULL OR inet_server_addr() IN ('127.0.0.1'::inet,'::1'::inet)
        FROM pg_roles WHERE rolname = current_user
    """).fetchone()
    if not STAGE_NAME.fullmatch(name) or user != SEED_ROLE or admin or not local:
        raise DeliveryError("Expected the dedicated, local, non-admin staging target.")
    _load_empty(conn, root, header)


def _load_empty(conn, root: Path, header: dict):
    conn.execute("SET LOCAL lock_timeout = '5s'")
    schema, cols, keys, sequences = _layout(conn)
    if schema != header["schema"] or sequences.keys() != header["sequences"].keys():
        raise DeliveryError("Source and destination schemas differ.")
    for table in TABLES:
        relation = sql.Identifier("public", table)
        conn.execute(sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(relation))
        if table != "alembic_version" and conn.execute(
                sql.SQL("SELECT 1 FROM {} LIMIT 1").format(relation)).fetchone():
            raise DeliveryError("Target must be empty. No replacement is supported.")
    # Break the one FK cycle without disabling constraints, triggers or checks.
    conn.execute("CREATE TEMP TABLE seed_profiles ON COMMIT DROP AS TABLE public.profiles WITH NO DATA")
    for table in TABLES:
        if table == "alembic_version":
            continue
        with (root / (table + ".copy")).open("rb") as source:
            _copy_table(conn, table, cols[table], source)
        if table == "profiles":
            fields = [field for field in cols[table] if field != "last_profile_sync_id"]
            conn.execute(sql.SQL("INSERT INTO public.profiles ({0}) SELECT {0} FROM pg_temp.seed_profiles")
                         .format(_fields(fields)))
        if table == "profile_syncs":
            conn.execute("""
                UPDATE public.profiles p SET last_profile_sync_id = src.last_profile_sync_id
                FROM pg_temp.seed_profiles src WHERE p.id = src.id
            """)
    for table in TABLES:
        if _export_table(conn, table, cols[table], keys[table]) != header["files"][table + ".copy"]:
            raise DeliveryError("Table verification failed; rolling back.")
    for table, (sequence, field) in sequences.items():
        last, called = header["sequences"][table]
        highest = conn.execute(sql.SQL("SELECT max({}) FROM {}").format(
            sql.Identifier(field), sql.Identifier("public", table))).fetchone()[0]
        next_id = max(last + int(called), (highest or 0) + 1)
        # Unlike setval(), RESTART participates in rollback. IDs generated
        # explicitly on the source can also be higher than its sequence.
        conn.execute(sql.SQL("ALTER SEQUENCE {} RESTART WITH {}").format(
            sql.Identifier("public", sequence), sql.Literal(next_id)))
