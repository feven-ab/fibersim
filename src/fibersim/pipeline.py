"""Build data/processed/fibersim.duckdb by running sql/*.sql in order."""
from __future__ import annotations

import duckdb

from fibersim.data import DB_PATH, PROCESSED, RAW, ROOT


# Tables the simulator reads at runtime. They're exported to small parquet files so the app
# and calibration run from committed files, without the DuckDB database or raw FCC/Census data.
RUNTIME_TABLES = ("tract_agents_seed", "market_build_age")


def build_db() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(str(DB_PATH))
    for sql_file in sorted((ROOT / "sql").glob("*.sql")):
        sql = sql_file.read_text()
        sql = sql.replace("{RAW}", RAW.as_posix()).replace("{PROCESSED}", PROCESSED.as_posix())
        con.execute(sql)
        print(f"  ran {sql_file.name}")
    return con


def export_runtime_tables(con: duckdb.DuckDBPyConnection) -> None:
    for t in RUNTIME_TABLES:
        out = PROCESSED / f"{t}.parquet"
        con.execute(f"COPY {t} TO '{out.as_posix()}' (FORMAT PARQUET)")
        print(f"  wrote {out.name}")


if __name__ == "__main__":
    con = build_db()
    export_runtime_tables(con)
    con.close()
