import os
import uuid

import psycopg
import pytest
from psycopg import sql


@pytest.fixture
def database(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to enable PostgreSQL integration")
    schema = "test_" + uuid.uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:
        c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        monkeypatch.setenv("DATABASE_URL",psycopg.conninfo.make_conninfo(url,options="-c search_path="+schema))
        monkeypatch.setenv("HMAC_KEY","synthetic"*6)
        monkeypatch.setenv("RESEARCH_TOKEN","test-token")
        try:
            yield
        finally:
            c.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
