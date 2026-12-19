"""Provenance store: every change any step makes is written here.

One row = one change to one report (or one mapping rule applied to many rows,
when `primaryid` is NULL and `n_rows` holds the count). The attribution engine
and the investigation report read this table to trace a result back to the
reports, rules and AI calls behind it.
"""

LAYERS = ("reporting", "pipeline", "ai")


def init(con):
    con.execute(
        """CREATE TABLE IF NOT EXISTS lineage (
               run      VARCHAR,   -- which pipeline run (base, a benchmark scenario, ...)
               layer    VARCHAR,   -- reporting | pipeline | ai
               step     VARCHAR,   -- e.g. P4_dedup
               rule     VARCHAR,   -- the rule or model that made the change
               primaryid VARCHAR,  -- report affected (NULL for rule-level rows)
               field    VARCHAR,   -- field changed
               old_value VARCHAR,
               new_value VARCHAR,
               n_rows   BIGINT,    -- rows affected (rule-level rows)
               ts       TIMESTAMP DEFAULT current_timestamp)"""
    )


def clear_run(con, run):
    con.execute("DELETE FROM lineage WHERE run = ?", [run])


def log_sql(con, run, layer, step, rule, select_sql, params=None):
    """Insert lineage rows produced by a SELECT returning
    (primaryid, field, old_value, new_value)."""
    assert layer in LAYERS
    con.execute(
        f"""INSERT INTO lineage (run, layer, step, rule, primaryid, field, old_value, new_value, n_rows)
            SELECT ?, ?, ?, ?, primaryid, field, old_value, new_value, 1 FROM ({select_sql})""",
        [run, layer, step, rule] + list(params or []),
    )


def log_rule(con, run, layer, step, rule, n_rows, detail=None):
    con.execute(
        """INSERT INTO lineage (run, layer, step, rule, primaryid, field, old_value, new_value, n_rows)
           VALUES (?, ?, ?, ?, NULL, NULL, NULL, ?, ?)""",
        [run, layer, step, rule, detail, n_rows],
    )


def summary(con, run):
    return con.execute(
        """SELECT layer, step, rule, sum(n_rows) AS rows_changed
           FROM lineage WHERE run = ? GROUP BY ALL ORDER BY layer, step, rule""",
        [run],
    ).df()


def trace(con, run, primaryids):
    """Every recorded change to the given reports, oldest first."""
    if not primaryids:
        return con.execute("SELECT * FROM lineage WHERE false").df()
    return con.execute(
        "SELECT * FROM lineage WHERE run = ? AND primaryid IN (SELECT unnest(?)) ORDER BY ts",
        [run, list(primaryids)],
    ).df()
