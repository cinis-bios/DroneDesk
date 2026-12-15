"""Google sign-in for an installed application: OAuth 2.0 with PKCE and a loopback redirect, as Google documents it
(https://developers.google.com/identity/protocols/oauth2/native-app).

The user creates their own OAuth client ("Desktop app") in Google Cloud Console and points DroneDesk at the downloaded
JSON (`productivity.google_client_file`); see docs/GOOGLE_SETUP.md. Nothing is built in: no client id, no secret.
The browser shows Google's own page, so DroneDesk never sees the password. The refresh token goes to Windows Credential
Manager (credentials.py); the access token stays in memory and is renewed when it runs out.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import logging
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger("dronedesk.google")

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
VAULT_NAME = "google"
SIGN_IN_TIMEOUT_S = 240


class AuthError(Exception):
    """Said to the user. `kind`: "client" (no or bad client file), "denied", "revoked", "offline", "timeout"."""

    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class Client:
    client_id: str
    client_secret: str  # for a Desktop client Google treats it as not secret; it still stays out of the log


def load_client(path: str) -> Client:
    if not path:
        raise AuthError("Не указан файл OAuth-клиента Google. Инструкция: docs/GOOGLE_SETUP.md.", "client")
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise AuthError("Файл OAuth-клиента Google не читается.", "client") from None
    section = raw.get("installed") or raw.get("web") or {}
    if not section.get("client_id"):
        raise AuthError("В файле нет client_id: скачайте JSON клиента типа «Desktop app».", "client")
    if "web" in raw and "installed" not in raw:
        raise AuthError("Нужен клиент типа «Desktop app», а не «Web application».", "client")
    return Client(section["client_id"], section.get("client_secret", ""))


def _post(url: str, form: dict, timeout: float = 20.0) -> dict:
    data = urllib.parse.urlencode(form).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - Google's fixed endpoints
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            body = json.loads(error.read() or b"{}")
        except json.JSONDecodeError:
            body = {}
        body.setdefault("error", f"http_{error.code}")
        return body
    except (urllib.error.URLError, TimeoutError, OSError):
        raise AuthError("Нет соединения с интернетом.", "offline") from None


class GoogleAuth:
    def __init__(self, client_file: Callable[[], str], vault, post: Callable[[str, dict], dict] = _post,
                 opener: Callable[[str], object] = webbrowser.open, clock: Callable[[], float] = time.time) -> None:
        self.client_file = client_file
        self.vault = vault
        self.post = post
        self.opener = opener
        self.clock = clock
        self._access: tuple[str, float] | None = None  # (token, expires at)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ state

    def account(self) -> dict | None:
        """{"email", "scopes"} of the stored sign-in, without the token."""
        saved = self.vault.get(VAULT_NAME)
        if not saved:
            return None
        return {"email": saved.get("email", ""), "scopes": saved.get("scopes", [])}

    def granted(self, scopes: tuple[str, ...]) -> bool:
        account = self.account()
        return bool(account) and all(s in account["scopes"] for s in scopes)

    # ------------------------------------------------------------------ sign-in

    def sign_in(self, scopes: list[str], login_hint: str = "", serve=None) -> dict:
        """Opens Google's page in the browser and waits for the answer on 127.0.0.1. Returns the account. Blocks for up
        to SIGN_IN_TIMEOUT_S: run it off the interface thread."""
        client = load_client(self.client_file())
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(24)
        server, port, box = (serve or _loopback)(state)
        redirect = f"http://127.0.0.1:{port}/"
        params = {"client_id": client.client_id, "redirect_uri": redirect, "response_type": "code",
                  "scope": " ".join(scopes), "code_challenge": challenge, "code_challenge_method": "S256",
                  "state": state, "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"}
        if login_hint:
            params["login_hint"] = login_hint
        self.opener(f"{AUTH_URL}?{urllib.parse.urlencode(params)}")
        try:
            if not box["done"].wait(SIGN_IN_TIMEOUT_S):
                raise AuthError("Вход в Google не завершён: время вышло.", "timeout")
        finally:
            server.shutdown()
        if box.get("error"):
            raise AuthError("Доступ не выдан." if box["error"] == "access_denied" else "Google отказал во входе.", "denied")
        token = self.post(TOKEN_URL, {"code": box["code"], "client_id": client.client_id, "client_secret": client.client_secret,
                                      "redirect_uri": redirect, "grant_type": "authorization_code", "code_verifier": verifier})
        if "refresh_token" not in token:
            raise AuthError("Google не выдал постоянный доступ. Попробуйте подключить заново.", "denied")
        granted = token.get("scope", "").split()
        self._access = (token["access_token"], self.clock() + int(token.get("expires_in", 3600)) - 60)
        email = self._email(token["access_token"])
        self.vault.put(VAULT_NAME, {"refresh_token": token["refresh_token"], "scopes": granted, "email": email}, email)
        log.info("Google account connected (%d scopes)", len(granted))
        return {"email": email, "scopes": granted}

    def _email(self, access: str) -> str:
        request = urllib.request.Request(USERINFO_URL, headers={"Authorization": f"Bearer {access}"})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310
                return json.loads(response.read()).get("email", "")
        except Exception:  # noqa: BLE001 - the address is only shown in the panel
            return ""

    # ------------------------------------------------------------------ tokens

    def token(self, force: bool = False) -> str:
        """A valid access token. Raises AuthError("revoked") when the user withdrew access in their Google account."""
        with self._lock:
            if not force and self._access and self._access[1] > self.clock():
                return self._access[0]
            saved = self.vault.get(VAULT_NAME)
            if not saved:
                raise AuthError("Аккаунт Google не подключён.", "revoked")
            client = load_client(self.client_file())
            answer = self.post(TOKEN_URL, {"client_id": client.client_id, "client_secret": client.client_secret,
                                           "refresh_token": saved["refresh_token"], "grant_type": "refresh_token"})
            if answer.get("error") == "invalid_grant":
                self.vault.delete(VAULT_NAME)
                self._access = None
                raise AuthError("Доступ к Google отозван или истёк. Подключите аккаунт заново.", "revoked")
            if "access_token" not in answer:
                raise AuthError("Google не продлил доступ.", "error")
            self._access = (answer["access_token"], self.clock() + int(answer.get("expires_in", 3600)) - 60)
            return self._access[0]

    def sign_out(self) -> bool:
        """Revokes the token at Google (when online) and deletes it from the vault. True if there was one."""
        saved = self.vault.get(VAULT_NAME)
        self._access = None
        if not saved:
            return False
        try:
            self.post(REVOKE_URL, {"token": saved["refresh_token"]})
        except AuthError:
            log.warning("could not reach Google to revoke: the token is deleted locally anyway")
        self.vault.delete(VAULT_NAME)
        return True


def _loopback(state: str):
    """A one-shot HTTP server on 127.0.0.1 and a free port that takes Google's redirect."""
    box: dict = {"done": threading.Event()}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if query.get("state", [""])[0] != state:
                self.send_response(400)
                self.end_headers()
                return
            box["code"] = query.get("code", [""])[0]
            box["error"] = query.get("error", [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<html><body style='font-family:sans-serif'><h2>DroneDesk: готово.</h2>"
                             "<p>Можно закрыть эту вкладку.</p></body></html>".encode("utf-8"))
            box["done"].set()

        def log_message(self, *args):  # noqa: ANN002 - the address bar holds the code: never logged
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, name="google-signin", daemon=True).start()
    return server, server.server_address[1], box
