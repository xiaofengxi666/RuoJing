; tauri NSIS 安装钩子（本文件需保存为带 BOM 的 UTF-8）。

Var RjFilesDir
!define RJ_DIRECTORY_ERROR "无法写入所选目录：$INSTDIR$\r$\n请选择有写入权限的文件夹。安装到 Program Files 等受保护目录时，请右键安装包并选择“以管理员身份运行”。"

; Extended paths are for Win32 file I/O. Shell links and uninstall registration use $INSTDIR.
!macro RjSetFilesDir
  StrCpy $RjFilesDir "$INSTDIR" 4
  ${If} $RjFilesDir != "\\?\"
    StrCpy $RjFilesDir "$INSTDIR" 2
    ${If} $RjFilesDir == "\\"
      StrCpy $RjFilesDir "$INSTDIR" "" 2
      StrCpy $RjFilesDir "\\?\UNC\$RjFilesDir"
    ${Else}
      StrCpy $RjFilesDir "\\?\$INSTDIR"
    ${EndIf}
  ${Else}
    StrCpy $RjFilesDir "$INSTDIR"
  ${EndIf}
!macroend

Function RjCheckDirectory
  !insertmacro RjSetFilesDir
  ClearErrors
  CreateDirectory "$RjFilesDir"
  ${Unless} ${Errors}
    Push $0
    System::Call 'kernel32::GetCurrentProcessId() i.r0'
    ; CREATE_NEW and DELETE_ON_CLOSE leave existing files untouched.
    System::Call 'kernel32::CreateFileW(w "$RjFilesDir\.ruojing-install-$0.tmp", i 0x40010000, i 7, p 0, i 1, i 0x04000100, p 0) p.r0'
    ${If} $0 P<> -1
      System::Call 'kernel32::CloseHandle(p r0)'
      Pop $0
      ClearErrors
      Return
    ${EndIf}
    Pop $0
  ${EndUnless}
  SetErrors
FunctionEnd

Function RjLeaveDirectory
  Call RjCheckDirectory
  ${If} ${Errors}
    MessageBox MB_ICONEXCLAMATION|MB_OK "${RJ_DIRECTORY_ERROR}"
    Abort
  ${EndIf}
FunctionEnd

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
