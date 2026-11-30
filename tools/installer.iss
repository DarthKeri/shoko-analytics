#ifndef Payload
  #error Payload is required
#endif
#ifndef BuildId
  #error BuildId is required
#endif
#ifndef FileList
  #error FileList is required
#endif

#ifndef SetupName
  #define SetupName "ShokoAnalytics-1.1.4-Setup"
#endif

[Setup]
AppId={{9ED85E01-B0B7-468C-A31F-1796EA36B8F0}
AppName=Shoko Analytics
AppVersion=1.1.4
AppPublisher=Shokolad
AppPublisherURL=https://github.com/DarthKeri/shoko-analytics
AppSupportURL=https://github.com/DarthKeri/shoko-analytics/issues
DefaultDirName={localappdata}\Programs\ShokoAnalytics
DefaultGroupName=Shoko Analytics
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#Output}
OutputBaseFilename={#SetupName}
SetupIconFile={#Payload}\app\assets\shoko.ico
UninstallDisplayIcon={app}\builds\{#BuildId}\ShokoAnalytics.exe
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
DisableWelcomePage=no
SetupLogging=yes
AppMutex=ShokoAnalytics.Desktop.Running
SetupMutex=ShokoAnalytics.Setup.Running
CloseApplications=no
RestartApplications=no
RestartIfNeededByRun=no
UninstallDisplayName=Shoko Analytics 1.1.4
VersionInfoVersion=1.1.4.0
VersionInfoDescription=Установка Shoko Analytics

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Ярлыки:"

[Files]
#include FileList

[Icons]
Name: "{group}\Shoko Analytics"; Filename: "{app}\builds\{#BuildId}\ShokoAnalytics.exe"; WorkingDir: "{app}\builds\{#BuildId}"
Name: "{group}\Проверить запуск"; Filename: "{app}\builds\{#BuildId}\Проверить запуск.cmd"; WorkingDir: "{app}\builds\{#BuildId}"; IconFilename: "{app}\builds\{#BuildId}\app\assets\shoko.ico"
Name: "{group}\Руководство пользователя"; Filename: "{app}\builds\{#BuildId}\Shokolad_User_Guide_RU.pdf"
Name: "{autodesktop}\Shoko Analytics"; Filename: "{app}\builds\{#BuildId}\ShokoAnalytics.exe"; WorkingDir: "{app}\builds\{#BuildId}"; Tasks: desktopicon

[Run]
Filename: "{app}\builds\{#BuildId}\ShokoAnalytics.exe"; Description: "Открыть Shoko Analytics"; Flags: postinstall nowait skipifsilent; Check: ReadyToLaunch
Filename: "{sys}\notepad.exe"; Parameters: """{code:GetReportPath}"""; Description: "Открыть отчёт проверки установки"; Flags: postinstall nowait skipifsilent unchecked

[Code]
var
  ReportPath: String;
  Validated: Boolean;
  InstallHealthy: Boolean;
  PrerequisitePage: TWizardPage;
  PrerequisiteText: TNewStaticText;

function ReadyToLaunch: Boolean;
begin
  Result := InstallHealthy;
end;

function GetReportPath(Param: String): String;
begin
  Result := ReportPath;
end;

function HasNetFramework: Boolean;
var Release: Cardinal;
begin
  Result := (RegQueryDWordValue(HKLM64, 'SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full', 'Release', Release) and (Release >= 528040)) or
            (RegQueryDWordValue(HKLM32, 'SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full', 'Release', Release) and (Release >= 528040));
end;

function HasWebViewAt(Root: Integer): Boolean;
var Names: TArrayOfString; I: Integer; ProductName, Version, Key: String;
begin
  Result := False;
  if RegGetSubkeyNames(Root, 'SOFTWARE\Microsoft\EdgeUpdate\Clients', Names) then
    for I := 0 to GetArrayLength(Names) - 1 do begin
      Key := 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + Names[I];
      if RegQueryStringValue(Root, Key, 'name', ProductName) and
         (Pos('webview', Lowercase(ProductName)) > 0) and
         RegQueryStringValue(Root, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0') then
        Result := True;
    end;
end;

function HasWebView: Boolean;
begin
  Result := HasWebViewAt(HKLM32) or HasWebViewAt(HKLM64) or HasWebViewAt(HKCU32) or HasWebViewAt(HKCU64);
end;

function PrerequisiteIssue: String;
begin
  Result := '';
  if not HasNetFramework then
    Result := Result + 'Не найден Microsoft .NET Framework 4.8 или новее.' + #13#10;
  if not HasWebView then
    Result := Result + 'Не найден Microsoft Edge WebView2 Runtime.' + #13#10;
  if Result <> '' then
    Result := Result + #13#10 + 'Установите недостающий компонент с сайта Microsoft и нажмите «Далее» ещё раз. Python устанавливать не нужно.';
end;

procedure OpenNet(Sender: TObject);
var Code: Integer;
begin
  ShellExec('open', 'https://dotnet.microsoft.com/download/dotnet-framework/net48', '', '', SW_SHOWNORMAL, ewNoWait, Code);
end;

procedure OpenWebView(Sender: TObject);
var Code: Integer;
begin
  ShellExec('open', 'https://developer.microsoft.com/microsoft-edge/webview2/', '', '', SW_SHOWNORMAL, ewNoWait, Code);
end;

procedure InitializeWizard;
var Button: TNewButton;
begin
  PrerequisitePage := CreateCustomPage(wpWelcome, 'Проверка компонентов Windows', 'Установка проверит компоненты и запуск окна до изменения программы.');
  PrerequisiteText := TNewStaticText.Create(WizardForm);
  PrerequisiteText.Parent := PrerequisitePage.Surface;
  PrerequisiteText.SetBounds(0, 0, PrerequisitePage.SurfaceWidth, ScaleY(115));
  PrerequisiteText.AutoSize := False;
  PrerequisiteText.WordWrap := True;
  Button := TNewButton.Create(WizardForm);
  Button.Parent := PrerequisitePage.Surface;
  Button.SetBounds(0, ScaleY(130), ScaleX(240), ScaleY(30));
  Button.Caption := '.NET Framework — сайт Microsoft';
  Button.OnClick := @OpenNet;
  Button := TNewButton.Create(WizardForm);
  Button.Parent := PrerequisitePage.Surface;
  Button.SetBounds(0, ScaleY(170), ScaleX(240), ScaleY(30));
  Button.Caption := 'WebView2 — сайт Microsoft';
  Button.OnClick := @OpenWebView;
end;

procedure CurPageChanged(CurPageID: Integer);
var Issue: String;
begin
  if CurPageID = PrerequisitePage.ID then begin
    Issue := PrerequisiteIssue;
    if Issue = '' then
      PrerequisiteText.Caption := 'Компоненты найдены: .NET Framework и WebView2.' + #13#10#13#10 + 'После выбора папки откроется тестовое окно и автоматически закроется. Настройки и таблицы не изменяются.'
    else PrerequisiteText.Caption := Issue;
  end;
  if (CurPageID = wpFinished) and not InstallHealthy then begin
    WizardForm.FinishedHeadingLabel.Caption := 'Проверка установки не пройдена';
    WizardForm.FinishedLabel.Caption := 'Программа установлена, но запуск не подтверждён. Откройте отчёт и передайте его ответственному:' + #13#10 + ReportPath + #13#10#13#10 + 'Настройки и таблицы сохранены. Повторная установка восстановит файлы программы.';
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var Issue: String;
begin
  Result := True;
  if CurPageID = PrerequisitePage.ID then begin
    Issue := PrerequisiteIssue;
    Result := Issue = '';
    if not Result then PrerequisiteText.Caption := Issue;
  end;
end;

function CheckPayload(Root: String): Boolean;
var Code: Integer; Parameters: String;
begin
  Parameters := '-I -B "' + Root + '\app\startup_diagnostics.py" --install-check --report "' + ReportPath + '"';
  Result := Exec(Root + '\runtime\python.exe', Parameters, Root, SW_HIDE, ewWaitUntilTerminated, Code);
  Result := Result and (Code = 0) and FileExists(ReportPath);
  Log('Проверка запуска: ' + IntToStr(Code) + '; отчёт: ' + ReportPath);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var StageRoot: String;
begin
  Result := PrerequisiteIssue;
  if Result <> '' then Exit;
  if CheckForMutexes('ShokoAnalytics.Desktop.Running') then begin
    Result := 'Закройте Shoko Analytics и повторите установку. Текущая операция не будет прервана.';
    Exit;
  end;
  if Validated then Exit;
  ReportPath := ExpandConstant('{localappdata}\ShokoAnalytics\diagnostics\installation-') + GetDateTimeString('yyyymmdd-hhnnss', '-', ':') + '.txt';
  if not ForceDirectories(ExtractFileDir(ReportPath)) then begin
    Result := 'Нет доступа к папке отчётов: ' + ExtractFileDir(ReportPath);
    Exit;
  end;
  WizardForm.PreparingLabel.Caption := 'Проверяем комплектность и открытие окна. Это может занять до двух минут. Тестовое окно закроется само.';
  try
    ExtractTemporaryFiles('{app}\builds\{#BuildId}\*');
    StageRoot := ExpandConstant('{tmp}') + '\{app}\builds\{#BuildId}';
    if not CheckPayload(StageRoot) then begin
      Result := 'Проверка запуска не пройдена. Файлы установленной программы не изменены.' + #13#10 + 'Отчёт: ' + ReportPath;
      Exit;
    end;
    Validated := True;
  except
    Result := 'Не удалось подготовить программу: ' + GetExceptionMessage + #13#10 + 'Журнал установки: ' + ExpandConstant('{log}');
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    WizardForm.StatusLabel.Caption := 'Проверяем установленные файлы и запуск окна...';
    InstallHealthy := CheckPayload(ExpandConstant('{app}\builds\{#BuildId}'));
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := 0;
  if not InstallHealthy then Result := 20;
end;
