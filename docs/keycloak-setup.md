# Keycloak setup (local development)

ResolveIQ uses Keycloak for sign-in (OpenID Connect). Keycloak proves **who** a
user is. What a user may do in an organization (their organization role) is
stored in the ResolveIQ database, not in Keycloak.

Everything here is for local development only. A production realm needs its
own configuration (HTTPS, real hostnames, password policy, no test users).

## How the realm is created

`docker compose up -d` starts Keycloak with `--import-realm`. On first start it
imports `keycloak/realm-resolveiq.json`, which defines the realm, clients, role,
and dev users. If the realm already exists, the file is **ignored**, so editing
the file does not change a running realm (see [Re-importing](#re-importing)).

The dev users' password is not in the file: the placeholder
`${KEYCLOAK_DEV_USER_PASSWORD}` is filled from the root `.env` at import time.

## Realm `resolveiq`

| Setting | Value | Why |
|---|---|---|
| Self-registration | off | users are created by admins |
| Brute-force protection | on (lockout after 10 failures) | slows password guessing |
| Access token lifetime | 5 minutes | limits the damage of a leaked token |
| Refresh tokens | single use (rotation) | a stolen refresh token stops working once used |
| SSO session | 30 min idle, 10 h max | |

Token issuer: `http://localhost:8180/realms/resolveiq` (fixed by `KC_HOSTNAME`,
also when the backend connects via `127.0.0.1`).

## Clients

### `resolveiq-web` (browser app)

- **Public** client: no secret (a browser cannot keep one).
- **Authorization Code + PKCE (S256)** only. Implicit flow and the password
  grant are disabled.
- Redirect URIs and web origin: `http://localhost:5173` only.
- An audience mapper adds `resolveiq-api` to the access token's `aud` claim,
  so the backend can check the token was issued for it.
- The app keeps tokens **in memory only** (never localStorage or
  sessionStorage). After a page reload it gets new tokens silently through
  Keycloak's SSO session cookie.

### `resolveiq-api` (backend)

- Bearer-only: issues no tokens; it exists as the access-token audience.
- The backend validates every access token: signature (keys from the realm's
  JWKS endpoint), issuer, audience `resolveiq-api`, and expiry.

## Roles

- `SUPER_ADMIN` (realm role): platform administrator across organizations.
  Appears in the access token under `realm_access.roles`.
- `ORG_ADMIN`, `SUPPORT_AGENT`, `EMPLOYEE`: **organization** roles, stored per
  membership in the ResolveIQ database (added in a later step). A Keycloak role
  never grants access to an organization's data on its own.

## Dev users

All use the password from `KEYCLOAK_DEV_USER_PASSWORD` in the root `.env`.

| Username | Realm role | Intended organization role (later step) |
|---|---|---|
| `super.admin` | `SUPER_ADMIN` | none needed |
| `alice.admin` | | `ORG_ADMIN` of the first test organization |
| `sam.agent` | | `SUPPORT_AGENT` of the first test organization |
| `emma.employee` | | `EMPLOYEE` of the first test organization |
| `oscar.other` | | member of a second organization (cross-tenant tests) |

Users can also sign in with their email address.

## Check the setup

With Keycloak running, from the repository root in Git Bash:

```bash
# Read the dev password from your .env into this shell only, then run the check
KEYCLOAK_DEV_USER_PASSWORD="$(grep '^KEYCLOAK_DEV_USER_PASSWORD=' .env | cut -d= -f2-)" \
  python scripts/check-keycloak-login.py alice.admin
```

It signs in like the browser app (Authorization Code + PKCE), prints the access
token's claims (issuer, audience, roles, lifetime), and confirms that a code
exchange without the PKCE verifier and the password grant are both rejected.

Admin console: http://localhost:8180/admin/ (sign in with `KEYCLOAK_ADMIN_USER`
and `KEYCLOAK_ADMIN_PASSWORD` from the root `.env`), then switch to the
`resolveiq` realm.

## Re-importing

The import only runs when the realm does not exist. To apply changes made to
`keycloak/realm-resolveiq.json` (this deletes all Keycloak data, including
users created in the console; PostgreSQL and Redis are not affected):

```bash
docker compose stop keycloak
docker compose rm -f keycloak
docker volume rm resolveiq_keycloak-data
docker compose up -d keycloak
```

Changing `KEYCLOAK_DEV_USER_PASSWORD` in `.env` also needs a re-import, or a
password reset per user in the admin console.
