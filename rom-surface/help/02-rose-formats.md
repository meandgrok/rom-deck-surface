# Rose formats

The **Rose Suite** is the set of Rosewood OS ROMs for writing, sheets, art, and page layout: **roseDOC**, **roseCELL**, **roseIMG**, and **rosePAGE**. This guide explains the files they use and how those files open in fileCAB.

## roseDOC

roseDOC is the word processor. You write directly on the page.

- A roseDOC document is a folder whose name ends in `.rosedoc`.
- Inside it, `file.md` holds the page as Markdown, and `rosedoc.yaml` marks the folder as a roseDOC document. Small files beside them keep the document's fields, tags, and notes.

**In fileCAB:** a `.rosedoc` folder shows as one item. Click it to read the page, with **Preview** and **Edit**. A loose `.md` file has a **Convert** button, which turns it into a `.rosedoc` beside it.

## roseCELL

roseCELL is the spreadsheet.

- A sheet is a plain `.csv` file (or `.tsv`), readable in other spreadsheet apps.
- The sheet's notes live in a `.md` file with the same name, beside it.
- **Export CSV** writes a `<name>.values.csv` file beside the sheet, with formulas worked out.

**In fileCAB:** a `.csv` file opens as text you can read and edit.

## roseIMG

roseIMG is the sketchbook: one good pen, with paper and ink that follow your skin.

- Sketches are saved inside roseIMG's own sketches folder, as `page.sketch`.
- **Export** saves a sketch as `.svg` or `.png`, as themed or plain.

**In fileCAB:** pictures can be packed into picture packages. A picture package is a folder named with a picture word, usually `.roseimg`, that keeps the picture together with its title and caption. Select a plain picture and click **Pack** to make one in the same folder. fileCAB shows the package as one picture.

## rosePAGE

rosePAGE is the page layout and mockup studio, for placing boxes, type, lines, and images on a page.


## Other files in fileCAB

- Text files (`.txt`, `.md`) and code files open for reading and editing.
- Pictures (`.png`, `.jpg`, `.svg`, and others) open as images.
- Documents such as `.pdf` open as a preview.
- **Pop** opens a file in its own window.
