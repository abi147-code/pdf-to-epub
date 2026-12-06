# SPDX-License-Identifier: AGPL-3.0-only

import argparse
from collections import defaultdict
from csv import DictReader
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from html import escape
from io import StringIO
from itertools import combinations
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
from tempfile import NamedTemporaryFile, SpooledTemporaryFile
import unicodedata
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pymupdf

XML = '<?xml version="1.0" encoding="UTF-8"?>\n'
XHTML = 'http://www.w3.org/1999/xhtml'
CSS = '''body { margin: 0 5%; line-height: 1.5; }
h1 { line-height: 1.2; margin: 0 0 1em; }
p { margin: 0 0 .85em; }
.cover { margin: 0; text-align: center; }
.cover img { display: block; max-width: 100%; max-height: 100vh; margin: auto; }
figure { margin: 0 0 1em; break-inside: avoid; }
figure img { display: block; max-width: 100%; height: auto; margin: auto; }
details, .page-links { margin: 0 0 1em; }
nav ol { list-style-type: none; padding-left: 1.2em; }
nav > ol { padding-left: 0; }
nav li { margin: .35em 0; }
'''


@dataclass
class Line:
    text: str
    x: float
    y: float
    size: float
    markup: str = ''
    paragraph: tuple[str, str] | None = None
    joins_next: bool = False


@dataclass
class Chapter:
    name: str
    page: int
    level: int
    children: list = field(default_factory=list)

    @property
    def href(self):
        return f'chapter-{self.page + 1}.xhtml'


def normalized_space(text):
    return ' '.join(clean_xml(text).replace('\u00ad', '').split())


def embedded_lines(page):
    fragments = []
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text('dict', flags=flags)['blocks']:
        for entry in block['lines']:
            spans = entry['spans']
            text = normalized_space(''.join(span['text'] for span in spans))
            if text:
                x, y = spans[0]['origin']
                fragments.append(Line(text, x, y, spans[0]['size']))

    # Some scanned PDFs store the words of a justified line in separate blocks.
    rows = []
    for line in sorted(fragments, key=lambda item: item.y):
        if not rows or abs(line.y - rows[-1][0].y) > 2:
            rows.append([])
        rows[-1].append(line)

    lines = []
    for row in rows:
        row.sort(key=lambda item: item.x)
        first = row[0]
        text = ' '.join(item.text for item in row)
        lines.append(Line(text, first.x, first.y, first.size))
    return lines


def styled_span(span, text):
    markup = escape(text)
    for flag, tag in ((pymupdf.TEXT_FONT_BOLD, 'strong'),
                      (pymupdf.TEXT_FONT_ITALIC, 'em'),
                      (pymupdf.TEXT_FONT_SUPERSCRIPT, 'sup')):
        if span['flags'] & flag:
            markup = f'<{tag}>{markup}</{tag}>'
    return markup


def extract_blocks(page):
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    blocks = []
    rotated = False
    for block in page.get_text('dict', flags=flags)['blocks']:
        lines = []
        for entry in block['lines']:
            spans = entry['spans']
            raw = [span['text'] for span in spans]
            values = [re.sub(r'[^\S ]+', ' ', part).replace('\u00ad', '') for part in raw]
            text = normalized_space(''.join(values))
            if not text:
                continue
            rotated |= entry['wmode'] != 0 or entry['dir'][0] < .99
            x, y = spans[0]['origin']
            size = max(span['size'] for span in spans)
            markup = ''.join(styled_span(span, clean_xml(value)) for span, value in zip(spans, values))
            lines.append(Line(text, x, y, size, markup.strip(), joins_next=''.join(raw).rstrip().endswith('\u00ad')))
        if lines:
            blocks.append((pymupdf.Rect(block['bbox']), lines))
    return sorted(blocks, key=lambda block: (block[0].y0, block[0].x0)), rotated


def clean_xml(text):
    return ''.join(char for char in text
                   if char in '\t\n\r' or 0x20 <= ord(char) <= 0xd7ff
                   or 0xe000 <= ord(char) <= 0xfffd or 0x10000 <= ord(char) <= 0x10ffff)


def scan_lines(page, tesseract, language):
    # Limit the pixel count for unusually large-format PDF pages.
    scale = min(3.2, 3000 / max(page.rect.width, page.rect.height))
    raster = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale),
                             colorspace=pymupdf.csGRAY, alpha=False)
    command = [tesseract, 'stdin', 'stdout', '-l', language, '--psm', '3']
    bundled_data = Path(__file__).with_name('tesseract') / 'tessdata'
    if Path(tesseract).parent == bundled_data.parent:
        missing = [code for code in language.split('+')
                   if not (bundled_data / f'{code}.traineddata').is_file()]
        if missing:
            raise ValueError(f'Windows setup does not include OCR data for {", ".join(missing)}. '
                             'Choose a bundled language or use embedded text.')
        command.extend(['--tessdata-dir', str(bundled_data)])
    result = subprocess.run(
        [*command, 'tsv'],
        input=raster.tobytes('png'), capture_output=True, timeout=120,
        env={**os.environ, 'OMP_THREAD_LIMIT': '1'},
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if result.returncode:
        reason = result.stderr.decode('utf-8', errors='replace').strip()
        raise ValueError(f'Tesseract failed on page {page.number + 1}. {reason}')

    rows = defaultdict(list)
    data = StringIO(result.stdout.decode('utf-8', errors='replace'))
    for word in DictReader(data, delimiter='\t', quoting=3):
        if word['level'] == '5' and word['text'].strip():
            key = tuple(word[name] for name in ('block_num', 'par_num', 'line_num'))
            rows[key].append(word)
    lines = []
    for words in rows.values():
        text = normalized_space(' '.join(word['text'] for word in words))
        x = int(words[0]['left']) / scale
        y = max(int(word['top']) + int(word['height']) for word in words) / scale
        size = median(int(word['height']) for word in words) / scale
        lines.append(Line(text, x, y, size, paragraph=(words[0]['block_num'], words[0]['par_num'])))
    return lines


def proofreading_differences(page_number, embedded, scanned):
    source = [line.text for line in embedded]
    alternate = [line.text for line in scanned]
    punctuation = str.maketrans('‘’“”–—', '\'\'""--')

    def comparison_key(text):
        return unicodedata.normalize('NFKC', text).translate(punctuation)

    match = SequenceMatcher(
        None, [comparison_key(line) for line in source],
        [comparison_key(line) for line in alternate], autojunk=False,
    )
    for operation, first, last, other_first, other_last in match.get_opcodes():
        if operation != 'equal':
            yield {
                'page': page_number,
                'embedded_line': first + 1,
                'ocr_line': other_first + 1,
                'embedded': source[first:last],
                'ocr': alternate[other_first:other_last],
            }


def paragraphs(lines):
    if not lines:
        return []
    gaps = [b.y - a.y for a, b in zip(lines, lines[1:]) if 3 < b.y - a.y < 42]
    usual_gap = median(gaps) if gaps else 14
    groups = [lines[0].markup or escape(lines[0].text)]
    for previous, line in zip(lines, lines[1:]):
        gap = line.y - previous.y
        if (line.paragraph != previous.paragraph or gap < 0 or gap > usual_gap * 1.35
                or abs(line.x - previous.x) > line.size * 1.5):
            groups.append('')
        continues_word = previous.joins_next or (previous.text.endswith('-') and line.text[:1].islower())
        joiner = ' ' if groups[-1] and not continues_word else ''
        groups[-1] += joiner + (line.markup or escape(line.text))
    return groups


def contents(document, first_page, title):
    entries = [
        Chapter(normalized_space(name), page - 1, level)
        for level, name, page in document.get_toc()
        if first_page <= page - 1 < len(document) and normalized_space(name)
    ]
    first_name = 'Start of text' if entries else title
    if not any(chapter.page == first_page for chapter in entries):
        entries.insert(0, Chapter(first_name, first_page, 1))

    roots, parents = [], []
    sections = {}
    for chapter in entries:
        sections.setdefault(chapter.page, chapter)
        while parents and chapter.level <= parents[-1].level:
            parents.pop()
        siblings = parents[-1].children if parents else roots
        siblings.append(chapter)
        parents.append(chapter)
    return roots, sorted(sections.values(), key=lambda chapter: chapter.page)


def xhtml(title, language, body):
    return (
        XML + f'<html xmlns="{XHTML}" xmlns:epub="http://www.idpf.org/2007/ops"'
        f' lang="{escape(language)}" xml:lang="{escape(language)}">'
        f'<head><title>{escape(title)}</title>'
        '<link rel="stylesheet" href="book.css" type="text/css"/>'
        f'</head><body>{body}</body></html>'
    )


def nav_list(chapters):
    items = []
    for chapter in chapters:
        nested = nav_list(chapter.children) if chapter.children else ''
        items.append(f'<li><a href="{chapter.href}">{escape(chapter.name)}</a>{nested}</li>')
    return '<ol>' + ''.join(items) + '</ol>'


def page_figure(book, assets, page, index, clip=None):
    rect = clip if clip is not None else page.rect
    scale = min(3, 2400 / max(rect.width, rect.height))
    raster = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip,
                             colorspace=pymupdf.csRGB, alpha=False)
    filename = f'images/page-{page.number + 1}-{index}.jpg'
    book.writestr(f'EPUB/{filename}', raster.tobytes('jpeg', jpg_quality=90), compress_type=ZIP_STORED)
    assets.append(filename)
    label = 'Original PDF page' if clip is None else 'Image from PDF page'
    return f'<figure><img src="{filename}" alt="{label} {page.number + 1}"/></figure>'


def complex_page(page, blocks, pictures, rotated):
    if page.rotation or rotated or page.first_annot or page.first_widget:
        return True
    if not blocks and pictures:
        return True
    text_areas = [rect for rect, lines in blocks
                  if len(lines) > 1 or rect.width >= page.rect.width * .2]
    for left, right in combinations(text_areas, 2):
        vertical_overlap = min(left.y1, right.y1) - max(left.y0, right.y0)
        if vertical_overlap > min(left.height, right.height) * .4 and (
                left.x1 <= right.x0 or right.x1 <= left.x0):
            return True
    if any((picture & rect).get_area() > rect.get_area() * .15
           for picture in pictures for rect, _ in blocks):
        return True
    if any((left & right).get_area() > min(left.get_area(), right.get_area()) * .15
           for left, right in combinations(pictures, 2)):
        return True
    for drawing in page.get_drawings():
        # A white rectangle painted on an empty page contains no visible information.
        if not (drawing['type'] == 'f' and drawing.get('fill') == (1., 1., 1.)
                and len(drawing['items']) == 1 and drawing['items'][0][0] == 're'
                and drawing.get('seqno') == 0
                and drawing.get('fill_opacity', 1) == 1):
            return True
    return any(kind == 'fill-shade' for kind, _ in page.get_bboxlog())


def page_links(page, destinations):
    links = []
    seen = set()
    for link in page.get_links():
        if link['kind'] == pymupdf.LINK_GOTO:
            target = link.get('page', -1)
            href = destinations.get(target)
            fallback = f'PDF page {target + 1}'
        elif link['kind'] == pymupdf.LINK_URI:
            href = link.get('uri', '')
            if not re.match(r'(?i)^(?:https?://|mailto:)\S+$', href):
                continue
            fallback = href
        else:
            continue
        label = normalized_space(page.get_textbox(link['from'])) or fallback
        if href and (href, label) not in seen:
            links.append(f'<li><a href="{escape(clean_xml(href))}">{escape(clean_xml(label))}</a></li>')
            seen.add((href, label))
    if not links:
        return ''
    return '<details class="page-links"><summary>Links from this PDF page</summary><ul>' + ''.join(links) + '</ul></details>'


def reflow_page(book, assets, page, blocks, pictures):
    sizes = [line.size for _, lines in blocks for line in lines]
    body_size = median(sizes) if sizes else 0
    positioned = []
    for rect, lines in blocks:
        tag = 'h2' if len(lines) == 1 and lines[0].size >= body_size * 1.25 else 'p'
        html = ''.join(f'<{tag}>{value}</{tag}>' for value in paragraphs(lines))
        positioned.append((rect.y0, rect.x0, html))
    for index, picture in enumerate(pictures, 1):
        positioned.append((picture.y0, picture.x0, page_figure(book, assets, page, index, picture)))
    return ''.join(html for _, _, html in sorted(positioned, key=lambda item: item[:2]))


def write_epub(book, title, author, language, roots, chapters, chapter_pages, cover,
               assets, destinations, native_headings, cover_asset, cover_links):
    identifier = f'urn:uuid:{uuid4()}'
    modified = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    manifest = [
        '<item id="css" href="book.css" media-type="text/css"/>',
        '<item id="nav" href="contents.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
    ]
    for index, asset in enumerate(assets, 1):
        properties = ' properties="cover-image"' if asset == cover_asset else ''
        manifest.append(f'<item id="img{index}" href="{asset}" media-type="image/jpeg"{properties}/>')
    spine = []
    if cover:
        manifest.extend([
            '<item id="cover-page" href="cover.xhtml" media-type="application/xhtml+xml"/>',
            '<item id="cover-image" href="cover.jpg" media-type="image/jpeg" properties="cover-image"/>',
        ])
        spine.append('<itemref idref="cover-page"/>')
    spine.append('<itemref idref="nav"/>')
    for index, chapter in enumerate(chapters, 1):
        manifest.append(f'<item id="c{index}" href="{chapter.href}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="c{index}"/>')

    creator = f'<dc:creator>{escape(author)}</dc:creator>' if author else ''
    package = (
        XML + '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="book-id">{identifier}</dc:identifier><dc:title>{escape(title)}</dc:title>'
        f'<dc:language>{escape(language)}</dc:language>{creator}'
        f'<meta property="dcterms:modified">{modified}</meta></metadata>'
        f'<manifest>{"".join(manifest)}</manifest><spine>{"".join(spine)}</spine></package>'
    )
    container = (
        XML + '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="EPUB/package.opf" media-type="application/oebps-package+xml"/>'
        '</rootfiles></container>'
    )

    book.writestr('META-INF/container.xml', container)
    book.writestr('EPUB/package.opf', package)
    book.writestr('EPUB/book.css', CSS)
    pages = ''.join(f'<li><a href="{href}">{index + 1}</a></li>' for index, href in destinations.items())
    navigation = (f'<nav epub:type="toc" id="toc"><h1>Contents</h1>{nav_list(roots)}</nav>'
                  f'<nav epub:type="page-list" hidden="hidden"><h2>PDF pages</h2><ol>{pages}</ol></nav>')
    book.writestr('EPUB/contents.xhtml', xhtml('Contents', language, navigation))
    if cover:
        book.writestr('EPUB/cover.jpg', cover, compress_type=ZIP_STORED)
        image = (f'<div class="cover" epub:type="cover" id="pdf-page-1">'
                 f'<img src="cover.jpg" alt="{escape(title)}"/></div>')
        book.writestr('EPUB/cover.xhtml', xhtml('Cover', language, image + cover_links))
    for chapter in chapters:
        heading = '' if chapter.page in native_headings else f'<h1>{escape(chapter.name)}</h1>'
        book.writestr(f'EPUB/{chapter.href}', xhtml(chapter.name, language, heading + ''.join(chapter_pages[chapter.page])))


def convert_page(book, assets, page, args, tesseract, report):
    blocks, rotated = extract_blocks(page)
    pictures = [rect for image in page.get_image_info()
                if not (rect := pymupdf.Rect(image['bbox']) & page.rect).is_empty]
    lines = [line for _, group in blocks for line in group]
    words = sum(len(line.text.split()) for line in lines)
    keep_layout = getattr(args, 'preserve_layout', False)
    use_ocr = args.ocr == 'always' or (
        args.ocr == 'auto' and not keep_layout and tesseract and pictures and words <= 3
    )
    scanned = []
    if use_ocr or args.proof_report:
        try:
            scanned = scan_lines(page, tesseract, args.ocr_language)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            if args.ocr == 'always' or args.proof_report:
                raise
        if args.proof_report:
            report.extend(proofreading_differences(page.number + 1, embedded_lines(page), scanned))

    snapshot = keep_layout or complex_page(page, blocks, pictures, rotated) or (pictures and words <= 3)
    if snapshot:
        body = page_figure(book, assets, page, 0)
        transcript = paragraphs(scanned) if use_ocr and scanned else [
            text for _, group in blocks for text in paragraphs(group)
        ]
        if transcript:
            body += (f'<details><summary>Text from PDF page {page.number + 1}</summary>'
                     + ''.join(f'<p>{text}</p>' for text in transcript) + '</details>')
        cover = words <= 3 and any(
            picture.get_area() >= page.rect.get_area() * .55 for picture in pictures
        )
        return body, 'preserved', lines, cover

    if args.ocr == 'always' and scanned:
        if not pictures:
            body = ''.join(f'<p>{text}</p>' for text in paragraphs(scanned))
        else:
            scanned_blocks = [(pymupdf.Rect(line.x, line.y - line.size, line.x, line.y), [line])
                              for line in scanned]
            body = reflow_page(book, assets, page, scanned_blocks, pictures)
    else:
        body = reflow_page(book, assets, page, blocks, pictures)
    return body, 'reflow' if body else 'blank', lines, False


def convert(args, *, progress=None, fallback_title=None, preserved_page=None):
    with pymupdf.open(args.input) as document, SpooledTemporaryFile(max_size=8 * 1024**2) as output:
        if not document.is_pdf or not len(document):
            raise ValueError('The input must be a nonempty PDF.')
        if document.needs_pass:
            raise ValueError('Open an unlocked copy of the PDF.')
        first_page = int(args.cover_first_page)
        if len(document) <= first_page:
            raise ValueError('The PDF needs at least one page after the cover.')

        metadata = document.metadata
        title = normalized_space(
            args.title or metadata.get('title') or fallback_title or args.input.stem
        ) or 'Untitled'
        author = normalized_space(args.author if args.author is not None else metadata.get('author') or '')
        roots, chapters = contents(document, first_page, title)
        chapter_pages = {chapter.page: [] for chapter in chapters}
        chapter_by_page = {chapter.page: chapter for chapter in chapters}
        destinations = {0: 'cover.xhtml#pdf-page-1'} if first_page else {}
        for index in range(first_page, len(document)):
            if index in chapter_by_page:
                current = chapter_by_page[index]
            destinations[index] = f'{current.href}#pdf-page-{index + 1}'
        bundled = Path(__file__).with_name('tesseract') / 'tesseract.exe'
        tesseract = str(bundled) if bundled.is_file() else shutil.which('tesseract')
        if not tesseract and (args.ocr == 'always' or args.proof_report):
            raise ValueError('Install Tesseract to use OCR or generate a proofreading report.')

        report = []
        native_headings = set()
        assets = []
        cover_asset = None
        total = len(document) - first_page
        if progress:
            progress(0, total)
        cover = None
        cover_links = ''
        if args.cover_first_page:
            cover_page = document[0]
            scale = min(3, 2400 / max(cover_page.rect.width, cover_page.rect.height))
            cover = cover_page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes('jpeg')
            cover_links = page_links(cover_page, destinations)
        with ZipFile(output, 'w', compression=ZIP_DEFLATED) as book:
            book.writestr('mimetype', 'application/epub+zip', compress_type=ZIP_STORED)
            for index in range(first_page, len(document)):
                page = document[index]
                body, layout, lines, looks_like_cover = convert_page(book, assets, page, args, tesseract, report)
                if index in chapter_by_page:
                    current = chapter_by_page[index]
                    if lines and lines[0].text.casefold() == current.name.casefold():
                        native_headings.add(index)
                if layout == 'preserved' and preserved_page:
                    preserved_page(index + 1)
                if index == 0 and looks_like_cover:
                    cover_asset = assets[-1]
                links = page_links(page, destinations)
                chapter_pages[current.page].append(
                    f'<div id="pdf-page-{index + 1}" data-layout="{layout}">{body}{links}</div>'
                )
                if progress:
                    progress(index - first_page + 1, total)
            write_epub(book, title, author, args.language, roots, chapters, chapter_pages, cover,
                       assets, destinations, native_headings, cover_asset, cover_links)
        output.seek(0)
        return output.read(), report


def save_new(path, data):
    # A same-directory temporary file keeps unfinished output out of the way.
    with NamedTemporaryFile(dir=path.parent, prefix=f'.{path.name}.', delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            os.link(temp, path)
        finally:
            handle.close()
            temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Convert a PDF to a reflowable EPUB.')
    parser.add_argument('input', type=Path, help='Input PDF')
    parser.add_argument('-o', '--output', type=Path, help='Destination EPUB, defaults to the PDF basename')
    parser.add_argument('--title', help='Override the PDF title')
    parser.add_argument('--author', help='Override the PDF author')
    parser.add_argument('--language', default='en', help='EPUB language tag, defaults to en')
    parser.add_argument('--cover-first-page', action='store_true', help='Use PDF page 1 as an image cover')
    parser.add_argument('--preserve-layout', action='store_true', help='Keep every original PDF page as an image')
    parser.add_argument('--ocr', choices=('auto', 'always', 'never'), default='auto',
                        help='When to use Tesseract, defaults to auto')
    parser.add_argument('--ocr-language', default='eng', help='Tesseract language code, defaults to eng')
    parser.add_argument('--proof-report', type=Path, help='Write a JSON Lines report of OCR disagreements')
    args = parser.parse_args(argv)
    output = args.output or args.input.with_suffix('.epub')
    paths = [args.input.resolve(), output.resolve()]
    if args.proof_report:
        paths.append(args.proof_report.resolve())
    if len(set(paths)) != len(paths):
        parser.error('Input, EPUB, and report must be different files.')
    if not re.fullmatch(r'[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*', args.language):
        parser.error('--language must be a language tag such as en or pt-BR.')
    for destination in (output, args.proof_report):
        if destination and (destination.exists() or destination.is_symlink()):
            parser.error(f'Output already exists: {destination}')
    try:
        book, report = convert(args)
        save_new(output, book)
        if args.proof_report:
            data = ''.join(json.dumps(item, ensure_ascii=False) + '\n' for item in report)
            save_new(args.proof_report, data.encode('utf-8'))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(f'pdf-to-epub: {error}', file=sys.stderr)
        return 1
    print(output)
    if args.proof_report:
        print(f'{args.proof_report} ({len(report)} groups of differing lines)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
