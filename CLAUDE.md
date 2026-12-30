# Dawnline

End-to-end MLOps platform for day-ahead electricity demand forecasting. The plan is in `docs/PLAN.md`.

## Code comments

Before writing or editing any code or configuration file in this repo, load the `code-comments`
skill (`.claude/skills/code-comments/SKILL.md`) and follow it. In short: few comments, each one
giving a reason the code cannot show.

## Goals and limits

- A portfolio project that should look and work like a real MLOps platform.
- Runs on one laptop with no cloud and no GPU needed. WSL 2 gets about 16 GB of memory.
- Must stay easy to move to a cloud: change configuration, not code.
- Maintained by one person, so prefer fewer moving parts.

## Making decisions

- Before choosing a tool, version, pattern or architecture, search the web. Prefer official docs
  and recent sources. Don't rely on memory.
- Compare 2-3 realistic options, including the simplest one. Recommend one, with the reason, the
  trade-off and source links.
- Judge options against the goals and limits above. If the industry standard is too heavy for us,
  say so, use the simpler option and note what production would use.
- Skip this for small, easily reversed choices. Follow the existing code.
- If something can't be verified, say so.

## Files

- Put files where the tool's docs or common convention expect them.
- Edit an existing file before creating a new one. Add a folder only when current files need it,
  not for possible future use.

## Tests

- Test behaviour whose failure would matter: data validation, feature logic, the training/serving
  match, the API contract, and bugs we have fixed.
- Don't test library code or trivial code, or chase a coverage number.
- No flaky tests: fix random seeds, control the clock, avoid live network calls, and wait for a
  condition instead of sleeping.
- When behaviour changes, update its tests in the same change. Delete tests that no longer protect
  anything. Never weaken a test just to make it pass.
- Run the relevant tests before saying work is done, and report the result.

## Works for everyone

- A stranger must be able to run everything from a fresh clone using only the README. No personal
  paths, usernames or undocumented manual steps.
- Pin versions. Check prerequisites and fail with a clear message.
- Document caveats in the README next to the step they affect: supported OS, memory, disk, ports and
  known limitations. Say what was not tested.

## Commands

- Setup: `uv sync`
- All tests: `uv run pytest`
- One file: `uv run pytest tests/test_config.py`
- Lint and format: `uv run pre-commit run --all-files`

## Scripts and cluster

- Scripts are Bash and must run on Bash 3.2, which macOS ships.
- Each tool's script covers its full lifecycle: install, status, uninstall, help.
- Shared layers get their own script. A tool that depends on one checks that it is ready and stops
  without changing anything if it isn't.
- Never delete the `dawnline-data` Docker volume without asking. It holds all saved data.

## Git

- Work on a `feat/<topic>` branch and merge to `master` through a pull request.
- Commit messages start with a type: `feat:`, `fix:`, `docs:`, `test:`.
- Commit or push only when asked.
