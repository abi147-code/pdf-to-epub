param(
    [Parameter(Mandatory)] [string] $TesseractDirectory,
    [Parameter(Mandatory)] [string] $MakeNsis,
    [string] $Python = 'python'
)

$ErrorActionPreference = 'Stop'
$tesseract = (Resolve-Path -LiteralPath $TesseractDirectory).Path
$compiler = (Resolve-Path -LiteralPath $MakeNsis).Path
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$work = Join-Path $root 'build\windows'
$release = Join-Path $root 'dist'
$bundle = Join-Path $work 'app\PDF-to-EPUB'

foreach ($file in @('tesseract.exe', 'doc\LICENSE', 'tessdata\LICENSE', 'tessdata\configs\tsv')) {
    if (!(Test-Path -LiteralPath (Join-Path $tesseract $file) -PathType Leaf)) {
        throw "The Tesseract bundle is missing $file."
    }
}
$models = & (Join-Path $tesseract 'tesseract.exe') --list-langs --tessdata-dir (Join-Path $tesseract 'tessdata')
if ($LASTEXITCODE) { throw 'The bundled Tesseract could not start.' }
foreach ($language in @('deu', 'eng', 'fra', 'ita', 'osd', 'por', 'spa')) {
    if ($models -notcontains $language) { throw "The Tesseract bundle is missing $language.traineddata." }
}

Push-Location -LiteralPath $root
try {
    $version = & $Python -c "import pathlib, tomllib; print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])"
    if ($LASTEXITCODE) { throw 'Could not read the app version. Use 64-bit Python 3.11 or later.' }
    & $Python -c "import struct; assert struct.calcsize('P') == 8"
    if ($LASTEXITCODE) { throw 'Build the Windows installer with 64-bit Python.' }

    & $Python -m PyInstaller --noconfirm --clean --onedir --windowed --noupx `
        --name 'PDF-to-EPUB' --paths $root --workpath (Join-Path $work 'freeze') `
        --distpath (Join-Path $work 'app') --specpath $work `
        --add-data "$(Join-Path $root 'pdf_epub_gui\web'):pdf_epub_gui/web" `
        --add-data "${tesseract}:tesseract" `
        --copy-metadata PyMuPDF --copy-metadata PySide6_Essentials --copy-metadata PySide6_WebEngine `
        'pdf_epub_gui/desktop.py'
    if ($LASTEXITCODE) { throw 'Could not package the desktop app.' }

    Copy-Item -LiteralPath 'LICENSE', 'README.md' -Destination $bundle
    $pythonLicense = & $Python -c "from pathlib import Path; import sys; print(Path(sys.base_prefix) / 'LICENSE.txt')"
    if ($LASTEXITCODE) { throw 'Could not locate the Python license.' }
    Copy-Item -LiteralPath $pythonLicense -Destination (Join-Path $bundle 'Python-LICENSE.txt')
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Third-party-notices.txt') -Destination $bundle
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Third-party-licenses') -Destination $bundle -Recurse -Force
    $uninstallManifest = Join-Path $work 'uninstall-manifest.nsh'
    & (Join-Path $PSScriptRoot 'New-UninstallManifest.ps1') -AppDirectory $bundle -OutputPath $uninstallManifest
    New-Item -ItemType Directory -Force -Path $release | Out-Null
    & $compiler '/WX' "/DAPP_VERSION=$version" "/DAPP_DIR=$bundle" "/DOUTPUT_DIR=$release" `
        "/DUNINSTALL_MANIFEST=$uninstallManifest" `
        (Join-Path $PSScriptRoot 'installer.nsi')
    if ($LASTEXITCODE) { throw 'Could not build the installer.' }

    Get-Item -LiteralPath (Join-Path $release 'PDF-to-EPUB-Setup.exe')
} finally {
    Pop-Location
}
