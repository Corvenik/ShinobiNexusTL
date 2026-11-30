# Shinobi NEXUS Translator

Plays Shinobi NEXUS (DMM PC) with its Japanese text translated inside the game's own interface.

> Unofficial fan tool, not affiliated with the game, its publisher or DMM. See [Safety](#safety).

## Setup

1. **Set up DMM.** Follow the steps in
   [this guide](https://gist.github.com/tilda/d52a8c7fa3f161de6cc45bbd2a1cbeec), then install
   Shinobi NEXUS from DMM Game Player.
   > To use **Fast launch**, also add `ShinobiNexusTranslator` to *Tunneled applications*.
2. **Install.** Download `ShinobiNexusTranslator-Setup-<version>.exe` from
   [Releases](https://github.com/Newangel105/ShinobiNexusTL/releases/latest) and run it.
   - You choose the install folder and whether to add a desktop shortcut.
   - It appears in **Start** and in **Installed apps**, where you can uninstall it.
   - **SmartScreen:** the installer isn't signed, so Windows may warn you. Choose **More info →
     Run anyway**.
   - **Portable:** the zip needs no install and keeps all data in its own folder.
3. **Choose a translation engine:**
   - **Local model:** click **Download** on a model. Gemma 4 E4B is recommended.
   - **Cloud provider:** enter a key or sign in.
   - **Dictionary only.**
4. **Choose how the game starts (under Game):**
   - **Fast launch:** uses your DMM login without opening DMM Game Player.
   - **DMM Game Player:** the normal way.
5. **Choose your language and click ▶ Play.** The app waits in the system tray and closes when the
   game closes. To quit it at any time, right-click its tray icon and choose **Quit**.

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

- **Data:** settings, dictionary and models are in `%LOCALAPPDATA%\ShinobiNexusTL`, or in the
  portable folder. Uninstalling asks whether to delete them.
- **Dictionary:** starts empty and fills as you play. Each text is translated once, then shown
  instantly.
- **Languages:** English, French, German, Spanish, Portuguese (BR/PT), Italian, Dutch, Indonesian,
  Russian, Traditional Chinese. These are the ones the game's font can display.
- **Long text** wraps, or shrinks a little, to fit its box.
- **Fast launch falls back to DMM Game Player** when it can't start the game directly (an update is
  pending, the login expired, or the app isn't tunneled).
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
powershell -ExecutionPolicy Bypass -File build\build.ps1     # build installer + portable zip (needs Inno Setup)
```

## Credits

- [DanteTL](https://github.com/nhmelo/danteTL) (Apache-2.0): UI style, model list, cloud providers.
- [DMMGamePlayerFastLauncher](https://github.com/fa0311/DMMGamePlayerFastLauncher) (MIT): the
  silent DMM launch.

See `THIRD_PARTY_NOTICES.md`.
