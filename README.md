# PDF - Epub

I built PDF - Epub to make PDFs easier to read on ebook readers. It turns a PDF into an EPUB 3 ebook on your computer, with resizable text where the layout can be recovered and original page images where the layout needs to be preserved.

I'm **Abishek Elangeswaran**, and I maintain this project under **The Mossy Roots**.

## Install and convert on Windows

1. Open [GitHub Releases](https://github.com/abi147-code/pdf-to-epub/releases) and download `PDF-to-EPUB-Setup.exe` from the release assets.
2. Run the installer and open **PDF to EPUB** from the Start menu.
3. Drop in a PDF or select **Choose PDF**, then select **Convert to EPUB** and **Save EPUB**.

The installer targets 64-bit Windows 10 and 11. It bundles the runtimes and OCR models needed for offline conversion. Windows may show a publisher warning because the installer is unsigned.

To uninstall, close the app and open **Uninstall PDF to EPUB** from the Start menu, or remove **PDF - Epub** through **Settings → Apps → Installed apps**. Your saved PDFs and EPUBs stay where you saved them.

## What the app can do

- Reflow text so you can change the font size in your reader. The app preserves detectable bold and italics, and keeps illustrations alongside the surrounding text.
- Preserve complex layouts as page images. In **Book settings**, choose **Keep the original layout of every page** if you want each page to keep its appearance. Expand **Text from PDF page** in the EPUB where a transcript is available.
- Use PDF bookmarks as a table of contents and retain supported links to PDF pages. The EPUB includes a page list for checking it against the source.
- Read scans using bundled OCR for English, French, German, Italian, Portuguese, and Spanish. Set **PDF language** to the language already used in the document. The ebook keeps the source language.
- Set a title and author, use the first page as a cover, and optionally save a proofreading report that compares embedded text with fresh OCR.

The desktop app accepts one unlocked PDF at a time, up to 500 MB. Keep enough disk space for a temporary copy. Single-column PDFs with selectable text are the strongest case for reflow. Scans can contain OCR errors, and reading order or paragraph breaks in complex PDFs may need review.

## Run from source

I use Python 3.10 or later for the converter. Create and activate a virtual environment before installing it.

```sh
git clone https://github.com/abi147-code/pdf-to-epub.git
cd pdf-to-epub
python -m pip install .
```

| Command | What it opens |
| --- | --- |
| `pdf-to-epub book.pdf -o book.epub` | Command-line conversion |
| `pdf-epub` | Local browser interface |
| `pdf-epub-desktop` | Desktop window after installing with `python -m pip install '.[desktop]'` |

For OCR from source, install [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html), add it to your `PATH`, and install the recognition data for the source language. Automatic mode can still keep an image of a scanned page when OCR is unavailable.

Here's how I convert a French scan with its cover and save a proofreading report:

```sh
pdf-to-epub book.pdf -o book.epub --cover-first-page --ocr always --language fr --ocr-language fra --proof-report review.jsonl
```

Run `pdf-to-epub --help` for all options. Use `--preserve-layout` to keep every page as an image. The app creates new output files, so choose a new destination if one already exists.

## Build the Windows installer

I build with 64-bit Python 3.11 or later, [NSIS](https://nsis.sourceforge.io/Download), and an extracted [UB Mannheim Tesseract Windows build](https://github.com/UB-Mannheim/tesseract/wiki). Keep `tesseract.exe` and its DLLs together, including `doc/LICENSE` and `tessdata/configs`. Add the `deu`, `eng`, `fra`, `ita`, `osd`, `por`, and `spa` models and the [tessdata_fast license](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0) under `tessdata`.

```powershell
python -m pip install '.[desktop]' 'PyInstaller>=6.16,<7'
./packaging/windows/build.ps1 -TesseractDirectory 'C:\path\to\tesseract' -MakeNsis 'C:\path\to\makensis.exe'
```

The build writes `dist/PDF-to-EPUB-Setup.exe`. Run the fidelity tests with `python -m unittest discover -s tests`.

## License and credits

I release the project code under the [GNU Affero General Public License v3.0](LICENSE). The Mossy Roots name and logo are reserved brand assets. Bundled fonts have their [own license files](pdf_epub_gui/web/fonts). The reading photograph is by [Aaron Burden](https://unsplash.com/photos/an-open-book-on-a-table-2wuccMIs9aM) under the [Unsplash License](https://unsplash.com/license). Windows runtime components are listed in the [third-party notices](packaging/windows/Third-party-notices.txt).
