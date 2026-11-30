;===============================================================================
; 开发环境管理器 Windows 安装脚本（NSIS 3.x / Modern UI 2）
; 生成带 Authenticode 数字签名的 Setup.exe 安装包
;
; 界面资源：wizard.bmp (164x314)、header.bmp (150x57)
;   由 installer/make_bitmaps.py 生成，可重复运行重建。
; 注意：NSIS 字符串里的换行必须写 $\r$\n，写 \r\n 会被当作字面文本显示。
;===============================================================================
!include "MUI2.nsh"
!include "WinVer.nsh"

Name "开发环境管理器"
OutFile "..\dist\DevBox-Setup.exe"

; --- 基本设置 ---
SetCompressor /SOLID lzma

!define WIN_ICON "devbox.ico"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\DevBox"
!if /FILEexists "${WIN_ICON}"
  Icon "${WIN_ICON}"
  UninstallIcon "${WIN_ICON}"
  !define MUI_ICON "${WIN_ICON}"
  !define MUI_UNICON "${WIN_ICON}"
!endif

; --- 安装目录 ---
InstallDir "$PROGRAMFILES64\DevBox"
InstallDirRegKey HKLM "Software\DevBox" "InstallDir"
RequestExecutionLevel admin

; --- 版本信息（文件属性） ---
; 版本号由 build.py 通过 /DAPP_VERSION=<semver> 注入，
; 保持与 app/ui/constants.py 的 APP_VERSION、release/<版本>/ 目录名一致。
!ifndef APP_VERSION
  !define APP_VERSION "2.0.0"
!endif
; Caption 依赖 APP_VERSION，必须放在上面的 define 之后
Caption "开发环境管理器 ${APP_VERSION} 安装向导"
UninstallCaption "开发环境管理器 卸载向导"

VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey "ProductName"      "开发环境管理器"
VIAddVersionKey "ProductVersion"   "${APP_VERSION}"
VIAddVersionKey "FileVersion"      "${APP_VERSION}"
VIAddVersionKey "FileDescription"   "开发环境管理器 - Windows 多版本开发环境管理器"
VIAddVersionKey "CompanyName"      "子柒"
VIAddVersionKey "LegalCopyright"   "© 2026 子柒"
VIAddVersionKey "OriginalFilename"  "DevBox-Setup.exe"

;===============================================================================
; MUI2 界面
;===============================================================================
; 品牌位图（尺寸为 MUI2 硬性约定，见 make_bitmaps.py）
!define MUI_WELCOMEFINISHPAGE_BITMAP "wizard.bmp"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_BITMAP "header.bmp"

; 底部品牌文字：替换 MUI 默认的 "Nullsoft Install System vX.XX"。
; ID 1256 控件很窄且高度固定，长中文串在高 DPI 下会被裁切/重叠，故用短 ASCII。
BrandingText "DevBox v${APP_VERSION}  ·  MIT"

!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "安装尚未完成，确定要退出 开发环境管理器 安装向导吗？$\r$\n$\r$\n您可以随时重新运行本安装程序继续安装。"

; --- 欢迎页 ---
; 文本区约 195u 宽 / 130u 高，每行约 20 个汉字，尽量保持短行避免溢出。
!define MUI_WELCOMEPAGE_TITLE "欢迎使用 开发环境管理器"
!define MUI_WELCOMEPAGE_TEXT "本向导将安装 开发环境管理器 v${APP_VERSION}。$\r$\n$\r$\n一键下载、安装并切换 8 种开发环境：$\r$\nJava / Node.js / Python / PHP / Maven$\r$\nMySQL / Redis / Neo4j$\r$\n$\r$\nNeo4j 需匹配版本的 JDK，程序会自动校验；$\r$\n三种数据库 / 图数据库服务支持多实例管理。$\r$\n$\r$\n点击「下一步」继续（需管理员权限）。"

; --- 目录页 ---
!define MUI_DIRECTORYPAGE_TEXT_TOP "请选择 开发环境管理器 的安装目录。$\r$\n仅安装程序文件；已下载的开发环境、各版本数据与配置保存在独立数据目录，升级或重装不会清除。"
!define MUI_DIRECTORYPAGE_TEXT_DESTINATION "安装目录"

; --- 安装进度页 ---
!define MUI_INSTFILESPAGE_ABORTHEADER_TEXT "安装已中止"
!define MUI_INSTFILESPAGE_ABORTHEADER_SUBTEXT "开发环境管理器未完成安装，您可以稍后重新运行安装程序。"
!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "安装完成"
!define MUI_INSTFILESPAGE_FINISHHEADER_SUBTEXT "开发环境管理器 v${APP_VERSION} 已成功安装到您的计算机。"

; --- 完成页 ---
; 页面带「立即启动」「查看使用说明」两个复选框，文本区用 LARGE 放宽到 60u。
!define MUI_FINISHPAGE_TEXT_LARGE
!define MUI_FINISHPAGE_TITLE "安装完成"
!define MUI_FINISHPAGE_TEXT "开发环境管理器 v${APP_VERSION} 已成功安装。$\r$\n首次运行请在 UAC 提示中允许管理员权限。$\r$\nNeo4j 需匹配 JDK，可在「Neo4j 服务」页检查依赖。$\r$\n点击「完成」退出，或勾选下方选项立即启动。"
!define MUI_FINISHPAGE_RUN "$INSTDIR\DevBox.exe"
!define MUI_FINISHPAGE_RUN_TEXT "立即启动开发环境管理器"
!define MUI_FINISHPAGE_SHOWREADME "$INSTDIR\README.txt"
!define MUI_FINISHPAGE_SHOWREADME_TEXT "查看使用说明（README.txt）"

; --- 卸载确认页 ---
!define MUI_UNCONFIRMPAGE_TEXT_TOP "即将从您的计算机卸载 开发环境管理器。$\r$\n仅移除程序文件与快捷方式；已下载的环境、版本数据与配置保存在独立数据目录，不会被删除。"
!define MUI_UNCONFIRMPAGE_TEXT_LOCATION "卸载目录"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"

;===============================================================================
; 安装前检查：程序正在运行时文件被占用，可能导致覆盖安装不完整
; 默认按钮为「否」（退出安装），但允许用户自行判断继续，不硬性阻断。
;===============================================================================
Function .onInit
    FindWindow $0 "" "环境管理 - 多版本开发环境管理器"
    StrCmp $0 0 done
        MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 \
            "检测到 开发环境管理器 正在运行。$\r$\n$\r$\n继续安装可能因文件被占用而失败，建议先退出程序。$\r$\n$\r$\n是否仍要继续安装？" \
            IDYES done
        Abort
    done:
FunctionEnd

;===============================================================================
; 主安装 Section
;===============================================================================
Section "开发环境管理器" SecMain
    SetRegView 64
    SetOutPath "$INSTDIR"

    ; 复制程序文件
    File /r "..\dist\DevBox\*"
    ; 复制图标文件（快捷方式引用）
    File "devbox.ico"

    WriteRegStr HKLM "Software\DevBox" "InstallDir" "$INSTDIR"
    WriteUninstaller "$INSTDIR\Uninstall.exe"

    ; 写入「设置 → 应用」/「控制面板 → 程序和功能」卸载入口
    ; （NSIS 默认不写这些键，缺失会导致系统里看不到本程序、无法从设置卸载）
    WriteRegStr HKLM "${UNINST_KEY}" "DisplayName" "开发环境管理器"
    WriteRegStr HKLM "${UNINST_KEY}" "DisplayVersion" "${APP_VERSION}"
    WriteRegStr HKLM "${UNINST_KEY}" "Publisher" "子柒"
    WriteRegStr HKLM "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKLM "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegStr HKLM "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
    WriteRegStr HKLM "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\DevBox.exe,0"
    WriteRegDWORD HKLM "${UNINST_KEY}" "NoModify" 1
    WriteRegDWORD HKLM "${UNINST_KEY}" "NoRepair" 1

    ; 创建桌面快捷方式（名称为"开发环境管理器"，带图标）
    CreateShortcut "$DESKTOP\开发环境管理器.lnk" \
                   "$INSTDIR\DevBox.exe" \
                   "" \
                   "$INSTDIR\devbox.ico" \
                   0

    ; 创建开始菜单快捷方式
    CreateDirectory "$SMPROGRAMS\开发环境管理器"
    CreateShortcut "$SMPROGRAMS\开发环境管理器\开发环境管理器.lnk" \
                   "$INSTDIR\DevBox.exe" \
                   "" \
                   "$INSTDIR\devbox.ico" \
                   0
    CreateShortcut "$SMPROGRAMS\开发环境管理器\卸载.lnk" \
                   "$INSTDIR\Uninstall.exe" \
                   "" \
                   "$INSTDIR\devbox.ico" \
                   0
SectionEnd

;===============================================================================
; 卸载 Section
;===============================================================================
Section "Uninstall"
    SetRegView 64
    ; 停止运行中的进程（若有）
    ExecWait 'taskkill /F /IM DevBox.exe'
    Sleep 300

    ; 删除快捷方式
    Delete "$DESKTOP\开发环境管理器.lnk"
    Delete "$SMPROGRAMS\开发环境管理器\开发环境管理器.lnk"
    Delete "$SMPROGRAMS\开发环境管理器\卸载.lnk"
    RMDir  "$SMPROGRAMS\开发环境管理器"

    ; 删除程序文件
    Delete "$INSTDIR\Uninstall.exe"
    Delete "$INSTDIR\devbox.ico"
    DeleteRegKey HKLM "Software\DevBox"
    DeleteRegKey HKLM "${UNINST_KEY}"

    RMDir /r "$INSTDIR"
SectionEnd
