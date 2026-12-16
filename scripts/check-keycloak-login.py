"""Development check: sign in to the local Keycloak like the browser app does.

Runs Authorization Code + PKCE for client `resolveiq-web` with a dev user,
then prints the access token's claims (never the token or the password).
Also checks that the code exchange fails without the PKCE verifier and that
the password grant is disabled.

Usage (Git Bash, repository root, Keycloak running):
    KEYCLOAK_DEV_USER_PASSWORD='...' python scripts/check-keycloak-login.py [username]

Standard library only. The claims are decoded for display, NOT validated:
the backend validates tokens properly.
"""

import base64
import hashlib
import html
import http.cookiejar
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request

KEYCLOAK_URL = os.environ.get("KEYCLOAK_URL", "http://localhost:8180")
REALM = "resolveiq"
CLIENT_ID = "resolveiq-web"
REDIRECT_URI = "http://localhost:5173/"
OIDC = f"{KEYCLOAK_URL}/realms/{REALM}/protocol/openid-connect"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


class LocalhostSecureCookiePolicy(http.cookiejar.DefaultCookiePolicy):
    """Send `Secure` cookies to http://localhost, as browsers do.

    Keycloak marks its login cookies `Secure`. Browsers treat localhost as a
    secure context; Python's cookie jar would otherwise drop them over HTTP.
    """

    def return_ok_secure(
        self, cookie: http.cookiejar.Cookie, request: urllib.request.Request
    ) -> bool:
        host = urllib.parse.urlparse(request.full_url).hostname
        if cookie.secure and host in ("localhost", "127.0.0.1"):
            return True
        return super().return_ok_secure(cookie, request)  # type: ignore[no-any-return]


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def decode_claims(jwt: str) -> dict[str, object]:
    payload = jwt.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def post_form(opener: urllib.request.OpenerDirector, url: str, data: dict[str, str]):
    body = urllib.parse.urlencode(data).encode()
    return opener.open(
        urllib.request.Request(url, data=body, method="POST"), timeout=15
    )


def authorize(
    opener: urllib.request.OpenerDirector, query: str
) -> tuple[str | None, str | None]:
    """GET the authorization endpoint: (login page, None) or (None, redirect location)."""
    try:
        with opener.open(f"{OIDC}/auth?{query}", timeout=15) as response:
            return response.read().decode(), None
    except urllib.error.HTTPError as error:
        if error.code in (302, 303):
            return None, error.headers["Location"]
        raise


def code_from(location: str, state: str) -> str | None:
    params = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)
    if params.get("state") != [state] or "code" not in params:
        return None
    return params["code"][0]


def token_request(data: dict[str, str]) -> tuple[int, dict[str, object]]:
    try:
        with post_form(
            urllib.request.build_opener(), f"{OIDC}/token", data
        ) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def main() -> int:
    username = sys.argv[1] if len(sys.argv) > 1 else "alice.admin"
    password = os.environ.get("KEYCLOAK_DEV_USER_PASSWORD")
    if not password:
        print("Set KEYCLOAK_DEV_USER_PASSWORD (see the root .env).", file=sys.stderr)
        return 2

    verifier = b64url(secrets.token_bytes(48))
    challenge = b64url(hashlib.sha256(verifier.encode()).digest())
    state = b64url(secrets.token_bytes(16))
    query = urllib.parse.urlencode(
        {
            "client_id": CLIENT_ID,
            "response_type": "code",
            "scope": "openid",
            "redirect_uri": REDIRECT_URI,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )

    cookies = http.cookiejar.CookieJar(policy=LocalhostSecureCookiePolicy())
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cookies), NoRedirect
    )

    page, _ = authorize(opener, query)
    match = re.search(r'<form[^>]+id="kc-form-login"[^>]+action="([^"]+)"', page or "")
    if not match:
        print("FAIL: login form not found", file=sys.stderr)
        return 1
    action = html.unescape(match.group(1))

    try:
        post_form(
            opener,
            action,
            {"username": username, "password": password, "credentialId": ""},
        )
        print("FAIL: login did not redirect (wrong password?)", file=sys.stderr)
        return 1
    except urllib.error.HTTPError as error:
        if error.code not in (302, 303):
            print(f"FAIL: login returned HTTP {error.code}", file=sys.stderr)
            return 1
        location = error.headers["Location"]
    code = code_from(location, state)
    if code is None:
        print("FAIL: redirect without matching state/code", file=sys.stderr)
        return 1

    status, body = token_request(
        {
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "code": code,
        }
    )
    print(f"code exchange without PKCE verifier: HTTP {status} {body.get('error')}")
    if status == 200:
        print("FAIL: PKCE is not enforced", file=sys.stderr)
        return 1

    # The failed exchange may have consumed the code. The SSO session cookie from the
    # login lets a second authorization request redirect straight back with a new code.
    _, location = authorize(opener, query)
    code = code_from(location, state) if location else None
    if code is None:
        print(
            "FAIL: no SSO redirect with a code on second authorization", file=sys.stderr
        )
        return 1

    status, body = token_request(
        {
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "code": code,
            "code_verifier": verifier,
        }
    )
    if status != 200:
        print(f"FAIL: code exchange HTTP {status} {body.get('error')}", file=sys.stderr)
        return 1
    claims = decode_claims(str(body["access_token"]))
    realm_access = claims.get("realm_access")
    roles = realm_access.get("roles", []) if isinstance(realm_access, dict) else []
    print("access token claims:")
    print(f"  iss: {claims.get('iss')}")
    print(f"  aud: {claims.get('aud')}")
    print(f"  azp: {claims.get('azp')}")
    print(f"  sub: {claims.get('sub')}")
    print(f"  preferred_username: {claims.get('preferred_username')}")
    print(f"  email: {claims.get('email')}")
    print(f"  realm roles: {sorted(r for r in roles if not r.startswith('default-'))}")
    print(f"  lifetime: {int(claims['exp']) - int(claims['iat'])} s")  # type: ignore[call-overload]
    print(f"  refresh token issued: {'refresh_token' in body}")

    status, body = token_request(
        {
            "grant_type": "password",
            "client_id": CLIENT_ID,
            "username": username,
            "password": password,
        }
    )
    print(f"password grant: HTTP {status} {body.get('error')}")
    if status == 200:
        print("FAIL: password grant is enabled", file=sys.stderr)
        return 1

    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
