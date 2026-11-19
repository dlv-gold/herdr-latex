import argparse
import json
import os
import sys
from pathlib import Path

from .document import checked_file, create_file
from .herdr import local_file, open_pane


def main():
    parser = argparse.ArgumentParser(
        description="LaTeX source, PDF preview and a Herdr agent shell"
    )
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--new", action="store_true", help="Create a starter .tex file and open it")
    parser.add_argument(
        "--split",
        "--pane",
        dest="split",
        action="store_true",
        help="Open in a separate Herdr split instead of the current pane",
    )
    parser.add_argument(
        "--terminal", action="store_true", help="Create a real Herdr shell below the editor"
    )
    parser.add_argument(
        "--engine",
        choices=["pdflatex", "xelatex", "lualatex"],
        default=os.environ.get("HERDR_LATEX_ENGINE", "pdflatex"),
    )
    parser.add_argument(
        "--graphics",
        choices=["auto", "text"],
        default=os.environ.get("HERDR_LATEX_GRAPHICS", "auto"),
    )
    parser.add_argument(
        "--no-auto-compile", action="store_true", help="Compile only when F5 is pressed"
    )
    parser.add_argument("--action", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.new and args.file is None:
        parser.error("--new requires a file path")
    auto_compile = not args.no_auto_compile and os.environ.get("HERDR_LATEX_AUTO") != "0"
    try:
        context = (
            json.loads(os.environ.get("HERDR_PLUGIN_CONTEXT_JSON", "{}")) if args.action else {}
        )
        path = args.file
        if args.action and context.get("clicked_url"):
            path = local_file(context["clicked_url"])
        elif not path and os.environ.get("HERDR_LATEX_FILE"):
            path = Path(os.environ["HERDR_LATEX_FILE"])
        if args.new:
            path = create_file(args.file)
        elif path:
            path = checked_file(path)
        if args.action or args.split:
            print(
                json.dumps(
                    open_pane(
                        path,
                        context,
                        engine=args.engine,
                        graphics=args.graphics,
                        auto_compile=auto_compile,
                        split=args.split,
                        terminal=args.terminal,
                    )
                )
            )
            return
        from .ui import Workspace

        Workspace(
            path,
            engine=args.engine,
            graphics=args.graphics,
            auto_compile=auto_compile,
            terminal=args.terminal or os.environ.get("HERDR_LATEX_TERMINAL") == "1",
        ).run()
    except (OSError, ValueError) as exc:
        print(f"herdr-latex: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
