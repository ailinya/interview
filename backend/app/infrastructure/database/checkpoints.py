from contextlib import contextmanager

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url


@contextmanager
def postgres_checkpointer(database_url: str):
    dsn = make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True, prepare_threshold=0, row_factory=dict_row) as conn:
        row = conn.execute("""
            SELECT CASE current_schema() WHEN 'public' THEN 'langgraph'
                   ELSE 'langgraph_' || md5(current_schema()) END AS checkpoint_schema
        """).fetchone()
        schema = row["checkpoint_schema"]
        # Concurrent workers share one migration path even on the first invocation.
        conn.execute("SELECT pg_advisory_lock(hashtext(%s)::bigint)", (f"zhiyu:checkpoint:{schema}",))
        try:
            if schema != "langgraph":
                conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            saver = PostgresSaver(conn)
            saver.setup()
        finally:
            conn.execute("SELECT pg_advisory_unlock(hashtext(%s)::bigint)", (f"zhiyu:checkpoint:{schema}",))
        yield saver
