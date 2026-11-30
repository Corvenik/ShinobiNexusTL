# Shinobi NEXUS Translator

Plays Shinobi NEXUS (DMM PC) with its Japanese text translated inside the game's own interface.

> Unofficial fan tool, not affiliated with the game, its publisher or DMM. See [Safety](#safety).

## Setup

1. **Get DMM working.** Install DMM Game Player, log in, and install Shinobi NEXUS.
   - **Outside Japan:** DMM needs a Japanese connection. Follow
     [this guide](https://gist.github.com/tilda/d52a8c7fa3f161de6cc45bbd2a1cbeec).
   - **Split tunnel:** if you use the guide's split tunnel, also add `ShinobiNexusTranslator` to
     *Tunneled applications*. Without it, the game opens through DMM Game Player instead of
     starting directly.
2. **Download** `ShinobiNexusTranslator.exe` from [Releases](https://github.com/Newangel105/ShinobiNexusTL/releases/latest).
   - **Portable:** the zip keeps all data in its own folder.
   - **SmartScreen:** the exe isn't signed, so Windows may warn you. Choose **More info → Run
     anyway**.
3. **Choose a translation engine:**
   - **Local model:** click **Download** on a model. Gemma 4 E4B is recommended.
   - **Cloud provider:** enter a key or sign in.
   - **Dictionary only.**
4. **Choose your language and click ▶ Play.**
   - **Starting the game:** it starts with your DMM login, without opening DMM's window.
   - **While playing:** the app waits in the system tray and closes when the game closes.

## Engines

| Engine | Cost | Notes |
|---|---|---|
| Local model | Free | Runs on your GPU (Vulkan); works offline. Models are 0.6–5 GB, downloaded once and checked against a published SHA-256 |
| Claude, OpenAI, Gemini, DeepSeek | Billed per request to your account | API key, stored in Windows Credential Manager |
| ChatGPT plan | Your plan's limits | Sign in with ChatGPT in the browser |
| Ollama | Free | This PC or another computer |
| Dictionary only | Free | Translates only text already in the dictionary |

- **What goes to the cloud:** only text that isn't in the dictionary yet, and each text only once.
  Sessions stop sending at 1,000 requests (you can change this).
- **Claude:** Opus 5.5 and Sonnet 5.5 use Anthropic's server-side fallback (beta).

## Good to know

- **Data:** `%LOCALAPPDATA%\ShinobiNexusTL`, or the portable folder.
- **Dictionary:** starts empty and fills as you play. Each text is translated once, then shown
  instantly.
- **Languages:** English, French, German, Spanish, Portuguese (BR/PT), Italian, Dutch, Indonesian,
  Russian, Traditional Chinese. These are the ones the game's font can display.
- **Long text** wraps, or shrinks a little, to fit its box.
- **When DMM Game Player opens instead:** this happens if the game can't start directly (an update
  is pending, or the login expired).
- **Not translated:** in-game web pages (notices, gacha rates), text inside images, and voice.

## Safety

- **No game files are changed.** The translator runs inside the game, in memory, only while you
  play.
- **It doesn't hide itself** from any protection.
- **Terms of service:** the game's terms (Art. 13) prohibit third-party tools, client
  modification, and use outside Japan. The risk to your account is yours to weigh.

## Troubleshooting

| Problem | Fix |
|---|---|
| "could not attach to the game" | Run the app as administrator |
| "self-test failed" (local model) | Try another model or update your GPU driver |
| Anything else | Check `data\logs\launcher.log` in the data folder |

## From source

```powershell
py -3.12 -m venv .venv; .venv\Scripts\python.exe -m pip install -r service\requirements.lock.txt
.venv\Scripts\pythonw.exe ShinobiNexusTL.pyw                 # run
powershell -ExecutionPolicy Bypass -File build\build.ps1     # build exe + portable zip
```

## Credits

- [DanteTL](https://github.com/nhmelo/danteTL) (Apache-2.0): UI style, model list, cloud providers.
- [DMMGamePlayerFastLauncher](https://github.com/fa0311/DMMGamePlayerFastLauncher) (MIT): the
  silent DMM launch.

See `THIRD_PARTY_NOTICES.md`.
