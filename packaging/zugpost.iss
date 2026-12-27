; Installationsprogramm für Windows (Inno Setup). Installiert nur für das eigene Benutzerkonto, ohne Administratorrechte.
[Setup]
AppId={{6B0F0C52-5D0B-4B7A-9C55-2E1D7B0F4A11}
AppName=Zugpost
AppVersion={#Version}
AppPublisher=Zugpost
DefaultDirName={localappdata}\Programs\Zugpost
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Zugpost-{#Version}-Windows
SetupIconFile=..\data\zugpost.ico
UninstallDisplayIcon={app}\Zugpost.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableWelcomePage=no
CloseApplications=force
RestartApplications=no
DisableDirPage=auto

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Symbol auf dem Desktop"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Zugpost\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\LIESMICH.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Zugpost"; Filename: "{app}\Zugpost.exe"; AppUserModelID: "Zugpost.Zugpost"
Name: "{autodesktop}\Zugpost"; Filename: "{app}\Zugpost.exe"; Tasks: desktopicon

[Registry]
; Als mögliches E-Mail-Programm anbieten; ausgewählt wird es in den Windows-Einstellungen
Root: HKCU; Subkey: "Software\Classes\Zugpost.mailto"; ValueType: string; ValueData: "URL:mailto"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Zugpost.mailto"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\Zugpost.mailto\shell\open\command"; ValueType: string; ValueData: """{app}\Zugpost.exe"" ""%1"""
Root: HKCU; Subkey: "Software\Zugpost\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "Zugpost"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Zugpost\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "E-Mail, Kalender, Kontakte, Aufgaben und Notizen"
Root: HKCU; Subkey: "Software\Zugpost\Capabilities\URLAssociations"; ValueType: string; ValueName: "mailto"; ValueData: "Zugpost.mailto"
Root: HKCU; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "Zugpost"; ValueData: "Software\Zugpost\Capabilities"; Flags: uninsdeletevalue

[Messages]
de.WelcomeLabel1=Zugpost {#Version}

[Code]
function Installed: Boolean;
begin
  Result := RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B0F0C52-5D0B-4B7A-9C55-2E1D7B0F4A11}_is1');
end;

{ Von der Update-Funktion gestartet: Zugpost danach wieder öffnen }
function Neustart: Boolean;
begin
  Result := ExpandConstant('{param:NEUSTART|0}') = '1';
end;

procedure InitializeWizard;
begin
  if Installed then begin
    WizardForm.Caption := 'Zugpost auf {#Version} aktualisieren';
    WizardForm.WelcomeLabel2.Caption := 'Zugpost ist schon installiert und wird auf Version {#Version} aktualisiert.' + #13#10#13#10 + 'Ein laufendes Zugpost wird vorher beendet, angefangene Nachrichten werden als Entwurf gespeichert. Deine E-Mails, Kalender, Konten und Einstellungen bleiben erhalten.';
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := Installed and (PageID = wpSelectTasks);
end;

{ Laufendes Zugpost sauber beenden, bevor Dateien ersetzt werden }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\Zugpost.exe')) then
    Exec(ExpandConstant('{app}\Zugpost.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

[Run]
Filename: "{app}\Zugpost.exe"; Description: "Zugpost starten"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Zugpost.exe"; Flags: nowait; Check: Neustart
