import pytest

import models


def get_auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def login(client, email: str, password: str) -> str:
    response = client.post(
        "/api/users/token",
        data={"username": email, "password": password},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


@pytest.mark.asyncio
async def test_login_returns_bearer_token(client, create_user):
    user = await create_user("alice", "alice@example.com", "password123")

    response = client.post(
        "/api/users/token",
        data={"username": user.email, "password": "password123"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["token_type"] == "bearer"
    assert isinstance(data["access_token"], str)
    assert data["access_token"]


@pytest.mark.asyncio
async def test_login_rejects_invalid_password(client, create_user):
    user = await create_user("alice", "alice@example.com", "password123")

    response = client.post(
        "/api/users/token",
        data={"username": user.email, "password": "wrong-password"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_requires_authentication(client):
    response = client.get("/api/users/me")

    assert response.status_code == 401
    assert response.json()["detail"] == "Not authenticated"


def test_me_rejects_invalid_token(client):
    response = client.get(
        "/api/users/me",
        headers=get_auth_headers("this.is.not-a-valid.jwt"),
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or expired token"
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_user_update_forbidden_for_different_user(client, create_user):
    owner = await create_user("owner", "owner@example.com", "password123")
    intruder = await create_user("intruder", "intruder@example.com", "password123")
    intruder_token = login(client, intruder.email, "password123")

    response = client.patch(
        f"/api/users/{owner.id}",
        json={"username": "hacked-name"},
        headers=get_auth_headers(intruder_token),
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Not Authorized to update this user"


@pytest.mark.asyncio
async def test_post_update_forbidden_for_non_owner(client, create_user, db_session_factory):
    owner = await create_user("owner", "owner@example.com", "password123")
    intruder = await create_user("intruder", "intruder@example.com", "password123")
    intruder_token = login(client, intruder.email, "password123")

    async with db_session_factory() as session:
        post = models.Post(
            title="Owner Post",
            content="Top secret",
            user_id=owner.id,
        )
        session.add(post)
        await session.commit()
        await session.refresh(post)
        post_id = post.id

    response = client.put(
        f"/api/posts/{post_id}",
        json={"title": "Changed", "content": "Changed"},
        headers=get_auth_headers(intruder_token),
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Not Authorized to update this post"


@pytest.mark.asyncio
async def test_post_delete_forbidden_for_non_owner(client, create_user, db_session_factory):
    owner = await create_user("owner", "owner@example.com", "password123")
    intruder = await create_user("intruder", "intruder@example.com", "password123")
    intruder_token = login(client, intruder.email, "password123")

    async with db_session_factory() as session:
        post = models.Post(
            title="Owner Post",
            content="Top secret",
            user_id=owner.id,
        )
        session.add(post)
        await session.commit()
        await session.refresh(post)
        post_id = post.id

    response = client.delete(
        f"/api/posts/{post_id}",
        headers=get_auth_headers(intruder_token),
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Not Authorized to delete this post"


@pytest.mark.asyncio
async def test_user_update_allowed_for_self(client, create_user):
    user = await create_user("selfuser", "self@example.com", "password123")
    token = login(client, user.email, "password123")

    response = client.patch(
        f"/api/users/{user.id}",
        json={"username": "selfuser-updated"},
        headers=get_auth_headers(token),
    )

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == user.id
    assert data["username"] == "selfuser-updated"


@pytest.mark.asyncio
async def test_post_update_allowed_for_owner(client, create_user, db_session_factory):
    owner = await create_user("ownerok", "ownerok@example.com", "password123")
    owner_token = login(client, owner.email, "password123")

    async with db_session_factory() as session:
        post = models.Post(
            title="Original Title",
            content="Original content",
            user_id=owner.id,
        )
        session.add(post)
        await session.commit()
        await session.refresh(post)
        post_id = post.id

    response = client.put(
        f"/api/posts/{post_id}",
        json={"title": "Updated Title", "content": "Updated content"},
        headers=get_auth_headers(owner_token),
    )

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == post_id
    assert data["title"] == "Updated Title"
    assert data["content"] == "Updated content"
    assert data["user_id"] == owner.id


@pytest.mark.asyncio
async def test_post_delete_allowed_for_owner(client, create_user, db_session_factory):
    owner = await create_user("deleteowner", "deleteowner@example.com", "password123")
    owner_token = login(client, owner.email, "password123")

    async with db_session_factory() as session:
        post = models.Post(
            title="Delete Me",
            content="Delete content",
            user_id=owner.id,
        )
        session.add(post)
        await session.commit()
        await session.refresh(post)
        post_id = post.id

    delete_response = client.delete(
        f"/api/posts/{post_id}",
        headers=get_auth_headers(owner_token),
    )
    assert delete_response.status_code == 204

    get_response = client.get(f"/api/posts/{post_id}")
    assert get_response.status_code == 404
    assert get_response.json()["detail"] == "Post not found"
