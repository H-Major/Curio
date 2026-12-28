#if Ver < EncodeVer(6, 3, 0) || Ver >= EncodeVer(7, 0, 0)
  #error "Curio requires the Inno Setup 6 compiler (6.3 or newer)."
#endif

[Setup]
AppId={{B8FB9DCF-DA36-4424-9ABE-B11F8CE20614}
AppName=Curio
AppVersion={#CurioVersion}
AppPublisher=Curio
AppPublisherURL=https://github.com/H-Major/Curio
DefaultDirName={localappdata}\Programs\Curio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2/max
SolidCompression=yes
SetupIconFile={#StageDir}\assets\curio.ico
UninstallDisplayIcon={app}\assets\curio.ico
LicenseFile={#StageDir}\licenses\license\runtimes\webview2.txt
CloseApplications=no
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "zhcn"; MessagesFile: "ChineseSimplified.isl"

[Messages]
english.ButtonFinish=&Finish and open
zhcn.ButtonFinish=完成并打开(&F)
english.ClickFinish=Click Finish and open to exit Setup and launch Curio.
zhcn.ClickFinish=点击“完成并打开”退出安装程序并启动 Curio。

[CustomMessages]
english.OpenFailed=Curio is installed. Please open it from the Start menu.
zhcn.OpenFailed=Curio 已安装，但未能启动。请从开始菜单打开 Curio。
english.StopFailed=Curio is still running. Close any running Curio service and try again.
zhcn.StopFailed=Curio 仍在运行。请停止正在运行的 Curio 本机服务后重试。
english.WebViewFailed=Microsoft Edge WebView2 could not be installed. You can still use Curio in your browser.
zhcn.WebViewFailed=未能安装 Microsoft Edge WebView2。你仍可在浏览器中使用 Curio。

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#WebViewPath}"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\Curio"; Filename: "{app}\Curio.exe"; WorkingDir: "{app}"; IconFilename: "{app}\assets\curio.ico"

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

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not StopInstalledCurio then
    Result := CustomMessage('StopFailed');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Code: Integer;
begin
  Result := True;
  if (CurPageID = wpFinished) and not WizardSilent and not WizardForm.YesRadio.Visible then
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

function HasEvergreen(Root: Integer): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Root, WebViewKey, 'pv', Version) and
    (Trim(Version) <> '') and (Version <> '0.0.0.0');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
begin
  if (CurStep <> ssPostInstall) or HasEvergreen(HKLM32) or HasEvergreen(HKCU) then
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
      (CompareText(Value, '"' + ExpandConstant('{app}\Curio.exe') + '" --open none') = 0) then
    RegDeleteValue(HKCU, RunKey, 'Curio');
end;
