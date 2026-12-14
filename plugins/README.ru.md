# Плагины Studio Meeting

[English](README.md)

Скачайте файл `.stplug` из [релизов](https://github.com/letya999/studio-mtng/releases).
Откройте **Настройки → Плагины**, выберите файл и проверьте, какие действия ему
доступны, куда он обращается и как использует данные для входа. Затем настройте
подключение в **Моих календарях** или в разделе агентов. Плагины агентов из этого
каталога входят в установщик.

## Календари

- [Google Calendar](calendar/google-calendar/README.ru.md)
- [Yandex Calendar](calendar/yandex-calendar/README.ru.md)
- [Bitrix24 Calendar](calendar/bitrix24-calendar/README.ru.md)

## Агенты для резюме

- [Antigravity](harness/agy/README.ru.md)
- [Claude Code](harness/claude/README.ru.md)
- [Codex](harness/codex/README.ru.md)
- [Custom CLI](harness/custom/README.ru.md)
- [Devin CLI](harness/devin/README.ru.md)
- [Grok Build](harness/grok/README.ru.md)
- [Oh My Pi](harness/omp/README.ru.md)
- [OpenAI-compatible API](harness/openai-compatible/README.ru.md)
- [OpenCode](harness/opencode/README.ru.md)
- [Pi](harness/pi/README.ru.md)

## Сборка из исходников

Установите Bun, [Extism JS PDK](https://github.com/extism/js-pdk) и
[Binaryen](https://github.com/WebAssembly/binaryen). Команда `wasm-merge`
должна быть доступна в PATH. Выполните команды из корня репозитория.
Готовые пакеты появятся в `apps/desktop/release/plugins/`.

```sh
bun install --cwd plugins/calendar --frozen-lockfile
uv run python scripts/build-plugins.py
```

С флагом `--type harness` Python соберёт только плагины агентов, с флагом
`--type calendar` — только плагины календарей. Формат манифеста и правила
совместимости описаны в [документации API плагинов](../docs/plugin-api.md).
