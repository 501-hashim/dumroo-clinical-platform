import os
import uuid
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from dotenv import load_dotenv

from .pipeline import process, sources

load_dotenv()


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=6)


def migrate(conn):
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(74918561)")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_versions(version text PRIMARY KEY)")
        migrations = Path(__file__).resolve().parents[1] / "database" / "migrations"
        if not (migrations / "001.sql").is_file():
            raise FileNotFoundError("Missing database/migrations. Run from a full project checkout.")
        for path in sorted(migrations.glob("*.sql")):
            if not conn.execute("SELECT 1 FROM schema_versions WHERE version=%s",(path.name,)).fetchone():
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_versions VALUES (%s)",(path.name,))


def ingest(folder, mapping, family):
    paths = sources(folder,mapping)
    dataset, run = uuid.uuid4(), uuid.uuid4()
    with connect() as conn:
        migrate(conn)
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",(family,))
            conn.execute("""INSERT INTO datasets SELECT %s,%s,coalesce(max(version),0)+1
                FROM datasets WHERE family=%s""",(dataset,family,family))
            conn.execute("INSERT INTO pipeline_runs(id,dataset_id,status) VALUES (%s,%s,'loading')",(run,dataset))
        try:
            with conn.transaction(), conn.cursor() as cur:
                def emit(batch):
                    for table, rows in batch.items():
                        with cur.copy(sql.SQL("COPY {} FROM STDIN").format(sql.Identifier(table))) as stream:
                            for row in rows:
                                stream.write_row(row)
                reports = process(paths,run,dataset,emit)
                cur.execute("ANALYZE patients, conditions, medications, medication_ingredients, observations")
                cur.executemany("INSERT INTO data_quality_statistics VALUES (%s,%s,%s)",
                                [(run,t,Jsonb(report)) for t,report in reports.items()])
                cur.execute("UPDATE pipeline_runs SET status='ready' WHERE id=%s",(run,))
        except Exception:
            with conn.transaction():
                conn.execute("UPDATE pipeline_runs SET status='failed' WHERE id=%s",(run,))
            conn.commit()
            raise RuntimeError("Ingestion failed; run " + str(run)) from None
    return dataset,run,reports
