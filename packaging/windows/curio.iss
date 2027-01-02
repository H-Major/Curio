#if Ver < EncodeVer(6, 3, 0) || Ver >= EncodeVer(7, 0, 0)
  #error "Curio requires the Inno Setup 6 compiler (6.3 or newer)."
#endif

#define AuthorLogin "H-Major"
#define AuthorURL "https://github.com/" + AuthorLogin

[Setup]
ShowLanguageDialog=no
DisableWelcomePage=no
; Keep the native reader visible on upgrades that skip directory selection.
AlwaysShowDirOnReadyPage=yes
WizardSizePercent=130,150
#if Ver >= EncodeVer(6, 7, 1)
WizardStyle=modern dark windows11 hidebevels
WizardBackColor=$100D09
WizardBackImageFile=blue-sky.png
WizardImageFile=
WizardSmallImageFile=
#elif Ver >= EncodeVer(6, 6, 0)
WizardStyle=modern dark
#else
WizardStyle=modern
#endif
AppId={{B8FB9DCF-DA36-4424-9ABE-B11F8CE20614}
AppName=Curio
AppVersion={#CurioVersion}
AppPublisher=Curio
AppPublisherURL={#AuthorURL}/Curio
DefaultDirName={localappdata}\Programs\Curio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2/max
SolidCompression=yes
SetupIconFile={#StageDir}\assets\curio.ico
UninstallDisplayIcon={app}\assets\curio.ico
CloseApplications=no
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "zhcn"; MessagesFile: "ChineseSimplified.isl"

[LangOptions]
zhcn.DialogFontName=Microsoft YaHei UI
zhcn.WelcomeFontName=Microsoft YaHei UI

[Messages]
english.ButtonBack=&Back
zhcn.ButtonBack=上一步
english.ButtonNext=&Next
zhcn.ButtonNext=下一步
english.ButtonInstall=&Agree and install
zhcn.ButtonInstall=同意并安装
english.ButtonWizardBrowse=&Choose folder
zhcn.ButtonWizardBrowse=手动选择
english.WelcomeLabel1=Curio
zhcn.WelcomeLabel1=Curio
english.WelcomeLabel2=Your open-source AI workspace   ·   v{#CurioVersion}
zhcn.WelcomeLabel2=开源个人 AI 工作台   ·   v{#CurioVersion}
english.ClickNext=
zhcn.ClickNext=
english.WizardSelectDir=Installation folder
zhcn.WizardSelectDir=安装位置
english.SelectDirDesc=Curio will be installed for your Windows account.
zhcn.SelectDirDesc=Curio 将安装到当前 Windows 账户。
english.SelectDirLabel3=Folder
zhcn.SelectDirLabel3=安装文件夹
english.SelectDirBrowseLabel=Use the suggested folder or choose another location.
zhcn.SelectDirBrowseLabel=可直接点击“下一步”，也可以手动选择其他文件夹。
english.WizardReady=Software licenses
zhcn.WizardReady=软件许可
english.ReadyLabel1=Curio is licensed under the GNU Affero General Public License, version 3.
zhcn.ReadyLabel1=Curio 采用 GNU Affero General Public License 第 3 版。
english.WizardInstalling=Installing Curio
zhcn.WizardInstalling=正在安装 Curio
english.InstallingLabel=Setting up your workspace…
zhcn.InstallingLabel=正在准备你的工作台…
english.FinishedHeadingLabel=Curio is ready
zhcn.FinishedHeadingLabel=Curio 已安装
english.FinishedLabel=Your workspace is ready.
zhcn.FinishedLabel=你的个人 AI 工作台已准备就绪。
english.FinishedLabelNoIcons=Your workspace is ready.
zhcn.FinishedLabelNoIcons=你的个人 AI 工作台已准备就绪。
english.ButtonFinish=&Finish and open
zhcn.ButtonFinish=完成并打开
english.ClickFinish=You can also launch Curio from the Start menu.
zhcn.ClickFinish=以后也可以从开始菜单打开 Curio。

[CustomMessages]
english.Developer=Developer Glenn · GitHub @{#AuthorLogin}
zhcn.Developer=开发者 Glenn · GitHub @{#AuthorLogin}
english.WorkspaceTitle=Chats, files and a terminal in one place
zhcn.WorkspaceTitle=对话、文件和终端，都在一处
english.CurioTerms=Curio · AGPL-3.0
zhcn.CurioTerms=Curio · AGPL-3.0
english.WebViewTerms=WebView2 license
zhcn.WebViewTerms=查看 WebView2 协议
english.CurioOnly=Curio only
zhcn.CurioOnly=仅安装 Curio
english.WebViewOffer=Agree and install accepts both licenses and adds WebView2 for desktop use.
zhcn.WebViewOffer=“同意并安装”将接受两份许可并安装桌面组件 WebView2。仅装 Curio 则使用浏览器。
english.WebViewNotice=WebView2 includes Microsoft Defender <a id="smartscreen">SmartScreen</a>, which collects and sends information to Microsoft. See the <a id="privacy">Microsoft Privacy Statement</a>.
zhcn.WebViewNotice=WebView2 包含 Microsoft Defender <a id="smartscreen">SmartScreen</a>，会收集信息并发送给 Microsoft。查看<a id="privacy">隐私声明</a>。
english.OpenFailed=Curio is installed. Please open it from the Start menu.
zhcn.OpenFailed=Curio 已安装，但未能启动。请从开始菜单打开 Curio。
english.StopFailed=Curio is still running. Close any running Curio service and try again.
zhcn.StopFailed=Curio 仍在运行。请停止正在运行的 Curio 本机服务后重试。
english.WebViewFailed=Microsoft Edge WebView2 could not be installed. You can still use Curio in your browser.
zhcn.WebViewFailed=未能安装 Microsoft Edge WebView2。你仍可在浏览器中使用 Curio。

[Files]
; Keep wizard resources before the application in the solid archive.
#if Ver >= EncodeVer(6, 7, 1)
Source: "developer-zhcn.png"; Flags: dontcopy
Source: "developer-english.png"; Flags: dontcopy
Source: "workspace.png"; Flags: dontcopy
#endif
Source: "{#StageDir}\assets\curio.png"; Flags: dontcopy
Source: "{#StageDir}\licenses\LICENSE.txt"; Flags: dontcopy
Source: "{#StageDir}\licenses\license\runtimes\webview2.txt"; Flags: dontcopy
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#WebViewPath}"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\Curio"; Filename: "{app}\Curio.exe"; WorkingDir: "{app}"; IconFilename: "{app}\Curio.exe"; IconIndex: 0; Check: not FileExists(ExpandConstant('{autoprograms}\Curio.lnk'))
Name: "{autodesktop}\Curio"; Filename: "{app}\Curio.exe"; WorkingDir: "{app}"; IconFilename: "{app}\Curio.exe"; IconIndex: 0; Check: not FileExists(ExpandConstant('{autodesktop}\Curio.lnk'))

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
  WebViewKey = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  StopTimeoutMs = 25000;
  CreateNoWindow = $08000000;
  GenericReadWrite = $C0000000;
  OpenExisting = 3;

type
  TStartupInfo = record
    Size, Reserved, Desktop, Title: Cardinal;
    X, Y, XSize, YSize, XChars, YChars, FillAttribute, Flags: Cardinal;
    ShowWindow, ReservedSize: Word;
    ReservedBuffer, StdInput, StdOutput, StdError: Cardinal;
  end;
  TProcessInfo = record
    Process, Thread, Pid, Tid: Cardinal;
  end;

var
  FreshInstall: Boolean;

function StartupCommand: String;
begin
  Result := '"' + ExpandConstant('{app}\Curio.exe') + '" --open none';
end;

function CreateProcess(App, Command: String; ProcessAttr, ThreadAttr: Cardinal;
  InheritHandles: Boolean; Flags, Env: Cardinal; CurrentDir: String;
  var Startup: TStartupInfo; var Proc: TProcessInfo): Boolean;
  external 'CreateProcessW@kernel32.dll stdcall';
function WaitForSingleObject(Handle, Milliseconds: Cardinal): Cardinal;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function GetExitCodeProcess(Handle: Cardinal; var Code: Cardinal): Boolean;
  external 'GetExitCodeProcess@kernel32.dll stdcall';
function GetTickCount64: Int64;
  external 'GetTickCount64@kernel32.dll stdcall';
function OpenInstalledFile(Name: String; Access, Sharing, Attr, Disposition,
  Flags, Template: Cardinal): Cardinal;
  external 'CreateFileW@kernel32.dll stdcall';
function CloseHandle(Handle: Cardinal): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';
procedure WaitMilliseconds(Milliseconds: Cardinal);
  external 'Sleep@kernel32.dll stdcall';

function StopInstalledCurio: Boolean;
var
  Exe, Command: String;
  Startup: TStartupInfo;
  Proc: TProcessInfo;
  ExitCode, Handle: Cardinal;
  Deadline: Int64;
begin
  Exe := ExpandConstant('{app}\Curio.exe');
  Result := not FileExists(Exe);
  if Result then
    Exit;
  Deadline := GetTickCount64 + StopTimeoutMs;
  Startup.Size := SizeOf(Startup);
  Command := '"' + Exe + '" --stop';
  if not CreateProcess(Exe, Command, 0, 0, False, CreateNoWindow, 0,
      ExpandConstant('{app}'), Startup, Proc) then
    Exit;
  CloseHandle(Proc.Thread);
  try
    if (WaitForSingleObject(Proc.Process, StopTimeoutMs) <> 0) or
        not GetExitCodeProcess(Proc.Process, ExitCode) or (ExitCode <> 0) then
      Exit;
  finally
    CloseHandle(Proc.Process);
  end;
  { The service can release its lock just before its GUI launcher exits. }
  repeat
    Handle := OpenInstalledFile(Exe, GenericReadWrite, 0, 0, OpenExisting, 0, 0);
    if Handle <> $FFFFFFFF then
    begin
      CloseHandle(Handle);
      Result := True;
      Exit;
    end;
    WaitMilliseconds(100);
  until GetTickCount64 >= Deadline;
end;

function UpdateId: String;
begin
  Result := ExpandConstant('{param:CURIOUPDATE|}');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  FreshInstall := False;
  if UpdateId <> '' then begin
    if (Length(UpdateId) <> 36) or
       not FileExists(ExpandConstant('{app}\.curio-update-') + UpdateId) then
      Result := CustomMessage('StopFailed');
    Exit;
  end;
  { A missing Run value on upgrade may be a deliberate opt-out. }
  FreshInstall := not FileExists(ExpandConstant('{app}\Curio.exe')) and
    not RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' +
      ExpandConstant('{#SetupSetting("AppId")}_is1'));
  if not StopInstalledCurio then
    Result := CustomMessage('StopFailed');
end;

function HasEvergreen(Root: Integer): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Root, WebViewKey, 'pv', Version) and
    (Trim(Version) <> '') and (Version <> '0.0.0.0');
end;

function WebViewInstalled: Boolean;
begin
  Result := HasEvergreen(HKLM32) or HasEvergreen(HKCU);
end;

#include "wizard.iss"

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Code: Integer;
begin
  Result := True;
  if (CurPageID = wpReady) and not WizardSilent then
    InstallWebView := (WebViewTab <> nil) and not CurioOnlyRequested;
  if (CurPageID = wpFinished) and (UpdateId = '') and not WizardSilent and not WizardForm.YesRadio.Visible then
    if not Exec(ExpandConstant('{app}\Curio.exe'), '', ExpandConstant('{app}'),
        SW_SHOWNORMAL, ewNoWait, Code) then
      MsgBox(CustomMessage('OpenFailed'), mbError, MB_OK);
end;

function InitializeUninstall: Boolean;
begin
  Result := StopInstalledCurio;
  if not Result then
    SuppressibleMsgBox(CustomMessage('StopFailed'), mbError, MB_OK, IDOK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
begin
  if CurStep <> ssPostInstall then
    Exit;
  if FreshInstall and not RegValueExists(HKCU, RunKey, 'Curio') then
    if not RegWriteStringValue(HKCU, RunKey, 'Curio', StartupCommand) then
      Log('Could not enable Curio at sign-in.');
  if not InstallWebView or WebViewInstalled then
    Exit;
  try
    ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
    if Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install',
        ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0) then
      Exit;
  except
    Log('WebView2 Bootstrapper could not be extracted or run.');
  end;
  SuppressibleMsgBox(CustomMessage('WebViewFailed'), mbInformation, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Value: String;
begin
  if (CurUninstallStep = usPostUninstall) and RegQueryStringValue(HKCU, RunKey, 'Curio', Value) and
      (CompareText(Value, StartupCommand) = 0) then
    RegDeleteValue(HKCU, RunKey, 'Curio');
end;
