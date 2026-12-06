# Changelog

All notable changes to TekTribe Text Viewer. Versions follow [semantic versioning](https://semver.org/).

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

