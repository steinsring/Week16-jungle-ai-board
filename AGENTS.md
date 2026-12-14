# Repository Guidelines

## Project Structure

The `whyblunder` workspace currently contains only this guide. The recommendations below are starting points for the first implementation.

Follow the chosen framework’s directory layout. If it leaves the layout open, use `src/` for application code, `tests/` for automated tests, and `assets/` for static files. Create each directory when it has content. Keep test fixtures under `tests/fixtures/` so they stay separate from shipped assets.

## Build, Test, and Development

No build, test, or local development commands are configured yet. When introducing the toolchain, add a root `README.md` with the required runtime version and commands to install dependencies, start the application, run tests, and build a release. Verify each command from the project root in a clean checkout.

## Coding Style and Naming

Use the language’s standard formatter for indentation and spacing. If you introduce a formatter or linter, commit its configuration and document how to run it. Name modules after their responsibility and follow the language’s file naming conventions.

## Testing Guidelines

No test framework or coverage threshold has been selected. Choose a runner that discovers tests automatically. Mirror source paths under `tests/` and use the runner’s default filename pattern. Name each test for the behavior it checks, such as `rejects empty input`. For bug fixes, confirm the regression test fails before the fix and passes afterward.

## Commits and Pull Requests

There is no local Git history to establish a commit convention. Use short, imperative subjects such as `Add local setup instructions`.

In each pull request, explain the change and its purpose, link any related issues, and list the checks you ran with their results. Include before-and-after screenshots for visible interface changes.
