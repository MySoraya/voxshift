; Installateur Windows de VoxShift (Inno Setup 6) — par utilisateur, sans droits administrateur.
; Compilation :  iscc /DAppVersion=0.3.0 packaging\windows\voxshift.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6E2B9C51-4D7A-4C1E-9A8B-2F5D0C3A7E14}
AppName=VoxShift
AppVersion={#AppVersion}
AppPublisher=Soraya
AppPublisherURL=https://github.com/MySoraya/voxshift
DefaultDirName={localappdata}\Programs\VoxShift
DefaultGroupName=VoxShift
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=VoxShift-Setup-{#AppVersion}
SetupIconFile=voxshift.ico
UninstallDisplayIcon={app}\VoxShift.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\..\LICENSE

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\pyinstaller\VoxShift\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\VoxShift"; Filename: "{app}\VoxShift.exe"
Name: "{group}\Désinstaller VoxShift"; Filename: "{uninstallexe}"
Name: "{autodesktop}\VoxShift"; Filename: "{app}\VoxShift.exe"; Tasks: desktopicon

[Run]
Filename: "https://vb-audio.com/Cable/"; Description: "Ouvrir la page de VB-CABLE (micro virtuel gratuit, nécessaire pour les appels)"; Flags: shellexec postinstall skipifsilent
Filename: "{app}\VoxShift.exe"; Description: "Lancer VoxShift"; Flags: nowait postinstall skipifsilent

[Messages]
french.FinishedLabel=VoxShift est installé. Au premier lancement, ouvrez la Bibliothèque vocale et cliquez « Télécharger les modèles requis » (environ 1 Go). Pour les appels, installez VB-CABLE (lien ci-dessous) puis choisissez « CABLE Output » comme micro dans WhatsApp ou Chrome.
