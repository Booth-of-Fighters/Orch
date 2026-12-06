; Orch 0.7 覆盖安装 0.6.x 的收尾脚本（electron-builder 的 NSIS include）。
; 1. 结束还在运行的旧 orch-desk.exe（先问用户）；
; 2. 静默跑掉旧 Inno Setup 卸载器，清掉它的卸载注册项；
; 3. 把原来指向 orch-desk.exe 的开机自启项改指向 Orch.exe；
; 4. 让桌面快捷方式变成安装时可选。

!include "LogicLib.nsh"
!include "MUI2.nsh"
!include "nsDialogs.nsh"

!ifndef BUILD_UNINSTALLER
Var OldOrchAutostart
Var DesktopShortcutCheckbox
Var DesktopShortcutWanted
!endif

!macro customInit
  StrCpy $OldOrchAutostart ""
  StrCpy $DesktopShortcutWanted 0
  ReadRegStr $OldOrchAutostart HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Orch"

  ; 0.6.x 的外壳进程。tasklist 的 CSV 输出第一列就是进程名；
  ; 没有匹配项时输出的是 "INFO: ..."，不会以引号开头。
  nsExec::ExecToStack '"$SYSDIR\tasklist.exe" /FI "IMAGENAME eq orch-desk.exe" /NH /FO CSV'
  Pop $R0
  Pop $R1
  StrCpy $R2 $R1 15
  ${If} $R2 == '"orch-desk.exe"'
    ${IfNot} ${Silent}
      MessageBox MB_YESNO|MB_ICONQUESTION "检测到旧版 Orch（0.6.x）正在运行。$\r$\n覆盖安装前要先结束它，未保存的窗口状态会丢失。继续吗？" IDYES +2
      Abort
    ${EndIf}
    nsExec::ExecToStack '"$SYSDIR\taskkill.exe" /F /T /IM orch-desk.exe'
    Pop $R0
    Pop $R1
  ${EndIf}

  ; 旧 Inno Setup 安装包留下的卸载器。静默卸载会清掉旧程序和 PATH 项，
  ; 但它也会删掉开机自启项，所以上面先记下了 $OldOrchAutostart。
  ${If} ${FileExists} "$LOCALAPPDATA\Programs\Orch\unins000.exe"
    nsExec::ExecToStack '"$LOCALAPPDATA\Programs\Orch\unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
    Pop $R0
    Pop $R1
    ; Inno 的卸载器会把自己复制到临时目录再跑，第一个进程可能先返回。
    ; 新版装在同一个目录，等它删完 unins000.exe（最多 30 秒）再继续，免得两边同时动文件。
    StrCpy $R3 0
    ${DoWhile} ${FileExists} "$LOCALAPPDATA\Programs\Orch\unins000.exe"
      ${If} $R3 >= 60
        ${Break}
      ${EndIf}
      Sleep 500
      IntOp $R3 $R3 + 1
    ${Loop}
  ${EndIf}
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Orch_is1"
!macroend

!macro customInstall
  ; Inno 的卸载项清干净，避免控制面板里出现两个 Orch。
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Orch_is1"

  ; 旧版的自启项指向 orch-desk.exe，改成新的外壳。
  ${If} $OldOrchAutostart != ""
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Orch" '"$INSTDIR\${APP_EXECUTABLE_FILENAME}" --tray'
  ${EndIf}

  ${If} $DesktopShortcutWanted == 1
    CreateShortCut "$DESKTOP\${SHORTCUT_NAME}.lnk" "$INSTDIR\${APP_EXECUTABLE_FILENAME}"
  ${EndIf}

  ; 0.7.0 → 0.7.1 覆盖安装后「设置 → 应用」里的版本还停在旧版本。
  ; 安装段的最后再写一遍名称和版本，保证和程序本身一致。
  WriteRegStr SHELL_CONTEXT "${UNINSTALL_REGISTRY_KEY}" "DisplayName" "${UNINSTALL_DISPLAY_NAME}"
  WriteRegStr SHELL_CONTEXT "${UNINSTALL_REGISTRY_KEY}" "DisplayVersion" "${VERSION}"
!macroend

!macro customUnInstall
  ; createDesktopShortcut=false 时 electron-builder 不会自动删桌面快捷方式，
  ; 这里补上，免得卸载后还留一个指向空目录的 Orch.lnk。
  ; 覆盖安装时新版会先静默跑旧卸载器（带 --updated），这时不能删，不然升级一次桌面图标就没了。
  ${ifNot} ${isUpdated}
    Delete "$DESKTOP\${SHORTCUT_NAME}.lnk"
  ${endIf}
!macroend

!macro customPageAfterChangeDir
  Page custom OrchDesktopShortcutPageCreate OrchDesktopShortcutPageLeave
!macroend

; 卸载器那一遍编译不用这两个页面函数，不包起来会报 6010 警告（electron-builder 把警告当错误）。
!ifndef BUILD_UNINSTALLER
Function OrchDesktopShortcutPageCreate
  ${If} ${Silent}
    Abort
  ${EndIf}
  !insertmacro MUI_HEADER_TEXT "选择附加任务" "要不要在桌面放一个 Orch 快捷方式？"
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateCheckbox} 0 0 100% 14u "创建桌面快捷方式（Orch）"
  Pop $DesktopShortcutCheckbox
  ${NSD_Check} $DesktopShortcutCheckbox
  nsDialogs::Show
FunctionEnd

Function OrchDesktopShortcutPageLeave
  ${NSD_GetState} $DesktopShortcutCheckbox $DesktopShortcutWanted
FunctionEnd
!endif
