"""Tools over the Google APIs (productivity/google_api.py). Each names its connector, so while that service is not
connected or is switched off the tool answers why instead of running, and nothing else is affected.

Sending an e-mail is two steps on purpose: a draft is made (and shown), then `gmail.send` sends that draft, and it asks
every time with the recipient and the subject in the question. Deleting an event or a Drive file asks every time too
(a Drive file goes to the Drive bin, not away for good).
"""

from __future__ import annotations

import datetime as dt
import email.utils
import json
import re
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..config import KEEP_ALIVE
from ..productivity.context import Context
from ..productivity.google_api import Calendar, Docs, Drive, Gmail, GoogleError, Sheets, safe_attachment_name, sender_name
from ..productivity.summarize import SummaryError, bullets, summarize
from ..productivity.web import as_untrusted
from .base import Access, Param, Registry, Result, Tool

DAY_S = 86400
_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")


@dataclass
class GoogleSuite:
    gmail: Gmail
    calendar: Calendar
    drive: Drive
    docs: Docs
    sheets: Sheets
    context: Context
    downloads: Callable[[], Path]
    local: Callable[[float], dt.datetime]  # epoch -> wall clock in the user's zone
    epoch: Callable[[dt.datetime], float]
    clock: Callable[[], float]
    summarizer: Callable[..., tuple[str, bool]] = summarize
    drafter: Callable[[dict], str] | None = None  # (mail) -> reply text from the local model; None: a plain template
    opener: Callable[[str], object] = webbrowser.open
    llm: dict = field(default_factory=dict)  # {"url", "model"}


def _when(suite: GoogleSuite, moment: float) -> str:
    wall, today = suite.local(moment), suite.local(suite.clock()).date()
    day = "сегодня" if wall.date() == today else "завтра" if wall.date() == today + dt.timedelta(days=1) else f"{wall.day} {_MONTHS[wall.month - 1]}"
    return f"{day} в {wall.hour}:{wall.minute:02d}"


def _mail_date(header: str) -> str:
    try:
        when = email.utils.parsedate_to_datetime(header).astimezone()
        return f"{when.day} {_MONTHS[when.month - 1]} в {when.hour}:{when.minute:02d}"
    except (TypeError, ValueError):
        return ""


def _guard(handler: Callable[..., Result]) -> Callable[..., Result]:
    """A Google failure becomes the sentence it carries, never a crash and never a made-up success."""
    def run(**kwargs: Any) -> Result:
        try:
            return handler(**kwargs)
        except GoogleError as error:
            return Result.fail(str(error))
    run.__signature__ = __import__("inspect").signature(handler)  # type: ignore[attr-defined]
    return run


def register(registry: Registry, g: GoogleSuite) -> None:
    _gmail(registry, g)
    _calendar(registry, g)
    _drive(registry, g)
    _docs(registry, g)
    _sheets(registry, g)


# ====================================================================== Gmail

def _gmail(registry: Registry, g: GoogleSuite) -> None:
    def describe(m: dict) -> str:
        date = _mail_date(m.get("date", ""))
        return f"от {sender_name(m['from'])}{', ' + date if date else ''}: «{m['subject'] or 'без темы'}»"

    def search(query: str, limit: int = 3) -> Result:
        found = g.gmail.search(query, limit)
        if not found:
            return Result.fail("Таких писем не нашла.")
        g.context.put("mail", found[0])
        lines = "; ".join(describe(m) for m in found[:limit])
        return Result.done(f"Нашла {len(found)}: {lines}.", data={"id": found[0]["id"], "items": [m["id"] for m in found]})

    def latest_from(sender: str) -> Result:
        return search(f"from:{sender}", 1)

    def unread() -> Result:
        found = g.gmail.search("is:unread in:inbox", 5)
        if not found:
            return Result.done("Новых писем нет.")
        g.context.put("mail", found[0])
        return Result.done(f"Непрочитанных: {len(found)}{'+' if len(found) == 5 else ''}. Последнее {describe(found[0])}.",
                           data={"id": found[0]["id"], "count": len(found)})

    def _mail(message_id: str) -> dict | Result:
        mid = message_id or (g.context.get("mail") or {}).get("id", "")
        if not mid:
            return Result.fail("Не знаю, какое письмо: сначала найдите его.")
        return g.gmail.read(mid)

    def read(message_id: str = "") -> Result:
        mail = _mail(message_id)
        if isinstance(mail, Result):
            return mail
        g.context.put("mail", mail)
        body = " ".join(mail["text"].split())
        return Result.done(f"Письмо {describe(mail)}. {body[:300]}", detail=mail["text"][:20000],
                           data={"id": mail["id"], "text": mail["text"], "from": mail["from"]})

    def summarize_mail(message_id: str = "") -> Result:
        mail = _mail(message_id)
        if isinstance(mail, Result):
            return mail
        try:
            summary, _cut = g.summarizer(mail["text"], **g.llm)
        except SummaryError as error:
            return Result.fail(str(error))
        points, conclusion = bullets(summary)
        return Result.done(f"Кратко: {conclusion or (points[0] if points else summary)}", detail=summary,
                           data={"summary": summary, "source": mail["subject"]})

    def draft_reply(message_id: str = "", text: str = "") -> Result:
        mail = _mail(message_id)
        if isinstance(mail, Result):
            return mail
        body = text or (g.drafter(mail) if g.drafter else "") or "Здравствуйте!\n\nСпасибо за письмо. \n\n"
        subject = mail["subject"] if mail["subject"].lower().startswith("re:") else f"Re: {mail['subject']}"
        address = email.utils.parseaddr(mail["from"])[1]
        made = g.gmail.draft(address, subject, body, mail)
        g.context.put("draft", {"id": made["draft"], "to": address, "subject": subject})
        return Result.done(f"Подготовила черновик ответа для {sender_name(mail['from'])}. Отправлю только по вашей команде.",
                           detail=body, data={"draft": made["draft"], "to": address, "subject": subject})

    def draft(to: str, subject: str, body: str) -> Result:
        if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", to):
            return Result.fail("Адрес получателя выглядит неправильно.")
        made = g.gmail.draft(to, subject, body)
        g.context.put("draft", {"id": made["draft"], "to": to, "subject": subject})
        return Result.done(f"Черновик для {to} готов. Отправлю только по вашей команде.", data={"draft": made["draft"]})

    def send(draft_id: str = "") -> Result:
        saved = g.context.get("draft") or {}
        did = draft_id or saved.get("id", "")
        if not did:
            return Result.fail("Нет черновика для отправки.")
        g.gmail.send_draft(did)
        g.context.put("draft", None)
        return Result.done("Письмо отправлено.")

    def confirm_send(p: dict) -> str:
        did = p.get("draft_id") or (g.context.get("draft") or {}).get("id", "")
        try:
            info = g.gmail.draft_info(did) if did else {}
        except GoogleError:
            info = {}
        to = info.get("to") or (g.context.get("draft") or {}).get("to", "?")
        subject = info.get("subject") or (g.context.get("draft") or {}).get("subject", "")
        return f"Отправить письмо на {to} с темой «{subject}»?"

    def attachments(message_id: str = "") -> Result:
        mail = _mail(message_id)
        if isinstance(mail, Result):
            return mail
        files = mail["attachments"]
        if not files:
            return Result.done("Вложений нет.")
        g.context.put("mail", mail)
        return Result.done(f"Вложения: {', '.join(f['name'] for f in files[:5])}.",
                           data={"choices": [{"attachment": f["attachment"], "name": f["name"], "label": f["name"]} for f in files]})

    def save_attachment(name: str = "", message_id: str = "") -> Result:
        mail = _mail(message_id)
        if isinstance(mail, Result):
            return mail
        files = [f for f in mail["attachments"] if not name or name.lower() in f["name"].lower()]
        if not files:
            return Result.fail("Такого вложения нет.")
        chosen = files[0]
        clean = safe_attachment_name(chosen["name"])
        data = g.gmail.attachment(mail["id"], chosen["attachment"])
        folder = g.downloads()
        folder.mkdir(parents=True, exist_ok=True)
        target, n = folder / clean, 2
        while target.exists():
            target, n = folder / f"{Path(clean).stem} ({n}){Path(clean).suffix}", n + 1
        target.write_bytes(data)
        g.context.put("file", str(target))
        return Result.done(f"Сохранила вложение «{target.name}» в Загрузки.", detail=str(target), data={"path": str(target)})

    c, cat = "google.gmail", "gmail"
    mid = Param(str, required=False, max_length=200)
    reg = registry.register
    reg(Tool("gmail.search", "Найти письма в Gmail (поисковый запрос Gmail)", _guard(search),
             {"query": Param(str, max_length=300), "limit": Param(int, required=False, minimum=1, maximum=10)},
             access=Access.READ, category=cat, connector=c, timeout_s=40, returns="id, items"))
    reg(Tool("gmail.latest_from", "Найти последнее письмо от отправителя", _guard(latest_from), {"sender": Param(str, max_length=200)},
             access=Access.READ, category=cat, connector=c, timeout_s=40, returns="id"))
    reg(Tool("gmail.unread", "Проверить новые письма", _guard(unread), access=Access.READ, category=cat, connector=c, timeout_s=40))
    reg(Tool("gmail.read", "Прочитать письмо", _guard(read), {"message_id": mid}, access=Access.READ, category=cat, connector=c,
             timeout_s=40, returns="id, text, from"))
    reg(Tool("gmail.summarize", "Кратко пересказать письмо", _guard(summarize_mail), {"message_id": mid}, access=Access.READ,
             category=cat, connector=c, timeout_s=180))
    reg(Tool("gmail.draft_reply", "Подготовить черновик ответа на письмо (не отправляет)", _guard(draft_reply),
             {"message_id": mid, "text": Param(str, required=False, max_length=5000)}, access=Access.LOCAL, category=cat,
             connector=c, timeout_s=180, returns="draft, to, subject"))
    reg(Tool("gmail.draft", "Создать черновик письма (не отправляет)", _guard(draft),
             {"to": Param(str, max_length=200), "subject": Param(str, max_length=300), "body": Param(str, max_length=20000)},
             access=Access.LOCAL, category=cat, connector=c, timeout_s=40, returns="draft"))
    reg(Tool("gmail.send", "Отправить подготовленный черновик", _guard(send), {"draft_id": Param(str, required=False, max_length=200)},
             access=Access.HIGH, category=cat, connector=c, timeout_s=40, confirm_text=confirm_send))
    reg(Tool("gmail.attachments", "Показать вложения письма", _guard(attachments), {"message_id": mid}, access=Access.READ,
             category=cat, connector=c, timeout_s=40, returns="choices"))
    reg(Tool("gmail.save_attachment", "Сохранить вложение письма в Загрузки", _guard(save_attachment),
             {"name": Param(str, required=False, max_length=200), "message_id": mid}, access=Access.LOCAL, category=cat,
             connector=c, timeout_s=90, returns="path"))


# ====================================================================== Calendar

def _calendar(registry: Registry, g: GoogleSuite) -> None:
    def _bounds(date: str) -> tuple[float, float, dt.date]:
        day = dt.date.fromisoformat(date) if date else g.local(g.clock()).date()
        begin = g.epoch(dt.datetime.combine(day, dt.time()))
        return begin, g.epoch(dt.datetime.combine(day + dt.timedelta(days=1), dt.time())), day

    def day(date: str = "") -> Result:
        begin, end, the_day = _bounds(date)
        events = g.calendar.events(begin, end)
        if not events:
            return Result.done("В Google Календаре на этот день ничего нет.")
        g.context.put("event", events[0])
        parts = [e["title"] if e["all_day"] else f"в {g.local(e['start']).hour}:{g.local(e['start']).minute:02d} {e['title']}"
                 for e in events[:6]]
        return Result.done("В календаре: " + ", ".join(parts) + ".", data={"items": [e["id"] for e in events]})

    def find(query: str) -> Result:
        now = g.clock()
        events = g.calendar.events(now - 30 * DAY_S, now + 120 * DAY_S, query, 5)
        if not events:
            return Result.fail(f"Событий «{query}» не нашла.")
        g.context.put("event", events[0])
        return Result.done(f"Нашла: {events[0]['title']}, {_when(g, events[0]['start'])}.", data={"id": events[0]["id"]})

    def create(start: int, title: str, minutes: int = 60, where: str = "") -> Result:
        if start < g.clock() - 60:
            return Result.fail("Это время уже прошло.")
        end = start + minutes * 60
        clash = g.calendar.conflicts(start, end)
        made = g.calendar.create(start, end, title, where)
        g.context.put("event", {"id": made["id"], "title": title, "start": start})
        warn = f" Пересекается с «{clash[0]['title']}»." if clash else ""
        return Result.done(f"Добавила в Google Календарь: {title}, {_when(g, start)}, {minutes} мин.{warn}",
                           data={"id": made["id"], "link": made.get("link", "")})

    def _event_id(event_id: str) -> str:
        return event_id or (g.context.get("event") or {}).get("id", "")

    def update(event_id: str = "", start: int | None = None, minutes: int | None = None, title: str = "") -> Result:
        eid = _event_id(event_id)
        if not eid:
            return Result.fail("Не знаю, какое событие изменить.")
        current = g.calendar.get(eid)
        new_start = start if start is not None else current["start"]
        length = minutes * 60 if minutes else current["end"] - current["start"]
        g.calendar.update(eid, new_start, new_start + length, title)
        return Result.done(f"Изменила событие «{title or current['title']}»: {_when(g, new_start)}.")

    def cancel(event_id: str = "") -> Result:
        eid = _event_id(event_id)
        if not eid:
            return Result.fail("Не знаю, какое событие отменить.")
        g.calendar.cancel(eid)
        g.context.put("event", None)
        return Result.done("Событие удалено из календаря.")

    def confirm_event(verb: str) -> Callable[[dict], str]:
        def text(p: dict) -> str:
            event = g.context.get("event") or {}
            title = event.get("title", "событие")
            return f"{verb} «{title}»" + (f" на {_when(g, p['start'])}" if p.get("start") else "") + "?"
        return text

    def free(date: str = "", after: int = 0, minutes: int = 30) -> Result:
        begin, end, _day = _bounds(date)
        begin = max(begin + max(after, 9) * 3600, g.clock()) if not date or after else begin + 9 * 3600
        end = min(end, g.epoch(dt.datetime.combine(_day, dt.time(19, 0))))
        if end <= begin:
            return Result.done("На сегодня рабочее время уже закончилось.")
        slots = g.calendar.free_slots(begin, end, minutes)
        if not slots:
            return Result.done("Свободного времени нет.")
        parts = [f"с {g.local(a).hour}:{g.local(a).minute:02d} до {g.local(b).hour}:{g.local(b).minute:02d}" for a, b in slots[:4]]
        return Result.done("Свободно " + ", ".join(parts) + ".", data={"slots": slots})

    c, cat = "google.calendar", "calendar"
    reg = registry.register
    reg(Tool("gcal.day", "Сказать события Google Календаря на день", _guard(day), {"date": Param(str, required=False)},
             access=Access.READ, category=cat, connector=c, timeout_s=30))
    reg(Tool("gcal.find", "Найти событие в Google Календаре", _guard(find), {"query": Param(str, max_length=200)},
             access=Access.READ, category=cat, connector=c, timeout_s=30, returns="id"))
    reg(Tool("gcal.create", "Создать событие в Google Календаре", _guard(create),
             {"start": Param(int, minimum=0), "title": Param(str, max_length=200),
              "minutes": Param(int, required=False, minimum=5, maximum=24 * 60), "where": Param(str, required=False, max_length=200)},
             access=Access.LOCAL, category=cat, connector=c, timeout_s=30, returns="id, link"))
    reg(Tool("gcal.update", "Перенести или переименовать событие", _guard(update),
             {"event_id": Param(str, required=False, max_length=300), "start": Param(int, required=False, minimum=0),
              "minutes": Param(int, required=False, minimum=5, maximum=24 * 60), "title": Param(str, required=False, max_length=200)},
             access=Access.SENSITIVE, category=cat, connector=c, timeout_s=30, confirm_text=confirm_event("Изменить")))
    reg(Tool("gcal.cancel", "Удалить событие из Google Календаря", _guard(cancel), {"event_id": Param(str, required=False, max_length=300)},
             access=Access.HIGH, category=cat, connector=c, timeout_s=30, confirm_text=confirm_event("Удалить")))
    reg(Tool("gcal.free", "Найти свободное время", _guard(free),
             {"date": Param(str, required=False), "after": Param(int, required=False, minimum=0, maximum=23),
              "minutes": Param(int, required=False, minimum=10, maximum=480)}, access=Access.READ, category=cat, connector=c, timeout_s=30))


# ====================================================================== Drive

def _drive(registry: Registry, g: GoogleSuite) -> None:
    def describe(f: dict) -> str:
        return f["name"]

    def search(query: str) -> Result:
        found = g.drive.search(query)
        if not found:
            return Result.fail(f"На Google Диске не нашла «{query}».")
        g.context.put("drive_file", found[0])
        data: dict = {"id": found[0]["id"], "name": found[0]["name"], "link": found[0].get("webViewLink", "")}
        if len(found) > 1:
            data["choices"] = [{"id": f["id"], "name": f["name"], "label": f["name"], "link": f.get("webViewLink", "")} for f in found[:4]]
        return Result.done(f"На Google Диске нашла {len(found)}: {', '.join(describe(f) for f in found[:3])}.", data=data)

    def recent() -> Result:
        found = g.drive.recent(5)
        if not found:
            return Result.done("На Google Диске файлов нет.")
        g.context.put("drive_file", found[0])
        return Result.done(f"Последний изменённый файл: {found[0]['name']}.", data={"id": found[0]["id"], "link": found[0].get("webViewLink", "")})

    def _file(file_id: str) -> str:
        return file_id or (g.context.get("drive_file") or {}).get("id", "")

    def open_file(file_id: str = "", link: str = "") -> Result:
        url = link or (g.drive.metadata(_file(file_id)).get("webViewLink", "") if _file(file_id) else "")
        if not url.startswith("https://"):
            return Result.fail("Не знаю, какой файл открыть.")
        g.opener(url)
        return Result.done("Открываю файл с Google Диска.")

    def download(file_id: str = "") -> Result:
        fid = _file(file_id)
        if not fid:
            return Result.fail("Не знаю, какой файл скачать.")
        path = g.drive.download(fid, g.downloads())
        g.context.put("file", str(path))
        return Result.done(f"Скачала «{path.name}» в Загрузки.", data={"path": str(path)})

    def upload(path: str) -> Result:
        made = g.drive.upload(Path(path))
        return Result.done(f"Загрузила «{made.get('name', Path(path).name)}» на Google Диск.", data={"id": made.get("id", "")})

    def new_folder(name: str) -> Result:
        made = g.drive.create_folder(name)
        return Result.done(f"Создала папку «{name}» на Google Диске.", data={"id": made.get("id", "")})

    def rename(name: str, file_id: str = "") -> Result:
        fid = _file(file_id)
        if not fid:
            return Result.fail("Не знаю, какой файл переименовать.")
        g.drive.rename(fid, name)
        return Result.done(f"Переименовала в «{name}».")

    def move(folder: str, file_id: str = "") -> Result:
        fid = _file(file_id)
        target = g.drive.find_folder(folder)
        if not fid or target is None:
            return Result.fail("Не нашла файл или папку назначения.")
        g.drive.move(fid, target["id"])
        return Result.done(f"Переместила в папку «{folder}».")

    def trash(file_id: str = "") -> Result:
        fid = _file(file_id)
        if not fid:
            return Result.fail("Не знаю, какой файл удалить.")
        meta = g.drive.trash(fid)
        return Result.done(f"«{meta.get('name', 'файл')}» перемещён в корзину Google Диска.")

    def metadata(file_id: str = "") -> Result:
        fid = _file(file_id)
        if not fid:
            return Result.fail("Не знаю, о каком файле.")
        meta = g.drive.metadata(fid)
        return Result.done(f"{meta['name']}, изменён {meta.get('modifiedTime', '')[:10]}.", data=meta)

    def name_of(p: dict) -> str:
        return (g.context.get("drive_file") or {}).get("name", "файл")

    c, cat = "google.drive", "drive"
    fid = Param(str, required=False, max_length=300)
    reg = registry.register
    reg(Tool("gdrive.search", "Найти файл на Google Диске", _guard(search), {"query": Param(str, max_length=200)},
             access=Access.READ, category=cat, connector=c, timeout_s=30, returns="id, name, link, choices?"))
    reg(Tool("gdrive.recent", "Последние файлы на Google Диске", _guard(recent), access=Access.READ, category=cat, connector=c, timeout_s=30))
    reg(Tool("gdrive.open", "Открыть файл Google Диска в браузере", _guard(open_file), {"file_id": fid, "link": Param(str, required=False, max_length=600)},
             access=Access.LOCAL, category=cat, connector=c, timeout_s=30))
    reg(Tool("gdrive.download", "Скачать файл с Google Диска", _guard(download), {"file_id": fid}, access=Access.LOCAL,
             category=cat, connector=c, timeout_s=120, returns="path"))
    reg(Tool("gdrive.upload", "Загрузить файл на Google Диск", _guard(upload), {"path": Param(str, max_length=1000)},
             access=Access.SENSITIVE, category=cat, connector=c, timeout_s=180,
             confirm_text=lambda p: f"Загрузить «{Path(p['path']).name}» на Google Диск?"))
    reg(Tool("gdrive.new_folder", "Создать папку на Google Диске", _guard(new_folder), {"name": Param(str, max_length=150)},
             access=Access.LOCAL, category=cat, connector=c, timeout_s=30))
    reg(Tool("gdrive.rename", "Переименовать файл на Google Диске", _guard(rename), {"name": Param(str, max_length=150), "file_id": fid},
             access=Access.SENSITIVE, category=cat, connector=c, timeout_s=30,
             confirm_text=lambda p: f"Переименовать «{name_of(p)}» в «{p['name']}»?"))
    reg(Tool("gdrive.move", "Переместить файл на Google Диске в папку", _guard(move), {"folder": Param(str, max_length=150), "file_id": fid},
             access=Access.SENSITIVE, category=cat, connector=c, timeout_s=30,
             confirm_text=lambda p: f"Переместить «{name_of(p)}» в папку «{p['folder']}»?"))
    reg(Tool("gdrive.delete", "Удалить файл Google Диска в корзину", _guard(trash), {"file_id": fid}, access=Access.HIGH,
             category=cat, connector=c, timeout_s=30, confirm_text=lambda p: f"Удалить «{name_of(p)}» в корзину Google Диска?"))
    reg(Tool("gdrive.info", "Сведения о файле Google Диска", _guard(metadata), {"file_id": fid}, access=Access.READ,
             category=cat, connector=c, timeout_s=30))


# ====================================================================== Docs

def _docs(registry: Registry, g: GoogleSuite) -> None:
    def _doc(doc_id: str) -> str:
        if doc_id:
            return doc_id
        f = g.context.get("drive_file") or {}
        return f.get("id", "") if f.get("mimeType", "").endswith("document") or "id" in f else ""

    def create(title: str, text: str = "") -> Result:
        made = g.docs.create(title, text)
        g.context.put("drive_file", {"id": made["id"], "name": title, "mimeType": "application/vnd.google-apps.document"})
        g.opener(made["link"])
        return Result.done(f"Создала документ Google «{title}».", data={"id": made["id"], "link": made["link"]})

    def read(doc_id: str = "") -> Result:
        did = _doc(doc_id)
        if not did:
            return Result.fail("Не знаю, какой документ.")
        doc = g.docs.read(did)
        return Result.done(f"{doc['title']}: {' '.join(doc['text'].split())[:300]}", detail=doc["text"][:20000],
                           data={"text": doc["text"], "id": did})

    def append(text: str, doc_id: str = "") -> Result:
        did = _doc(doc_id)
        if not did:
            return Result.fail("Не знаю, в какой документ дописать.")
        g.docs.append(did, text)
        return Result.done("Дописала в документ Google.")

    def heading(text: str, level: int = 2, doc_id: str = "") -> Result:
        did = _doc(doc_id)
        if not did:
            return Result.fail("Не знаю, в какой документ.")
        g.docs.heading(did, text, level)
        return Result.done(f"Добавила заголовок «{text}».")

    def replace(old: str, new: str, doc_id: str = "") -> Result:
        did = _doc(doc_id)
        if not did:
            return Result.fail("Не знаю, в каком документе заменить.")
        count = g.docs.replace(did, old, new)
        return Result.done(f"Заменила {count} раз.") if count else Result.fail(f"«{old}» в документе не нашлось.")

    def search(phrase: str, doc_id: str = "") -> Result:
        did = _doc(doc_id)
        if not did:
            return Result.fail("Не знаю, в каком документе искать.")
        text = g.docs.read(did)["text"]
        hits = [m.start() for m in re.finditer(re.escape(phrase.lower()), text.lower())]
        if not hits:
            return Result.fail(f"«{phrase}» в документе нет.")
        at = hits[0]
        return Result.done(f"Нашла {len(hits)} раз. Первое: …{' '.join(text[max(0, at - 60):at + 100].split())}…")

    def export(fmt: str = "pdf", doc_id: str = "") -> Result:
        did = _doc(doc_id)
        if not did:
            return Result.fail("Не знаю, какой документ.")
        mime = {"pdf": "application/pdf",
                "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}[fmt]
        path = g.drive.export(did, mime, f".{fmt}", g.downloads())
        return Result.done(f"Сохранила «{path.name}» в Загрузки.", data={"path": str(path)})

    c, cat = "google.docs", "gdocs"
    did = Param(str, required=False, max_length=300)
    reg = registry.register
    reg(Tool("gdocs.create", "Создать документ Google", _guard(create), {"title": Param(str, max_length=200), "text": Param(str, required=False, max_length=20000)},
             access=Access.LOCAL, category=cat, connector=c, timeout_s=40, returns="id, link"))
    reg(Tool("gdocs.read", "Прочитать документ Google", _guard(read), {"doc_id": did}, access=Access.READ, category=cat,
             connector=c, timeout_s=40, returns="text, id"))
    reg(Tool("gdocs.append", "Дописать текст в документ Google", _guard(append), {"text": Param(str, max_length=20000), "doc_id": did},
             access=Access.SENSITIVE, category=cat, connector=c, timeout_s=40, confirm_text=lambda p: "Дописать текст в документ Google?"))
    reg(Tool("gdocs.heading", "Добавить заголовок в документ Google", _guard(heading),
             {"text": Param(str, max_length=200), "level": Param(int, required=False, minimum=1, maximum=6), "doc_id": did},
             access=Access.SENSITIVE, category=cat, connector=c, timeout_s=40, confirm_text=lambda p: f"Добавить заголовок «{p['text']}»?"))
    reg(Tool("gdocs.replace", "Заменить текст в документе Google", _guard(replace),
             {"old": Param(str, max_length=500), "new": Param(str, max_length=500), "doc_id": did},
             access=Access.SENSITIVE, category=cat, connector=c, timeout_s=40,
             confirm_text=lambda p: f"Заменить «{p['old']}» на «{p['new']}» в документе Google?"))
    reg(Tool("gdocs.search", "Найти текст в документе Google", _guard(search), {"phrase": Param(str, max_length=200), "doc_id": did},
             access=Access.READ, category=cat, connector=c, timeout_s=40))
    reg(Tool("gdocs.export", "Скачать документ Google как DOCX или PDF", _guard(export),
             {"fmt": Param(str, required=False, choices=("pdf", "docx")), "doc_id": did}, access=Access.LOCAL, category=cat,
             connector=c, timeout_s=90, returns="path"))


# ====================================================================== Sheets

def _sheets(registry: Registry, g: GoogleSuite) -> None:
    def _sheet(sheet_id: str) -> str:
        return sheet_id or (g.context.get("drive_file") or {}).get("id", "")

    def inspect(sheet_id: str = "") -> Result:
        sid = _sheet(sheet_id)
        if not sid:
            return Result.fail("Не знаю, какая таблица.")
        meta = g.sheets.inspect(sid)
        return Result.done(f"Таблица «{meta['title']}», листы: {', '.join(meta['sheets'])}.", data=meta)

    def read(cells: str = "A1:F20", sheet_id: str = "") -> Result:
        sid = _sheet(sheet_id)
        if not sid:
            return Result.fail("Не знаю, какая таблица.")
        rows = g.sheets.read(sid, cells)
        if not rows:
            return Result.done("В этом диапазоне пусто.")
        return Result.done(f"Строк: {len(rows)}. Первая: {', '.join(rows[0])}.", detail="\n".join("\t".join(r) for r in rows),
                           data={"rows": rows})

    def update(cells: str, values: list, sheet_id: str = "") -> Result:
        sid = _sheet(sheet_id)
        if not sid:
            return Result.fail("Не знаю, какая таблица.")
        grid = values if values and isinstance(values[0], list) else [values]
        count = g.sheets.update(sid, cells, grid)
        return Result.done(f"Обновила ячеек: {count}.")

    def append(row: list, sheet_id: str = "", cells: str = "A1") -> Result:
        sid = _sheet(sheet_id)
        if not sid:
            return Result.fail("Не знаю, в какую таблицу.")
        where = g.sheets.append(sid, cells, row)
        return Result.done(f"Добавила строку{' (' + where + ')' if where else ''}.")

    def add_sheet(title: str, sheet_id: str = "") -> Result:
        sid = _sheet(sheet_id)
        if not sid:
            return Result.fail("Не знаю, в какую таблицу.")
        g.sheets.add_sheet(sid, title)
        return Result.done(f"Добавила лист «{title}».")

    def count(column: str, value: str, sheet_id: str = "", cells: str = "A1:Z2000") -> Result:
        sid = _sheet(sheet_id)
        if not sid:
            return Result.fail("Не знаю, какая таблица.")
        rows = g.sheets.read(sid, cells)
        if not rows:
            return Result.done("Таблица пустая.")
        header = [h.lower() for h in rows[0]]
        col = next((i for i, h in enumerate(header) if column.lower() in h), None)
        if col is None:
            return Result.fail(f"Столбца «{column}» нет.")
        hits = sum(1 for r in rows[1:] if col < len(r) and value.lower() in r[col].lower())
        return Result.done(f"«{value}» в столбце «{rows[0][col]}»: {hits} из {len(rows) - 1}.", data={"count": hits})

    def find(value: str, sheet_id: str = "", cells: str = "A1:Z2000") -> Result:
        sid = _sheet(sheet_id)
        if not sid:
            return Result.fail("Не знаю, какая таблица.")
        rows = g.sheets.read(sid, cells)
        hits = [(r, c) for r, row in enumerate(rows) for c, v in enumerate(row) if value.lower() in v.lower()]
        if not hits:
            return Result.fail(f"«{value}» в таблице нет.")
        r, c = hits[0]
        return Result.done(f"Нашла {len(hits)}. Первое: строка {r + 1}, «{rows[r][c]}».")

    def export(fmt: str = "xlsx", sheet_id: str = "") -> Result:
        sid = _sheet(sheet_id)
        if not sid:
            return Result.fail("Не знаю, какая таблица.")
        mime = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf",
                "csv": "text/csv"}[fmt]
        path = g.drive.export(sid, mime, f".{fmt}", g.downloads())
        return Result.done(f"Сохранила «{path.name}» в Загрузки.", data={"path": str(path)})

    c, cat = "google.sheets", "gsheets"
    sid = Param(str, required=False, max_length=300)
    rng = Param(str, required=False, max_length=60, description="диапазон A1, например Лист1!A1:C10")
    reg = registry.register
    reg(Tool("gsheets.inspect", "Листы таблицы Google", _guard(inspect), {"sheet_id": sid}, access=Access.READ, category=cat,
             connector=c, timeout_s=30))
    reg(Tool("gsheets.read", "Прочитать диапазон таблицы Google", _guard(read), {"cells": rng, "sheet_id": sid},
             access=Access.READ, category=cat, connector=c, timeout_s=30, returns="rows"))
    reg(Tool("gsheets.update", "Изменить ячейки таблицы Google", _guard(update),
             {"cells": Param(str, max_length=60), "values": Param(list, max_length=500), "sheet_id": sid},
             access=Access.SENSITIVE, category=cat, connector=c, timeout_s=30,
             confirm_text=lambda p: f"Изменить ячейки {p['cells']} на {json.dumps(p['values'], ensure_ascii=False)[:120]}?"))
    reg(Tool("gsheets.append", "Добавить строку в таблицу Google", _guard(append),
             {"row": Param(list, max_length=50), "sheet_id": sid, "cells": rng}, access=Access.SENSITIVE, category=cat,
             connector=c, timeout_s=30, confirm_text=lambda p: f"Добавить строку ({', '.join(map(str, p['row']))}) в таблицу Google?"))
    reg(Tool("gsheets.add_sheet", "Добавить лист в таблицу Google", _guard(add_sheet), {"title": Param(str, max_length=100), "sheet_id": sid},
             access=Access.SENSITIVE, category=cat, connector=c, timeout_s=30, confirm_text=lambda p: f"Добавить лист «{p['title']}»?"))
    reg(Tool("gsheets.count", "Посчитать строки таблицы Google со значением в столбце", _guard(count),
             {"column": Param(str, max_length=100), "value": Param(str, max_length=100), "sheet_id": sid, "cells": rng},
             access=Access.READ, category=cat, connector=c, timeout_s=30))
    reg(Tool("gsheets.find", "Найти значение в таблице Google", _guard(find), {"value": Param(str, max_length=200), "sheet_id": sid, "cells": rng},
             access=Access.READ, category=cat, connector=c, timeout_s=30))
    reg(Tool("gsheets.export", "Скачать таблицу Google как XLSX, CSV или PDF", _guard(export),
             {"fmt": Param(str, required=False, choices=("xlsx", "csv", "pdf")), "sheet_id": sid}, access=Access.LOCAL,
             category=cat, connector=c, timeout_s=90, returns="path"))


def draft_with_model(url: str, model: str, post=None) -> Callable[[dict], str]:
    """A reply draft written by the local model from the e-mail (untrusted material, no tools). "" on any failure."""
    from ..productivity.summarize import _post  # noqa: PLC0415

    def write(mail: dict) -> str:
        prompt = ("Напиши короткий вежливый ответ на это письмо по-русски, 2–4 предложения, без подписи и без выдуманных фактов. "
                  "Если в письме вопрос, на который ты не знаешь ответа, оставь [ответ] в квадратных скобках.\n\n"
                  + as_untrusted(f"Тема: {mail.get('subject', '')}\n{mail.get('text', '')}", 2500))
        body = json.dumps({"model": model, "prompt": prompt, "stream": False, "keep_alive": KEEP_ALIVE,
                           "options": {"num_predict": 160, "temperature": 0.3}}).encode()
        try:
            answer = json.loads((post or _post)(f"{url.rstrip('/')}/api/generate", body, 120)).get("response", "")
        except Exception:  # noqa: BLE001 - the template is used instead
            return ""
        answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.S).strip()
        from ..i18n import T

        return "" if answer.startswith("{") else f"{T('Здравствуйте!', 'Hello!')}\n\n{answer}\n"

    return write
