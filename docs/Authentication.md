# How to set up authentication in a FastAPI app

This guide walks through the patterns used in this project: **password hashing**, **JWT access tokens**, **OAuth2-style login** (`OAuth2PasswordRequestForm`), and a reusable **`get_current_user`** dependency. Use it as a template for other FastAPI apps.

---

## What “authentication” means here

**Authentication** answers: *who is this caller?*  
In this app, the server trusts a **Bearer JWT** sent on protected requests. The token was issued only after the user proved identity with email + password at `/api/users/token`.

**Authorization** (who may do what) is covered separately in [`Authorization.md`](Authorization.md).

---

## Prerequisites

- Python 3.13+ (see `.python-version`).
- Dependencies include FastAPI, SQLAlchemy, `pwdlib`, `PyJWT`, and `pydantic-settings` (see `pyproject.toml` / `uv.lock`).
- A `.env` file with at least:

```env
SECRET_KEY=your-long-random-secret
```

`config.py` loads this via Pydantic Settings:

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )

    secret_key: SecretStr
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30


settings = Settings()
```

**Gotcha:** never commit real secrets. Keep `.env` out of version control.

---

## Step 1: Store only password *hashes* in the database

Never store plaintext passwords. This project uses **`pwdlib`** in `auth.py`:

```python
password_hash = PasswordHash.recommended()

def hash_password(password: str) -> str:
    return password_hash.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return password_hash.verify(plain_password, hashed_password)
```

Registration (`POST /api/users` in `routers/users.py`) saves `password_hash=hash_password(user.password)` on the `User` model.

---

## Step 2: Issue JWTs after a successful login

### 2a Encode the token

`create_access_token` puts claims (including `sub` and `exp`) and signs with your secret:

```python
def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(UTC) + expires_delta
    else:
        expire = datetime.now(UTC) + timedelta(
            minutes=settings.access_token_expire_minutes,
        )
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(
        to_encode,
        settings.secret_key.get_secret_value(),
        algorithm=settings.algorithm,
    )
    return encoded_jwt
```

This project uses **`sub`** to hold the user’s numeric id as a string (easy to parse later).

### 2b Expose a token endpoint with `OAuth2PasswordRequestForm`

FastAPI’s **`OAuth2PasswordRequestForm`** expects **form-encoded** fields named **`username`** and **`password`**. This app uses the `username` field for **email** (a common convention when the OAuth2 spec’s name does not match your domain):

```python
@router.post("/token", response_model=Token)
async def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(
        select(models.User).where(
            func.lower(models.User.email) == form_data.username.lower(),
        ),
    )
    user = result.scalars().first()

    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
    access_token = create_access_token(
        data={"sub": str(user.id)},
        expires_delta=access_token_expires,
    )
    return Token(access_token=access_token, token_type="bearer")
```

**Gotchas:**

- Do **not** send JSON to this endpoint; send `FormData` / `application/x-www-form-urlencoded`.
- Use a **generic** error message for bad login so you do not leak whether an email exists.

The response shape is defined in `schemas.py`:

```python
class Token(BaseModel):
    access_token: str
    token_type: str
```

---

## Step 3: Accept Bearer tokens on protected routes

### 3a Wire `OAuth2PasswordBearer`

In `auth.py`:

```python
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/users/token")
```

`tokenUrl` is used by OpenAPI/Swagger as the “login” URL. It should match how your app mounts the users router (here, `main.py` uses `prefix="/api/users"`, so the full path is `/api/users/token`).

### 3b Decode and validate the JWT

```python
def verify_access_token(token: str) -> str | None:
    try:
        payload = jwt.decode(
            token,
            settings.secret_key.get_secret_value(),
            algorithms=[settings.algorithm],
            options={"require": ["exp", "sub"]},
        )
    except jwt.InvalidTokenError:
        return None
    else:
        return payload.get("sub")
```

Requiring **`exp`** and **`sub`** avoids accepting malformed tokens.

---

## Step 4: Turn a token into a `User` with a dependency

`get_current_user` is an **`async` dependency**: it runs on every route that declares `CurrentUser`. It loads the user from the database so handlers work with a real `models.User` instance.

```python
async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> models.User:
    user_id = verify_access_token(token)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id_int = int(user_id)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    result = await db.execute(
        select(models.User).where(models.User.id == user_id_int),
    )
    user = result.scalars().first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user

CurrentUser = Annotated[models.User, Depends(get_current_user)]
```

**Why `CurrentUser`?** It is shorthand: any endpoint parameter typed as `CurrentUser` automatically requires a valid Bearer token and injects the `User`.

Example — `GET /api/users/me`:

```python
@router.get("/me", response_model=UserPrivate)
async def get_current_user(current_user: CurrentUser):
    return current_user
```

**Gotcha:** route parameter name `get_current_user` shadows the imported dependency function name in this file; the dependency still works because FastAPI resolves `CurrentUser` → `Depends(get_current_user)`. Renaming the route handler (e.g. `read_me`) can reduce confusion.

---

## Step 5: Call protected APIs from the browser

### Login: form POST, then store the token

`templates/login.html` posts **`FormData`** to `/api/users/token` and stores `access_token` in **`localStorage`**:

```javascript
const response = await fetch('/api/users/token', {
  method: 'POST',
  body: formData,
});
```

The email field uses `name="username"` so it maps to `OAuth2PasswordRequestForm.username`.

### Authenticated fetch: `Authorization: Bearer …`

`static/js/auth.js` loads the current user by calling `/api/users/me` with the token:

```javascript
const response = await fetch("/api/users/me", {
  headers: {
    Authorization: `Bearer ${token}`,
  },
});
```

Any mutating API in this project that uses `CurrentUser` expects the same header (see `templates/layout.html` for create-post, `templates/post.html` for edit/delete).

**Security note:** `localStorage` is fine for learning; production apps often prefer **httpOnly cookies** to reduce XSS token theft. The server-side JWT validation pattern stays the same.

---

## Step 6: Quick checklist for a new FastAPI app

1. Add settings for `secret_key`, algorithm, and token lifetime (`config.py`).
2. Hash passwords at registration; verify at login (`auth.py` + user router).
3. Add `POST .../token` using `OAuth2PasswordRequestForm`.
4. Implement `create_access_token` / `verify_access_token`.
5. Add `OAuth2PasswordBearer` + `get_current_user` + a `CurrentUser` alias.
6. Inject `CurrentUser` on routes that require a logged-in user.
7. From the client, send `Authorization: Bearer <token>` on those routes.

For **who may change which resource**, continue to [`Authorization.md`](Authorization.md).
