; Offline per-user Windows x64 installer. Compile through build_windows_installer.ps1.
Unicode True
; The requested literal Setup.exe name triggers NSIS's compatibility-shim-name
; warning. Acknowledge that filename diagnostic only; /WX still covers all others.
!pragma warning disable 9000
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"

!ifndef PAYLOAD
  !error "PAYLOAD is required"
!endif
!ifndef OUTPUT_FILE
  !error "OUTPUT_FILE is required"
!endif
!ifndef VERSION
  !define VERSION "0.1.0"
!endif
!define APP_ID "JASCDataProcessor"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}"

Name "JASC Data Processor ${VERSION} (x64)"
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\JASC"
RequestExecutionLevel user
ManifestSupportedOS all
ManifestDPIAware true
SetCompressor /SOLID lzma
SetCompressorDictSize 32
CRCCheck force
ShowInstDetails show
ShowUninstDetails show
Icon "${BUILD_DIR}\JASC.ico"
UninstallIcon "${BUILD_DIR}\JASC.ico"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "JASC Data Processor"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "Offline per-user Windows x64 installer"
VIAddVersionKey "LegalCopyright" "JASC contributors"

!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "Install JASC for your Windows account.$\r$\n$\r$\nPython, scientific libraries, the PDF manual and examples are included. Installation works offline and does not require administrator rights.$\r$\n$\r$\nSave personal projects outside the application installation directory."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH
!insertmacro MUI_LANGUAGE "English"

Var RemovalErrors
Var ExtractOnly

Function .onInit
  SetShellVarContext current
  SetRegView 64
  StrCpy $ExtractOnly 0
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/EXTRACTONLY" $1
  ${IfNot} ${Errors}
    StrCpy $ExtractOnly 1
  ${EndIf}
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "JASC requires 64-bit Windows."
    SetErrorLevel 1633
    Quit
  ${EndIf}
  ${If} $ExtractOnly == 1
    Return
  ${EndIf}
  ReadRegStr $0 HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ${If} $0 != ""
    IfSilent +2
    MessageBox MB_ICONINFORMATION "JASC is already installed at $0. Uninstall that copy from Windows Installed apps before installing this version."
    SetErrorLevel 1638
    Quit
  ${EndIf}
FunctionEnd

Function .onVerifyInstDir
  IfFileExists "$INSTDIR\*.*" 0 valid_directory
  Abort
valid_directory:
FunctionEnd

Section "JASC" MainSection
  IfFileExists "$INSTDIR\*.*" 0 directory_is_empty
    IfSilent +2
    MessageBox MB_ICONSTOP "Choose a new or empty installation directory."
    SetErrorLevel 87
    Quit
directory_is_empty:
  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD}\*.*"
  ${If} $ExtractOnly == 1
    Goto extraction_finished
  ${EndIf}
  WriteINIStr "$INSTDIR\install.ini" "JASC" "AppId" "${APP_ID}"
  WriteINIStr "$INSTDIR\install.ini" "JASC" "Version" "${VERSION}"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\JASC Data Processor"
  SetOutPath "$INSTDIR"
  CreateShortcut "$SMPROGRAMS\JASC Data Processor\JASC.lnk" "$INSTDIR\JASC.exe" "" "$INSTDIR\JASC.exe"
  CreateShortcut "$SMPROGRAMS\JASC Data Processor\User Manual.lnk" "$INSTDIR\JASC_Manual.pdf"
  CreateShortcut "$SMPROGRAMS\JASC Data Processor\Examples.lnk" "$INSTDIR\Test_Data"
  CreateShortcut "$SMPROGRAMS\JASC Data Processor\Uninstall JASC.lnk" "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "JASC Data Processor (x64)"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "JASC Project"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\JASC.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '$\"$INSTDIR\Uninstall.exe$\" /S'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "URLInfoAbout" "https://github.com/KZD72/JASC_dataProcessor"
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
extraction_finished:
SectionEnd

Function un.onInit
  SetShellVarContext current
  SetRegView 64
  ReadINIStr $0 "$INSTDIR\install.ini" "JASC" "AppId"
  ReadRegStr $1 HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ${If} $0 != "${APP_ID}"
  ${OrIf} $1 != "$INSTDIR"
    IfSilent +2
    MessageBox MB_ICONSTOP "The JASC installation identity does not match this folder."
    SetErrorLevel 87
    Quit
  ${EndIf}
FunctionEnd

Section "Uninstall"
  ClearErrors
  Delete "$INSTDIR\JASC.exe"
  ${If} ${Errors}
    IfSilent +2
    MessageBox MB_ICONSTOP "Close JASC and its workers before uninstalling."
    SetErrorLevel 5
    Quit
  ${EndIf}
  StrCpy $RemovalErrors 0
  !include "${BUILD_DIR}\uninstall_files.nsh"
  ${If} $RemovalErrors != 0
    IfSilent +2
    MessageBox MB_ICONSTOP "Some application files are in use. Close JASC and retry uninstalling."
    SetErrorLevel 5
    Quit
  ${EndIf}
  Delete "$SMPROGRAMS\JASC Data Processor\JASC.lnk"
  Delete "$SMPROGRAMS\JASC Data Processor\User Manual.lnk"
  Delete "$SMPROGRAMS\JASC Data Processor\Examples.lnk"
  Delete "$SMPROGRAMS\JASC Data Processor\Uninstall JASC.lnk"
  RMDir "$SMPROGRAMS\JASC Data Processor"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  Delete "$INSTDIR\install.ini"
  Delete "$INSTDIR\Uninstall.exe"
  ; Empty-directory removal preserves any user-created projects/files.
  RMDir "$INSTDIR"
SectionEnd
