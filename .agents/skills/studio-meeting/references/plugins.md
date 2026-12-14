# Plugin maintenance

Use the [catalog](../../../../plugins/README.md) and
[manifest API](../../../../docs/plugin-api.md). For a new calendar sign-in
method, start with the Bitrix24 manifest and its `index.ts`. It covers browser
OAuth, a token, CalDAV, iCalendar, and webhooks. Keep the plugin ID, existing
method IDs, endpoint and permission semantics stable. Give the new method
its own ID and request only the operations it needs. The broker owns
credential attachment and origin checks.

For a harness update, preserve its manifest ID and `kind`. Check argument
arrays, input and output mode, and the bounded execution timeout with the
existing harness code. A custom CLI and an OpenAI-compatible API are
different connection types. Confirm what data the configured provider sees.

Build harness packages with `uv run python scripts/build-plugins.py --type harness`.
Run the focused `summaries.test.ts` Bun tests from the desktop directory.
Build calendar packages before running `uv run pytest tests/test_calendar_plugins.py`
to exercise the compiled cross-account fixture as well as broker tests.
Use synthetic accounts and Playwright plugin approval and reinstall scenarios.
Update the plugin's `README.md` and `README.ru.md` together.
