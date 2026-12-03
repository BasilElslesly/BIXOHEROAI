"""Shared unit-test environment guards.

Unit tests must never touch the production memory database. The production
URL is stripped unless a test explicitly sets its own value.
"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_production_memory(monkeypatch):
    monkeypatch.delenv("BIXOHEROAI_DATABASE_URL", raising=False)
    monkeypatch.delenv("BASILAI_DATABASE_URL", raising=False)
    yield


@pytest.fixture(autouse=True)
def _block_production_connections(monkeypatch):
    """حارس المرحلة C3: منع أي اتصال اختبار لقاعدة الإنتاج — فشل صريح لا صامت.

    يعترف psycopg.connect وAsyncConnection.connect ويوقف أي conninfo يشير
    لقاعدة إنتاج أو لقاعدة بلا اسم اختباري (assert_not_production).
    """
    import psycopg

    from tests.unit.testdb import assert_not_production

    orig_connect = psycopg.connect
    orig_aconnect = psycopg.AsyncConnection.connect

    def _guard(conninfo) -> None:
        if isinstance(conninfo, str):
            assert_not_production(conninfo)
        # conninfo غير نصي (dict/kwargs) يُمرر كما هو — الحارس يشمل النمط الأساسي

    def safe_connect(*args, **kwargs):
        if args:
            _guard(args[0])
        elif "conninfo" in kwargs:
            _guard(kwargs["conninfo"])
        return orig_connect(*args, **kwargs)

    def safe_aconnect(*args, **kwargs):
        if args:
            _guard(args[0])
        elif "conninfo" in kwargs:
            _guard(kwargs["conninfo"])
        return orig_aconnect(*args, **kwargs)

    monkeypatch.setattr(psycopg, "connect", safe_connect)
    monkeypatch.setattr(psycopg.AsyncConnection, "connect", staticmethod(safe_aconnect))
    yield
