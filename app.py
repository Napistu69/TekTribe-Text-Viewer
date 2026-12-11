"""Entry point: python app.py [file ...]  (also the PyInstaller entry script).

python app.py FILE [FILE ...]            opens the files, each in its own tab
python app.py --version                  prints the version, then exits
python app.py --diagnose [report.json]   prints (or writes) a short self-check report, then exits. No window.
"""
import json
import sys


def diagnose(out_path=None):
    from tekpad import APP_NAME, APP_VERSION, config
    from tekpad import highlight, render
    from tekpad.settings import Settings

    s = Settings.load()
    try:
        import PySide6
        qt = PySide6.__version__
    except Exception:  # noqa: BLE001
        qt = None
    report = {"app": APP_NAME, "version": APP_VERSION, "frozen": bool(getattr(sys, "frozen", False)),
              "meipass": getattr(sys, "_MEIPASS", None), "config_path": config.config_path(), "pyside6": qt,
              "languages": len(highlight.language_choices()),
              "python_highlight_check": [t for t, _, _ in highlight.iter_tag_ranges(
                  "def f(): return 1", highlight.lexer_for_language("Python"))][:3],
              "markdown_render_check": sorted({seg.block[0] for seg in render.render_text("# Hi\n\n- a\n- **b**\n\n```py\nx = 1\n```\n")}),
              "restore_session": s.restore_session}
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text)


if __name__ == "__main__":
    if "--version" in sys.argv:
        from tekpad import APP_NAME, APP_VERSION
        print(f"{APP_NAME} {APP_VERSION}")
    elif "--diagnose" in sys.argv:
        args = sys.argv[1:]
        i = args.index("--diagnose")
        diagnose(args[i + 1] if len(args) > i + 1 else None)
    else:
        from tekpad.gui.app import main
        sys.exit(main())
