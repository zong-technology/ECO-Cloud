Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
Name "${PRODUCT} P1-A"
OutFile "${OUTPUT}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\${PRODUCT}-P1A"
SetCompressor /SOLID lzma
SetCompressorDictSize 32
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${PRODUCT}-P1A"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "此候选版本需要 Windows x64。"
    Abort
  ${EndIf}
  SetRegView 64
  ReadRegDWORD $0 HKLM "SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full" "Release"
!ifdef DESK
  IntCmp $0 528040 ok missing ok
  missing:
    MessageBox MB_OK|MB_ICONSTOP "请先安装 .NET Framework 4.8。"
    Abort
  ok:
!endif
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\${PRODUCT}-P1A"
  IfFileExists "$INSTDIR\*.*" 0 empty
    MessageBox MB_OK|MB_ICONSTOP "候选目录已存在。请先退出程序，卸载上一候选版或备份后移走旧目录。不会覆盖已有内容。"
    Abort
  empty:
FunctionEnd

Section
  SetShellVarContext current
  SetRegView 64
  SetOutPath "$INSTDIR"
  SetOverwrite off
  File /r "${PAYLOAD}/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\${PRODUCT} P1-A"
!ifdef DESK
  CreateShortcut "$SMPROGRAMS\DeskBox P1-A\DeskBox 工程工作台.lnk" "$INSTDIR\DeskBox.exe"
!else
  CreateShortcut "$SMPROGRAMS\ECO P1-A\ECO 云端.lnk" "$INSTDIR\runtime\pythonw.exe" '-I -B "$INSTDIR\entry.py" --cloud'
  CreateShortcut "$SMPROGRAMS\ECO P1-A\ECO 本机.lnk" "$INSTDIR\runtime\python.exe" '-I -B "$INSTDIR\entry.py"'
!endif
  WriteRegStr HKCU "${KEY}" "DisplayName" "${PRODUCT} P1-A"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "1.0.0-P1A"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  SetRegView 64
  StrCmp $INSTDIR "$LOCALAPPDATA\Programs\${PRODUCT}-P1A" +2
  Abort
!ifdef DESK
  ; Avoid orphaning a credential or silently re-enabling an old schedule on reinstall.
  FindFirst $0 $1 "$LOCALAPPDATA\DeskBox-P1A\Vault\*"
  scan:
    StrCmp $1 "" scanned
    IfFileExists "$LOCALAPPDATA\DeskBox-P1A\Vault\$1\worker.dpapi" armed 0
    FindNext $0 $1
    Goto scan
  armed:
    FindClose $0
    MessageBox MB_ICONSTOP "此账户仍有后台授权。请先在资料备份与恢复中心停止任务并停用撤权。离线移除方法见无人值守指南。"
    Abort
  scanned:
    FindClose $0
!endif
  !include "${REMOVE}"
!ifdef DESK
  Delete "$SMPROGRAMS\DeskBox P1-A\DeskBox 工程工作台.lnk"
!else
  Delete "$SMPROGRAMS\ECO P1-A\ECO 云端.lnk"
  Delete "$SMPROGRAMS\ECO P1-A\ECO 本机.lnk"
!endif
  RMDir "$SMPROGRAMS\${PRODUCT} P1-A"
  DeleteRegKey HKCU "${KEY}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
