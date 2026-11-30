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
