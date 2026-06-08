# Local Whisper Studio

Локальное минималистичное приложение для транскрибации аудио и видео через Whisper.

Сделано под сценарий: кинул `mp3/mp4/wav/m4a`, увидел прогресс, получил транскрипт, смысловые чанки, таймкоды, speaker labels при включенной диаризации, и экспорт в `md/txt/csv/json/zip`.

По умолчанию проект заточен под русскую речь:

- language: `ru`
- model: `medium`
- compute type: `int8`
- VAD: включен
- word timestamps: включены

## Что умеет

- Streamlit UI на `http://localhost:8501`
- запуск без Docker через `uv`
- запуск в Docker CPU
- запуск в Docker GPU через отдельный compose override
- автоматическое скачивание Python 3.12 через `uv`, если Python не установлен
- автоматическое скачивание Whisper-модели при первом использовании
- локальный cache моделей в `data/models`
- хранение исходных записей в `data/recordings`
- хранение экспортов в `data/outputs`
- извлечение аудио из видео через `ffmpeg`
- смысловые чанки с таймкодами
- сегменты с таймкодами
- удобные copyable text areas
- экспорт в Markdown, TXT, JSON, CSV и ZIP
- опциональная диаризация через `pyannote.audio`
- тесты для chunking/storage/timecode
- `AGENTS.md` для ИИ-агентов и вайб-кодинга

## Почему такой стек

- `uv` управляет Python-проектом и может автоматически скачать нужную версию Python, если она требуется проекту.
- `faster-whisper` использует CTranslate2 и быстрее/экономнее оригинального Whisper в типичных локальных сценариях.
- `Streamlit` дает быстрый локальный UI с загрузкой файлов, прогрессом и download-кнопками.
- `pyannote.audio` вынесен в optional extra, потому что speaker diarization тяжелее и часто требует Hugging Face token.
- Docker добавлен как стерильный режим запуска, но не является обязательным.

## Структура

```text
local-whisper-studio/
  app.py                         # Streamlit entrypoint
  src/local_whisper_studio/       # основная логика
  tests/                          # pytest tests
  scripts/                        # install/preload helpers
  data/
    recordings/                   # исходники и wav после ffmpeg
    outputs/                      # результаты транскрибации
    models/                       # cache моделей faster-whisper
  Dockerfile
  docker-compose.yml
  docker-compose.gpu.yml
  README.md
  AGENTS.md
```

## Быстрый запуск без Docker на Windows

Открой PowerShell в папке проекта:

```powershell
.\run.ps1
```

Скрипт:

1. проверит `uv`
2. установит `uv`, если его нет
3. подтянет Python 3.12 и зависимости
4. запустит Streamlit

Потом открой:

```text
http://localhost:8501
```

Также можно двойным кликом по:

```text
run.bat
```

## Быстрый запуск без Docker на macOS/Linux

```bash
./run.sh
```

Или вручную:

```bash
uv sync
uv run streamlit run app.py
```

## Запуск в Docker CPU

```bash
docker compose up --build
```

Открыть:

```text
http://localhost:8501
```

Данные сохраняются на хосте в `./data`, потому что compose монтирует volume:

```yaml
./data:/app/data
```

То есть модели, записи и экспорты не пропадают после перезапуска контейнера.

## Запуск в Docker GPU

Только если у тебя NVIDIA GPU и настроен проброс GPU в Docker.

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build
```

GPU override выставляет:

```text
LWS_DEFAULT_DEVICE=cuda
LWS_DEFAULT_COMPUTE_TYPE=float16
```

Если GPU не настроен, используй обычный CPU Docker или запуск через `uv`.

## Скачает ли модель само?

Да.

При первом запуске транскрибации `faster-whisper` скачает выбранную модель в:

```text
data/models/
```

Дальше она используется локально и повторно не скачивается.

Можно заранее прогреть модель:

Windows:

```powershell
.\scripts\preload-model.ps1 -Model medium
```

macOS/Linux:

```bash
./scripts/preload-model.sh medium
```

В Docker можно сделать так:

```bash
docker compose run --rm local-whisper-studio uv run lws-preload-model --model medium --device auto --compute-type int8
```

## Рекомендованные модели

Для русского на обычном ноуте:

```text
small  -> быстро, качество норм для чистой речи
medium -> лучший баланс для русского
large-v3 -> лучше, но тяжелее
large-v3-turbo -> быстрее large-v3, если доступна в faster-whisper
```

Рекомендованный старт:

```text
model: medium
language: ru
device: auto
compute_type: int8
VAD: on
word timestamps: on
```

Если есть NVIDIA GPU:

```text
model: large-v3 или large-v3-turbo
device: cuda
compute_type: float16
```

## Диаризация, разные спикеры

Базовая транскрибация работает без токенов.

Для speaker diarization нужен optional extra и Hugging Face token:

```bash
uv sync --extra diarization
```

Потом в UI включи:

```text
Определять разных спикеров
```

И вставь Hugging Face token.

По умолчанию используется:

```text
pyannote/speaker-diarization-community-1
```

Важно: diarization определяет `кто когда говорил`, но не транскрибирует сама по себе. В проекте она накладывается поверх Whisper-сегментов.

## CLI режим

Можно транскрибировать файл без UI:

```bash
uv run lws-transcribe ./my-recording.mp3 --model medium --language ru
```

## Тесты

Windows:

```powershell
.\test.ps1
```

macOS/Linux:

```bash
./test.sh
```

Или напрямую:

```bash
uv sync --extra dev
uv run ruff check .
uv run pytest
```

## Где лежат файлы

```text
data/recordings/<job-id>/source.mp3
data/recordings/<job-id>/audio_16k_mono.wav

data/outputs/<job-id>/transcript.md
data/outputs/<job-id>/transcript.txt
data/outputs/<job-id>/transcript.json
data/outputs/<job-id>/segments.csv
data/outputs/<job-id>/chunks.csv
data/outputs/<job-id>/exports.zip

data/models/<downloaded-whisper-models>
```

## Частые проблемы

### ffmpeg not found

Без Docker нужно установить `ffmpeg`.

Windows варианты:

```powershell
winget install Gyan.FFmpeg
```

или:

```powershell
choco install ffmpeg
```

В Docker `ffmpeg` уже установлен.

### CUDA не работает в Docker

Проверь, что Docker видит GPU:

```bash
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi
```

Если не видит, запускай CPU mode.

### Модель долго скачивается

Это нормально на первом запуске. Потом модель лежит в `data/models`.

### Диаризация не работает

Проверь:

- установлен extra `diarization`
- есть Hugging Face token
- у токена есть доступ к модели pyannote
- модельные terms приняты на Hugging Face

## Принципы проекта

- локальность важнее облачной магии
- Docker есть, но не навязан
- зависимости не ставятся глобально, кроме `uv` и `ffmpeg` в non-Docker режиме
- тяжелые ML-пакеты импортируются лениво
- вся бизнес-логика вынесена из Streamlit UI и покрывается тестами
- результат должен быть удобно копировать кусками, а не только скачивать файлом
