# Shinobi NEXUS Translator

**English** · [Português (Brasil)](README.pt-BR.md)

Plays Shinobi NEXUS with its Japanese text translated, on PC and on Android:

- **PC (DMM version):** a Windows app that translates inside the game's own interface while you
  play, with a ready-made translation, a local AI model or a cloud provider. See
  [PC setup](#pc-setup-dmm).
- **Android (Google Play version):** an app that translates the game on your phone, without root:
  the story, menus, missions, items, skills and names. See [Android app](#android-app-google-play).

Both use the same ready-made translations (English and Brazilian Portuguese) and the same
[translation files](#translation-files).

> Unofficial fan tool, not affiliated with the game, its publisher or DMM. See [Safety](#safety).

## PC setup (DMM)

1. **Set up DMM.** Follow the steps in
   [this guide](https://gist.github.com/tilda/d52a8c7fa3f161de6cc45bbd2a1cbeec), then install
   Shinobi NEXUS from DMM Game Player.
   > To use **Fast launch**, also add `ShinobiNexusTranslator` and the game's `ShinoviNexus.exe` to
   > *Tunneled applications*.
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
   - **Custom launch:** starts the game's `ShinoviNexus.exe` directly, without DMM Game Player, with
     the parameters you type. The game has to accept those parameters.
5. **Choose your language (under Language).** Optionally, click **Download** next to the ready-made
   translation (English or Brazilian Portuguese). It covers the story, home-screen lines, choices
   and menus, so they show translated from the start. When a better version is published, an
   **Update** button appears there. See [Translation files](#translation-files).
6. **Click ▶ Play.** The app waits in the system tray and closes when the game closes. To quit it at
   any time, right-click its tray icon and choose **Quit**.

## Android app (Google Play)

For the Google Play version of Shinobi NEXUS, on Android 12L or newer. The app translates the text in
the game's files on your phone: the story, choices, home-screen lines, menus and pop-ups, and the
game data (missions, items, skills and leader skills, character and card names, enemies, quests,
costumes). It needs no root: it works through [Shizuku](https://shizuku.rikka.app/), which lets an
app do what a debugging connection to your PC could.

1. **Install Shizuku** ([GitHub](https://github.com/RikkaApps/Shizuku/releases) or Google Play) and
   start it with **Wireless debugging**, as Shizuku explains. After the phone restarts, start it
   again.
2. **Install the app.** Download `ShinobiNexusTranslator-Android-<version>.apk` from the newest
   *Android app* release on the [Releases](https://github.com/Newangel105/ShinobiNexusTL/releases)
   page and open it (allow installing apps from your browser or files app when asked). Newer
   versions are offered in the app (**Update the app**).
3. **Download the game's data.** In the game: title screen › メニュー › 一括ダウンロード (Bulk
   Download).
4. **Translate.** Open **Shinobi NEXUS Translator**, allow it in Shizuku, choose the language and tap
   **Translate the game**. The game has to be closed while its files change: the app asks and closes
   it.
5. **Tap Play.**

- **Restore Japanese** puts the game's original files back. If one is missing, the game downloads it
  again (a small download at the title screen).
- **When the Play Store updates the game,** open the translator before playing: it adjusts the
  translation to the new version (while Shizuku runs it also does this in the background, otherwise
  it notifies you). After an update with new story or events, tap **Translate the game** again: new
  files stay Japanese until then.
- **Text in pictures:** turn it on (the text reader downloads once, 46 MB) and allow screen sharing
  when Android asks. Buttons and sentences drawn as pictures get their translation shown over them.
  The screen is read on the phone only.
- **Your own corrections:** **Import file** takes a translation file (yours, a friend's, or one made
  in the PC app's [workshop](#translation-workshop)); its lines win over the downloaded ones.
  **Export text** saves the lines still in Japanese, or all the game's text with its translations,
  to translate or correct them and import the result.
- **Still in Japanese:** text drawn in pictures (unless Text in pictures is on), news pages, the
  titles of presents in the present box (they come from the game's server) and lines missing from
  the ready-made translation.
- **Test builds** are signed with a development key: a later build with the final key may need one
  uninstall and reinstall.

## Engines (PC)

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

## Good to know (PC)

- **Data:** settings, dictionary, models and downloaded translations are in
  `%LOCALAPPDATA%\ShinobiNexusTL`; English pictures are in the `pictures` folder in the install
  folder. Uninstalling asks whether to delete them.
- **Update check:** when its window opens, the app asks GitHub which ready-made translations exist.
  Nothing is downloaded until you click. With [English pictures](#english-pictures-pc) on, it also
  downloads a newer set of pictures by itself.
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
  play. To hide it for a moment: tray icon → **Show translations of pictures**. It's off while
  [English pictures](#english-pictures-pc) are on.
- **Resizable window and full screen:** under **Game**, tick *Let me resize and maximize the game
  window*. You can then drag the border (the window keeps the game's shape), maximize it like any
  window, or press **F11** for borderless full screen, which stays on screen when you Alt+Tab (F11
  again goes back). The game redraws at the new size.
- **Frame rate:** under **Game**, choose how many frames a second the game is drawn at: the game's own
  30, a cap (60, 120 or 165), the monitor's refresh rate (VSync: 144 on a 144 Hz monitor, 60 on a 60 Hz
  one), or unlimited. The game's skills are timed in 30-fps steps, but it keeps counting in its own
  steps at any of these, so skills, multi-hit attacks, movies and battle speed keep their timing. It
  applies at once while you play. A cap uses VSync when the monitor's refresh rate is a multiple of it,
  and the cap alone otherwise (as the game does); unlimited has no cap and no VSync — the picture can
  tear, and your graphics card draws as many frames as it can.
- **Not translated:** voice.

## English pictures (PC)

Menu buttons, tabs and badges have their Japanese drawn into the picture. Under **English pictures**,
tick *Replace pictures and buttons with English versions*: the app downloads English versions of them
from the [English pictures](https://github.com/Newangel105/ShinobiNexusTL-pictures/releases/tag/pictures)
release (checked against a published SHA-256), and the game shows them instead of its own. They're
swapped in memory while you play; the game's files don't change. For now they're in English only.

- **Text in pictures** is off while English pictures are on (it would read the same buttons). It
  comes back as it was when you switch them off.
- **Your own pictures:** the `pictures\en` folder in the install folder (**Open pictures folder** in
  the app). A PNG there replaces the game's picture with the same name and size. **Add a picture…**
  puts one there for you: it checks the size against the picture already in the folder and keeps
  that one as `<name>.png.bak`. A picture with the right name but the wrong size isn't used, and the
  log says so.
- **Updates** never overwrite a picture you added or changed.
- **Event cards** keep their name from one event to the next. An English card is shown only while the
  game still has the card it was made from, so a new event's card stays Japanese until its English
  version is published.

## Translation files

A translation file is plain text, one line per text: `Japanese=translation`. Escapes: `\n` is a line
break, `\=` an equals sign. Lines starting with `//` are comments; `// language: fr` sets the language
(otherwise it's taken from the file name, e.g. `story-fr.txt`, or English). The ready-made files are in
reading order, grouped under headings like `// == Main story · Prologue, Episode 1: Assault ==` (story
episodes, character stories, home-screen lines, names, menus, labels, game data); the headings are
comments too.

- **Ready-made:** both apps download these from the
  [Ready-made translations](https://github.com/Newangel105/ShinobiNexusTL/releases/tag/translations)
  release and check them against a published SHA-256. On PC: **Language → Download**, kept in the
  data folder. On Android: for the language you choose, when you translate the game, with **Update
  translation** when a newer version is published.
- **On Android:** **Import file** adds a file of your own; its lines win over the ready-made ones.
- **Your own files (PC):** the `translations` folder in the install folder (**Open translations folder**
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

- **PC: no game files are changed.** The translator runs inside the game, in memory, only while you
  play.
- **Android: the game's files on your phone are changed.** The app rewrites the text in the game's
  downloaded files and game data (through Shizuku, no root) and keeps what it needs to undo that:
  **Restore Japanese** puts the originals back. The app contains none of the game's files; it reads
  what it needs from the game installed on your phone.
- **News pages (PC):** to translate them, the app switches on the debugging port of the game's embedded
  browser while the game runs (on `127.0.0.1` only, so only programs on your PC can reach it).
- **Text in pictures:** the game's picture is read on your PC or phone and never sent anywhere. Only
  the Japanese text found in it goes to your engine, like any other text.
- **It doesn't hide itself** from any protection.
- **Terms of service:** the game's terms (Art. 13) prohibit third-party tools, client
  modification, and use outside Japan. This applies to both apps. The risk to your account is yours
  to weigh.

## Troubleshooting

| Problem | Fix |
|---|---|
| "could not attach to the game" | Run the app as administrator |
| "self-test failed" (local model) | Try another model or update your GPU driver |
| A translation of a picture covers something it shouldn't | Tray icon → **Show translations of pictures**, or switch off **Text in pictures** |
| A button stays Japanese with English pictures on | Only the pictures in the published set change. A new event's card stays Japanese until its English version is out. If you prefer, switch them off and use **Text in pictures** |
| Your own picture isn't used | The log in the app says when a name matches but the size doesn't |
| Anything else (PC) | Check `data\logs\launcher.log` in the data folder |
| Android: the app asks for Shizuku | Start Shizuku again (needed after every phone restart) |
| Android: black screen or Japanese menus after the game updated | Open the translator with Shizuku running: it adjusts the translation. **Restore Japanese** also fixes it |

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
- [Shizuku](https://github.com/RikkaApps/Shizuku) (Apache-2.0): how the Android app changes the
  game's files without root.
- [UnityPy](https://github.com/K0lb3/UnityPy) (MIT): the Android app reads and writes the game's
  files with a port of it.

See `THIRD_PARTY_NOTICES.md`.
