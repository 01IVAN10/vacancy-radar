"""Contract tests: requests generated from the app's own OpenAPI schema.

Schemathesis builds valid and invalid query strings, forms and path
parameters for every operation, and checks that none of them makes the app
fail with a server error. Field errors (400, 422), a refused CSRF token (403),
redirects to the login page and 404s are all fine: a 5xx is not. The requests
are anonymous and carry no CSRF token, so forms are checked only up to the
point where they are refused.

The site is HTML, so responses are not checked against the schema: FastAPI
documents most of them as JSON.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
import schemathesis
from fastapi import FastAPI
from hypothesis import HealthCheck, settings
from schemathesis.checks import not_a_server_error
from sqlalchemy import Engine, NullPool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.support import to_sqlalchemy
from vacancy_radar.db.engine import make_async_engine


@pytest.fixture
def contract_app(committed_database: Engine, test_database_url: str) -> FastAPI:
    """The app with sessions that open a new connection for every request.

    Schemathesis calls the app from an event loop of its own, so the app
    cannot share the test's session or keep pooled connections between calls.
    """
    from vacancy_radar.api.app import create_app

    engine = make_async_engine(to_sqlalchemy(test_database_url), poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def sessions() -> AsyncIterator[AsyncSession]:
        async with maker() as session:
            yield session

    return create_app(sessions=sessions)


@pytest.fixture
def api_schema(contract_app: FastAPI) -> schemathesis.BaseSchema:
    return schemathesis.openapi.from_asgi("/openapi.json", contract_app)


schema = schemathesis.pytest.from_fixture("api_schema")


@schema.parametrize()
@settings(
    max_examples=50,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
def test_no_page_fails_with_a_server_error(case: schemathesis.Case[Any]) -> None:
    response = case.call()

    case.validate_response(response, checks=[not_a_server_error])
