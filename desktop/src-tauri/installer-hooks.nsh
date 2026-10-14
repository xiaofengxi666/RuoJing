; tauri NSIS 安装钩子（本文件需保存为带 BOM 的 UTF-8）。

!macro NSIS_HOOK_PREINSTALL
  ; 旧版若境由 Electron（electron-builder，当前用户）安装在另一个目录：先静默卸载它的程序文件，
  ; 避免两套快捷方式并存。用户数据在 %APPDATA%\若境，旧卸载程序默认不删，新版继续使用。
  StrCpy $R9 "$LOCALAPPDATA\Programs\若境"
  ${If} ${FileExists} "$R9\Uninstall 若境.exe"
    DetailPrint "正在移除旧版若境…"
    ExecWait '"$R9\Uninstall 若境.exe" /S _?=$R9'
    Delete "$R9\Uninstall 若境.exe"
    RMDir "$R9"
  ${EndIf}
!macroend
