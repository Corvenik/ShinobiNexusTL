# Third-party notices

## App icon

- **The released exe's icon:** the game's own icon, used to show which game the tool is for. It
  belongs to the game's rights holders. It isn't in this repository; the build copies it from a
  locally installed game.
- **The window and tray icon:** read at start from the player's own `ShinoviNexus.exe`.

## DanteTL

- Source: https://github.com/nhmelo/danteTL
- License: Apache License 2.0 (full text in `licenses/DanteTL-LICENSE.txt`)

Adapted, with changes, in this project:

| This project | DanteTL source | Changes |
|---|---|---|
| `service/tlsvc/ui.py` | `src/dantetl/ui/theme.py` | Theme colours and card style |
| `service/tlsvc/cloud/providers.py` | `translation/cloud/protocol.py`, `catalog.py`, `values.py` | Request bodies, answer parsing, model filtering. Claude moved to the official Anthropic SDK; prompts are this project's |
| `service/tlsvc/cloud/chatgpt.py` | `translation/cloud/chatgpt_auth.py`, `responses.py` | ChatGPT sign-in and Responses stream; condensed into one module |
| `service/tlsvc/cloud/secrets.py` | `translation/cloud/credentials.py`, `protected_store.py` | Credential Manager and DPAPI storage |
| `service/tlsvc/cloud/ollama.py` | Ollama support | Adapted |
| `service/tlsvc/models.json` | Curated model list | Pinned model list (repository revisions and SHA-256) |
| `service/tlsvc/ocr/overlay.py`, `capture.py` | `src/dantetl/ui/overlay.py`, `text_layout.py`, `capture/windows.py` | Click-through overlay window and English text layout; boxes take the colour around the text; capture of the game window only |
| `service/tlsvc/ocr/models.py` | `src/dantetl/ocr/models.py` | The same pinned MeikiOCR model revisions and SHA-256, downloaded with this app's verified download |

## MeikiOCR

- Source: https://github.com/rtr46/meikiocr (models: https://huggingface.co/rtr46)
- License: Apache License 2.0 (full text in `licenses/MeikiOCR-LICENSE.txt`)

`service/tlsvc/ocr/meiki.py` adapts its `ocr.py` (meikiocr 0.3.5): the same ONNX models,
preprocessing, recognition and box merging. Changes: models come from the app's own verified
download, OpenCV's resize is replaced by an equivalent numpy one, CPU only with two threads.

## UnityPy

- Source: https://github.com/K0lb3/UnityPy
- Copyright (c) 2019-2021 K0lb3
- License: MIT (full text in `licenses/UnityPy-LICENSE.txt`)

`service/tlsvc/unity.py` (the translation workshop's game scan) re-implements, read only, the parts of
UnityPy 1.25 that finding text needs: the UnityFS container (`files/BundleFile.py`), serialized files
(`files/SerializedFile.py`), type trees and reading objects through them (`helpers/TypeTreeNode.py`,
`helpers/TypeTreeHelper.py`, including `[SerializeReference]` data). The Android app's reader/writer
(`core/UnityFs.kt`, `SerializedFile.kt`, `TypeTree.kt`) is a port of the same parts.

## Runtime libraries

Bundled in the installer, each under its own license: ONNX Runtime (MIT, Microsoft), NumPy (BSD-3-Clause),
FlatBuffers and Protocol Buffers (Apache-2.0 / BSD-3-Clause), PySide6 / Qt (LGPLv3), Frida (wxWindows
Library Licence), python-lz4 and the LZ4 library (BSD), msgpack (Apache-2.0), and the Python packages listed in
`service/requirements.lock.txt`.

## DMMGamePlayerFastLauncher

- Source: https://github.com/fa0311/DMMGamePlayerFastLauncher
- Copyright (c) 2022 yuki
- License: MIT (full text in `licenses/DMMGamePlayerFastLauncher-LICENSE.txt`)

`service/tlsvc/dmm.py` re-implements its launch method:
- reading DMM Game Player's saved login;
- the `/v5/r2/launch/cl` request;
- starting the game with the returned arguments.

Changes: TLS verification is kept on, and the device identifiers are generated once and kept. It
never writes to DMM's files or updates the game; it falls back to the official launch instead.
