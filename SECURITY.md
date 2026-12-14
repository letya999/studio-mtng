# Security policy

We investigate vulnerabilities in the latest Studio Meeting release and in
the current `main` branch. Include the app or plugin version and platform when
you report a problem.

## Report privately

Open a private [GitHub security report](https://github.com/letya999/studio-mtng/security/advisories/new).
If the private form is unavailable, contact [@letya999](https://github.com/letya999)
to arrange a private channel before sending details.

Describe the affected feature, expected and observed behavior, and impact.
Use a synthetic recording, transcript, or test account if an attachment is
needed. Remove access tokens, OAuth configuration, meeting invitations, and
personal paths from logs and screenshots. Please coordinate disclosure through
the report so users can update once a fix is available.

## Data and trust

Report problems with recording ownership, storage boundaries, imported files,
plugin capabilities, credential handling, or network actions initiated by
Studio. Calendar plugins can request network access to approved origins.
Harness plugins can invoke an installed CLI or send prompt content to a
configured API. Review those capabilities in **Settings → Plugins**.

Report vulnerabilities in a third-party provider or model to its maintainer.
If Studio's integration increases the impact, also let us know.
