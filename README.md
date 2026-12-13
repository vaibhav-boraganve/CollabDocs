# CollabDocs API

Backend API for **CollabDocs**, a simplified Notion / Google Docs: users create workspaces,
invite collaborators with roles, write versioned documents, tag them, leave threaded comments,
and every important change is recorded in an audit log. API-only, built with Django REST Framework
and PostgreSQL. Postman is the client.

**Demo video:** _add your Loom / Google Drive link here_

---

## Tech stack

| | |
|---|---|
| Language | Python 3.12 |
| Framework | Django 5.2 LTS, Django REST Framework 3.16 |
| Database | PostgreSQL (tested on 18) |
| Auth | DRF token authentication (`Authorization: Token <key>`) |

---

## Setup

### 1. Prerequisites

- Python 3.10+ (3.12 recommended)
- PostgreSQL running locally

### 2. Clone and install

```bash
git clone <your-repo-url> CollabDocs
cd CollabDocs
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Create the database

```bash
createdb collabdocs
# or: psql -U postgres -c "CREATE DATABASE collabdocs;"
```

### 4. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env` and fill in your values. Credentials are never hardcoded; `config/settings.py` reads them from the environment.

| Variable | Description |
|---|---|
| `DJANGO_SECRET_KEY` | Django secret key (generate one with the command in `.env.example`) |
| `DJANGO_DEBUG` | `True` for local development |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hosts, e.g. `localhost,127.0.0.1` |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL connection |

### 5. Apply migrations

```bash
python manage.py migrate
```

All migrations are committed and apply cleanly on an empty database.

(Optional) create an admin user for `/admin/`:

```bash
python manage.py createsuperuser
```

### 6. Run the server

```bash
python manage.py runserver
```

The API is served at `http://127.0.0.1:8000/api/`. Every request prints a line from the custom middleware:

```
[REQUEST] PUT /api/documents/4f1c.../ -> 200 (38.41 ms)
```

### 7. Run the tests

```bash
python manage.py test tests
```

The suite has 46 API tests. They cover every endpoint, role permissions, transaction rollbacks, the signal, the middleware, and constant query counts on list endpoints (no N+1).

---

## Using the Postman collection

1. Import `CollabDocs.postman_collection.json` (repository root) into Postman.
2. Start the server. `base_url` defaults to `http://127.0.0.1:8000`.
3. Run the folders top to bottom, or click **Run collection**. Requests save tokens and IDs
   (`token`, `workspace_id`, `document_id`, ...) into collection variables for later requests. A random `run_id` keeps usernames unique, so you can re-run the collection.

The collection has 50 requests in the folders **Users, Workspaces, Documents, Comments, Tags, Audit Logs**. Every POST/PUT/PATCH has a sample body, and every request has status-code assertions. It includes the error cases (400, 403, 404, 409) and both rollback demos.

Auth is set at collection level: `Authorization: Token {{token}}` (Alice, the owner). Some requests override it with `{{bob_token}}` (editor) or `{{carol_token}}` (viewer) to show role-based permissions.

---

## Data model

All primary keys are `UUIDField(primary_key=True, default=uuid.uuid4, editable=False)`. All enums use `TextChoices`.

| Model | Key fields | Notes |
|---|---|---|
| `User` (`apps/users`) | username, email (unique), bio | Custom user model (`AUTH_USER_MODEL`) |
| `Workspace` | name, description, owner → User, is_active (default `True`) | `members` M2M through `WorkspaceMember`; DELETE is a soft delete |
| `WorkspaceMember` | workspace, user, role (`admin` / `editor` / `viewer`) | `UniqueConstraint(fields=['workspace','user'], name='unique_workspace_member')` |
| `Document` | workspace, title, content, status (`draft` / `published` / `archived`), created_by, last_edited_by | `post_save` signal writes an AuditLog |
| `DocumentVersion` | document, version_number, title, content, status, change_note, edited_by | `version_number = document.versions.count() + 1`, unique per document |
| `Comment` | document, author, parent → self, content, is_resolved | `parent = ForeignKey('self', null=True, blank=True, on_delete=SET_NULL, related_name='replies')` |
| `Tag` | name (unique, lower-case), documents ↔ Document | `ManyToManyField` (`tag.documents.add(doc)` / `doc.tags.add(tag)`) |
| `AuditLog` | actor, action (`created` / `updated` / `deleted`), model_name, object_id, workspace, changes (JSON), timestamp | Written by the signal and inside each service's atomic block |

### Roles

| Action | admin | editor | viewer |
|---|:-:|:-:|:-:|
| View workspace, documents, versions, stats | ✓ | ✓ | ✓ |
| Comment | ✓ | ✓ | ✓ |
| Create / edit documents, change tags | ✓ | ✓ | |
| Delete document | ✓ | creator only | |
| Update / delete workspace, add members | ✓ | | |
| Resolve / delete others' comments | ✓ | | |

Non-members get `404` for workspace resources, because the querysets are scoped to the user's workspaces. Members without the required role get `403` with a message naming the role they need.

---

## API endpoints

Base path: `/api/`. All endpoints except register and login require `Authorization: Token <key>`.

### Users

| Method | Path | Description |
|---|---|---|
| POST | `/users/` | Register (public); returns `{user, token}` |
| POST | `/users/login/` | Log in with username or email (public); returns `{user, token}` |
| GET / PATCH | `/users/me/` | Current user's profile (`workspace_count` via `SerializerMethodField`) |
| GET | `/users/?search=&joined_after=&joined_before=` | Search users (Q OR across username/email/name) |
| GET | `/users/{id}/` | User detail |

### Workspaces

| Method | Path | Description |
|---|---|---|
| POST | `/workspaces/` | Create. Owner becomes admin; optional `members: [{email, role}]`; all in one `transaction.atomic()` |
| GET | `/workspaces/?name=&is_active=&role=&created_after=&created_before=` | List my workspaces (annotated `member_count`, `document_count`, `current_user_role`) |
| GET | `/workspaces/{id}/` | Detail with memberships |
| PUT / PATCH | `/workspaces/{id}/` | Update (admin) |
| DELETE | `/workspaces/{id}/` | Soft delete, sets `is_active=False` (admin) |
| GET | `/workspaces/{id}/members/?role=` | List members |
| POST | `/workspaces/{id}/members/` | Add member `{user_id \| email, role}` (admin). **409** if already a member |
| GET | `/workspaces/{id}/stats/` | Aggregations: members by role, documents by status, comments, versions, top contributors, top tags |

### Documents

| Method | Path | Description |
|---|---|---|
| POST | `/documents/` | Create document + version 1 + tags (+ signal AuditLog) atomically |
| GET | `/documents/?search=&workspace=&status=&tag=&created_by=&created_after=&created_before=&updated_after=&updated_before=&ordering=` | List with filters; `search` uses Q objects (title OR content OR tag) |
| GET | `/documents/{id}/` | Detail (`version_count`, `comment_count`, `word_count`) |
| PUT / PATCH | `/documents/{id}/` | Update; every save creates a new `DocumentVersion` in the same transaction |
| DELETE | `/documents/{id}/` | Delete (admin or creator) |
| GET | `/documents/{id}/versions/?min_version=` | Version history, newest first |
| GET / POST / DELETE | `/documents/{id}/tags/` | List / add / remove tags `{"tags": ["python"]}` |
| GET | `/documents/summary/` | Aggregations across all visible documents |

### Comments

| Method | Path | Description |
|---|---|---|
| POST | `/comments/` | `{document, content, parent?}`; parent must belong to the same document |
| GET | `/comments/?document={id}` | Threaded: top-level comments with nested `replies` (built in memory, no N+1 queries) |
| GET | `/comments/?flat=true&author=&parent=&is_resolved=&search=&created_after=&created_before=` | Flat filtered list |
| GET / PATCH / DELETE | `/comments/{id}/` | Author edits text; author or admin can resolve or delete |

### Tags and audit logs

| Method | Path | Description |
|---|---|---|
| GET | `/tags/?name=&min_documents=&ordering=popular` | Tags with `document_count` (annotate + Count) |
| POST | `/tags/` | Create; **409** on duplicate name (case-insensitive) |
| GET | `/tags/{id}/` | Tag detail |
| GET | `/audit-logs/?action=&model_name=&object_id=&actor=&workspace=&since=&until=` | Audit trail for my workspaces and my own actions |
| GET | `/audit-logs/{id}/` | Audit entry detail |
| GET | `/audit-logs/summary/` | Counts by action, model and actor |

### Error format

Every error has the same shape and the correct status code:

```json
{ "error": "Validation failed.", "status_code": 400, "details": { "title": ["Title must be at least 3 characters long."] } }
{ "error": "User \"bob\" is already a member of this workspace.", "status_code": 409 }
{ "error": "Your role \"viewer\" cannot create documents. Required role: admin, editor.", "status_code": 403 }
```

---

## Where each requirement is implemented

| Requirement | Location |
|---|---|
| UUID PKs, TextChoices, UniqueConstraint, M2M, self-FK | `apps/*/models.py` |
| Request logging middleware (method, path, status, ms) | `apps/core/middleware.py`, first entry in `MIDDLEWARE` in `config/settings.py` |
| `post_save` signal using `_state.adding` | `apps/documents/signals.py`, connected in `DocumentsConfig.ready()` (`apps/documents/apps.py`) |
| Workspace + admin member in one `transaction.atomic()` | `apps/workspaces/services.py` → `create_workspace` |
| Document save + version in one `transaction.atomic()` | `apps/documents/services.py` → `create_document`, `update_document` |
| AuditLog written inside the same atomic block | Signal fires inside those blocks; explicit `record_audit()` calls in each service and view |
| `DoesNotExist` / `IntegrityError` handled explicitly (409) | `apps/workspaces/services.py`, `apps/tags/views.py`, `apps/core/exceptions.py` |
| `ModelViewSet` + `@action` (stats, summary, tags, versions, members, login, me) | `apps/*/views.py` |
| `SerializerMethodField` | `current_user_role`, `word_count`, `workspace_count`, `replies`, `reply_count` |
| Custom validation | `RegisterSerializer`, `WorkspaceSerializer.validate_name`, `AddMemberSerializer.validate`, `DocumentWriteSerializer` (title, workspace role, archived rule), `CommentSerializer` (parent same document), `TagSerializer` |
| `select_related` / `prefetch_related` | Every viewset's `get_queryset` |
| Lookups `gte`, `lte`, `in`, `icontains` | `apps/core/filters.py` + list endpoints |
| Q objects (OR) | Document list `search`, user search, audit-log scoping |
| `aggregate()` / `annotate()` with Count | Workspace stats, documents summary, audit-log summary, tag list, workspace list, document list |
| `values_list()` for IDs | `member_workspace_ids()`, tag filters in document list, role lookups |

### A note on `_state.adding` in `post_save`

Django sets `instance._state.adding = False` *before* `post_save` fires, so reading it inside the `post_save` handler always gives `False`. The project connects a `pre_save` receiver that saves the flag onto the instance (`instance._was_adding`). The `post_save` handler then uses it to choose between `created` and `updated`. The actor is `created_by` on create and `last_edited_by` (falling back to `created_by`) on update.

---

## Demo video checklist (5–10 min)

Keep the `runserver` terminal visible next to Postman.

1. **Middleware**: send any request and point at the `[REQUEST] METHOD path -> status (ms)` line in the console.
2. **Atomic transaction with rollback**: run *Workspaces → Create workspace - ROLLBACK demo*. The response is 404 with "transaction rolled back", and the console shows `[WARNING] ... Transaction rolled back`. Then run *List workspaces*: "Rollback Demo" does not exist, although its row and Bob's membership were inserted before the failure. *Create workspace - duplicate member ROLLBACK (409)* shows the same thing for an `IntegrityError`.
3. **409 on duplicate member**: *Add member - duplicate (409)*.
4. **Signal → AuditLog after an update**: run *Update document (PUT)*, then *Audit Logs → List audit logs for the document*. An `updated` entry by Bob sits above the `created` entry. *List document versions* shows the new version.
5. **Aggregation**: *Workspace stats* and/or *Audit log summary*.

---

## Project structure

```
config/            settings, urls, wsgi/asgi
apps/core/         middleware, exception handler, query-param filters
apps/users/        custom User, register/login/me
apps/workspaces/   Workspace, WorkspaceMember, services (transactions), permissions (roles)
apps/documents/    Document, DocumentVersion, services, signals
apps/comments/     threaded Comment
apps/tags/         Tag (M2M with Document)
apps/audit/        AuditLog + record_audit helper
tests/             API test suite
CollabDocs.postman_collection.json
```
