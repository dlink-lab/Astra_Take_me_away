Unicode true
RequestExecutionLevel user
Name "Astra Dot 对话指纹"
OutFile "${PRODUCT}\AstraDot-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\AstraDot"
!define REG "Software\Microsoft\Windows\CurrentVersion\Uninstall\AstraDot"
InstallDirRegKey HKCU "${REG}" "InstallLocation"
!include "MUI2.nsh"
!include "LogicLib.nsh"
!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_FINISHPAGE_RUN "$INSTDIR\AstraDot.exe"
!define MUI_FINISHPAGE_RUN_TEXT "打开 Dot 对话指纹"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
Function .onInit
  SetShellVarContext current
FunctionEnd
Section
  ReadRegStr $0 HKCU "${REG}" "InstallLocation"
  ${If} $0 != ""
  ${AndIf} $0 != $INSTDIR
    MessageBox MB_ICONSTOP "请先卸载旧版 Dot 面板再更改目录，Astra 主程序不受影响。" /SD IDOK
    SetErrorLevel 3
    Abort
  ${EndIf}
  ${If} $0 == ""
    IfFileExists "$INSTDIR\*.*" 0 +4
      MessageBox MB_ICONSTOP "请选择空目录，不能与 Astra 安装目录共用。" /SD IDOK
      SetErrorLevel 4
      Abort
  ${EndIf}
  SetOutPath "$INSTDIR"
  SetOverwrite on
  File "${PRODUCT}\AstraDot.exe"
  WriteUninstaller "$INSTDIR\UninstallDot.exe"
  WriteRegStr HKCU "${REG}" "DisplayName" "Astra Dot 对话指纹（本地预览）"
  WriteRegStr HKCU "${REG}" "DisplayIcon" "$INSTDIR\AstraDot.exe"
  WriteRegStr HKCU "${REG}" "DisplayVersion" "0.1.1"
  WriteRegStr HKCU "${REG}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${REG}" "UninstallString" '"$INSTDIR\UninstallDot.exe"'
  CreateShortcut "$SMPROGRAMS\Astra Dot 对话指纹.lnk" "$INSTDIR\AstraDot.exe"
SectionEnd
Section "Uninstall"
  SetShellVarContext current
  ReadRegStr $0 HKCU "${REG}" "InstallLocation"
  ${If} $0 != $INSTDIR
    SetErrorLevel 5
    Abort
  ${EndIf}
  ClearErrors
  Delete "$INSTDIR\AstraDot.exe"
  IfErrors 0 +4
    MessageBox MB_ICONSTOP "请先关闭 Dot 指纹面板。" /SD IDOK
    SetErrorLevel 6
    Abort
  Delete "$SMPROGRAMS\Astra Dot 对话指纹.lnk"
  DeleteRegKey HKCU "${REG}"
  Delete "$INSTDIR\UninstallDot.exe"
  RMDir "$INSTDIR"
SectionEnd
