"""Gmail, Calendar, Drive, Docs and Sheets through Google's REST APIs (v1/v3/v4), over urllib.

`GoogleApi.call` adds the access token, renews it once on 401, maps Google's errors to connector states (403
insufficient scope -> permission required, no network -> offline, revoked -> sign-in required) and reports them to the
connector manager. Each service class is a thin set of operations returning plain dicts; the tools (tools/google_tools.py)
turn them into Russian sentences. Mail bodies and document texts are untrusted: they are returned as data only.
"""

from __future__ import annotations

import base64
import datetime as dt
import email.utils
import json
import logging
import mimetypes
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Callable

from .connectors import ConnectorManager, State
from .google_auth import AuthError, GoogleAuth

log = logging.getLogger("dronedesk.google.api")

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR = "https://www.googleapis.com/calendar/v3"
DRIVE = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3"
DOCS = "https://docs.googleapis.com/v1/documents"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
TIMEOUT_S = 25.0
MAX_DOWNLOAD = 25 * 1024 * 1024
BLOCKED_TYPES = {".exe", ".bat", ".cmd", ".com", ".js", ".jse", ".vbs", ".vbe", ".ps1", ".psm1", ".scr", ".msi", ".msp",
                 ".lnk", ".hta", ".jar", ".dll", ".reg", ".wsf", ".cpl", ".pif", ".iso", ".img", ".appx", ".msix"}
GOOGLE_EXPORT = {"application/vnd.google-apps.document": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
                 "application/vnd.google-apps.spreadsheet": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
                 "application/vnd.google-apps.presentation": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx")}


class GoogleError(Exception):
    """Said to the user."""


Transport = Callable[[urllib.request.Request, float], tuple[int, dict, bytes]]


def _transport(request: urllib.request.Request, timeout: float) -> tuple[int, dict, bytes]:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - Google's API hosts
            return response.status, dict(response.headers), response.read(MAX_DOWNLOAD + 1)
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers or {}), error.read() or b""


class GoogleApi:
    def __init__(self, auth: GoogleAuth, connectors: ConnectorManager, transport: Transport = _transport) -> None:
        self.auth = auth
        self.connectors = connectors
        self.transport = transport

    def call(self, connector: str, method: str, url: str, query: dict | None = None, body: Any = None,
             raw: bytes | None = None, content_type: str = "", want_bytes: bool = False) -> Any:
        if query:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query, doseq=True)
        for attempt in (0, 1):
            try:
                token = self.auth.token(force=attempt == 1)
            except AuthError as error:
                self.connectors.set_state("google", State.OFFLINE if error.kind == "offline" else State.AUTH_REQUIRED)
                raise GoogleError(str(error)) from None
            data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
            headers = {"Authorization": f"Bearer {token}"}
            if data is not None:
                headers["Content-Type"] = content_type or "application/json; charset=utf-8"
            request = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                status, _headers, payload = self.transport(request, TIMEOUT_S)
            except (urllib.error.URLError, TimeoutError, OSError):
                self.connectors.set_state(connector, State.OFFLINE)
                raise GoogleError("Нет соединения с интернетом.") from None
            if status == 401 and attempt == 0:
                continue
            return self._answer(connector, status, payload, want_bytes)
        raise GoogleError("Google не принял вход.")

    def _answer(self, connector: str, status: int, payload: bytes, want_bytes: bool) -> Any:
        if 200 <= status < 300:
            self.connectors.succeeded(connector)
            if want_bytes:
                if len(payload) > MAX_DOWNLOAD:
                    raise GoogleError("Файл больше 25 МБ: скачайте его в браузере.")
                return payload
            return json.loads(payload) if payload else {}
        try:
            problem = json.loads(payload).get("error", {})
        except (json.JSONDecodeError, AttributeError):
            problem = {}
        reason = ""
        if isinstance(problem, dict):
            reason = " ".join(str(e.get("reason", "")) for e in problem.get("errors", []) if isinstance(e, dict))
            reason += " " + str(problem.get("status", ""))
        if status == 401:
            self.connectors.set_state("google", State.AUTH_REQUIRED)
            raise GoogleError("Нужно заново войти в Google.")
        if status == 403 and re.search(r"insufficient|PERMISSION_DENIED|scope", reason, re.I):
            self.connectors.set_state(connector, State.PERMISSION_REQUIRED)
            raise GoogleError("Не хватает разрешения: подключите этот сервис заново в меню «Подключения».")
        if status == 404:
            raise GoogleError("Не нашла этого в Google.")
        if status == 429 or "rateLimit" in reason:
            raise GoogleError("Google просит подождать: слишком много запросов.")
        self.connectors.set_state(connector, State.ERROR, f"код {status}")
        raise GoogleError(f"Google ответил ошибкой {status}.")


def _rfc3339(moment: float, zone=None) -> str:
    when = dt.datetime.fromtimestamp(moment, zone) if zone else dt.datetime.fromtimestamp(moment).astimezone()
    return when.isoformat(timespec="seconds")


def _epoch(value: dict) -> tuple[float, bool]:
    """(epoch, all day) of a Calendar start/end."""
    if "dateTime" in value:
        return dt.datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00")).timestamp(), False
    return dt.datetime.fromisoformat(value["date"]).timestamp(), True


def _q(text: str) -> str:
    return text.replace("\\", "\\\\").replace("'", "\\'")


# ====================================================================== Gmail

class Gmail:
    C = "google.gmail"

    def __init__(self, api: GoogleApi) -> None:
        self.api = api

    def search(self, query: str, limit: int = 5) -> list[dict]:
        listing = self.api.call(self.C, "GET", f"{GMAIL}/messages", {"q": query, "maxResults": limit})
        return [self.headers(m["id"]) for m in listing.get("messages", [])[:limit]]

    def headers(self, message_id: str) -> dict:
        m = self.api.call(self.C, "GET", f"{GMAIL}/messages/{message_id}",
                          {"format": "metadata", "metadataHeaders": ["From", "Subject", "Date", "Message-ID"]})
        h = {x["name"].lower(): x["value"] for x in m.get("payload", {}).get("headers", [])}
        return {"id": m["id"], "thread": m.get("threadId", ""), "from": h.get("from", ""), "subject": h.get("subject", ""),
                "date": h.get("date", ""), "snippet": m.get("snippet", ""), "unread": "UNREAD" in m.get("labelIds", []),
                "message_id": h.get("message-id", "")}

    def read(self, message_id: str) -> dict:
        m = self.api.call(self.C, "GET", f"{GMAIL}/messages/{message_id}", {"format": "full"})
        h = {x["name"].lower(): x["value"] for x in m.get("payload", {}).get("headers", [])}
        texts, files = [], []
        self._walk(m.get("payload", {}), texts, files)
        return {"id": m["id"], "thread": m.get("threadId", ""), "from": h.get("from", ""), "to": h.get("to", ""),
                "subject": h.get("subject", ""), "date": h.get("date", ""), "message_id": h.get("message-id", ""),
                "references": h.get("references", ""), "text": "\n".join(texts)[:100_000], "attachments": files}

    def _walk(self, part: dict, texts: list[str], files: list[dict]) -> None:
        mime = part.get("mimeType", "")
        body = part.get("body", {})
        if part.get("filename") and body.get("attachmentId"):
            files.append({"name": part["filename"], "attachment": body["attachmentId"], "size": body.get("size", 0),
                          "mime": mime})
        elif mime == "text/plain" and body.get("data"):
            texts.append(base64.urlsafe_b64decode(body["data"] + "==").decode("utf-8", "replace"))
        elif mime == "text/html" and body.get("data") and not texts:
            html = base64.urlsafe_b64decode(body["data"] + "==").decode("utf-8", "replace")
            texts.append(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", html)))
        for child in part.get("parts", []) or []:
            self._walk(child, texts, files)

    def draft(self, to: str, subject: str, body: str, reply_to: dict | None = None) -> dict:
        message = EmailMessage()
        message["To"] = to
        message["Subject"] = subject
        if reply_to:
            message["In-Reply-To"] = reply_to.get("message_id", "")
            message["References"] = (reply_to.get("references", "") + " " + reply_to.get("message_id", "")).strip()
        message.set_content(body)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        payload: dict = {"message": {"raw": raw}}
        if reply_to and reply_to.get("thread"):
            payload["message"]["threadId"] = reply_to["thread"]
        made = self.api.call(self.C, "POST", f"{GMAIL}/drafts", body=payload)
        return {"draft": made.get("id", ""), "to": to, "subject": subject}

    def send_draft(self, draft_id: str) -> dict:
        sent = self.api.call(self.C, "POST", f"{GMAIL}/drafts/send", body={"id": draft_id})
        return {"id": sent.get("id", "")}

    def draft_info(self, draft_id: str) -> dict:
        d = self.api.call(self.C, "GET", f"{GMAIL}/drafts/{draft_id}", {"format": "metadata"})
        h = {x["name"].lower(): x["value"] for x in d.get("message", {}).get("payload", {}).get("headers", [])}
        return {"to": h.get("to", ""), "subject": h.get("subject", "")}

    def attachment(self, message_id: str, attachment_id: str) -> bytes:
        a = self.api.call(self.C, "GET", f"{GMAIL}/messages/{message_id}/attachments/{attachment_id}")
        return base64.urlsafe_b64decode(a.get("data", "") + "==")


def safe_attachment_name(name: str) -> str:
    """The name to save an attachment under, or GoogleError when the type is one that runs code."""
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(name).name).strip(" .") or "вложение"
    suffixes = [s.lower() for s in Path(clean).suffixes]
    if any(s in BLOCKED_TYPES for s in suffixes):
        raise GoogleError("Это вложение может запускать программы: сохранять его я не буду.")
    return clean[:150]


def sender_name(header: str) -> str:
    name, address = email.utils.parseaddr(header)
    return name or address


# ====================================================================== Calendar

class Calendar:
    C = "google.calendar"

    def __init__(self, api: GoogleApi, zone=None, zone_name: str = "") -> None:
        self.api = api
        self.zone = zone
        self.zone_name = zone_name  # an IANA name from the settings; "" = only the offset is sent

    def events(self, begin: float, end: float, query: str = "", limit: int = 20) -> list[dict]:
        params = {"timeMin": _rfc3339(begin, self.zone), "timeMax": _rfc3339(end, self.zone), "singleEvents": "true",
                  "orderBy": "startTime", "maxResults": limit}
        if query:
            params["q"] = query
        listing = self.api.call(self.C, "GET", f"{CALENDAR}/calendars/primary/events", params)
        out = []
        for e in listing.get("items", []):
            if e.get("status") == "cancelled":
                continue
            start, all_day = _epoch(e.get("start", {}))
            stop, _ = _epoch(e.get("end", e.get("start", {})))
            out.append({"id": e["id"], "title": e.get("summary", "без названия"), "start": start, "end": stop,
                        "all_day": all_day, "where": e.get("location", ""),
                        "people": [a.get("email", "") for a in e.get("attendees", [])], "link": e.get("htmlLink", "")})
        return out

    def get(self, event_id: str) -> dict:
        e = self.api.call(self.C, "GET", f"{CALENDAR}/calendars/primary/events/{urllib.parse.quote(event_id)}")
        start, all_day = _epoch(e.get("start", {}))
        stop, _ = _epoch(e.get("end", e.get("start", {})))
        return {"id": e["id"], "title": e.get("summary", ""), "start": start, "end": stop, "all_day": all_day,
                "where": e.get("location", ""), "description": e.get("description", "")}

    def _time(self, moment: float) -> dict:
        value = {"dateTime": _rfc3339(moment, self.zone)}
        if self.zone_name:
            value["timeZone"] = self.zone_name
        return value

    def create(self, start: float, end: float, title: str, where: str = "") -> dict:
        body = {"summary": title, "start": self._time(start), "end": self._time(end)}
        if where:
            body["location"] = where
        e = self.api.call(self.C, "POST", f"{CALENDAR}/calendars/primary/events", {"sendUpdates": "none"}, body)
        return {"id": e.get("id", ""), "link": e.get("htmlLink", "")}

    def update(self, event_id: str, start: float | None = None, end: float | None = None, title: str = "") -> dict:
        body: dict = {}
        if start is not None:
            body["start"] = self._time(start)
        if end is not None:
            body["end"] = self._time(end)
        if title:
            body["summary"] = title
        e = self.api.call(self.C, "PATCH", f"{CALENDAR}/calendars/primary/events/{urllib.parse.quote(event_id)}",
                          {"sendUpdates": "none"}, body)
        return {"id": e.get("id", event_id)}

    def cancel(self, event_id: str) -> None:
        self.api.call(self.C, "DELETE", f"{CALENDAR}/calendars/primary/events/{urllib.parse.quote(event_id)}",
                      {"sendUpdates": "none"})

    def conflicts(self, start: float, end: float) -> list[dict]:
        return [e for e in self.events(start - 86400, end + 86400) if not e["all_day"] and e["start"] < end and e["end"] > start]

    def free_slots(self, begin: float, end: float, minutes: int = 30) -> list[tuple[float, float]]:
        busy = sorted((max(e["start"], begin), min(e["end"], end)) for e in self.events(begin, end) if not e["all_day"])
        slots, cursor = [], begin
        for b_start, b_end in busy:
            if b_start - cursor >= minutes * 60:
                slots.append((cursor, b_start))
            cursor = max(cursor, b_end)
        if end - cursor >= minutes * 60:
            slots.append((cursor, end))
        return slots


# ====================================================================== Drive

FILE_FIELDS = "id,name,mimeType,modifiedTime,webViewLink,size,parents,owners(displayName)"


class Drive:
    C = "google.drive"

    def __init__(self, api: GoogleApi) -> None:
        self.api = api

    def _list(self, q: str, limit: int, order: str = "modifiedTime desc") -> list[dict]:
        listing = self.api.call(self.C, "GET", f"{DRIVE}/files", {"q": q, "pageSize": limit, "orderBy": order,
                                                                  "fields": f"files({FILE_FIELDS})", "spaces": "drive"})
        return listing.get("files", [])

    def search(self, words: str, limit: int = 8, mime: str = "") -> list[dict]:
        q = "trashed = false" + "".join(f" and name contains '{_q(w)}'" for w in words.split() if w)
        if mime:
            q += f" and mimeType = '{_q(mime)}'"
        return self._list(q, limit)

    def recent(self, limit: int = 5) -> list[dict]:
        return self._list("trashed = false and mimeType != 'application/vnd.google-apps.folder'", limit)

    def folder(self, folder_id: str = "root", limit: int = 30) -> list[dict]:
        return self._list(f"'{_q(folder_id)}' in parents and trashed = false", limit, "folder,name")

    def find_folder(self, name: str) -> dict | None:
        hits = self._list(f"trashed = false and mimeType = 'application/vnd.google-apps.folder' and name = '{_q(name)}'", 2)
        return hits[0] if hits else None

    def metadata(self, file_id: str) -> dict:
        return self.api.call(self.C, "GET", f"{DRIVE}/files/{urllib.parse.quote(file_id)}", {"fields": FILE_FIELDS})

    def download(self, file_id: str, folder: Path) -> Path:
        meta = self.metadata(file_id)
        name = safe_attachment_name(meta["name"])
        exported = GOOGLE_EXPORT.get(meta.get("mimeType", ""))
        if exported:
            data = self.api.call(self.C, "GET", f"{DRIVE}/files/{urllib.parse.quote(file_id)}/export",
                                 {"mimeType": exported[0]}, want_bytes=True)
            name = Path(name).stem + exported[1]
        elif meta.get("mimeType", "").startswith("application/vnd.google-apps"):
            raise GoogleError("Этот тип файлов Google скачать нельзя.")
        else:
            data = self.api.call(self.C, "GET", f"{DRIVE}/files/{urllib.parse.quote(file_id)}", {"alt": "media"}, want_bytes=True)
        return _save_new(folder, name, data)

    def export(self, file_id: str, mime: str, suffix: str, folder: Path) -> Path:
        meta = self.metadata(file_id)
        data = self.api.call(self.C, "GET", f"{DRIVE}/files/{urllib.parse.quote(file_id)}/export", {"mimeType": mime},
                             want_bytes=True)
        return _save_new(folder, safe_attachment_name(Path(meta["name"]).stem + suffix), data)

    def upload(self, path: Path, folder_id: str = "") -> dict:
        boundary = uuid.uuid4().hex
        meta: dict = {"name": path.name}
        if folder_id:
            meta["parents"] = [folder_id]
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
                f"--{boundary}\r\nContent-Type: {mime}\r\n\r\n").encode() + path.read_bytes() + f"\r\n--{boundary}--".encode()
        return self.api.call(self.C, "POST", f"{UPLOAD}/files", {"uploadType": "multipart", "fields": FILE_FIELDS},
                             raw=body, content_type=f"multipart/related; boundary={boundary}")

    def create_folder(self, name: str, parent: str = "") -> dict:
        body: dict = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
        if parent:
            body["parents"] = [parent]
        return self.api.call(self.C, "POST", f"{DRIVE}/files", {"fields": FILE_FIELDS}, body)

    def rename(self, file_id: str, name: str) -> dict:
        return self.api.call(self.C, "PATCH", f"{DRIVE}/files/{urllib.parse.quote(file_id)}", {"fields": FILE_FIELDS},
                             {"name": name})

    def move(self, file_id: str, folder_id: str) -> dict:
        meta = self.metadata(file_id)
        return self.api.call(self.C, "PATCH", f"{DRIVE}/files/{urllib.parse.quote(file_id)}",
                             {"addParents": folder_id, "removeParents": ",".join(meta.get("parents", [])),
                              "fields": FILE_FIELDS}, {})

    def trash(self, file_id: str) -> dict:
        """To the Drive bin (restorable for 30 days), never a permanent delete."""
        return self.api.call(self.C, "PATCH", f"{DRIVE}/files/{urllib.parse.quote(file_id)}", {"fields": FILE_FIELDS},
                             {"trashed": True})


def _save_new(folder: Path, name: str, data: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    n = 2
    while target.exists():
        target = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    target.write_bytes(data)
    return target


# ====================================================================== Docs

class Docs:
    C = "google.docs"

    def __init__(self, api: GoogleApi) -> None:
        self.api = api

    def create(self, title: str, text: str = "") -> dict:
        made = self.api.call(self.C, "POST", DOCS, body={"title": title})
        if text:
            self.append(made["documentId"], text)
        return {"id": made["documentId"], "link": f"https://docs.google.com/document/d/{made['documentId']}/edit"}

    def read(self, doc_id: str) -> dict:
        doc = self.api.call(self.C, "GET", f"{DOCS}/{urllib.parse.quote(doc_id)}")
        parts = []
        for element in doc.get("body", {}).get("content", []):
            for run in element.get("paragraph", {}).get("elements", []):
                parts.append(run.get("textRun", {}).get("content", ""))
        return {"id": doc_id, "title": doc.get("title", ""), "text": "".join(parts)}

    def append(self, doc_id: str, text: str) -> None:
        self.api.call(self.C, "POST", f"{DOCS}/{urllib.parse.quote(doc_id)}:batchUpdate",
                      body={"requests": [{"insertText": {"endOfSegmentLocation": {}, "text": "\n" + text}}]})

    def heading(self, doc_id: str, text: str, level: int = 2) -> None:
        doc = self.api.call(self.C, "GET", f"{DOCS}/{urllib.parse.quote(doc_id)}")
        end = doc.get("body", {}).get("content", [{}])[-1].get("endIndex", 2) - 1
        self.api.call(self.C, "POST", f"{DOCS}/{urllib.parse.quote(doc_id)}:batchUpdate", body={"requests": [
            {"insertText": {"location": {"index": end}, "text": "\n" + text}},
            {"updateParagraphStyle": {"range": {"startIndex": end + 1, "endIndex": end + 1 + len(text)},
                                      "paragraphStyle": {"namedStyleType": f"HEADING_{max(1, min(6, level))}"},
                                      "fields": "namedStyleType"}}]})

    def replace(self, doc_id: str, old: str, new: str) -> int:
        answer = self.api.call(self.C, "POST", f"{DOCS}/{urllib.parse.quote(doc_id)}:batchUpdate", body={"requests": [
            {"replaceAllText": {"containsText": {"text": old, "matchCase": True}, "replaceText": new}}]})
        replies = answer.get("replies", [{}])
        return int(replies[0].get("replaceAllText", {}).get("occurrencesChanged", 0)) if replies else 0


# ====================================================================== Sheets

class Sheets:
    C = "google.sheets"

    def __init__(self, api: GoogleApi) -> None:
        self.api = api

    def inspect(self, sheet_id: str) -> dict:
        meta = self.api.call(self.C, "GET", f"{SHEETS}/{urllib.parse.quote(sheet_id)}",
                             {"fields": "properties.title,sheets.properties(title,gridProperties)"})
        return {"title": meta.get("properties", {}).get("title", ""),
                "sheets": [s["properties"]["title"] for s in meta.get("sheets", [])]}

    def read(self, sheet_id: str, cells: str) -> list[list[str]]:
        answer = self.api.call(self.C, "GET", f"{SHEETS}/{urllib.parse.quote(sheet_id)}/values/{urllib.parse.quote(cells)}")
        return [[str(v) for v in row] for row in answer.get("values", [])]

    def update(self, sheet_id: str, cells: str, values: list[list]) -> int:
        answer = self.api.call(self.C, "PUT", f"{SHEETS}/{urllib.parse.quote(sheet_id)}/values/{urllib.parse.quote(cells)}",
                               {"valueInputOption": "USER_ENTERED"}, {"range": cells, "values": values})
        return int(answer.get("updatedCells", 0))

    def append(self, sheet_id: str, cells: str, row: list) -> str:
        answer = self.api.call(self.C, "POST", f"{SHEETS}/{urllib.parse.quote(sheet_id)}/values/{urllib.parse.quote(cells)}:append",
                               {"valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"}, {"values": [row]})
        return answer.get("updates", {}).get("updatedRange", "")

    def add_sheet(self, sheet_id: str, title: str) -> None:
        self.api.call(self.C, "POST", f"{SHEETS}/{urllib.parse.quote(sheet_id)}:batchUpdate",
                      body={"requests": [{"addSheet": {"properties": {"title": title}}}]})
