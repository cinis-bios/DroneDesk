"""Many real-world phrasings through the real engine and this PC's program list. Nothing is executed.

    .venv\\Scripts\\python.exe scripts\\scenario_check.py [report.txt]

Each line: phrase -> expected tool (or NoMatch for "not a command, the local model answers").
Prints the failures; exit code 1 if any.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dronedesk.catalog import Catalog  # noqa: E402
from dronedesk.commands.engine import Ask, Call, Engine, NoMatch, Reply  # noqa: E402
from dronedesk.config import data_dir  # noqa: E402
from dronedesk.memory import AliasStore  # noqa: E402
from dronedesk.tools import yandex_music  # noqa: E402

CASES = """
# --- opening sites and programs
открой ютуб | web.open
открой youtube | web.open
нори открой ютуб | web.open
открой пожалуйста ютуб | web.open
можешь открыть ютуб | web.open
запусти ютуб | web.open
зайди на ютуб | web.open
открой ютюб | web.open
открой юту | web.open
рот ютуб | web.open
открой телеграм | apps.open
открой телегу | apps.open
запусти телеграмм | apps.open
открой дискорд | apps.open
запусти браузер | apps.open
открой хром | apps.open
открой гугл | web.open
открой вк | web.open
открой вконтакте | web.open
открой гитхаб | web.open
открой переводчик | web.open
открой яндекс музыку | apps.open
запусти яндекс музыку | apps.open
открой блокнот | apps.open
открой калькулятор | apps.open
открой диспетчер задач | apps.open
открой настройки | apps.open_uri
открой настройки звука | apps.open_uri
открой папку загрузки | files.open_folder
открой загрузки | files.open_folder
открой документы | files.open_folder
открой рабочий стол | files.open_folder
открой корзину | apps.open_uri
закрой телеграм | apps.close
закрой дискорд | apps.close
# --- music in the app
включи imagine dragons | music.play
включи кино группа крови | music.play
включи группу кино | music.play
включи песню believer | music.play
включи believer в яндекс музыке | music.play
поставь в яндекс музыке рамштайн | music.play
включи мою волну | music.wave
поставь мою волну | music.wave
включи музыку | media.play
# --- youtube
включи видео про котов | web.youtube
найди на ютубе обзор айфона | web.youtube
найди в ютубе как приготовить плов | web.youtube
включи на ютубе лофи | web.youtube
# --- media control
пауза | media.pause
поставь на паузу | media.pause
поставь видео на паузу | media.pause
останови музыку | media.pause
стоп музыка | media.pause
продолжи | media.play
продолжай | media.play
сними с паузы | media.play
плей | media.play
следующий трек | media.next
следующая песня | media.next
дальше | media.next
переключи песню | media.next
предыдущий трек | media.previous
верни прошлую песню | media.previous
что сейчас играет | media.now_playing
что за песня | media.now_playing
перемотай на 3:14 | media.seek
перемотай на одну минуту | media.seek
перемотай вперёд на 10 секунд | media.seek_relative
перемотай назад | media.seek_relative
# --- volume and screen
убавь громкость | volume.change
сделай потише | volume.change
тише | volume.change
погромче | volume.change
сделай погромче | volume.change
громкость на 50 | volume.set
громкость 30 | volume.set
поставь громкость на максимум | volume.set
выключи звук | volume.mute
включи звук | volume.mute
убавь яркость | brightness.change
яркость на 70 | brightness.set
# --- system
сделай скриншот | system.screenshot
скриншот | system.screenshot
делать скриншот | system.screenshot
заскринь экран | system.screenshot
который час | system.time
сколько времени | system.time
какое сегодня число | system.date
заблокируй компьютер | system.lock
что грузит компьютер | system.load
# --- windows and tabs
сверни окно | windows.minimize
сверни все окна | windows.show_desktop
покажи рабочий стол | windows.show_desktop
разверни окно | windows.maximize
закрой окно | windows.close
переключись на другое окно | windows.switch
новая вкладка | keys.press
открой новую вкладку | keys.press
закрой вкладку | keys.press
верни закрытую вкладку | keys.press
обнови страницу | keys.press
прокрути вниз | keys.scroll
пролистай вверх | keys.scroll
нажми энтер | keys.press
нажми контрол ц | keys.press
напечатай привет как дела | keys.type
# --- telegram
открой чат с мамой | telegram.open_chat
открой в телеграме чат саша | telegram.open_chat
напиши в телеграм маме привет | telegram.send
напиши маме в телеграм я скоро буду | telegram.send
# --- search, memory, assistant
найди в интернете рецепт борща | web.search
погугли погода в ташкенте | web.search
запомни ютуб как видосы | memory.save_alias
создай папку проекты | files.create_folder
стоп | assistant.stop
хватит | assistant.stop
спи | assistant.sleep
иди спать | assistant.sleep
что ты умеешь | assistant.help
# --- conversation: NOT commands, the local model answers
расскажи что такое черная дыра | NoMatch
как дела | NoMatch
привет | NoMatch
кто ты | NoMatch
что такое дерево | NoMatch
почему небо голубое | NoMatch
посоветуй фильм на вечер | NoMatch
как приготовить плов | NoMatch
сколько будет два плюс два | NoMatch
"""


def main() -> int:
    d = data_dir()
    catalog = Catalog(AliasStore(d / "aliases.json"), d / "apps-cache.json", Path.home() / "Pictures" / "DroneDesk")
    catalog.refresh_apps()
    engine = Engine(catalog, music="yandex" if yandex_music.installed() else "youtube")
    rows, failures = [], 0
    for line in CASES.strip().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        phrase, expected = (part.strip() for part in line.split("|"))
        outcome = engine.match(phrase)
        got = outcome.tool if isinstance(outcome, Call) else type(outcome).__name__
        ok = got == expected
        detail = getattr(outcome, "params", None) or getattr(outcome, "text", "") or getattr(outcome, "question", "")
        failures += not ok
        rows.append(f"{'ok  ' if ok else 'FAIL'} {phrase!r:44} -> {got:22} {'' if ok else '(expected ' + expected + ')'} {detail}")
    report = "\n".join(rows) + f"\n\n{len(rows) - failures}/{len(rows)} as expected"
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(report, encoding="utf-8")
    else:
        print(report)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
