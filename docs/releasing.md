# Releasing Studio Meeting

## Prepare on dev

1. Review the user-visible changes and choose a version using
   [Semantic Versioning](https://semver.org/). For a pre-1.0 release, communicate
   any compatibility changes in the notes.
2. Set the same version in `pyproject.toml`, `apps/desktop/package.json` and
   the web image tag in `deploy/compose.yaml`, then
   run `uv lock` and `bun install --cwd apps/desktop`. Add a `## vX.Y.Z - YYYY-MM-DD`
   section to `CHANGELOG.md`. The release copies that section as its notes.
3. Run `just check` and `just check-web`, review the lockfiles and scan for secrets. Use
   **Actions → Release → Run workflow** on `dev` to test packaging on GitHub
   without creating a release. Review smoke checks, compatibility, and
   installer availability per platform.
4. Open the release PR from `dev` to `main`. The maintainer reviews the
   changes and merges once required checks pass.

## Publish from main

Fetch the merged `main`, then create an annotated tag for the exact commit.
Use the release version in place of `X.Y.Z`.

```sh
git fetch origin main
git tag -a vX.Y.Z origin/main -m "Studio Meeting vX.Y.Z"
git push origin refs/tags/vX.Y.Z
```

Push the tag from your own Git session. A push made by a workflow's
`GITHUB_TOKEN` does not start another push workflow. If the tag reaches GitHub
without a release run, **Release recovery** checks the version on `main`
every 15 minutes and dispatches **Release** for the matching annotated tag.
GitHub can delay scheduled runs. Recovery respects existing releases and
runs. If a release job fails, retry it from its Actions page.

The workflow checks that the tag matches the Python, desktop and web image
versions and points to a commit on `main`. It tests the web image with
PostgreSQL and archives that same image. It runs the desktop checks, packages installer payloads
on native runners, runs each packaged CPU worker's health check, and builds
and tests the project plugins. The health check uses an empty temporary data
directory and loads no speech models.
If your local release directory contains old packages, target the unpacked
payload with `uv run python scripts/check-release.py smoke --payload PATH`.

Publishing uploads Windows NSIS, macOS arm64 DMG, Linux AppImage,
the web Docker image archive and `.stplug` packages. The release also includes:

- `BUILD-INFO.txt` with the tag, source commit, and GitHub Actions run.
- `SHA256SUMS` for each uploaded asset.
- A source archive of the exact commit used for the packages.

A failed build leaves the tag for investigation. Retry failed jobs for
transient failures. Fix source failures in a new commit. If the affected tag
is already public, use a new version. The publish job can resume an
incomplete draft and refuses to overwrite a published release.

## Distribution and issue triage

Public installers use system FFmpeg. Local `just desktop-package` bundles the
FFmpeg chosen on the build machine. The first public installers are unsigned.
Models and OBS are installed or downloaded separately.

For release issues, record the installer name, platform, app version, and
the relevant workflow run or diagnostic event. Use an isolated application
data folder and synthetic media. Keep meeting details, identifiers, and
credentials out of public issues.

Maintainers manage the GitHub description, topics, branch rules, and private
reporting in repository settings. The GitHub social preview is
[`studio-cover.jpg`](assets/studio-cover.jpg). A square
[avatar asset](assets/studio-avatar.jpg) is also available.
