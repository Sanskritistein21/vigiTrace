"""Load one FAERS quarterly ASCII release into DuckDB.

FAERS ASCII files are '$'-delimited with a header row. Every table links to
DEMO through primaryid (= caseid + caseversion). All columns are loaded as text
first ("raw" tables) so that nothing is silently converted; typed, cleaned
views are built later by the pipeline, and every change is logged there.
"""
import glob
import os

import duckdb

TABLES = ["DEMO", "DRUG", "REAC", "OUTC", "RPSR", "THER", "INDI"]


def find_file(data_dir, table, quarter):
    """Find e.g. DEMO26Q3.txt, tolerating upload prefixes such as 'ab12-DEMO26Q3.txt'."""
    hits = sorted(glob.glob(os.path.join(data_dir, f"*{table}{quarter}.txt")))
    if not hits:
        raise FileNotFoundError(f"No file for {table}{quarter} in {data_dir}")
    return hits[0]


def load(db_path, data_dir, quarter="26Q3"):
    con = duckdb.connect(db_path)
    for t in TABLES:
        path = find_file(data_dir, t, quarter)
        con.execute(f"DROP TABLE IF EXISTS raw_{t.lower()}")
        con.execute(
            f"""CREATE TABLE raw_{t.lower()} AS
                SELECT * FROM read_csv(?, delim='$', header=true, all_varchar=true,
                                       quote='', escape='', null_padding=true,
                                       ignore_errors=false)""",
            [path],
        )
    # Cases FDA asks users to delete (one caseid per line)
    dele = sorted(glob.glob(os.path.join(data_dir, f"*DELETE{quarter}.txt")))
    con.execute("DROP TABLE IF EXISTS raw_deleted")
    if dele:
        con.execute(
            """CREATE TABLE raw_deleted AS
               SELECT DISTINCT trim(column0) AS caseid
               FROM read_csv(?, header=false, all_varchar=true, delim='|')
               WHERE trim(column0) <> ''""",
            [dele[0]],
        )
    else:
        con.execute("CREATE TABLE raw_deleted (caseid VARCHAR)")
    counts = {t: con.execute(f"SELECT count(*) FROM raw_{t.lower()}").fetchone()[0] for t in TABLES}
    counts["DELETED"] = con.execute("SELECT count(*) FROM raw_deleted").fetchone()[0]
    con.close()
    return counts


if __name__ == "__main__":
    import sys
    print(load(sys.argv[1], sys.argv[2]))
