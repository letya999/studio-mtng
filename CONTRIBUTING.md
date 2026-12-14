# Contributing to Studio Meeting

Open an issue for behavior you can describe with a short recording, fake
calendar event, or concrete expected result. Use the
[private security process](SECURITY.md) for vulnerabilities.

1. Fork the repository and branch from `dev`.
2. Read [AGENTS.md](AGENTS.md) for repository rules and
   [architecture](docs/architecture.md) for the desktop and worker boundary.
3. Test the behavior you changed. Use temporary files and simulated connectors
   so contributors can run checks without downloading models.
4. Open a pull request against `dev`. Explain the user-facing change, provide the
   verification you ran, and link related issues. Update the English README and
   its Russian counterpart when the steps or behavior change.

Run the Python checks from the root.

```sh
uv sync --extra dev
uv run ruff check .
uv run pytest
```

For desktop changes, install Node.js 24, Bun, and just, then run `just check`.
Renderer changes require a browser component test. Flows that cross component or
desktop-bridge boundaries also need a scenario test with controlled fixtures.

The maintainer promotes tested changes from `dev` to protected `main`. See the
[release procedure](docs/releasing.md) for versioning and artifacts. By submitting
a contribution, you agree to license it under the [project license](LICENSE.md)
and [attribution terms](NOTICE.md).
