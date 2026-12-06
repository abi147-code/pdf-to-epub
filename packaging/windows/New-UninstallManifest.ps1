param(
    [Parameter(Mandatory)] [string] $AppDirectory,
    [Parameter(Mandatory)] [string] $OutputPath
)

$ErrorActionPreference = 'Stop'
$appRoot = (Resolve-Path -LiteralPath $AppDirectory).Path
$entries = Get-ChildItem -LiteralPath $appRoot -Recurse -Force
if ($entries | Where-Object { $_.Attributes -band [System.IO.FileAttributes]::ReparsePoint } | Select-Object -First 1) {
    throw 'The packaged app must contain regular files and directories.'
}
$directories = $entries | Where-Object PSIsContainer | Sort-Object { $_.FullName.Length }
$files = $entries | Where-Object { !$_.PSIsContainer -and $_.FullName -ne (Join-Path $appRoot 'PDF-to-EPUB.exe') }

$manifest = @(
    '!macro CheckAppDirectories'
    foreach ($directory in $directories) {
        $relative = $directory.FullName.Substring($appRoot.Length + 1).Replace('$', '$$')
        '  !insertmacro CheckOwnedDirectory "$INSTDIR\{0}"' -f $relative
    }
    '!macroend'
    '!macro RemoveAppFiles'
    foreach ($file in $files) {
        $relative = $file.FullName.Substring($appRoot.Length + 1).Replace('$', '$$')
        '  !insertmacro RemoveOwnedFile "$INSTDIR\{0}"' -f $relative
    }
    '!macroend'
    '!macro RemoveAppDirectories'
    foreach ($directory in ($directories | Sort-Object { $_.FullName.Length } -Descending)) {
        $relative = $directory.FullName.Substring($appRoot.Length + 1).Replace('$', '$$')
        '  RMDir "$INSTDIR\{0}"' -f $relative
    }
    '!macroend'
)
Set-Content -LiteralPath $OutputPath -Value $manifest -Encoding UTF8
