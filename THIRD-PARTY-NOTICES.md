# Third-party notices

Claudio is licensed under the GNU General Public License version 3 (`LICENSE`).

This file lists what Claudio uses, what it ships, and under what terms. The installer puts
both in the install folder, as `LICENSE.txt` and `THIRD-PARTY-NOTICES.txt`.

## Claude Code is Anthropic's, and Claudio does not include it

Claudio is an independent project. It is not affiliated with, endorsed by, or sponsored by
Anthropic. "Claude" and "Claude Code" are Anthropic's.

**Claude Code is not distributed with Claudio.** The app runs whatever copy of `claude` the
user already has on their PATH, as a separate process communicating over standard input and
output. You need your own Claude Code installation and your own Anthropic account or
subscription; Claudio provides neither and cannot.

This matters to anyone building the app:

- The `claude-agent-sdk` wheel ships Anthropic's Claude Code CLI inside itself, at
  `claude_agent_sdk/_bundled/claude.exe`, around 220 MB. Installing `requirements.txt` will
  therefore download it into your virtual environment.
- **`pickup.spec` deliberately filters that binary out of the build, and
  `engine.system_cli_path()` pins the SDK to the system `claude`.** Do not "improve" this by
  bundling the CLI to make the installer self-contained. It would put Anthropic's
  proprietary binary inside a GPL package, and it reintroduces the version drift that made
  the in-app updater a no-op.

## Shipped in the installer

**NVDA Controller Client** (`Project/win/selfdrive/bin/nvdaControllerClient.dll`, version 2026.2,
x64 only), NV Access Limited, under the GNU Lesser General Public License version 2.1
(`Project/win/selfdrive/bin/nvdaControllerClient-LICENSE.txt`). Shipped unmodified. LGPL 2.1
section 3 permits its terms to be taken as GPL v2 or any later version, which is how it sits
inside a GPL v3 program.

Self Drive uses it to speak through a running NVDA rather than over the top of it, and it is
optional at runtime: with the DLL absent or NVDA not running, narration falls back to JAWS
and then to Windows speech, which always exists. NV Access also ship x86 and ARM64 builds;
only x64 is here because that is what Claudio is built as, so an ARM64 build of the app would
need the matching DLL added.

**eSpeak NG** (`espeak-ng.dll` and the `espeak-ng-data` pronunciation tables, carried
inside the `espeakng_loader` package), under the GNU General Public License version 3 or
later. Shipped unmodified. Claude's natural voice phonemises its text through it, so it is
present whenever Kokoro is. Claudio is itself GPL v3, so this sits inside the program
directly rather than needing an exception, and the project is at
https://github.com/espeak-ng/espeak-ng.

The `espeakng_loader` wheel carries no copy of the GPL text alongside the DLL it ships,
and declares no licence of its own in its metadata. The installer supplies the text:
`LICENSE.txt` in the install folder is GPL v3, which covers eSpeak NG as well as Claudio.

**FFmpeg** (`avcodec`, `avformat`, `avutil`, `swresample` and `swscale` in `av.libs`),
carried inside the PyAV wheel, under the GNU Lesser General Public License version 2.1 or
later: PyAV's published wheels are built without `--enable-gpl` and without non-free
components. PyAV itself is BSD 3-Clause. `faster-whisper` uses it to decode audio files;
Claudio hands the recogniser microphone samples directly, so it ships as a dependency
rather than being called.

**phonemizer-fork**, under the GNU General Public License version 3 or later. It is the
phonemiser that drives eSpeak NG above. Compatible with Claudio's own licence, and named
separately here because it is the only GPL Python package in the build.

**wxPython** and the underlying wxWidgets, under the wxWindows Library Licence: LGPL v2 with
an exception explicitly permitting distribution of binaries under your own terms. Compatible
with the GPL and with this project's use.

**Python** and its standard library, under the Python Software Foundation Licence, along
with `pywin32` (PSF) and `typing_extensions` (PSF-2.0).

**The Python dependencies** in `requirements.txt`, apart from `phonemizer-fork` above,
all under permissive licences:

- MIT: `claude-agent-sdk`, `mcp`, `annotated-types`, `anyio`, `attrs`, `cffi`,
  `ctranslate2`, `dlinfo`, `faster-whisper`, `filelock`, `h11`, `httpx-sse`, `jsonschema`,
  `jsonschema-specifications`, `kokoro-onnx`, `language-tags`, `onnxruntime`, `pydantic`,
  `pydantic-core`, `pydantic-settings`, `PyJWT`, `pyparsing`, `PyYAML`, `referencing`,
  `rpds-py`, `six`, `sounddevice`, `termcolor`, `truststore`, `typing-inspection`
- BSD 3-Clause: `av`, `babel`, `click`, `colorama`, `fsspec`, `httpcore`, `httpcore2`,
  `httpx`, `httpx2`, `idna`, `isodate`, `joblib`, `protobuf`, `pycparser`,
  `python-dotenv`, `rdflib`, `sse-starlette`, `starlette`, `uvicorn`
- Apache 2.0: `csvw`, `flatbuffers`, `hf-xet`, `huggingface-hub`, `python-multipart`,
  `rfc3986`, `segments`, `tokenizers`; `cryptography` (Apache 2.0 or BSD 3-Clause)
- MIT or Apache 2.0: `sniffio`
- Apache 2.0 or BSD 2-Clause: `packaging`
- BSD 3-Clause or Apache 2.0: `python-dateutil`, `uritemplate`
- Apache 2.0 with CNRI-Python parts: `regex`
- MPL 2.0: `certifi`; `tqdm` (MPL 2.0 with MIT parts)
- MIT, in the Mac build only: `pyobjc-core` and the `pyobjc-framework-*` packages
- BSD 3-Clause with 0BSD, MIT, Zlib and CC0-1.0 parts: `numpy`

`espeakng-loader` declares no licence at all in its metadata; see eSpeak NG above, which
is what it carries.

## The speech models, which are downloaded and not shipped

Voice fetches its models into the user's own app data folder at first use, so the
installer carries neither and uninstalling Claudio can remove them.

**Whisper** `base.en` and `small.en`, from the Systran faster-whisper conversions on
Hugging Face, under the MIT licence, as OpenAI's original weights are.

**Kokoro-82M**, the natural voice, under Apache 2.0.

## Build tooling, which is not shipped

**PyInstaller**, GPL v2 or later with an explicit exception permitting the distribution of
non-free programs built with it. It therefore places no requirement on Claudio's own licence.

**Inno Setup**, under its own licence, used to produce the installer.

Neither is part of what Claudio distributes.

## Keeping this file honest

Regenerate the dependency list from the virtual environment rather than editing it by hand,
and re-read this file after changing `requirements.txt` or `pickup.spec`. A licence notice
is also not a section to trim by line number: grep for the dependency name after any large
deletion here.
