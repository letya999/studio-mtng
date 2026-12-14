# Studio Meeting plugins

[Russian](README.ru.md)

Download a plugin `.stplug` from [Releases](https://github.com/letya999/studio-mtng/releases).
In Studio, open **Settings → Plugins**, select the package, and review the
requested operations, network destinations, and credential handling. Then
configure the connection in **My calendars** or **Harnesses**. The desktop
installer includes the project’s harness packages.

## Calendars

- [Google Calendar](calendar/google-calendar/README.md)
- [Yandex Calendar](calendar/yandex-calendar/README.md)
- [Bitrix24 Calendar](calendar/bitrix24-calendar/README.md)

## Summary harnesses

- [Antigravity](harness/agy/README.md)
- [Claude Code](harness/claude/README.md)
- [Codex](harness/codex/README.md)
- [Custom CLI](harness/custom/README.md)
- [Devin CLI](harness/devin/README.md)
- [Grok Build](harness/grok/README.md)
- [Oh My Pi](harness/omp/README.md)
- [OpenAI-compatible API](harness/openai-compatible/README.md)
- [OpenCode](harness/opencode/README.md)
- [Pi](harness/pi/README.md)

## Build from source

Install Bun, [Extism JS PDK](https://github.com/extism/js-pdk), and
[Binaryen](https://github.com/WebAssembly/binaryen) with `wasm-merge` on PATH.
Run the commands below in the repository root. The packages will be in
`apps/desktop/release/plugins/`.

```sh
bun install --cwd plugins/calendar --frozen-lockfile
uv run python scripts/build-plugins.py
```

Use `--type harness` to build only harnesses with Python or `--type calendar` for
calendar adapters. For the manifest format and compatibility rules, see the
[plugin API](../docs/plugin-api.md).
