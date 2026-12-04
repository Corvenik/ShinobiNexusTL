# Shinobi NEXUS Translator

**English** · [Português (Brasil)](README.pt-BR.md)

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
3. **Choose a translation engine:**
   - **Local model:** click **Download** on a model. Gemma 4 E4B is recommended.
   - **Cloud provider:** enter a key or sign in.
   - **Dictionary only.**
4. **Choose how the game starts (under Game):**
   - **Fast launch:** uses your DMM login without opening DMM Game Player.
   - **DMM Game Player:** the normal way.
5. **Choose your language (under Language).** Optionally, click **Download** next to the ready-made
   translation (English or Brazilian Portuguese). It covers the story, home-screen lines, choices
   and menus, so they show translated from the start. When a better version is published, an
   **Update** button appears there. See [Translation files](#translation-files).
6. **Click ▶ Play.** The app waits in the system tray and closes when the game closes. To quit it at
   any time, right-click its tray icon and choose **Quit**.

## Engines

| Engine | Cost | Notes |
|---|---|---|
| Local model | Free | Runs on your GPU (NVIDIA, AMD or Intel, via Vulkan), or on the CPU if no GPU works; works offline. Models are 0.6–5 GB, downloaded once and checked against a published SHA-256 |
| Claude, OpenAI, Gemini, DeepSeek | Billed per request to your account | API key, stored in Windows Credential Manager |
| ChatGPT plan | Your plan's limits | Sign in with ChatGPT in the browser |
| Ollama | Free | This PC or another computer |
| Dictionary only | Free | Translates only text already in the dictionary |

- **What goes to the cloud:** only text that isn't in the dictionary yet, and each text only once.
  Sessions stop sending at 1,000 requests (you can change this).
- **Claude:** Opus 5.5 and Sonnet 5.5 use Anthropic's server-side fallback (beta).

## Good to know

- **Data:** settings, dictionary, models and downloaded translations are in
  `%LOCALAPPDATA%\ShinobiNexusTL`. Uninstalling asks whether to delete them.
- **Update check:** when its window opens, the app asks GitHub which ready-made translations exist.
  Nothing is downloaded until you click.
- **Dictionary:** fills as you play. Each text is translated once, then shown instantly.
- **Languages:** English, French, German, Spanish, Portuguese (BR/PT), Italian, Dutch, Indonesian,
  Russian, Traditional Chinese. These are the ones the game's font can display.
- **Long text** wraps, or shrinks a little, to fit its box. Lines typed out letter by letter show the
  whole translation.
- **Fast launch falls back to DMM Game Player** when it can't start the game directly (an update is
  pending, the login expired, or the app isn't tunneled).
- **News and gacha-rate pages** are translated inside the game's own browser before they're shown,
  keeping their layout and links.
- **Text in pictures** (buttons drawn as images, sentences in help pictures and gacha descriptions)
  is read on your PC and its translation shown over it, in the button's own colour. Banner art,
  logos and the character screens' labels are left alone, and nothing is read while the news is
  open. Switch it under **Text in pictures**; the text reader (46 MB) downloads the first time you
  play. To hide it for a moment: tray icon → **Show translations of pictures**.
- **Resizable window and full screen:** under **Game**, tick *Let me resize and maximize the game
  window*. You can then drag the border (the window keeps the game's shape), maximize it like any
  window, or press **F11** for borderless full screen, which stays on screen when you Alt+Tab (F11
  again goes back). The game redraws at the new size.
- **Not translated:** voice.

## Translation files

A translation file is plain text, one line per text: `Japanese=translation`. Escapes: `\n` is a line
break, `\=` an equals sign. Lines starting with `//` are comments; `// language: fr` sets the language
(otherwise it's taken from the file name, e.g. `story-fr.txt`, or English). The ready-made files are in
reading order, grouped under headings like `// == Main story · Prologue, Episode 1: Assault ==` (story
episodes, character stories, home-screen lines, names, menus, labels, game data); the headings are
comments too.

- **Ready-made:** the app downloads these from the
  [Ready-made translations](https://github.com/Newangel105/ShinobiNexusTL/releases/tag/translations)
  release (**Language → Download**), checks them against a published SHA-256 and keeps them in the
  data folder.
- **Your own files:** the `translations` folder in the install folder (**Open translations folder**
  in the app). Every file there is used for its language.
- **What wins:** lines you wrote or checked in the workshop, then your own files, then the glossary's
  exact terms (names, stat labels), then the ready-made translation, then the app's own translations.
  Text that isn't in any of them is translated by your engine.
- **Several files of your own:** they're combined in name order; a later file wins where both have a
  line.
- **Sharing:** **Export my translations…** saves everything you have (files plus your own dictionary)
  as one file anyone can import. To use a better translation, replace the file and that's it.

## Translation workshop

**Language → Translation workshop…** shows every known text of the game in one table: the Japanese,
the translation the game shows, whether it's missing, the model's or checked by a person, and where
it comes from. Lines are in reading order (**Reading order**, or **Problems first**), and the
**section** list picks one story episode, character's home lines, menu or kind of game data.

- **Correct a line:** double-click its translation, or select it and edit below. Your line is
  *checked*: the model never replaces it, and it wins over every file. The app refuses an edit that
  drops a `{0}`-style placeholder (the game fills in a number or name there).
- **The model:** **Translate missing lines** and **Re-translate** use the local model only (nothing
  is sent anywhere, no costs). A re-translated line replaces the file's line until a newer ready-made
  file changes that line.
- **Glossary tab:** how many lines use each term, how many don't use its form yet (⚠ in the table),
  and **Re-translate its machine lines** after you change a term.
- **Bring in:** **Scan the game (DMM)** reads the text in the game's files (read only, about a
  minute); **Import a translation file…** takes a friend's corrections or the phone app's export;
  **Get the phone's game text (adb)** reads it from the phone app over USB or wireless debugging.
- **Send out:** changes reach the PC game at once while it runs (the next time it shows that text),
  otherwise from the next Play. **Send to the phone (adb)** / **Export for the phone…** give the phone
  app what this PC knows beyond the ready-made file; **Export my corrections…** saves only the lines
  a person checked, to send to whoever makes the ready-made translation.

## Safety

- **No game files are changed.** The translator runs inside the game, in memory, only while you
  play.
- **News pages:** to translate them, the app switches on the debugging port of the game's embedded
  browser while the game runs (on `127.0.0.1` only, so only programs on your PC can reach it).
- **Text in pictures:** the game window's picture is read on your PC and never sent anywhere. Only
  the Japanese text found in it goes to your engine, like any other text.
- **It doesn't hide itself** from any protection.
- **Terms of service:** the game's terms (Art. 13) prohibit third-party tools, client
  modification, and use outside Japan. The risk to your account is yours to weigh.

## Troubleshooting

| Problem | Fix |
|---|---|
| "could not attach to the game" | Run the app as administrator |
| "self-test failed" (local model) | Try another model or update your GPU driver |
| A translation of a picture covers something it shouldn't | Tray icon → **Show translations of pictures**, or switch off **Text in pictures** |
| Anything else | Check `data\logs\launcher.log` in the data folder |

## From source

```powershell
py -3.12 -m venv .venv; .venv\Scripts\python.exe -m pip install -r service\requirements.lock.txt
.venv\Scripts\pythonw.exe ShinobiNexusTL.pyw                 # run
powershell -ExecutionPolicy Bypass -File build\build.ps1     # build the installer (needs Inno Setup)
```

## Credits

- [DanteTL](https://github.com/nhmelo/danteTL) (Apache-2.0): UI style, model list, cloud providers,
  the overlay for text in pictures.
- [MeikiOCR](https://github.com/rtr46/meikiocr) (Apache-2.0): reading Japanese in pictures.
- [DMMGamePlayerFastLauncher](https://github.com/fa0311/DMMGamePlayerFastLauncher) (MIT): the
  silent DMM launch.

See `THIRD_PARTY_NOTICES.md`.
