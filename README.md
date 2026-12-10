# Herdr LaTeX

A local LaTeX workspace for Herdr: edit source on the left, compile and read the
PDF on the right, and run your preferred editing agent in a real shell below.

The workspace opens in the current window by default. A separate editor split
and the lower agent shell are optional.

```text
┌───────────────────────┬───────────────────────┐
│ Project · LaTeX source│ Compiled PDF           │
│                       │ Pages, zoom, scrolling │
└───────────────────────┴───────────────────────┘
```

## Setup

Requires Linux, Herdr 0.9.0+, Python 3.12+ with venv support, latexmk, a TeX
distribution with `synctex`, and Poppler (`pdfinfo`, `pdftoppm`, `pdftotext`). For example, on
Debian/Ubuntu the system packages are `python3-venv latexmk texlive-latex-extra
poppler-utils`. XeLaTeX and LuaLaTeX need their respective TeX packages.

From this checkout:

```sh
python3 scripts/bootstrap.py
herdr plugin link "$PWD"
```

For rendered PDF pages, enable graphics in your existing Herdr config:

```toml
[terminal]
kitty_graphics = true
```

Add the setting to an existing `[terminal]` section if one exists. Use a terminal
that supports Herdr's Kitty graphics output. Text fallback shows extracted PDF
text when graphics cannot be used. Headless tests cannot verify visible pixels.

## Open a document

Run the CLI **inside a Herdr shell** to use its current pane:

```sh
.venv/bin/herdr-latex /path/to/main.tex
```

Try the included example:

```sh
.venv/bin/herdr-latex examples/main.tex
```

The default plugin action opens the workspace over the current pane, without
dividing the window. Closing it restores the underlying pane and layout:

```sh
herdr plugin action invoke herdr-latex.open
```

To open a separate split instead, choose **Open LaTeX workspace in split** or run:

```sh
herdr plugin action invoke herdr-latex.open-split
.venv/bin/herdr-latex --split /path/to/main.tex
```

`--pane` remains an alias for `--split`. The lower shell is also optional:
press **F6** or click **Agent shell** to open it, or pass `--terminal` when
launching the CLI. Once created, F6 focuses the existing shell. It remains open
when the editor exits, preserving your agent session. Use Herdr's usual pane
switching to return to the editor. The plugin never starts an agent automatically.

In the lower shell, start your installed coding agent as usual, then ask it to
edit the root TeX file. The shell starts in the document's directory. For example,
tell it: “Edit main.tex to improve the introduction, preserving the equations.”
Clean buffers reload external saves and rebuild automatically. Unsaved buffers
are preserved, and saving offers reload, keep editing, or overwrite with a disk
backup. If you switch documents, an existing shell stays in its original directory;
change its directory yourself when it is at a shell prompt.

## Controls

The Build Bench workspace uses a navy background and lavender accents. The
project tree opens in terminals at least 100 columns wide. **F9** toggles it.
The build log starts hidden. Press **F8** or click **Build log** to toggle it.
A failed compilation opens the log automatically.

Drag the vertical divider between the TeX source and PDF. Move it left to widen
the PDF or right to widen the editor. With the divider focused, **Left** and
**Right** move it one column, and **Home** restores equal widths.

Click **Files F9** or press **F9** to show or hide the file sidebar. It lists all
files and folders, including hidden files. Expand folders and select a `.tex`
file to open it; unsaved edits require confirmation before switching documents.
Other file types are listed for browsing.

Select a folder in the sidebar and click **New folder** to create a folder
inside it. Enter a name and press Enter or click **Create folder**. If a file
is selected, the new folder is created beside that file. Existing names are
never overwritten. **New file** creates a TeX document in the selected folder.
Use **Up** to browse the parent folder and **Refresh** to pick up external changes.

Click **New file** in the toolbar or file picker, or press **Ctrl+N**, to create
a starter LaTeX document. Enter its path in an existing folder and click
**Create file** (or press Enter). The `.tex` extension is added if omitted.
Existing files are never overwritten. The new document opens in the editor
and compiles automatically when auto build is enabled.

You can also create a document from a Herdr shell:

```sh
.venv/bin/herdr-latex --new --terminal /path/to/paper.tex
```

| Control | Action |
| --- | --- |
| Ctrl+N | Create a starter `.tex` document |
| Ctrl+O | Choose a root `.tex` file |
| Ctrl+S | Save; resolve an external-edit conflict if needed |
| F2 / Comment | Add a review comment to the selected PDF words |
| F4 | Show the source cursor's location in the last compiled PDF |
| Ctrl+F4 / Jump to source | Open the source line for the first selected PDF word |
| Ctrl+click in the PDF | Open the corresponding source line |
| F5 | Save and compile |
| F6 | Create/focus the lower agent shell |
| F7 | Toggle automatic compilation after saves and external changes |
| F8 | Show/hide the build log |
| F9 | Show/hide the file sidebar |
| Ctrl+R | Reload source from disk; confirm if there are unsaved edits |
| − / + buttons | Preview zoom |
| Mouse wheel / PDF scrollbar | Scroll continuously through all PDF pages |
| Drag over PDF text | Mark words, including across pages |
| Ctrl+C while PDF is focused / Copy button | Copy the marked PDF text |
| Escape while PDF is focused | Clear the PDF selection |
| Click PDF, then Page Up / Page Down / Home / End | Scroll or jump to the start/end of the PDF |
| Ctrl+Q | Exit editor; confirm unsaved edits |

The editor supports selection, undo/redo and line numbers through Textual's
TextArea. Commands appear in lavender, with comments and delimiters in muted slate.

The PDF preview stacks all pages vertically, with gaps between pages. Scroll
over the preview with the mouse wheel or use its scrollbar; the page indicator
tracks your reading position. Pages render as they enter the viewport, with a
small cache for nearby pages. Successful recompilation keeps your reading
position. Text fallback also scrolls through the complete document.

Press **F4** on a source line to reveal it in the rendered PDF. To go the other
way, select PDF text and press **Ctrl+F4**, or click **Jump to source** in the PDF
header. Both use the first selected word. **Ctrl+click** on a typeset line also
works. If the line comes from an included `.tex` file, the editor opens that file
and keeps compiling the original root. Switching source files prompts before
discarding unsaved edits. In text preview, F4 reveals the page and Ctrl+click uses
the word under the pointer. Both directions use the last successful build. Press
**F5** to refresh the map after edits.

Click and drag over PDF text to mark it in blue. Copy with **Ctrl+C** while the
PDF is focused, or click **Copy** above the preview. Selection follows whole
words and preserves line breaks when copied. Drag beyond the top or bottom of
the preview to scroll while selecting. The mark stays aligned during zoom and
resizing; rebuilding the PDF clears it. Selection uses the PDF's embedded text
layer, which normal TeX output provides; image-only scanned pages have no text
to select. Clipboard transfer uses the terminal's clipboard support.

### Review a passage with your agent

1. Drag over PDF text, then click **Comment** or press **F2**. A small panel below
   the PDF shows the selected passage. You can edit the TeX source or scroll the
   PDF while drafting. **F2** returns to the draft. Click **Save comment** or
   press **Ctrl+Enter** in the panel to save.
2. The passage is highlighted in gold. Each comment is saved as a separate JSON
   file next to the root document, in a folder such as `main.tex.comments/`.
   It records the request, selected text, PDF page numbers, and the source file
   and line when SyncTeX can locate them. This works with rendered and text previews.
3. Open your agent shell with **F6** and ask your agent, for example,
   “Read the open comments in `main.tex.comments/`, edit the cited TeX files,
   and set each completed comment’s `status` to `resolved`.”
4. A successful rebuild reloads the comments. Press **F5** to refresh after
   status-only changes. Open highlights reappear when their words still match
   on the recorded page. If a passage moves to another page or is rewritten,
   the comment file retains the original quote and source hint.

Options for direct CLI use:

```sh
.venv/bin/herdr-latex --engine xelatex main.tex
.venv/bin/herdr-latex --engine lualatex main.tex
.venv/bin/herdr-latex --no-auto-compile main.tex
.venv/bin/herdr-latex --graphics text main.tex
```

## Compilation and scope

- Open the root document; latexmk handles repeated TeX passes and bibliography
  tools available in the TeX installation. Included files resolve from the root
  document's directory. Source, bibliography, style and figure saves inside that
  directory trigger automatic rebuilds.
- Build files are under `.herdr-latex/<document stem>/work/`. A separate
  `.herdr-latex/<document stem>/preview.pdf` retains the last successful build.
  Add `.herdr-latex/` to the document project's `.gitignore`.
- TeX shell escape and latexmk rc files are disabled. Builds have a 120 second
  timeout and are cancelled when changing documents or exiting. Shell-escape
  workflows such as minted require a future explicit configuration option.
- UTF-8 source files are supported. CRLF line endings and permissions survive
  saves. Overwriting a conflicting disk file backs it up under
  `.herdr-latex/backups/`.
- The editor shows one source buffer at a time. Opening a file through the
  picker or sidebar selects a root. A SyncTeX jump to an included file keeps
  that root. Project-wide watching covers the root directory.
- Outside Herdr, the editor works with extracted PDF text; the separate shell
  and rendered PDF graphics require Herdr.

## Development

Run the local performance benchmark with:

```sh
.venv/bin/python scripts/benchmark.py --output /tmp/latex-performance.json
```

```sh
.venv/bin/pip install -r requirements-dev.lock
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest -q
.venv/bin/python -m build --no-isolation
HERDR_LATEX_LIVE_TEST=1 .venv/bin/pytest tests/test_live_herdr.py -q
```

The opt-in test uses its own configuration, plugin registry, named server and
panes. It never starts an agent or changes your live session. It verifies plugin
launch, the lower shell and the graphics stream. Visible PDF rendering still
needs an interactive check in your graphical terminal.

Unlink a development checkout with `herdr plugin unlink herdr-latex`.

## License

Herdr LaTeX is available under the [MIT License](LICENSE).
