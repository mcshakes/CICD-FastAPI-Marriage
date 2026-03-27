from collections.abc import AsyncGenerator
from pathlib import Path
import sys

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.append(str(Path(__file__).resolve().parents[1]))

import models
from auth import hash_password
from database import Base, get_db
from main import app


TEST_DATABASE_URL = "sqlite+aiosqlite:///./test_blog.db"

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
)
TestingSessionLocal = async_sessionmaker(
    test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@pytest_asyncio.fixture(autouse=True)
async def clean_database() -> AsyncGenerator[None, None]:
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield


async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
    async with TestingSessionLocal() as session:
        yield session


@pytest.fixture
def client() -> TestClient:
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def db_session_factory():
    return TestingSessionLocal


@pytest_asyncio.fixture
async def create_user() -> AsyncGenerator:
    async def _create_user(
        username: str,
        email: str,
        password: str,
    ) -> models.User:
        async with TestingSessionLocal() as session:
            user = models.User(
                username=username,
                email=email,
                password_hash=hash_password(password),
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
            return user

    yield _create_user
