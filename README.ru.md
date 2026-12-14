<div align="center">
  <img src="docs/assets/studio-cover.jpg" alt="Значок календаря Studio Meeting на тёмно-синем фоне со звуковой волной" width="100%">
  <h1>Studio Meeting</h1>
  <p><strong>Запишите встречу. Вернитесь к нужному моменту.</strong></p>
  <p>Расшифровка на процессоре, календари и библиотека записей в одном приложении.</p>
  <p><a href="https://github.com/letya999/studio-mtng/releases">Скачать</a> · <a href="#быстрый-старт">Быстрый старт</a> · <a href="#календарь-в-работе">Демо</a> · <a href="plugins/README.ru.md">Плагины</a> · <a href="README.md">English</a></p>
  <a href="https://github.com/letya999/studio-mtng/actions/workflows/desktop.yml"><img alt="Проверки сборки" src="https://github.com/letya999/studio-mtng/actions/workflows/desktop.yml/badge.svg?branch=dev"></a>
  <a href="LICENSE.md"><img alt="Лицензия AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-295fba"></a>
</div>

## Быстрый старт

1. Скачайте установщик для Windows x64, macOS с Apple Silicon или Linux x64 из [релизов GitHub](https://github.com/letya999/studio-mtng/releases). Там же есть требования к системе и контрольные суммы.
2. Откройте Studio Meeting, нажмите **Добавить файл** и выберите короткий WAV, MP3 или MP4, в котором хорошо слышна речь.
3. Для русского выберите **GigaAM**, для английского и других поддерживаемых языков — **Parakeet**. Запустите расшифровку. В первый раз приложение скачает выбранную модель.
4. Откройте результат в **Библиотеке**. Нажмите на отметку времени, чтобы услышать нужный фрагмент, или сохраните расшифровку в Markdown.

Запись из трея, OBS и подключение календарей описаны в [руководстве для Windows](docs/first-check.md) на английском.

## Календарь в работе

Встречи и участники на скриншотах и в ролике вымышлены.

![Неделя в Studio Meeting с событиями из четырёх календарей разных цветов](docs/assets/calendar-week.png)

<details>
<summary>Посмотреть карточку встречи в тёмной теме</summary>

![Тёмная тема календаря и боковая панель с описанием и участниками встречи Design review](docs/assets/calendar-meeting.png)

</details>

<details>
<summary>Посмотреть демо календаря</summary>

![В демо открывается встреча Design review, затем её карточка переносится в боковую панель](docs/assets/calendar-demo.gif)

</details>

[Открыть видео в MP4](docs/assets/calendar-demo.mp4)

## От встречи до расшифровки

| Задача | Что можно сделать |
| --- | --- |
| Записать | Начать запись из трея, загрузить файл или подключить OBS Studio. |
| Разобрать | Прослушать реплики по отметкам времени, разделить речь по спикерам, подписать участников и найти запись по названию или тегу. |
| Выгрузить | Скопировать расшифровку или сохранить её в выбранную папку. Можно подключить Google Drive и локальный MCP-сервер. |
| Запланировать | Подключить календари через плагины и связать записи с событиями. |
| Продиктовать и подвести итоги | Диктовать в Windows и составлять резюме встречи через настроенный CLI-агент или OpenAI-совместимый API. |

Речь распознаётся на процессоре через ONNX Runtime. После загрузки моделей расшифровка работает без интернета. Если вы подключаете внешние сервисы, приложение может передавать им данные. Например, для резюме выбранная расшифровка и запрос уйдут агенту или API, который вы настроили.

## Запуск из исходников

Установите **Python 3.12**, **uv**, **FFmpeg**, **Node.js 24**, **Bun** и **just**. FFmpeg должен быть доступен в PATH.

```sh
git clone https://github.com/letya999/studio-mtng.git
cd studio-mtng
just dev
```

### Расшифровка из терминала

```sh
uv sync
uv run lws-transcribe ./meeting.wav --model gigaam-v3-e2e-rnnt
```

Для Docker положите файл в `data/recordings`. Контейнер тоже работает на процессоре.

```sh
docker compose run --rm --build local-whisper-studio /app/data/recordings/meeting.wav
```

CLI пишет расшифровки в `data/outputs` и хранит модели в `data/models`. При запуске из исходников приложение использует каталог `data/` в проекте, после установки — системный каталог данных приложения. OBS пишет файлы в папку, указанную в его профиле. Подробнее — в [документации об архитектуре и хранении](docs/architecture.md).

## Плагины и разработка

- [Каталог плагинов](plugins/README.ru.md) для Google Calendar, Яндекс Календаря, Битрикс24 и AI-агентов.
- [Как внести изменения](CONTRIBUTING.md) и [архитектура](docs/architecture.md) с картой кода и командами для тестов.
- [История релизов](CHANGELOG.md) и [проверки](docs/verification.md) по платформам.
- [Политика безопасности](SECURITY.md) с приватным каналом для сообщений об уязвимостях.

Studio Meeting распространяется по [GNU AGPLv3](LICENSE.md) с [условием о сохранении указания на продукт](NOTICE.md) по разделу 7(b).
