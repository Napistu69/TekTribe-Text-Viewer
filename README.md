<p align="center"><img src="docs/logo.png" width="128" alt="Text Viewer logo: two stacked pages with coloured code lines and a gold code badge"></p>

# TekTribe Text Viewer

A free Windows app that **opens text files and lets you read them**, like Notepad, with three extras:

- **One click between three views.** The same file, shown **Plain**, with **Syntax** colours (code, Markdown, JSON, YAML, logs), or **Rendered**, which turns a Markdown file into a proper page with real headings, lists, tables and code boxes.
- **Tabs.** Open as many files as you like, each in its own tab.

Version **0.1.0**. MIT licensed.

**It only ever reads.** It cannot change, save over, rename or delete the files you open. Editing is not in this version (it is planned for 0.2.0). A test checks that your files are byte-for-byte the same, with the same modified time, after use.

![Syntax view of a Python file, five tabs open](docs/ui-dark-syntax.png)

*(All screenshots use invented sample files.)*

## Install

**Windows exe:** download `TekTribeTextViewer.exe` from the [Releases page](https://github.com/Napistu69/TekTribe-Text-Viewer/releases) once a release is published, put it anywhere, and double-click it. There is no installer. Each release has a `.sha256` file if you want to check the download:

```
certutil -hashfile TekTribeTextViewer.exe SHA256
```

The exe is not code-signed, so Windows SmartScreen may say "unknown publisher". Choose *More info*, then *Run anyway*.

**Or run it from the source** (needs Python 3.12 or newer from python.org, with "tcl/tk" ticked):

```
pip install -r requirements.txt
python app.py
```

## Use it

1. **Open files.** Press `Ctrl+O` or click **Open…**. You can pick several files at once; each gets a tab. You can also drag files onto the window, or right-click a file in Windows, choose *Open with*, and pick the exe (the file opens in a tab). **Recent ▾** lists the last files you opened.
2. **Switch the view.** Click **Plain**, **Syntax** or **Rendered**. `Ctrl+Shift+S` flips between Plain and Syntax; `Ctrl+Shift+R` goes into Rendered and back out again. Each tab remembers its own choice. In Settings you choose which view files start in, with a separate choice for Markdown files.
3. **Language.** The app guesses the language from the file name, and from the first lines if the name says nothing (for example a log saved as `.txt`). To override it, use the **Language** box: it lists the common ones first, then every language the colouring library knows.
4. **Move between tabs.** Click a tab, press `Ctrl+Tab` (next) or `Ctrl+Shift+Tab` (previous), or use the **▾** at the right end to list them all. Close a tab with its **✕**, a middle click, or `Ctrl+W`. `Ctrl+Shift+T` brings back the last one you closed. Opening a file that is already open just takes you to its tab.
5. **Find.** `Ctrl+F` opens the find bar. It jumps as you type and shows "3 of 17". `Enter` or `F3` goes to the next match, `Shift+Enter` or `Shift+F3` to the previous one. **Match case** is optional. `Esc` closes the bar.
6. **Go to line.** `Ctrl+G`.
7. **Make the text bigger or smaller.** `Ctrl` and `+` / `-` (or hold `Ctrl` and use the mouse wheel). `Ctrl+0` resets it. **Wrap** and **Line numbers** are tick boxes on the bar (`Alt+Z` toggles wrap).
8. **Copy.** Select text and press `Ctrl+C`, or click **Copy**. With nothing selected, **Copy** copies the whole file (up to 5 MB).
9. **The status bar** shows the file path, the cursor line and column, how many lines, the size, the text encoding (UTF-8, UTF-8 with BOM, UTF-16, Windows-1252…), the line endings (LF, CRLF…), the language, and the view.
10. **Next time.** The app reopens the tabs you had open when you closed it (you can turn that off in Settings). Only the tab you were on is read straight away; the others load when you click them.

![Plain view of the same file](docs/ui-dark-plain.png)

## Rendered view (Markdown as a proper page)
Markdown is a way of writing a document in plain text: `# Title` for a heading, `**bold**`, `- item` for a list, and so on. **Plain** and **Syntax** show those symbols. **Rendered** shows what they mean, the way a README looks on GitHub:

![A README in Rendered view](docs/ui-dark-rendered.png)

What you get:
- **Headings** in six sizes, **bold**, *italic*, ~~strikethrough~~ and `inline code`.
- **Bullet lists and numbered lists**, nested as deep as you like, and tick-box lists (☐ ☑).
- **Block quotes**, **horizontal lines**, and **code blocks** in a shaded box with the text font. If the block names a language (for example ` ```python `), it is coloured like the Syntax view.
- **Tables**, drawn as a neat grid with the columns lined up and left, centre or right alignment kept. Long cells wrap inside their cell. Bold or links inside a table cell show as plain words.
- **Links.** A link opens in your browser **only when you click it**, and **only if it starts with `http://` or `https://`**. Anything else (a `file:` path, `javascript:`, `mailto:`, or a link to another file) is shown as plain words and does nothing. Point at a link to see its address in the status bar.
- **Pictures are never loaded.** An image shows its description in brackets, like `[image: sketch of the garden]`. The app never fetches anything from the internet to draw a page.
- **Raw HTML is never run.** If the file contains HTML tags, they are shown as plain grey text so nothing is hidden and nothing can run.

How it behaves:
- **Which files:** Rendered is for `.md`, `.markdown` and `.mdown` files. For any other file the **Rendered** button is greyed out, and clicking it tells you why. It deliberately does not guess: a `.txt` file full of `*` and `#` would be mangled. If you do have a Markdown file with another name, set **Language** to **Markdown** and Rendered turns on.
- **Still read-only.** The page is a read-only view of the file; **Copy** copies the selected words, or the Markdown text if nothing is selected.
- **Find** (`Ctrl+F`) works on the page, and **zoom** (`Ctrl +/-`), your **fonts** and all the **colour themes** apply to it. Headings, links and code colours are checked so they stay readable on every theme.
- **No line numbers and no Go to line** on the page (the lines of a page are not the lines of the file). Switch to Plain or Syntax for those; the app keeps roughly the same place when you switch.
- **Big files** follow the same limit as Syntax colours (5 MB by default). A bigger Markdown file opens Plain with a notice; click **Rendered** (or **Render it anyway**) and it builds in the background while you keep scrolling.
- **Default:** Markdown files open **Rendered**. Change that in **Settings → Markdown files open in** (Rendered, Syntax colours, Plain text, or the same as other files).

![A log file with coloured dates and levels, and the find bar](docs/ui-dark-find.png)

Keyboard: `Ctrl+O` open · `Ctrl+W` close tab · `Ctrl+Tab` next tab · `Ctrl+Shift+T` reopen closed tab · `Ctrl+Shift+S` plain/syntax · `Ctrl+Shift+R` rendered · `Ctrl+F` find · `F3` next match · `Ctrl+G` go to line · `Ctrl +/-/0` text size · `F5` or `Ctrl+R` reload · `Alt+Z` wrap · `Ctrl+,` Settings · `F1` About.

### Big files
- A **50 MB log (600,000 lines) opens in about a second** on the build machine, and the window stays responsive while it loads.
- Colouring a big file takes time, so files over **5 MB** open in **plain view** with a notice at the top. Click **Syntax** (or **Colour it anyway**) to colour it; it works in the background and you can keep scrolling. Change the 5 MB limit in Settings (1 to 50 MB).
- Files over **128 MB** show their first 128 MB, with a notice saying so.
- A single line that is millions of characters long can scroll slowly. That is a limit of the text box the app is built on.

### If something goes wrong
The app explains in plain words and nothing is harmed:

- *"I can't find…"*: the file was moved or deleted. Open it again from its new place.
- *"Another program is using…"*: Windows won't let the app read it right now. Close it in the other program, then click **Try again**.
- *"Windows says you don't have permission…"*: the file is locked down. Ask whoever owns it, or copy it somewhere you can read.
- *"This doesn't look like a text file"*: pictures, programs, zip files and so on are not shown as garbled text. If you really want to look at the raw bytes as text, click **Show as text anyway**.
- *"This file changed on disk"*: another program changed the file while you were reading. A bar offers **Reload**; nothing moves until you click it. If you were at the very end (watching a growing log), Reload keeps you at the end. Switch this off in Settings if you don't want it.

## Settings, 4K and readability
Open **Settings** (or press `Ctrl+,`). Changes show live in the preview. **Apply** and **OK** re-skin the whole window; your tabs stay open and nothing is reloaded.

![Settings window](docs/ui-dark-settings.png)

- **UI scale.** The window follows your monitor's real DPI, so it is not tiny on a 4K screen. **Auto** reads the display; on a 3840 px wide screen still set to 100%, Auto steps up to 150%. Pick 100–200% to override.
- **Fonts.** The interface font and size (7–28 pt), and a separate font for the file text (default: Cascadia Mono or Consolas).
- **Colours.** Presets: *Emerald forest* (default), *Forest*, *Void*, *High contrast* and *Light*. You can also override text, accent, background and button colours. The window warns when a combination is hard to read. The syntax colours follow the theme and are checked so they stay readable on it.
- **Behaviour.** Plain or syntax view for new files, the view Markdown files open in, the colour size limit, wrap, line numbers, reopen last tabs, tell me when a file changes, remember window size, and the update check.

![Light theme](docs/ui-light-syntax.png)

![4K display](docs/4k-dark-syntax.png)

![A file that isn't text](docs/ui-dark-binary.png)

**About** (`F1`) shows the version, the licence, where settings are stored, and links to the project on GitHub and to [overseer.ae](https://overseer.ae).

### Updates and privacy
- No telemetry, no accounts, no ads. Your files stay on your PC and are never sent anywhere.
- The only network code is in `text_viewer/updates.py`, and it runs only when you click **Check for updates** (or switch the startup check on, which is **off** by default). It asks GitHub for the newest release number and offers to open the page. It never downloads or installs anything. A test checks that no other file touches the network.
- Settings, the recent list and the open-tabs list are saved in `%APPDATA%\TekTribe\TextViewer\config.json` (not beside the exe, so nothing is written to your TekTribe folder). Delete it to start fresh.

## Not in this version
- **Editing and saving** (planned for 0.2.0). Today it is a viewer only, by design.
- **One window only per launch.** Opening another file from Windows starts a second window rather than adding a tab to the first.
- **Drag and drop** needs the optional `tkinterdnd2` package. It is included in the exe, and if it is missing the app still works; use **Open…** instead.

## Build it yourself (Windows)
1. Install Python 3.12+ from python.org, with tcl/tk ticked.
2. Run `build_windows.bat`. It builds in `%USERPROFILE%\TekTribeTools\build-text-viewer` and leaves this folder untouched. It refuses to build inside `C:\TekTribe` or a Proton Drive folder.
3. The output is `...\dist\TekTribeTextViewer.exe`.

## Run the tests
```
python -m unittest discover -s tests -v
```
GUI tests need a display (on Linux: `xvfb-run -a python -m unittest discover -s tests -v`) and skip themselves without one. The 4K test needs a 3000+ px wide screen (`xvfb-run -a -s '-screen 0 3840x2160x24' python -m unittest discover -s tests -v`). The big-file test writes a 50 MB log into your temp folder and removes it afterwards. All sample files are invented.

The version lives in one place, `APP_VERSION` in `text_viewer/__init__.py`. The app, About, the update check and the exe's Windows version info all read it. To release: bump it, add a CHANGELOG entry and tag it `vX.Y.Z`. The GitHub workflow checks the tag against it, runs the tests and builds the exe as a downloadable build artifact. It does not touch the release page; release files and notes are attached by hand after the exe has been checked.

## Layout
```
app.py                         entry point (files to open; --diagnose [report.json])
text_viewer/                   reader.py (read-only file loading, encodings, binary check), highlight.py (languages,
                               colours, log lexer), render.py (Markdown to styled pieces for the Rendered view),
                               docview.py (one tab: text, line numbers, formatted page, find, notices),
                               gui.py (window, tabs, bars), dialogs.py (Settings, About, Go to line), widgets.py,
                               theme.py, scaling.py, settings.py, updates.py, config.py
tests/                         test_core.py, test_render.py, test_gui.py, fixtures.py (invented sample files)
tools/                         make_icon.py (SVG to PNG and .ico), capture_preview.py (screenshots), version_info.py
assets/                        icon.svg (hand-drawn logo), icon.png, icon.ico, png/ (all sizes)
tektribe_text_viewer.spec      PyInstaller one-file, windowed, no UPX
```

## Open-source parts and licences
- **Markdown reading** (Rendered view) is done by [mistune](https://github.com/lepture/mistune), BSD 3-Clause licence. It is pure Python, has no dependencies of its own, and is bundled into the exe. The app draws the page itself with the text box's tags; mistune only reads the Markdown.
- **Syntax colouring** is done by [Pygments](https://pygments.org), BSD 2-Clause licence.
- **Drag and drop** uses [tkinterdnd2](https://github.com/Eliav2/tkinterdnd2), MIT licence (optional).
- **Pillow** (HPND licence) draws the icon.
- The full licence texts are in the [NOTICE](NOTICE) file, which also goes next to the exe in a release. Icons and screenshots are made by hand and by the app itself.

MIT licensed. Built for the TekTribe.
