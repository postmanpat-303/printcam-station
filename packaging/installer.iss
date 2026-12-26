#ifndef MyVersion
#define MyVersion "1.0.0"
#endif

[Setup]
AppId={{1A12E0E2-133C-401F-BEDD-AA48816E6B25}
AppName=PrintCam Station
AppVersion={#MyVersion}
VersionInfoVersion={#MyVersion}
AppPublisher=postmanpat-303
AppPublisherURL=https://github.com/postmanpat-303/printcam-station
AppSupportURL=https://github.com/postmanpat-303/printcam-station/issues
AppUpdatesURL=https://github.com/postmanpat-303/printcam-station/releases
DefaultDirName={localappdata}\Programs\PrintCam Station
DefaultGroupName=PrintCam Station
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DisableWelcomePage=no
#if VER >= EncodeVer(6,6,0)
WizardStyle=modern dynamic
WizardImageFileDynamicDark=media\wizard.png
WizardSmallImageFileDynamicDark=media\wizard-small.png
#else
WizardStyle=modern
#endif
WizardImageFile=media\wizard.png
WizardSmallImageFile=media\wizard-small.png
WizardImageStretch=yes
WizardResizable=yes
DisableReadyPage=no
UninstallDisplayIcon={app}\PrintCam Station.exe
SetupIconFile=media\Setup.ico
OutputDir=..\release
OutputBaseFilename=PrintCam-Station-{#MyVersion}-Windows-x64-Setup
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=no
RestartApplications=no

[Messages]
WelcomeLabel1=Welcome to PrintCam Station
WelcomeLabel2=Keep an eye on your 3D printers in one window.%n%nSet up the camera wall for your Windows account. You can try it with sample prints or discover compatible printers on your network.%n%nFree and open source. No PrintCam account required.
FinishedHeadingLabel=PrintCam Station is ready
FinishedLabel=Choose Discovery to find printers on your network. To get a feel for the controls first, choose Try the demo from the Start menu.

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts"; Flags: unchecked

[Files]
Source: "..\dist\PrintCam Station\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\PrintCam Station"; Filename: "{app}\PrintCam Station.exe"; WorkingDir: "{app}"
Name: "{group}\Try the demo"; Filename: "{app}\PrintCam Station.exe"; Parameters: "--demo"; WorkingDir: "{app}"; Comment: "Explore a simulated workshop without your printers"
Name: "{autodesktop}\PrintCam Station"; Filename: "{app}\PrintCam Station.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\PrintCam Station.exe"; Description: "Open PrintCam Station"; Flags: postinstall nowait skipifsilent
