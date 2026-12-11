# Changelog

All notable changes to TekPad (called TekTribe Text Viewer up to 0.2.0). Versions follow [semantic versioning](https://semver.org/).

## [0.3.0] - 2026-12-11
The app moves to the TekTribe glass look and is renamed **TekPad**. Every 0.2.0 feature is still here.

### Changed
- **New name: TekPad** (was TekTribe Text Viewer), with a new ember notepad icon. The window title shows "Tek" in the
  theme's gold and "Pad" in its ember red. The GitHub repository keeps its old name for now.
- **Glass look** (Qt for Python / PySide6 instead of Tk), the same as TekGrab: frosted panels, the TekTribe themes,
  text size and interface scale, your own colours. **It starts in TekTribe Ember**; the old Text Viewer colour theme
  is not carried over.
- **Shortcuts follow Notepad++:** Save all is now `Ctrl+Shift+S` and Save as is now `Ctrl+Alt+S` (in 0.2.0,
  `Ctrl+Shift+S` was Save as).
- **Settings live in `%APPDATA%\TekTribe\TekPad`.** On first start TekPad reads the Text Viewer settings once (recent
  files, last tabs, view choices) and never changes the old file.
- The Windows build is now a folder with `TekPad.exe` in it (starts faster than one big exe, and lets you swap the
  LGPL Qt files as that licence allows).

### Added
- **Print** (`Ctrl+P` or the toolbar): the text, or the page as shown in Rendered view (dark text on white paper).
- **Notepad++-style toolbar:** New, Open, Save, Save all | Close, Close all | Print | Cut, Copy, Paste | Undo, Redo |
  Find, Replace | Zoom in, Zoom out. Every button has a tooltip with its shortcut and greys out when there's nothing
  to act on. Buttons that don't fit go into a **▾** menu at the end of the bar.
- Settings → Updates, and the About screen's GitHub, overseer.ae and Check for updates buttons (the start-up check
  stays off by default).
- Tests for the toolbar, the ▾ menu at narrow widths, and the whole window at 28 pt and 200% scale (2560 and 2100
  pixels wide): nothing overlaps and nothing is cut short except the status-bar path, which shows the whole path
  when you hover it.

### Fixed
- **The Line numbers box and the view switch no longer overlap the quick buttons** on a narrow window (the 0.2.0
  bug). They now sit on their own row under the toolbar, and that row wraps instead of overlapping.

### Known limits
- A paragraph separator character (U+2029) in a file is saved as a normal line break: the Qt text box uses that
  character for its own line breaks. A test pins this behaviour.

## [0.2.0] - 2026-12-06
The viewer becomes a light, Notepad-style editor. A file still only changes when you press Save.

### Added
- **Editing in the Plain and the Syntax view.** Both show one shared document: same text, one Undo history, one
  unsaved mark, and Save works the same from either. Syntax colours catch up about 300 ms after you stop typing, in
  small steps that never hold up the keyboard, swapping old colours for new so nothing flashes uncoloured.
- **Rendered** stays a read-only preview that catches up the same way (only the preview on screen rebuilds, so big
  files stay quick; switching views never shows an old preview). Typing there says to click Plain or Syntax.
- **File ▾ menu**: New (`Ctrl+N`, an *Untitled* tab), Open (`Ctrl+O`), Save (`Ctrl+S`), Save as (`Ctrl+Shift+S`),
  Reload, Close tab, Exit. A Save button in the top bar; Save / Save as on the tab's right-click menu.
- **Edit ▾ menu**: Undo (`Ctrl+Z`), Redo (`Ctrl+Y`, `Ctrl+Shift+Z`), Cut, Copy, Paste, Select all, Find, Go to line.
  Unlimited undo from Tk's own undo history, which starts empty once a file is loaded.
- **Unsaved-changes mark** (●) on the tab and window title, and "Unsaved changes" in the status bar. Undo back to the
  saved text clears it.
- **Save / Don't save / Cancel** when closing an edited tab, other tabs, all tabs or the window (in the app's own
  colours and scale). Reload of an edited tab asks first.
- **Save keeps the file's format**: encoding, byte-order mark only if it had one, line endings and the final line break.
  Mixed line endings are saved with the most common one; new files are UTF-8 with Windows line endings.
- **Safe saving** through a temporary file swapped into place (new `writer.py`, the only module that writes your
  files). Read-only files are refused with a hint to use Save as; characters that do not fit the file's encoding offer a
  switch to UTF-8; unreadable bytes get a warning first.
- Opening a file replaces an empty, untouched *Untitled* tab, as in Notepad++.

### Changed
- The Plain / Syntax switch moved from `Ctrl+Shift+S` to **`Ctrl+Shift+H`** (`Ctrl+Shift+S` is now Save as).
- App shortcuts on the text area run before Tk's own text keys, so e.g. `Ctrl+O` never types a line break.
- Partly loaded big files and binary files shown as text cannot be edited or saved (it would damage them).
- Save with no changes does nothing, so the file and its modified time stay as they are.

### Fixed
- The rare test crash "Tcl_AsyncDelete: async handler deleted by the wrong thread": helper threads that read files or
  check for updates now pause Python's clean-up, and each test frees its windows on the main thread.
- A late repaint of the unsaved mark for a tab that had just gone no longer raises "invalid command name".
- The last line of a file is now coloured even when it has no line break at the end (for example a Markdown
  heading you just typed at the bottom). Found while testing on Windows; present since 0.1.0.

## [0.1.0] - 2026-12-05
First working version. A viewer only: it never writes to the files it opens.

### Added
- **Rendered view** for Markdown (`.md`, `.markdown`, `.mdown`): a third button beside Plain and Syntax. Headings in six
  sizes, bold, italic, strikethrough, inline code, bullet / numbered / tick-box lists with nesting, block quotes,
  horizontal rules, fenced code in a shaded box (coloured when the language is named), tables as an aligned grid, and
  links. Everything is drawn with tags in the same read-only text box, using the **mistune** Markdown reader (BSD,
  pure Python, bundled in the exe; licences in the new `NOTICE` file).
  Safe by design: links open in the browser only on a click and only for `http://` / `https://`; pictures are never
  loaded (the description shows as `[image: …]`); raw HTML is shown as grey text, never run; nothing touches the network.
  It is read-only per tab, and find, zoom, fonts, every colour theme and 4K scaling apply. No line numbers or Go to line
  on the page. The Rendered button is greyed out for non-Markdown files (set **Language** to Markdown to override).
  Same size limit as Syntax colours (bigger files open Plain with a **Render it anyway** button). Shortcut `Ctrl+Shift+R`.
- Settings: **Markdown files open in** (Rendered by default, or Syntax, Plain, or same as other files).
- Opens any text file **read-only**, in its own **tab**. Several files at once from the Open dialog, drag and drop,
  or the command line (so *Open with* and double-click work). Opening a file that is already open just focuses its
  tab. Close with ✕, middle click or `Ctrl+W`; `Ctrl+Tab` / `Ctrl+Shift+Tab` cycle; `Ctrl+Shift+T` reopens the last
  closed tab. A **▾** menu lists every tab, and the tab strip scrolls when there are many.
- **Plain / Syntax** switch per tab (buttons or `Ctrl+Shift+S`), with a default in Settings. Language auto-detected from
  the file name and the first lines, and a **Language** picker for every language Pygments knows. A small built-in log
  colourer (dates, levels, IP addresses, URLs). Syntax colours follow the colour theme and are checked for readability.
- **Encodings:** UTF-8, UTF-8 with BOM, UTF-16 and UTF-32 (with or without BOM), then Windows-1252 and Latin-1.
  Encoding and line endings (LF, CRLF, CR, mixed) are shown in the status bar.
- **Binary files** (pictures, programs, archives…) get a friendly notice instead of garbage, with a **Show as text
  anyway** button.
- **Big files:** a 50 MB log opens in about a second and the window stays responsive. Colouring runs in the
  background; files over the colour limit (5 MB by default, 1–50 MB in Settings) open in plain view with a notice.
  Files over 128 MB show their first 128 MB, with a notice.
- Find (`Ctrl+F`, next/previous, match case, "3 of 17"), go to line (`Ctrl+G`), zoom (`Ctrl +/-/0`, `Ctrl`+wheel),
  word wrap, line numbers, copy (selection, or the whole file up to 5 MB).
- Notices, never pop-ups, when an open file changes or disappears on disk, with a **Reload** button (it keeps your place,
  or stays at the end of a growing log). Can be switched off.
- Recent files, and the last session's tabs reopened on start (only the active tab is read until you click the others).
- Plain-English messages for missing files, files in use by another program, permission problems and folders.
- Settings (interface font and size, text font, UI scale, colour themes and custom colours, default view, colour size
  limit, wrap, line numbers, session restore, change notices, remember window, optional update check that is off by
  default) and an About screen with GitHub and overseer.ae links.
- DPI-aware, with automatic scale-up on 4K screens.
- Windows build: PyInstaller one-file exe, `build_windows.bat`, and a GitHub workflow that only builds and tests
  (it never edits releases).

### Fixed
- Opening a large file no longer freezes the window on the last step of loading. The last chunk of text, painting
  the status bar and tabs, and writing the last-session file now happen as separate short turns (the window still
  writes the session file immediately when you close, so nothing is lost). The status bar no longer asks Tk to
  re-measure the whole window after a large file is packed, which was a long hitch on Windows.

