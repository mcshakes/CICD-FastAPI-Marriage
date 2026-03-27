# How to handle authorization in a FastAPI app

This guide explains **authorization** in this project: after authentication establishes *who* the user is, the API decides *whether they may perform an action* on a given resource. The implementation here uses **resource ownership** (comparing `current_user.id` to `user_id` / `post.user_id`) and returns **`403 Forbidden`** when the rule fails.

Companion doc: [`Authentication.md`](Authentication.md).

---

## Authentication vs authorization

| Concept | Question | Typical HTTP status |
|--------|----------|---------------------|
| **Authentication** | Is this a valid logged-in user? | `401 Unauthorized` (missing/invalid token) |
| **Authorization** | Is this user allowed to do *this* to *that*? | `403 Forbidden` (known user, not allowed) |

In this codebase, **`CurrentUser`** (from `auth.py`) covers authentication for protected handlers. Authorization rules live **inside** those handlers (and in the UI for better UX).

---

## Pattern: require login, then check ownership

1. Add `current_user: CurrentUser` to the route signature so unauthenticated calls fail with **401** before your logic runs.
2. Load the target row (post, user profile, etc.).
3. Compare IDs (or roles, if you add them later).
4. If the comparison fails, raise **`HTTPException(403, ...)`**.

`CurrentUser` is defined as:

```python
CurrentUser = Annotated[models.User, Depends(get_current_user)]
```

---

## Authorizing post mutations (`routers/posts.py`)

Posts belong to a user via `Post.user_id`. After login, **create** uses the authenticated user’s id (no client-supplied `user_id` in `PostCreate`):

```python
@router.post("", response_model=PostResponse, status_code=status.HTTP_201_CREATED)
async def create_post(
    post: PostCreate,
    current_user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    new_post = models.Post(
        title=post.title,
        content=post.content,
        user_id=current_user.id,
    )
    db.add(new_post)
    await db.commit()
    await db.refresh(new_post, attribute_names=["author"])
    return new_post
```

**Update (full or partial)** and **delete** require that the post’s author matches the current user:

```python
if post.user_id != current_user.id:
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Not Authorized to update this post",
    )
```

The same check appears in `update_post_partial` and `delete_post`.

**PUT** (`update_post_full`) updates only title and content; ownership is enforced, so another user cannot change the post even if they guess the `post_id`.

**Reads** (`GET /api/posts`, `GET /api/posts/{post_id}`) remain public in this app—authorization is only applied to **mutations**.

---

## Authorizing user profile mutations (`routers/users.py`)

Users may **update or delete only their own account**. The path parameter `user_id` must match `current_user.id`:

```python
@router.patch("/{user_id}", response_model=UserPrivate)
async def update_user(
    user_id: int,
    user_update: UserUpdate,
    current_user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not Authorized to update this user",
        )
    ...
```

```python
@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: int,
    current_user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not Authorized to delete this user",
        )
    ...
```

**Gotcha:** `GET /api/users/{user_id}` is still public (by design here). If you need “private profiles,” add `CurrentUser` and your own rules.

---

## UI authorization (optional but recommended for UX)

The **API** must enforce rules (users can always call your API with `curl`). The **browser UI** can hide buttons so people are not confused.

### Example: post page (`templates/post.html`)

The edit/delete block is hidden until the client confirms the logged-in user’s `id` matches `post.user_id`:

```javascript
const postUserId = {{ post.user_id }};

async function checkOwnership() {
    const user = await getCurrentUser();
    if (user && user.id === postUserId) {
        document.getElementById('postActions').classList.remove('d-none');
    }
}
```

API calls send the Bearer token and handle **401** (re-login) and **403** (not allowed):

```javascript
if (response.status === 403) {
    document.getElementById('errorMessage').textContent =
        'You are not authorized to edit this post.';
    ...
}
```

### Example: create post (`templates/layout.html`)

Before `POST /api/posts`, the script checks for a token and sends `Authorization: Bearer …`. A **401** response redirects to `/login`.

---

## Extending beyond “owner only”

This app does **not** implement admin roles or scopes. A common next step:

1. Add a `role` (or `is_admin`) column on `User`.
2. After `current_user: CurrentUser`, check `current_user.role == "admin"` for specific routes.
3. Or embed roles in the JWT claims at login and read them in a custom dependency (trade-offs: token staleness vs DB hit on every request).

Keep **401** for “not logged in / bad token” and **403** for “logged in but not permitted.”

---

## Authorization checklist for a new FastAPI app

1. List which routes are **public**, **authenticated only**, or **authenticated + restricted**.
2. Add `current_user: CurrentUser` (or a stricter dependency) on restricted routes.
3. Compare `current_user` to the resource (or role) and raise **403** on failure.
4. Mirror important rules in the UI for clarity, but **never** rely on the UI alone.
5. Return consistent `detail` strings and status codes so clients (and your JS) can branch on `401` vs `403`.
