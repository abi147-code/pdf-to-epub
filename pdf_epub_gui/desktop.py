# SPDX-License-Identifier: AGPL-3.0-only

from pathlib import Path
import sys
from threading import Thread

from PySide6.QtCore import QStandardPaths, QUrl
from PySide6.QtGui import QIcon
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from pdf_epub_gui import ConverterServer, WEB


def save_download(window, download):
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    suggested_path = Path(folder) / download.suggestedFileName()
    filename, _ = QFileDialog.getSaveFileName(window, 'Save file', str(suggested_path))
    if not filename:
        download.cancel()
        return

    path = Path(filename)
    download.setDownloadDirectory(str(path.parent))
    download.setDownloadFileName(path.name)
    download.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName('PDF - Epub')
    app.setWindowIcon(QIcon(str(WEB / 'mossy-roots.svg')))
    try:
        server = ConverterServer(0, desktop=True)
    except OSError as error:
        QMessageBox.critical(None, 'PDF - Epub', f'The app could not start. {error}')
        return 1

    with server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.1}, daemon=True)
        worker.start()
        try:
            window = QWebEngineView()
            window.setWindowTitle('PDF - Epub')
            window.resize(1100, 800)
            window.page().profile().downloadRequested.connect(
                lambda download: save_download(window, download)
            )
            window.load(QUrl(f'http://127.0.0.1:{server.server_port}/'))
            window.show()
            return app.exec()
        finally:
            server.shutdown()
            worker.join()


if __name__ == '__main__':
    sys.exit(main())
