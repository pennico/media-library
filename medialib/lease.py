"""A pooled connection held only while the database is used.

The console's pool is small (D15: its few connections are the whole server's database concurrency), so a
request that also calls a provider (a lookup, a cover download, TMDB) must not keep a connection while it
waits on the network. The web server hands such routes a Lease instead of a connection: the first database
call takes a connection from the pool, and release() gives it back before the network call; the next
database call takes one again. Code shared with the CLI and the feeds calls release(conn), which does
nothing for a plain connection.
"""
import psycopg


class Lease:
    def __init__(self, pool, timeout=None):
        self._pool = pool
        self._timeout = timeout
        self._held = None                # (the pool's context manager, the connection)

    def _conn(self):
        if self._held is None:
            cm = self._pool.connection(timeout=self._timeout)
            self._held = (cm, cm.__enter__())
        return self._held[1]

    def __getattr__(self, name):         # execute, transaction, cursor, info...: the connection's
        return getattr(self._conn(), name)

    @property
    def holding(self):
        return self._held is not None

    def release(self):
        if self._held is None:
            return
        cm, conn = self._held
        if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            raise RuntimeError("a connection is released only between transactions")
        self._held = None
        cm.__exit__(None, None, None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self._held is not None:
            cm, self._held = self._held[0], None
            return cm.__exit__(*exc)
        return False


def release(conn):
    """Before a network call: give a leased connection back to the pool (no-op for a plain connection)."""
    if isinstance(conn, Lease):
        conn.release()
