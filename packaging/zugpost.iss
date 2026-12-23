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
CloseApplications=yes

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

[Run]
Filename: "{app}\Zugpost.exe"; Description: "Zugpost starten"; Flags: nowait postinstall skipifsilent
