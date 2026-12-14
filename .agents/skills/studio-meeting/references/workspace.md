# Workspace and checks

From the checkout, run `git status --short` and confirm that
`pyproject.toml` and `apps/desktop/package.json` are present. Check
`uv --version` for Python work. For the desktop also check `node --version`,
`bun --version`, `just --version`, and `ffmpeg -version`. Use the installation
instructions in the root [README](../../../../README.md) if a required tool is missing.

- Run `just dev` to start the desktop app. Use `uv run lws-transcribe --help`
  for the CLI. Use CPU Docker when the requested work concerns Compose.
- Read [architecture](../../../../docs/architecture.md) to locate Electron
  main, preload, renderer, the Python worker, and file storage. Reuse their
  interfaces before introducing a new layer.
- Use `uv run pytest` with temporary databases and a fake provider for Python
  changes. For desktop UI, follow the component and scenario requirements
  in [AGENTS.md](../../../../AGENTS.md). The fake `window.studio` bridge lives
  in `apps/desktop/tests/desktopFixture.ts`.
- Run `just check` before handing off desktop work. Run manual workflows in a
  fresh `STUDIO_MTNG_DATA` directory. Reserve model downloads and real meetings
  for an explicitly requested end-to-end check.

Studio Meeting uses the [Agent Skills format](https://agentskills.io/specification).
In a harness that discovers `.agents/skills`, open the checkout normally. In a
harness with another discovery path, install the whole `studio-meeting` directory
under its supported skills location or explicitly open this checkout's
`SKILL.md`. Keep references with the skill. For an installed copy, resolve
links into the project from the original skill path in the checkout.
Examples include Codex and OpenCode
workspace skills and Claude Code's `.claude/skills` location. Harnesses without
skill discovery can read `SKILL.md` and its references as repository files.
