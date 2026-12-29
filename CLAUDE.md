# Claudio

An accessible Windows desktop front-end for Claude Code, for screen-reader users. Claude +
audio: it speaks Claude's replies. It is a UI shell over the user's SYSTEM-installed Claude
Code, driven through the Claude Agent SDK (Python), in a wxPython frame of native controls
only.

## Layout

- `Project\` - the app. `main.py` is the entry point, `engine.py` wraps the Agent SDK,
  `ui\` holds the frame and every dialog. `ui\native_transcript.py` is the conversation (a
  read-only rich edit, the message box, Send and Stop), speaking through
  `ui\announce.py`; `chat\` is its model and markdown converter (no wx). `selfupdate\`
  updates CLAUDIO; `updater.py` beside it updates the user's CLAUDE CODE, and the two are
  unrelated.
- `Project\win\` and `Project\mac\` - each system's half of every module that touches
  the system. The module of the same name outside them documents what "the platform
  supplies" and imports one half (`tests/test_platform_parity.py`). `features.py` says
  what a system lacks or does differently.
- `ProjectBuilds\build.bat` - chains `stamp_build.py`, PyInstaller (`pickup.spec`) and Inno
  Setup (`installer.iss`) into `ProjectBuilds\output\Claudio-Setup-<version>.exe`. Every
  build path lives under `ProjectBuilds\`: `build\` (PyInstaller work), `dist\` (the onedir
  app Inno packages) and `output\` (the installers). All three are gitignored.
  `ProjectBuilds/build-mac.sh` is the Mac chain: the same stamp and spec, then
  `output/Claudio-<version>.dmg`, signed ad hoc unless `CLAUDIO_SIGN_IDENTITY` names a
  Developer ID, and notarised when `CLAUDIO_NOTARY_PROFILE` names a notarytool profile.
- `tests\` - the pytest suite (`requirements-dev.txt`). Run the silent tests with
  `.venv\Scripts\python.exe DevTools\run_silent_tests.py`, which puts them on a hidden
  desktop so nothing can take the user's focus; `--watch-focus` names any test that activates
  a window. `-m desktop` adds the tests that open windows and take the mouse and keyboard,
  so ASK THE USER before running those. `tests/window_catalogue.py` builds every window, and
  `tests/test_layout.py` measures each for clipped or misplaced controls;
  `DevTools\layout_check.py` repeats that at 100% and photographs every window in both
  themes.
- `DevTools\` - the dev launchers (`run-sandbox.bat`; `run-mac.command` and the Dock app `make-mac-app.sh` builds on the Mac, in
  the copy `mac_sync.sh` makes and runs commands in over `ssh neo`), checks that need a person, a voice
  or a real Claude session, and the reproductions for CLI behaviour the engine relies
  on. Nothing here ships.

## Read these

READING THIS FROM THE PUBLIC REPO? Skip this section. It points at a private notes repo
that is not published, and nothing below is available to you. Everything a user or a
contributor needs is in `README.md` and the comments in the source.

All of these are in `..\_Notes\Claudio\`, NOT in this repo. Never recreate them here: a
note written into this folder ends up on the internet at the next push.

- `..\_Notes\Claudio\ProjectNotes.md` - what is current. Read at the start of every
  session.
- No `Completed.md` in this project: finished work is a `CHANGELOG.md` line, and a
  rejected method is a comment at the code it concerns.
- `..\_Notes\Claudio\ProjectMemory\ARCHITECTURE.md` - threading, the permission flow and
  message handling.
- `..\_Notes\Claudio\ProjectMemory\Publishing.md` - how this repo went public, and where its earlier
  history is kept.

## Rules specific to this project

- The app runs the user's SYSTEM `claude`, never the SDK's bundled copy. `pickup.spec`
  filters the bundle out and `engine.system_cli_path()` pins `cli_path`.
- All user-facing strings are spoken by a screen reader, not read. No em or en dashes, no
  symbols that carry meaning only visually.
- COMMENT THE TRAP AND THE WHY, NEVER NARRATE THE WHAT. A comment earns its place by saying
  something the code cannot: a measured platform behaviour, a rejected alternative and why
  it failed, an invariant that will be re-broken without it.
- NO PROVENANCE IN THE CODE. No naming who asked for something, no "found on 8th September
  2026", no quotes attributed by name. Who asked and when is in git history. The exception
  is a claim about the outside world that ages: "confirmed against NVDA 2026.1.1".
- A comment stating Claude Code behaviour the app relies on names the DevTools probe that
  re-checks it, such as "(DevTools/mcp_add_probe.py --timing)". This departs from the
  CodeAudit standard on purpose: the behaviour is undocumented and can change in any CLI
  release, and the probes need a real signed-in session, so they cannot be tests. The name
  is how a session confirms the fact still holds. Never delete a probe a comment names.
- THE WINDOWS SUITE GUARDS EVERY MAC CHANGE. Windows tests skip on a Mac, so Mac work
  reaches Windows unchecked. A Windows session that pulls commits made on the Mac runs
  the silent suite straight after the pull and fixes what fails before anything else.
  `mac` merges into `main` only with the silent suite and `-m desktop` passing on
  Windows. A Mac commit that edits files outside `Project\mac\` says so in its message.
- EVERY PUSH OF `main` MOVES `mac` UP WITH IT: `git push origin main main:mac`. Git
  refuses the second half when `mac` has commits of its own; never force it. That merge
  is made and tested at the start of the next Mac session.
- A MAC SESSION STARTS BY PULLING `mac` AND CHECKING IT HAS ALL OF `main`:
  `git fetch`, then `git log mac..origin/main` lists nothing. If it lists commits, merge
  `origin/main` into `mac` before any Mac work.
- Do NOT use `run_in_background` for app launches or builds in a dev session: completion
  notifications race with input and can retrigger message desync. Launch detached, build in
  the foreground.
