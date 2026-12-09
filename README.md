# Nagpur Connect API

Python 3.12+ REST/WebSocket backend for the Nagpur Connect marketplace. It uses FastAPI, async SQLAlchemy 2, PostgreSQL (Supabase), Alembic, Supabase Auth JWTs and Supabase Storage. OpenAPI is available at `/docs` and `/openapi.json`.

## Local setup

From `backend/`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
Copy-Item .env.example .env
```

Set the values in `.env`, then apply the schema and start the API:

```powershell
alembic upgrade head
uvicorn app.main:app --reload
```

Migrations create schema only. Category records must be added by an authorized administrator; no seed data is required or installed.

Run unit tests and lint:

```powershell
pytest
ruff check app tests migrations scripts
```

## Supabase setup

1. Create a Supabase project and configure Email OTP, Google OAuth and an SMTP provider (for example Resend) in Supabase Auth. Supabase owns OTP issuance, delivery and verification; this API never generates or stores OTPs.
2. Configure Supabase Auth to issue asymmetric ES256 or RS256 access tokens. The API fetches and caches public keys from `/auth/v1/.well-known/jwks.json`, and verifies signature, issuer, audience, expiry and subject. A verified subject is the only source of the application user ID. The JWT role claim is not used for marketplace authorization.
3. Use a server-only PostgreSQL connection URL in `DATABASE_URL`, preferably the Supabase pooler URL with the `postgresql+asyncpg` driver. The API account needs the migration privileges required to create `pg_trgm`, types, tables, indexes and RLS.
4. Set `SUPABASE_URL` and `SUPABASE_ANON_KEY`. Keep `SUPABASE_SERVICE_ROLE_KEY` on the backend only; it is used only for authorized Storage uploads. Never add it to frontend environment variables or return it from an endpoint.
5. Create the public image bucket and restrict its allowed MIME types and size in Supabase Storage. For example, as the project database administrator:

   ```sql
   insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
   values ('business-media', 'business-media', true, 10485760, array['image/jpeg', 'image/png', 'image/webp'])
   on conflict (id) do update set public = excluded.public,
     file_size_limit = excluded.file_size_limit,
     allowed_mime_types = excluded.allowed_mime_types;
   ```

6. Create a private document bucket for owner verification files. Do not enable public access:

   ```sql
   insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
   values ('business-documents', 'business-documents', false, 10485760,
     array['application/pdf', 'image/jpeg', 'image/png', 'image/webp'])
   on conflict (id) do update set public = false,
     file_size_limit = excluded.file_size_limit,
     allowed_mime_types = excluded.allowed_mime_types;
   ```

   The API uploads private documents with the server-only service role key. Only administrators can request short-lived signed links through the API.
7. Configure `CORS_ORIGINS` as a JSON list of exact frontend origins, such as `["https://nagpurconnect.example"]`. Do not use wildcard origins with credentials.
8. Provision administrators out of band by setting `BOOTSTRAP_ADMIN_USER_IDS` to a JSON list of trusted Supabase Auth user UUIDs, then restart the API. Public role selection accepts only `customer` or `owner`; administrator roles are never accepted from client input. Do not expose this deployment setting to users.
9. Configure `CACHE_URL` to a Redis-compatible service for shared search caching, rate limits and cross-worker realtime delivery. When unset or unavailable, search caching and distributed realtime are disabled and rate limiting uses a process-local fallback.

The initial Alembic migration creates all marketplace tables, enables RLS on each public table and installs no direct-client policies. This intentionally denies direct Supabase `anon`/`authenticated` table access; use the API's verified JWT and ownership checks. The API service database credentials must remain server-side.

## API areas

- `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`, `PUT /api/v1/auth/role`, `/api/v1/users/me`
- `/api/v1/categories` and administrator-only category/subcategory maintenance
- `/api/v1/businesses`, `/api/v1/services`, owner-only pricing, service area, timing and image management
- `GET /api/v1/search` with full-text/trigram search, filters, sorting and pagination; `/api/v1/search/suggestions`
- `/api/v1/bookings`, `/api/v1/enquiries`, `/api/v1/reviews`, `/api/v1/wishlist`
- `/api/v1/messages` and authenticated `/api/v1/messages/ws/{conversation_id}`
- `/api/v1/notifications`, `/api/v1/reports`, administrator moderation and analytics under `/api/v1/admin`

Booking state transitions are enforced server-side and recorded in `booking_status_history`. A customer can cancel only their own eligible booking; the owning business account alone can accept, reject, start or complete it. Private booking addresses are returned only to the customer and that business's owner. Search and public business responses do not include customer addresses.

## Limits and integrations

The API persists data in PostgreSQL and uploads validated JPEG/PNG/WebP images to Supabase Storage; it does not use mock database operations. Auth provider callbacks, OTP email, Google OAuth and real customer records require a configured Supabase project. Redis is optional. Realtime uses authenticated, participant-scoped WebSockets; Redis Pub/Sub carries user-specific events across API workers when configured, with a same-process WebSocket fallback otherwise. No whole-database polling is used.

The committed tests cover schema validation, price transparency, role input restrictions and booking state transitions. PostgreSQL search, Supabase Auth/Storage, migrations, distributed Redis delivery and WebSocket behavior require configured external services and are not represented as locally integration-tested.

Frontend:
[Nagpur--Connect-frontend](https://github.com/saniyakhobragade23/Nagpur--Connect-frontend)
