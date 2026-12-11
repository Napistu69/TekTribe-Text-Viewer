# TekPad

**Version 0.3.0** (not released yet) · MIT licence · Windows · formerly **TekTribe Text Viewer**

TekPad is a free notepad for Windows. It opens any text file in its own tab, colours code, shows Markdown as a
proper page, and lets you edit and save. It never goes online unless you ask it to check for updates, and a file
only changes when you press Save.

![TekPad, wide window](docs/shots/wide.png)

> **New name, same app.** Until 0.2.0 this was *TekTribe Text Viewer*. In 0.3.0 it moved to the new TekTribe glass
> look and got the short Tek-name **TekPad**. The GitHub repository keeps its old name for now
> (`Napistu69/TekTribe-Text-Viewer`), so old links still work.

## What it does
- **Tabs.** Open as many files as you like. Click a tab, use `Ctrl+Tab`, or the **▾** at the end of the tabs to list them all.
- **Three views** for every tab: **Plain** (just the text), **Syntax** (code in colour) and **Rendered** (a Markdown file
  shown as a page, like a README on GitHub).
- **Edit and save** in Plain or Syntax. Save keeps the file's text encoding, line endings and byte-order mark the way they were.
- **A toolbar** like Notepad++: New, Open, Save, Save all · Close, Close all · Print · Cut, Copy, Paste · Undo, Redo ·
  Find, Replace · Zoom in, Zoom out. Hover a button to see what it does and its shortcut. When the window is too narrow
  for all of them, the ones that don't fit move into the **▾** menu at the end of the bar, so nothing is ever squashed
  or hidden behind something else.
- **Find and replace** (`Ctrl+F`, `Ctrl+H`), **Go to line** (`Ctrl+G`), **line numbers**, **wrap long lines**.
- **Recent files**, and **last time's tabs come back** when you start it.
- **Notices, not pop-ups,** when an open file changes on disk, with a Reload button.
- **Big files stay quick** (they open in Plain with a "Colour it anyway" button), and **pictures and programs**
  get a short notice instead of a screen of garbage.
- **Settings** (what files open in, the text font, colour size limit, and the glass look: themes, text size, interface
  scale, your own colours) and an **About** screen with GitHub and overseer.ae links.
- **Sharp on 4K screens.** Everything scales with Windows, and you can make the text and the whole interface bigger in
  Settings → Appearance. At the biggest sizes, rows wrap onto new lines instead of overlapping.

| Narrow window: extra buttons go into ▾ | The ▾ menu open |
|---|---|
| ![Narrow window](docs/shots/narrow.png) | ![Overflow menu](docs/shots/overflow-menu.png) |

## Install
**Windows:** once a 0.3.0 release is published, download the TekPad zip from the
[Releases page](https://github.com/Napistu69/TekTribe-Text-Viewer/releases), unzip it anywhere, and double-click
`TekPad.exe` inside the folder. There is no installer. The exe isn't code-signed, so Windows SmartScreen may say
"unknown publisher": choose *More info*, then *Run anyway*.

**Or run it from the source** (Python 3.12 or newer from python.org):

```
pip install -r requirements.txt
python app.py
```

## Use it
1. **Open files** with `Ctrl+O`, the Open button, drag and drop, or *Open with* in Windows.
2. **Pick a view** with the Plain / Syntax / Rendered switch under the toolbar. `Ctrl+Shift+H` flips Plain and Syntax,
   `Ctrl+Shift+R` goes in and out of Rendered.
3. **Edit**, then **Save** (`Ctrl+S`). **Save all** is `Ctrl+Shift+S` and **Save as** is `Ctrl+Alt+S`, the same as
   Notepad++. Closing a tab with changes asks Save / Don't save / Cancel.
4. **Print** (`Ctrl+P`) prints the text, or the page as you see it in Rendered view (always dark text on white paper).
5. **Zoom** with `Ctrl` `+` / `-`, or `Ctrl` and the mouse wheel. `Ctrl+0` resets it.

### Keys
| | | | |
|---|---|---|---|
| New `Ctrl+N` | Open `Ctrl+O` | Save `Ctrl+S` | Save all `Ctrl+Shift+S` |
| Save as `Ctrl+Alt+S` | Close tab `Ctrl+W` | Close all `Ctrl+Shift+W` | Reopen closed tab `Ctrl+Shift+T` |
| Print `Ctrl+P` | Undo `Ctrl+Z` | Redo `Ctrl+Y` | Reload `F5` |
| Find `Ctrl+F` | Replace `Ctrl+H` | Find next / previous `F3` / `Shift+F3` | Go to line `Ctrl+G` |
| Zoom `Ctrl +` / `Ctrl -` | Reset zoom `Ctrl+0` | Wrap `Alt+Z` | About `F1` |

## Rendered view
Markdown is a way of writing a document in plain text: `# Title` for a heading, `**bold**`, `- item` for a list.
The **Rendered view** shows what those mean: headings, bold and italic, lists (also nested and tick-box lists), quotes,
code blocks in colour, tables and links. It's a read-only preview; click Plain or Syntax to edit.
Safe by design: pictures are never downloaded, raw HTML is shown as text and never run, and a link opens in your
browser only when you click it (and only for `http://` and `https://`).

## Settings and the look
Settings has four parts: **General** (what files open in, the text font, wrap, line numbers), **Files** (reopen tabs,
change notices, colour size limit, remember the window, clear recent files), **Appearance** (the TekTribe glass themes,
starting with TekTribe Ember, plus text size, interface scale and your own colours) and **Updates**.

| Settings | About |
|---|---|
| ![Settings](docs/shots/settings.png) | ![About](docs/shots/about.png) |

Everything at the biggest text size (28 pt) and interface scale (200%):

![Large text](docs/shots/large-text.png)

**Your old settings:** TekPad keeps its settings in `%APPDATA%\TekTribe\TekPad`. The first time it starts it reads
your Text Viewer settings once (recent files, last tabs, view choices) and never changes the old file. The old colour
theme isn't carried over; TekPad starts in TekTribe Ember, and you can pick another look in Settings → Appearance.

## Updates and privacy
TekPad has no telemetry and no account. It only goes online when you press **Check for updates** (in About or
Settings), or if you switch on the start-up check (off by default). Then it asks GitHub one question: what is the
newest release? Nothing about you or your files is sent.

## Known limits
- **Paragraph separator (U+2029):** a file that contains this rare character gets a normal line break in its place
  when you save. The editor uses that character for its own line breaks, so it can't tell the two apart. (A test pins
  this behaviour so it can't change by accident.)
- Rendered view is a preview: no editing, line numbers or Go to line there.
- Files over 128 MB show their first 128 MB, read-only.

## Build it yourself (Windows)
Double-click `build_windows.bat` (or run `build_windows.ps1 -RunTests`). It builds in
`%USERPROFILE%\TekTribeTools\build-tekpad` and refuses to run inside `C:\TekTribe` or a Proton Drive folder.
The result is a `TekPad` folder with `TekPad.exe` in it.

## Run the tests
```
pip install -r requirements-build.txt
python -m pytest tests -q
```
They run without showing a window (offscreen) and check, among other things, that every toolbar button works, that
the ▾ menu holds exactly the buttons that didn't fit, that the Line numbers switch never lands on the toolbar, and that
at 28 pt and 200% nothing overlaps or gets cut short (the file path in the status bar is the one place allowed to end
in "…"; hover it to see the whole path).

## Layout
```
app.py                    start-up (--version, --diagnose)
tekpad/                   reader.py (reads files safely), writer.py (the only module that writes your files),
                          highlight.py (syntax colours), render.py (Markdown), settings.py, config.py, updates.py
tekpad/gui/               window.py (the main window), pages.py (editor, About), quickbar.py (toolbar and ▾),
                          editor.py, rendered.py, document.py (one tab), settings_pages.py, tool_icons.py
tekpad/gui/theme/         the TekTribe glass kit (shared with TekGrab)
tests/                    pytest: test_core, test_render, test_writer, test_gui, test_layout
assets/                   icon.svg (TekPad's ember notepad), icon.png, icon.ico, png/
docs/shots/               the screenshots above (made by tools/make_shots.py)
tekpad.spec               PyInstaller: one folder, windowed, no UPX
```

## Open-source parts and licences
- **Windows and controls:** [Qt for Python (PySide6)](https://www.qt.io/qt-for-python), LGPL v3, used as a separate,
  unmodified library.
- **Markdown reading** for the Rendered view: [mistune](https://github.com/lepture/mistune), BSD 3-Clause licence.
- **Syntax colours:** [Pygments](https://pygments.org), BSD 2-Clause licence.
- The full licence texts are in the [NOTICE](NOTICE) file, which also goes next to the exe in a release.

MIT licensed. Built for the TekTribe. [GitHub](https://github.com/Napistu69/TekTribe-Text-Viewer) · [overseer.ae](https://overseer.ae)
