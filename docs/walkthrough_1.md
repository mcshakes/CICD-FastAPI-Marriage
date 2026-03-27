# FastAPI Blog - Walkthrough Notes (Implementation) - 2026-03-23

This is a “how it currently works” document meant to be reused as a guide for future FastAPI apps.

## What this app is

This repo is a single FastAPI application that serves:

1. HTML pages rendered with **Jinja2** (server-side rendered templates in `templates/`)
2. JSON APIs under the `/api/...` namespace (FastAPI `APIRouter`s in `routers/`)
3. A small JS frontend (ES modules in `static/js/`) that calls the JSON APIs

The app also uses **async SQLAlchemy** with **SQLite** for persistence.

## Folder / module map

Top-level Python modules:

- `main.py`: creates the FastAPI app, mounts static files, wires routers, and defines the HTML “page routes”
- `database.py`: SQLAlchemy async engine/session + `get_db()` dependency
- `models.py`: SQLAlchemy models (`User`, `Post`)
- `schemas.py`: Pydantic request/response models
- `auth.py`: password hashing + JWT encode/decode helpers
- `config.py`: settings loaded from environment variables (`.env`)
- `routers/users.py`: `/api/users...` endpoints (register, login, current user, user CRUD-ish)
- `routers/posts.py`: `/api/posts...` endpoints (post CRUD)

Frontend:

- `templates/*.html`: Jinja2 templates (layout + pages)
- `static/js/auth.js` and `static/js/utils.js`: client auth UI + small helpers
- `static/css/main.css`: styling

## Tooling / dependencies

From `pyproject.toml`, the important runtime dependencies are:

- `fastapi[standard]`: FastAPI + Starlette + standard extras (includes `uvicorn`/etc via “standard” extras)
- `sqlalchemy>=2.0.48`: ORM + query building + relationships
- `aiosqlite>=0.22.1`: async SQLite driver used by SQLAlchemy
- `jinja2>=3.1.6`: template rendering
- `greenlet>=3.3.2`: required by SQLAlchemy in some async execution paths

This repo also includes `uv.lock` and uses `uv` for dev:

```bash
uv run fastapi dev main.py
```

## Application startup (lifespan) + DB schema creation

`main.py` uses a lifespan context manager to create tables at startup.

```python
@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Startup
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    # Shutdown
    await engine.dispose()

app = FastAPI(lifespan=lifespan)
```

**Gotcha:** because this runs `Base.metadata.create_all` on startup, your “first run” behavior is different from later runs. If you change models, you may need to drop/recreate the SQLite DB (there is no migrations setup in this repo).

## Static files and templates

`main.py` mounts:

- `/static` -> `static/`
- `/media` -> `media/` (note: the `media/` directory may not exist yet in your filesystem)

```python
app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/media", StaticFiles(directory="media"), name="media")

templates = Jinja2Templates(directory="templates")
```

If you reference images/CSS in templates, the URLs must match these mounts and the actual filesystem layout.

## Exception handling (API vs pages)

`main.py` customizes error responses based on the request path:

- paths starting with `/api` use FastAPI/Starlette’s built-in JSON handlers
- non-API paths render `templates/error.html` so you get a nice HTML error page

```python
@app.exception_handler(StarletteHTTPException)
async def general_http_exception_handler(
    request: Request,
    exception: StarletteHTTPException,
):
    if request.url.path.startswith("/api"):
        return await http_exception_handler(request, exception)

    message = (
        exception.detail
        if exception.detail
        else "An error occurred. Please check your request and try again."
    )

    return templates.TemplateResponse(
        request,
        "error.html",
        {
            "status_code": exception.status_code,
            "title": exception.status_code,
            "message": message,
        },
        status_code=exception.status_code,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exception: RequestValidationError,
):
    if request.url.path.startswith("/api"):
        return await request_validation_exception_handler(request, exception)

    return templates.TemplateResponse(
        request,
        "error.html",
        {
            "status_code": status.HTTP_422_UNPROCESSABLE_CONTENT,
            "title": status.HTTP_422_UNPROCESSABLE_CONTENT,
            "message": "Invalid request. Please check your input and try again.",
        },
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )
```

## Routers (JSON API)

`main.py` wires routers like this:

```python
app.include_router(users.router, prefix="/api/users", tags=["users"])
app.include_router(posts.router, prefix="/api/posts", tags=["posts"])
```

### Users API (`routers/users.py`)

Key endpoints:

- `POST /api/users` -> register (`create_user`)
- `POST /api/users/token` -> login for JWT (`login_for_access_token`)
- `GET /api/users/me` -> current user from JWT (`get_current_user`)
- `GET /api/users/{user_id}` -> fetch a user
- `GET /api/users/{user_id}/posts` -> list posts by user
- `PATCH /api/users/{user_id}` -> update user
- `DELETE /api/users/{user_id}` -> delete user

Example: login uses `OAuth2PasswordRequestForm` (important for the frontend).

```python
@router.post("/token", response_model=Token)
async def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    # OAuth2PasswordRequestForm uses "username" field, but we treat it as email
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
```

**Gotcha:** `OAuth2PasswordRequestForm` expects `application/x-www-form-urlencoded` *form fields* named `username` and `password`. The backend does not accept JSON here.

### Posts API (`routers/posts.py`)

Key endpoints:

- `GET /api/posts` -> list all posts
- `POST /api/posts` -> create post
- `GET /api/posts/{post_id}` -> get one post
- `PUT /api/posts/{post_id}` -> full update (expects `PostCreate`)
- `PATCH /api/posts/{post_id}` -> partial update (expects `PostUpdate`)
- `DELETE /api/posts/{post_id}` -> delete post

Example: partial update (`PATCH`) uses `model_dump(exclude_unset=True)` so only provided fields change.

```python
update_data = post_data.model_dump(exclude_unset=True)
for field, value in update_data.items():
    setattr(post, field, value)
```

## Models (SQLAlchemy ORM)

`models.py` defines:

- `User` table: `users`
- `Post` table: `posts`
- Relationship: `Post.author` <-> `User.posts`

Highlights:

```python
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    image_file: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        default=None,
    )

    posts: Mapped[list[Post]] = relationship(
        back_populates="author",
        cascade="all, delete-orphan",
    )
```

```python
class Post(Base):
    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    date_posted: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )

    author: Mapped[User] = relationship(back_populates="posts")
```

**Gotcha:** there are no authorization checks in the posts endpoints themselves. The UI currently limits editing/deleting with a temporary `user_id == 1` check (see templates section), but the backend will still allow edits if you call the API directly.

## Schemas (Pydantic)

`schemas.py` is where the request/response shapes live.

Two notable patterns:

- `model_config = ConfigDict(from_attributes=True)` lets Pydantic read ORM attributes/properties (like `User.image_path`)
- separate `PostCreate`, `PostUpdate`, and `PostResponse` schemas control what fields are required/optional

Example:

```python
class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    image_file: str | None
    image_path: str
```

## Auth (password hashing + JWT)

`auth.py` handles:

- password hashing with `pwdlib`
- JWT access token creation + validation
- wiring `OAuth2PasswordBearer`

Key code:

```python
password_hash = PasswordHash.recommended()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/users/token")

def hash_password(password: str) -> str:
    return password_hash.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return password_hash.verify(plain_password, hashed_password)
```

JWT encode:

```python
encoded_jwt = jwt.encode(
    to_encode,
    settings.secret_key.get_secret_value(),
    algorithm=settings.algorithm,
)
```

JWT decode + required claims:

```python
payload = jwt.decode(
    token,
    settings.secret_key.get_secret_value(),
    algorithms=[settings.algorithm],
    options={"require": ["exp", "sub"]},
)
```

**Gotcha (settings):** `config.py` requires `secret_key` and loads from `.env`:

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

There is no `.env` file committed in this repo. If you run the server without creating `.env`, settings validation will fail.

## Frontend flow: templates + JS -> API

### Page routes in `main.py`

The HTML pages are defined in `main.py` and call the DB with `Depends(get_db)`.

Example: home page (`GET /`) loads posts with `selectinload(models.Post.author)`:

```python
result = await db.execute(
    select(models.Post)
    .options(selectinload(models.Post.author))
    .order_by(models.Post.date_posted.desc()),
)
posts = result.scalars().all()
return templates.TemplateResponse(
    request,
    "home.html",
    {"posts": posts, "title": "Home"},
)
```

### Auth UI in `layout.html`

`templates/layout.html` imports the JS module that talks to `/api/users/me`:

```html
<script type="module">
  import { getCurrentUser, logout } from '/static/js/auth.js';
  async function updateAuthUI() {
    const user = await getCurrentUser();
    ...
  }
  document.getElementById('logoutBtn').addEventListener('click', logout);
  updateAuthUI();
</script>
```

And `static/js/auth.js` stores tokens client-side:

```js
const token = localStorage.getItem("access_token");
const response = await fetch("/api/users/me", {
  headers: { Authorization: `Bearer ${token}` },
});
```

**Gotcha:** tokens are stored in `localStorage` (this is common in tutorials, but it is not the most secure option in production apps).

### Login (`templates/login.html`)

Login page sends **form data** (not JSON) to `/api/users/token`:

```js
const response = await fetch('/api/users/token', {
  method: 'POST',
  body: formData,
});
```

Also note the input naming:

- email input has `name="username"` so it maps to `OAuth2PasswordRequestForm.username`
- password input has `name="password"`

### Register (`templates/register.html`)

Register sends JSON to `POST /api/users`:

```js
const userData = {
  username: formData.get('username'),
  email: formData.get('email'),
  password: formData.get('password'),
};

const response = await fetch('/api/users', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(userData),
});
```

### Create/Edit/Delete posts

Temporary shortcut #1: hardcoded `user_id = 1` during “create post”

In `templates/layout.html`, the “New Post” modal posts JSON to `/api/posts`, but also forces:

```js
// TEMPORARY - hardcoded until authorization (Tutorial 11)
postData.user_id = 1;
```

Temporary shortcut #2: editing UI only visible for `post.user_id == 1`

In `templates/post.html`, edit/delete buttons are gated by:

```html
{% if post.user_id == 1 %}
   ... Edit Post / Delete Post ...
{% endif %}
```

**Gotcha:** these are UI-only shortcuts; the API endpoints themselves do not validate ownership or JWT scopes/permissions. If you later implement “real auth”, move ownership checks into the API layer.

### Template endpoint name consistency (important gotcha)

Template routing uses `url_for(...)` with the route “name” registered in FastAPI.

In `main.py`, the “user posts page” route is:

```python
@app.get("/users/{user_id}/posts", include_in_schema=False, name="user_posts")
async def user_posts_page(
    request: Request,
    user_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(select(models.User).where(models.User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    result = await db.execute(
        select(models.Post)
        .options(selectinload(models.Post.author))
        .where(models.Post.user_id == user_id)
        .order_by(models.Post.date_posted.desc()),
    )
    posts = result.scalars().all()
    return templates.TemplateResponse(
        request,
        "user_posts.html",
        {"posts": posts, "user": user, "title": f"{user.username}'s Posts"},
    )
```

But `templates/home.html` links with:

```html
href="{{ url_for('user_posts_page', user_id=post.author.id) }}"
```

That mismatch (`user_posts_page` vs `user_posts`) is the kind of thing that breaks template rendering with a routing “build” error.

**Rule of thumb:** double-check `name="..."` in decorators and ensure templates call the same name.

## Database access pattern (`get_db`)

`database.py` provides an async session dependency:

```python
async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
```

**Gotcha:** in FastAPI, this is used with `Depends(get_db)` in both routers and page routes; you must keep your handler `async` and ensure you `await` SQLAlchemy calls.

## Where to look when you add a feature

If you add a new capability, decide which layer it belongs to:

- “shape validation / response formatting” -> `schemas.py`
- “data persistence” -> `models.py` + `database.py`
- “JWT/password logic” -> `auth.py`
- “API endpoints” -> `routers/*`
- “HTML pages + server-side rendering” -> `templates/*` + page routes in `main.py`
- “client behavior” -> `static/js/*`

## Known missing bits / student checklist

These are things a novice is likely to trip over because they are referenced but not fully “in place” by default:

- Create a `.env` with `secret_key` (required by `config.py`)
- Ensure the `media/` directory exists (because `main.py` mounts `/media`)
- Ensure default images exist at paths referenced by templates/models:
  - templates and `User.image_path` reference `/static/profile_pics/default.jpg`
- Revisit the “hardcoded user_id == 1” shortcuts when implementing real authorization

