# Лицензии и заимствования

## Capricorn (MIT)

Copyright (c) 2026 kystt29 — https://github.com/kystt29/capricorn

Из Capricorn **не скопирован код и не взяты изображения/анимации персонажа**. Использованы идеи и
наблюдения, на основе которых код DroneDesk написан заново:

- идея потокового распознавания с живым текстом (в DroneDesk теперь сделана по-своему: GigaAM по накопленному звуку);
- пробуждение по имени внутри распознанного текста с вариантами написания и «окном» для следующих фраз;
- словарь произношения клавиш (вин, контрол, эскейп, «эф четыре»…) и названий папок;
- последовательность автоматизации Telegram Desktop (поле поиска → проверка заголовка окна → вставка текста);
- ввод текста через SendInput с KEYEVENTF_UNICODE.

Текст лицензии MIT Capricorn:

> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and
> associated documentation files (the "Software"), to deal in the Software without restriction,
> including without limitation the rights to use, copy, modify, merge, publish, distribute,
> sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions: The above copyright notice and this
> permission notice shall be included in all copies or substantial portions of the Software.
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.

Сознательно **не** перенесено из Capricorn: облачное распознавание Google (`use_google_stt`),
облачный голос Microsoft edge-tts, клиент Anthropic.

## Образ персонажа (аватар)

Образ «Узи» — **чужая работа**, в проект не входит. Это фан-модель PNGTuber для программы PNGTuber Remix
(персонаж из мультсериала Murder Drones), которую пользователь скачал отдельно (`UZI PNGTUBER V.1`).
Имя автора и условия использования **в файле модели не указаны** — перед любой публикацией или передачей
образа другим людям их нужно узнать у автора.

- Скрипт `scripts/import_avatar.py` читает `.pngRemix` и записывает готовые слои в папку данных пользователя
  (`%APPDATA%\NORI2\avatar\uzi`), **вне** проекта. Сам файл модели не изменяется.
- Формат `.pngRemix` — двоичная сериализация Godot; читалка написана с нуля (`dronedesk/avatar/godotvar.py`),
  код PNGTuber Remix не использовался.
- Встроенный запасной портрет (тёмный бюст с рогами) нарисован кодом и ни на чьём рисунке не основан.

### Мини-персонажи (Uzi, V, N, J, Cyn) — арт MegBanned

Набор `MDMiniPNGtubers.rar` (`MINIUZI/MINIV/MININ/MINIJ/MINICYN.pngRemix`) нарисовала и опубликовала **MegBanned**
(Instagram: [@megbanned](https://instagram.com/megbanned)). 28.10.2026 автор разрешила использовать эти аватары в
приложении **при условии указания авторства** (переписка в Instagram у владельца проекта). Поэтому её имя стоит в окне
«О программе», на экране выбора дрона, в данных каждого персонажа (`credit` в `avatar.json`), в README, и должно стоять
на странице GitHub и на сайте, когда они появятся. Аватар Nori Doorman автор рисует сейчас: до его выхода Нори в
списке есть, но выбрать её нельзя.

По словам владельца проекта, автор разрешила и распространять эти картинки вместе с приложением (27.12.2026), с указанием
авторства. Они лежат в архиве релиза, а не среди исходников; лицензия DroneDesk на них не распространяется.

Импорт: `scripts/import_mini_pack.py` пишет слои в `%APPDATA%\NORI2\avatar\mini_*`, вне проекта. Сами персонажи
Murder Drones принадлежат Glitch Productions, это фан-арт по сериалу. Иконка приложения вырезается из выбранного
персонажа. Большой «UZI PNGTUBER V.1» — другой файл, его автор не установлен (не считать, что это MegBanned).


## Голоса дронов (RVC)

Модель `Uzi_Doorman_Rus_e300_s1200.pth` и индекс — **чужая работа** (фан-озвучка персонажа; архив
`Uzi Doorman (Murder Drones) Rus Dub.zip` из загрузок пользователя). Автор и условия использования в
архиве не указаны: только для личного использования, без публикации результата и самой модели, пока
условия не уточнены. Лежит в `models/rvc/uzi` (вне системы контроля версий, `models/` в `.gitignore`).
Так же подключены (2026-10-29) модели **V, N, J** (`V/N/J (Murder Drones) Rus Dub.zip`) и **Cyn** (`MurderSyn.zip`,
файл `Syn_e1600_s8000.pth`) из загрузок пользователя: `models/rvc/v`, `n`, `j`, `cyn`. Это такие же чужие фан-озвучки:
автор и условия использования в архивах не указаны, поэтому они только для личного использования и **не должны
попадать на GitHub и сайт**, пока автор и условия не выяснены (папка `models/` не входит в систему контроля версий).
Файлы `.pth` перед подключением загружены в режиме «только тензоры» (`weights_only=True`), то есть исполняемого
кода внутри нет. Второй вариант голоса Узи (`Uzi Doorman-rus dub.zip`, `e500`) не подключался.

Вспомогательные модели скачаны с Hugging Face: `r3gm/hubert_base` (HuBERT) и `r3gm/sonitranslate_voice_models`
(`rmvpe.pt`), лицензии на страницах репозиториев **не проверялись**. Пакет `infer-rvc-python` — MIT; torch — BSD.

## Голоса дронов (XTTS-v2)

Модель **XTTS-v2** (huggingface.co/coqui/XTTS-v2, `models/xtts`) распространяется по **Coqui Public Model License 1.0.0
(https://coqui.ai/cpml.txt): только некоммерческое использование**, и того, кто получает от вас копию модели или её вывод, надо
уведомить об этих условиях. Текст: `models/xtts/LICENSE.txt`. Личное и любительское использование разрешено; коммерческое нет,
и это распространяется на всю озвучку, сделанную этой моделью. Модель в проект не входит (`models/` вне контроля версий).

Образцы голосов `models/voices/<дрон>/ref.wav` сделаны из тех же фан-моделей RVC (см. выше), поэтому к ним относится то же
ограничение: только для личного использования, **не публиковать** ни образцы, ни озвученные фразы (`models/voices/*/lines`), пока
условия авторов фан-моделей неизвестны. Голоса персонажей Murder Drones в русском дубляже принадлежат их правообладателям и актёрам.

## Модели

| Модель | Источник | Лицензия |
|---|---|---|
| Qwen3-ASR-1.7B (ONNX int4), основное распознавание | huggingface.co/andrewleech/qwen3-asr-1.7b-onnx (оригинал: Qwen/Qwen3-ASR-1.7B) | Apache-2.0 (так указано в метаданных репозитория выгрузки; страница оригинала Qwen **не перепроверялась**) |
| GigaAM-Multilingual (ONNX int8), запасное распознавание | huggingface.co/istupakov/gigaam-multilingual-large-ctc-onnx (оригинал: ai-sage/GigaAM-Multilingual) | MIT |
| Whisper (OpenVINO), необязательный второй проход при GigaAM | лежит в `models/whisper-ov`, `setup.bat` его не ставит | **не проверялась**; для Qwen не нужен |
| ru_RU-dmitri-medium (Piper) | huggingface.co/rhasspy/piper-voices | см. MODEL_CARD голоса в репозитории piper-voices — **здесь не проверено** |
| granite4.1:3b (Ollama, необязательно) | ollama.com | Apache 2.0 (показывает `ollama show granite4.1:3b`) |

## Библиотеки (проверено по метаданным пакетов)

- **piper-tts 1.8.0 — GPL-3.0-or-later.** Для личного использования ограничений нет. При
  **распространении** DroneDesk вместе с этой библиотекой действуют условия GPL-3.0 (исходный код
  открыт, совместимая лицензия для всей сборки).
- PySide6 — LGPL-3.0 (используется как динамическая библиотека).
- onnx-asr — MIT. onnxruntime, sounddevice, pycaw, comtypes, winrt — MIT. psutil, numpy — BSD.
  Pillow — MIT-CMU.

## Шрифт заставки

`Futura MdCn BT` (Bitstream, коммерческий) пользователь положил в свою папку данных (`fonts`): он **не входит в проект и
не распространяется**. Без него заставка набирает название системным шрифтом Windows (Bahnschrift). Логотип Murder
Drones не копируется: надпись DRONEDESK набрана шрифтом, сам знак сериала не используется.
