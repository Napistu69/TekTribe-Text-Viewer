"""Entry point: python app.py [file ...]  (also the PyInstaller entry script).

python app.py FILE [FILE ...]            opens the files, each in its own tab
python app.py --diagnose [report.json]   prints (or writes) a short self-check report, then exits. No window.
"""
import json
import sys


def diagnose(out_path=None):
    from text_viewer import APP_VERSION, config
    from text_viewer import highlight, render
    from text_viewer.settings import Settings

    s = Settings.load()
    try:
        import tkinterdnd2  # noqa: F401
        dnd = True
    except Exception:
        dnd = False
    report = {"version": APP_VERSION, "frozen": bool(getattr(sys, "frozen", False)),
              "meipass": getattr(sys, "_MEIPASS", None), "config_path": config.config_path(),
              "languages": len(highlight.language_choices()), "drag_and_drop": dnd,
              "python_highlight_check": [t for t, _, _ in highlight.iter_tag_ranges(
                  "def f(): return 1", highlight.lexer_for_language("Python"))][:3],
              "markdown_render_check": sorted({seg.block[0] for seg in render.render_text("# Hi\n\n- a\n- **b**\n\n```py\nx = 1\n```\n")}),
              "theme": s.theme, "restore_session": s.restore_session}
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text)


if __name__ == "__main__":
    if "--diagnose" in sys.argv:
        args = sys.argv[1:]
        i = args.index("--diagnose")
        diagnose(args[i + 1] if len(args) > i + 1 else None)
    else:
        from text_viewer.gui import main
        main()
