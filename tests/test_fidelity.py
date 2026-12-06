from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pymupdf

from pdf_to_epub import Line, convert


def illustration():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=240, height=140)
        page.draw_rect((0, 0, 240, 140), fill=(.1, .4, .6), color=None)
        page.insert_text((20, 85), 'Illustration', color=(1, 1, 1), fontsize=18)
        return page.get_pixmap().tobytes('png')


class FidelityTests(unittest.TestCase):
    def convert_pdf(self, pdf, **overrides):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'fixture.pdf'
            pdf.save(path)
            args = SimpleNamespace(input=path, title='Fixture', author=None, language='en',
                                   cover_first_page=False, preserve_layout=False, ocr='never',
                                   ocr_language='eng', proof_report=False)
            vars(args).update(overrides)
            result, _ = convert(args)
        return ZipFile(BytesIO(result))

    def test_text_styles_illustration_caption_and_source_links(self):
        with pymupdf.open() as pdf:
            pdf.new_page(width=420, height=520)
            pdf.new_page(width=420, height=520)
            pdf[0].draw_rect((25, 25, 390, 500), color=None, fill=(1, 1, 1))
            pdf[0].insert_text((45, 50), 'Bold label', fontname='hebo')
            pdf[0].insert_text((45, 75), 'Italic label', fontname='heit')
            pdf[0].insert_image((45, 110, 285, 250), stream=illustration())
            pdf[0].insert_text((45, 272), 'An illustration caption.')
            pdf[0].insert_link({'kind': pymupdf.LINK_GOTO, 'from': pymupdf.Rect(45, 258, 145, 275),
                                'page': 1, 'to': pymupdf.Point(45, 42)})
            pdf[1].insert_text((45, 50), 'Target text.')
            pdf.set_toc([[1, 'Chapter', 1], [1, 'Notes', 2]])
            with self.convert_pdf(pdf) as book:
                self.assertIsNone(book.testzip())
                chapter = ET.fromstring(book.read('EPUB/chapter-1.xhtml'))
                page = chapter.find('.//*[@id="pdf-page-1"]')
                self.assertEqual(page.get('data-layout'), 'reflow')
                self.assertEqual(page.find('.//{*}strong').text, 'Bold label')
                self.assertEqual(page.find('.//{*}em').text, 'Italic label')
                elements = list(page)
                figure = page.find('{*}figure')
                self.assertEqual(elements[elements.index(figure) + 1].text, 'An illustration caption.')
                image = figure.find('{*}img').get('src')
                self.assertTrue(book.read('EPUB/' + image).startswith(b'\xff\xd8'))
                self.assertEqual(page.find('.//{*}a').get('href'), 'chapter-2.xhtml#pdf-page-2')
                self.assertIsNotNone(ET.fromstring(book.read('EPUB/chapter-2.xhtml')).find('.//*[@id="pdf-page-2"]'))

    def test_columns_vector_graphics_and_blank_pages_are_accounted_for(self):
        with pymupdf.open() as pdf:
            columns = pdf.new_page(width=420, height=520)
            columns.insert_text((34, 60), 'First column and its order\nremain together.')
            columns.insert_text((235, 60), 'Second column and its order\nremain together.')
            diagram = pdf.new_page(width=420, height=520)
            diagram.draw_circle((110, 110), 35, fill=(0, 0.4, 1))
            pdf.new_page()
            with self.convert_pdf(pdf) as book:
                chapter = ET.fromstring(book.read('EPUB/chapter-1.xhtml'))
                for number in (1, 2):
                    page = chapter.find(f'.//*[@id="pdf-page-{number}"]')
                    self.assertEqual(page.get('data-layout'), 'preserved')
                    self.assertIsNotNone(page.find('.//{*}img'))
                self.assertEqual(chapter.find('.//*[@id="pdf-page-3"]').get('data-layout'), 'blank')
                contents = ET.fromstring(book.read('EPUB/contents.xhtml'))
                anchors = [link.get('href') for link in contents.iterfind('.//{*}a')]
                self.assertIn('chapter-1.xhtml#pdf-page-3', anchors)

    def test_watermarked_scan_keeps_page_and_ocr_transcript(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=240, height=160)
            page.insert_image((0, 0, 240, 140), stream=illustration())
            page.insert_text((94, 153), 'archive.example', fontsize=7)
            with patch('pdf_to_epub.shutil.which', return_value='tesseract'), patch(
                    'pdf_to_epub.scan_lines', return_value=[Line('Text recovered from the scan.', 0, 12, 12)]
            ) as ocr:
                with self.convert_pdf(pdf, ocr='auto') as book:
                    ocr.assert_called_once()
                    chapter = ET.fromstring(book.read('EPUB/chapter-1.xhtml'))
                    self.assertIsNotNone(chapter.find('.//{*}img'))
                    self.assertIn('Text recovered from the scan.', ''.join(chapter.itertext()))

    def test_image_only_pdf_converts_without_ocr(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=240, height=140)
            page.insert_image(page.rect, stream=illustration())
            with patch('pdf_to_epub.shutil.which', return_value=None):
                with self.convert_pdf(pdf, ocr='auto') as book:
                    package = ET.fromstring(book.read('EPUB/package.opf'))
                    self.assertIsNotNone(package.find('.//*[@properties="cover-image"]'))
                    self.assertIn('EPUB/images/page-1-0.jpg', book.namelist())

    def test_explicit_layout_mode_keeps_text_accessible(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((45, 50), 'A text-only sheet.')
            with self.convert_pdf(pdf, preserve_layout=True) as book:
                chapter = ET.fromstring(book.read('EPUB/chapter-1.xhtml'))
                self.assertIsNotNone(chapter.find('.//{*}img'))
                self.assertIn('A text-only sheet.', ''.join(chapter.find('.//{*}details').itertext()))


if __name__ == '__main__':
    unittest.main()
