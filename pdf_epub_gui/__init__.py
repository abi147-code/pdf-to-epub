# SPDX-License-Identifier: AGPL-3.0-only

import argparse
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
from shutil import disk_usage
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from types import SimpleNamespace
from urllib.parse import quote, unquote, urlsplit
import webbrowser

from pdf_to_epub import convert, normalized_space

WEB = Path(__file__).with_name('web')
MAX_UPLOAD_MB = 500
MAX_UPLOAD = MAX_UPLOAD_MB * 1024 * 1024
ASSETS = {
    '/style.css': 'text/css; charset=utf-8',
    '/app.js': 'text/javascript; charset=utf-8',
    '/mossy-roots.svg': 'image/svg+xml',
    '/reading-book.webp': 'image/webp',
    '/fonts/instrument-serif.woff2': 'font/woff2',
    '/fonts/dm-sans.woff2': 'font/woff2',
}


@dataclass
class Conversion:
    id: str
    stem: str
    state: str = 'running'
    completed: int = 0
    total: int = 0
    error: str = ''
    epub: bytes | None = None
    report: bytes | None = None
    differences: int = 0
    preserved_pages: int = 0


class ConverterServer(ThreadingHTTPServer):
    def __init__(self, port, preview_host=None, *, desktop=False):
        self.key = secrets.token_urlsafe(32)
        self.lock = Lock()
        self.current = None
        self.preview_host = preview_host
        self.desktop = desktop
        bind_address = '0.0.0.0' if preview_host else '127.0.0.1'
        super().__init__((bind_address, port), ConverterHandler)
        port = self.server_port
        self.hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        if preview_host:
            self.hosts.add(preview_host)

    def convert_file(self, job, upload, options):
        def progress(completed, total):
            with self.lock:
                job.completed = completed
                job.total = total

        def preserved_page(_page_number):
            with self.lock:
                job.preserved_pages += 1

        try:
            options.input = Path(upload.name) / 'source.pdf'
            epub, report = convert(options, progress=progress, fallback_title=job.stem,
                                   preserved_page=preserved_page)
            report_bytes = None
            if options.proof_report:
                report_bytes = ''.join(
                    json.dumps(entry, ensure_ascii=False) + '\n' for entry in report
                ).encode('utf-8')
            with self.lock:
                job.epub = epub
                job.report = report_bytes
                job.differences = len(report)
                job.state = 'ready'
        except Exception as error:
            with self.lock:
                job.error = str(error) or 'This PDF could not be converted.'
                job.state = 'failed'
        finally:
            upload.cleanup()


class ConverterHandler(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        return

    def send_data(self, status, content_type, data, *, filename=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; base-uri 'none'; frame-ancestors 'self'; object-src 'none'")
        if filename:
            suffix = Path(filename).suffix
            name = quote(filename, safe='')
            self.send_header('Content-Disposition',
                             f"attachment; filename=\"converted{suffix}\"; filename*=UTF-8''{name}")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, payload):
        self.send_data(status, 'application/json; charset=utf-8', json.dumps(payload).encode('utf-8'))

    def check_host(self):
        if self.headers.get('Host', '').lower() in self.server.hosts:
            return True
        self.send_json(HTTPStatus.FORBIDDEN, {'error': 'Open the app using its local address.'})
        return False

    def check_key(self):
        key = self.headers.get('X-Pdf-Epub-Key', '')
        if key.isascii() and secrets.compare_digest(key, self.server.key):
            return True
        self.send_json(HTTPStatus.FORBIDDEN, {'error': 'Reload the app and try again.'})
        return False

    def do_GET(self):
        if not self.check_host():
            return
        path = urlsplit(self.path).path
        if path == '/':
            location = 'in this cloud workspace' if self.server.preview_host else 'on this device'
            page = (WEB / 'index.html').read_text(encoding='utf-8')
            page = page.replace('{{key}}', self.server.key).replace('{{location}}', location)
            page = page.replace('{{max_upload_mb}}', str(MAX_UPLOAD_MB))
            ocr_help = ('The Windows installer includes OCR for English, French, German, Italian, '
                        'Portuguese, and Spanish.' if self.server.desktop else
                        'Install the OCR language pack for your book.')
            page = page.replace('{{ocr_help}}', ocr_help)
            page = page.replace('{{hide_terminal}}', ' hidden' if self.server.desktop else '')
            self.send_data(HTTPStatus.OK, 'text/html; charset=utf-8', page.encode('utf-8'))
            return
        if path in ASSETS:
            data = (WEB / path.lstrip('/')).read_bytes()
            self.send_data(HTTPStatus.OK, ASSETS[path], data)
            return
        match = re.fullmatch(r'/jobs/([0-9a-f]{32})(?:/(book|report))?', path)
        if not match:
            self.send_json(HTTPStatus.NOT_FOUND, {'error': 'Page not found.'})
            return
        job_id, download = match.groups()
        if not download and not self.check_key():
            return
        with self.server.lock:
            job = self.server.current
            if job and job.id == job_id:
                snapshot = Conversion(**vars(job))
            else:
                snapshot = None
        if snapshot is None:
            self.send_json(HTTPStatus.NOT_FOUND, {'error': 'This conversion is no longer available.'})
        elif not download:
            self.send_json(HTTPStatus.OK, {
                'state': snapshot.state, 'completed': snapshot.completed, 'total': snapshot.total,
                'error': snapshot.error, 'report': snapshot.report is not None,
                'differences': snapshot.differences,
                'preservedPages': snapshot.preserved_pages,
            })
        elif download == 'book' and snapshot.epub is not None:
            self.send_data(HTTPStatus.OK, 'application/epub+zip', snapshot.epub,
                           filename=snapshot.stem + '.epub')
        elif download == 'report' and snapshot.report is not None:
            self.send_data(HTTPStatus.OK, 'application/x-ndjson; charset=utf-8', snapshot.report,
                           filename=snapshot.stem + '-review.jsonl')
        else:
            self.send_json(HTTPStatus.NOT_FOUND, {'error': 'The download is not ready.'})

    def do_POST(self):
        if not self.check_host() or not self.check_key():
            return
        if self.path != '/jobs':
            self.send_json(HTTPStatus.NOT_FOUND, {'error': 'Page not found.'})
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_UPLOAD:
                raise ValueError(f'Choose a PDF between 1 byte and {MAX_UPLOAD_MB} MB.')
            values = json.loads(unquote(self.headers.get('X-Pdf-Epub-Options', '')))
            options, stem = parse_options(values)
        except (ValueError, TypeError) as error:
            self.send_json(HTTPStatus.BAD_REQUEST, {'error': str(error)})
            return

        with self.server.lock:
            current = self.server.current
            if current and current.state == 'running':
                job = None
            else:
                job = Conversion(secrets.token_hex(16), stem)
                self.server.current = job
        if job is None:
            self.send_json(HTTPStatus.CONFLICT, {'error': 'Another conversion is running. Try again when it finishes.'})
            return

        upload = None
        try:
            self.connection.settimeout(45)
            upload = TemporaryDirectory(prefix='pdf-epub-')
            if disk_usage(upload.name).free < size:
                raise ValueError('Free up space on the temporary files drive, then try again.')
            with (Path(upload.name) / 'source.pdf').open('wb') as file:
                remaining = size
                while remaining:
                    chunk = self.rfile.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise ValueError('The upload ended early. Choose the PDF and try again.')
                    file.write(chunk)
                    remaining -= len(chunk)
        except (OSError, ValueError) as error:
            if upload:
                upload.cleanup()
            with self.server.lock:
                self.server.current = current
            message = str(error) if isinstance(error, ValueError) else 'The PDF could not be received. Please try again.'
            self.send_json(HTTPStatus.BAD_REQUEST, {'error': message})
            return

        Thread(target=self.server.convert_file, args=(job, upload, options), daemon=True).start()
        self.send_json(HTTPStatus.ACCEPTED, {'id': job.id})


def parse_options(values):
    if not isinstance(values, dict):
        raise ValueError('Invalid conversion options.')
    name = str(values.get('name', '')).replace('\\', '/').rsplit('/', 1)[-1]
    if not name.lower().endswith('.pdf') or len(name) > 250:
        raise ValueError('Choose a PDF with a filename ending in .pdf.')
    language = str(values.get('language', 'en')).strip() or 'en'
    ocr_language = str(values.get('ocrLanguage', 'eng')).strip() or 'eng'
    ocr = values.get('ocr', 'auto')
    if not re.fullmatch(r'[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*', language):
        raise ValueError('Enter an ebook language tag such as en or pt-BR.')
    if not re.fullmatch(r'[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*', ocr_language) or len(ocr_language) > 60:
        raise ValueError('Enter a Tesseract language code such as eng or fra.')
    if ocr not in ('auto', 'always', 'never'):
        raise ValueError('Choose an OCR mode.')
    options = SimpleNamespace(
        title=normalized_space(str(values.get('title', '')))[:250] or None,
        author=normalized_space(str(values.get('author', '')))[:250] or None,
        language=language, ocr_language=ocr_language, ocr=ocr,
        cover_first_page=values.get('cover') is True,
        preserve_layout=values.get('preserveLayout') is True,
        proof_report=values.get('proof') is True,
    )
    return options, normalized_space(name[:-4]) or 'Book'


def main(argv=None):
    parser = argparse.ArgumentParser(description='Open the PDF - Epub app.')
    parser.add_argument('--port', type=int, default=0, help='Local port. The app selects a free port by default.')
    parser.add_argument('--no-browser', action='store_true', help='Print the local address without opening the browser.')
    parser.add_argument('--preview-host', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    preview_host = args.preview_host.lower() if args.preview_host else None
    if preview_host and not re.fullmatch(r'[a-z0-9.-]+', preview_host):
        parser.error('Invalid preview host.')
    try:
        with ConverterServer(args.port, preview_host) as server:
            url = f'http://127.0.0.1:{server.server_port}/'
            print(f'PDF - Epub is ready at {url}', flush=True)
            print('Press Ctrl+C to close the app.', flush=True)
            if not args.no_browser and not preview_host:
                webbrowser.open(url)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except OSError as error:
        parser.exit(1, f'PDF - Epub could not start. {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
