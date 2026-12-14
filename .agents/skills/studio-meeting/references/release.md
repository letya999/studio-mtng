# Release and documentation

Follow [releasing](../../../../docs/releasing.md). Compare the lockfiles and
release notes to the source version. Use the packaged worker health check
on each native target, then inspect the checksums and build information for
the exact release commit. Source lint and browser fixtures alone do not prove
that a packaged binary has all native dependencies.

Studio's existing launcher icon is
[`apps/desktop/resources/icon.png`](../../../../apps/desktop/resources/icon.png).
Use [theme tokens](../../../../apps/desktop/src/renderer/theme.css) for colors
and existing Storybook stories for UI examples. The matching
[cover](../../../../docs/assets/studio-cover.jpg) and
[square artwork](../../../../docs/assets/studio-avatar.jpg) are for public
documentation and repository branding. Use fixture data in screenshots.

Write project documentation in English. Update paired `README.ru.md` files
for any changed workflow. Point readers to what they can do now, and identify
platform-specific or unverified behavior in the verification guide.
