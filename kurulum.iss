; Inno Setup 6 - CA-7 İş Akışı Yöneticisi Türkçe kurulum sihirbazı
#ifndef Surum
  #define Surum "0.1.0"
#endif

[Setup]
AppId={{8A4E2F11-3C1D-4B99-9E2A-7C4B1D2E9F01}
AppName=CA-7 İş Akışı Yöneticisi
AppVersion={#Surum}
AppPublisher=Hrcan
DefaultDirName={autopf}\CA7 Akis Yoneticisi
DefaultGroupName=CA-7 İş Akışı Yöneticisi
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=kurulum
OutputBaseFilename=CA7_Akis_Yoneticisi_Kurulum_v{#Surum}
SetupIconFile=assets\logo.ico
UninstallDisplayIcon={app}\CA7_Akis_Yoneticisi.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"

[Tasks]
Name: "masaustu"; Description: "Masaüstü kısayolu oluştur"; GroupDescription: "Ek görevler:"

[Files]
Source: "dist\CA7_Akis_Yoneticisi\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\CA-7 İş Akışı Yöneticisi"; Filename: "{app}\CA7_Akis_Yoneticisi.exe"
Name: "{group}\CA-7 İş Akışı Yöneticisi'ni Kaldır"; Filename: "{uninstallexe}"
Name: "{autodesktop}\CA-7 İş Akışı Yöneticisi"; Filename: "{app}\CA7_Akis_Yoneticisi.exe"; Tasks: masaustu

[Run]
Filename: "{app}\CA7_Akis_Yoneticisi.exe"; Description: "CA-7 İş Akışı Yöneticisi'ni başlat"; Flags: nowait postinstall skipifsilent
