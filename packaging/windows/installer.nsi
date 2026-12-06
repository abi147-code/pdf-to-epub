; SPDX-License-Identifier: AGPL-3.0-only
Unicode true
!include "MUI2.nsh"
!include "x64.nsh"

!define APP_NAME "PDF - Epub"
!ifndef UNINSTALL_KEY
  !define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\TheMossyRoots.PdfToEpub"
!endif
!ifndef START_MENU_FOLDER
  !define START_MENU_FOLDER "The Mossy Roots"
!endif

Var RemovalFailed

!macro CheckOwnedDirectory PATH
  System::Call 'kernel32::GetFileAttributesW(w "${PATH}") i .r0'
  ${If} $0 != -1
    IntOp $0 $0 & 0x400 ; FILE_ATTRIBUTE_REPARSE_POINT
    ${If} $0 != 0
      SetErrorLevel 1
      MessageBox MB_OK|MB_ICONSTOP "Setup found a redirected app folder. Restore the original folder before uninstalling." /SD IDOK
      Abort
    ${EndIf}
  ${EndIf}
!macroend

!macro RemoveOwnedFile PATH
  ${If} ${FileExists} "${PATH}"
    ClearErrors
    Delete "${PATH}"
    ${If} ${Errors}
      StrCpy $RemovalFailed 1
    ${EndIf}
  ${EndIf}
!macroend

!include "${UNINSTALL_MANIFEST}"

Name "${APP_NAME}"
OutFile "${OUTPUT_DIR}\PDF-to-EPUB-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\The Mossy Roots\PDF to EPUB"
RequestExecutionLevel user
SetCompressor zlib
VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "FileDescription" "PDF to EPUB Windows Setup"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "CompanyName" "The Mossy Roots"
VIAddVersionKey "LegalCopyright" "The Mossy Roots"

!define MUI_FINISHPAGE_RUN "$INSTDIR\PDF-to-EPUB.exe"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "Uninstall PDF - Epub and remove its Start menu shortcuts. Your saved PDFs and EPUBs stay where they are."
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "PDF - Epub requires 64-bit Windows."
    SetErrorLevel 1
    Abort
  ${EndIf}
FunctionEnd

Function un.onInit
  ReadRegStr $0 HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ${If} $0 == ""
  ${OrIf} $0 != $INSTDIR
    SetErrorLevel 1
    MessageBox MB_OK|MB_ICONSTOP "Open the registered uninstaller from the Start menu or Windows Settings." /SD IDOK
    Abort
  ${EndIf}

  !insertmacro CheckOwnedDirectory "$INSTDIR"
  !insertmacro CheckAppDirectories
FunctionEnd

Section "Install"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "${APP_DIR}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateDirectory "$SMPROGRAMS\${START_MENU_FOLDER}"
  CreateShortcut "$SMPROGRAMS\${START_MENU_FOLDER}\PDF to EPUB.lnk" "$INSTDIR\PDF-to-EPUB.exe"
  CreateShortcut "$SMPROGRAMS\${START_MENU_FOLDER}\Uninstall PDF to EPUB.lnk" "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "The Mossy Roots"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\PDF-to-EPUB.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  StrCpy $RemovalFailed 0
  !insertmacro RemoveOwnedFile "$INSTDIR\PDF-to-EPUB.exe"
  ${If} $RemovalFailed == 0
    !insertmacro RemoveAppFiles
  ${EndIf}
  ${If} $RemovalFailed != 0
    SetErrorLevel 1
    MessageBox MB_OK|MB_ICONSTOP "Close PDF - Epub and any open app files, then run the uninstaller again." /SD IDOK
    Abort
  ${EndIf}

  Delete "$INSTDIR\Uninstall.exe"
  !insertmacro RemoveAppDirectories
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\${START_MENU_FOLDER}\PDF to EPUB.lnk"
  Delete "$SMPROGRAMS\${START_MENU_FOLDER}\Uninstall PDF to EPUB.lnk"
  RMDir "$SMPROGRAMS\${START_MENU_FOLDER}"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
SectionEnd
