# Connecting Google (Gmail, Calendar, Drive, Docs, Sheets)

DroneDesk talks to Google only through Google's official APIs and only with **your own** OAuth client. No client ID or
secret ships with the app. Your Google password is typed on Google's own page in your browser; DroneDesk never sees it.
The long-lived refresh token is stored in **Windows Credential Manager** (Control Panel → Credential Manager → Windows
Credentials → `DroneDesk/google`), never in `settings.json`.

Everything local (reminders, files, documents, memory, timers, ordinary commands) works without any of this.

## 1. Create the OAuth client (once, about 10 minutes)

1. Open https://console.cloud.google.com/ and create a project, for example "DroneDesk".
2. **APIs & Services → Library**: enable the APIs you want: *Gmail API*, *Google Calendar API*, *Google Drive API*,
   *Google Docs API*, *Google Sheets API*.
3. **APIs & Services → OAuth consent screen** (shown as "Google Auth Platform" in newer consoles):
   - User type **External**, app name "DroneDesk", your e-mail as support and developer contact.
   - **Audience / Test users**: add your own Google address. While the app is in *Testing*, only test users can sign in,
     and Google expires refresh tokens after 7 days. To avoid reconnecting every week, publish the app to *In production*.
     For personal use Google shows an "unverified app" warning, which you accept for your own client.
   - Scopes: you can leave the list empty here. DroneDesk asks only for the scopes of the services you leave switched on.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**, application type **Desktop app**.
   Download the JSON file.

## 2. Connect in DroneDesk

1. Tray menu → **Подключения…** → **Файл клиента Google…**, then choose the downloaded JSON.
2. Untick any Google service you don't want. Only the ticked ones are requested.
3. Click **Подключить Google**. Your browser opens Google's consent page. When you allow access, the page says
   "DroneDesk: готово" and the panel shows the account.

## Scopes requested

| Service | Scope | Why |
|---|---|---|
| Gmail | `gmail.readonly`, `gmail.compose` | search and read mail; create drafts and send them (sending always asks first) |
| Calendar | `calendar.events` | read, create, move and delete your events |
| Drive | `drive` | search all your files (the narrower `drive.file` only sees files DroneDesk created) |
| Docs | `documents` | create, read and edit Google Docs |
| Sheets | `spreadsheets` | read and edit Google Sheets |
| — | `openid`, `email` | show which account is connected |

## Disconnecting

- **Подключения → Отключить Google** revokes the token at Google and deletes it from Credential Manager.
- Unticking a service (or saying "отключи Google Drive") only switches it off in DroneDesk. The account stays connected.
- If you revoke access at https://myaccount.google.com/permissions, DroneDesk notices on the next request, deletes its
  copy and asks you to connect again.

## What always asks for your "да"

Sending an e-mail (the question names the recipient and the subject), deleting a calendar event, moving a Drive file to
the bin, and the language model proposing any change. The model is never shown the send or delete tools at all.

## Time zone

Events are sent with your Windows UTC offset. To pin an IANA zone (for example for a laptop that travels), set
`"productivity": {"timezone": "Asia/Tashkent"}` in `settings.json`. The Connections panel shows the zone in use.
