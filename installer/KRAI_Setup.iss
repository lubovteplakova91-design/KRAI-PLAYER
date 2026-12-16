#define MyAppName "KRAI PLAYER"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "KRAI Studio"

[Setup]
AppId={{8E4C7A91-2B4F-4E9D-9A15-8A1A9C4B6F20}}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\KRAI PLAYER
DefaultGroupName=KRAI PLAYER
AllowNoIcons=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\release
OutputBaseFilename=KRAI_Setup
SetupIconFile=..\assets\krai.ico
UninstallDisplayIcon={app}\KRAI_PLAYER.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
DisableProgramGroupPage=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на Рабочем столе"; GroupDescription: "Дополнительные значки:"
Name: "contextmenu"; Description: "Добавить «Открыть в KRAI PLAYER» в контекстное меню Windows"; GroupDescription: "Интеграция с Windows:"
Name: "associate"; Description: "Ассоциировать видео- и аудиофайлы"; GroupDescription: "Интеграция с Windows:"

[Files]
Source: "..\dist\KRAI_PLAYER\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\redist\vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

[Icons]
Name: "{group}\KRAI PLAYER"; Filename: "{app}\KRAI_PLAYER.exe"
Name: "{group}\Удалить KRAI PLAYER"; Filename: "{uninstallexe}"
Name: "{autodesktop}\KRAI PLAYER"; Filename: "{app}\KRAI_PLAYER.exe"; Tasks: desktopicon

[Registry]
Root: HKCR; Subkey: "*\shell\KraiPlayerOpen"; ValueType: string; ValueName: ""; ValueData: "Открыть в KRAI PLAYER"; Tasks: contextmenu; Flags: uninsdeletekey
Root: HKCR; Subkey: "*\shell\KraiPlayerOpen"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\KRAI_PLAYER.exe"",0"; Tasks: contextmenu
Root: HKCR; Subkey: "*\shell\KraiPlayerOpen\command"; ValueType: string; ValueName: ""; ValueData: """{app}\KRAI_PLAYER.exe"" ""%1"""; Tasks: contextmenu
Root: HKCR; Subkey: "Directory\shell\KraiPlayerPlayFolder"; ValueType: string; ValueName: ""; ValueData: "Воспроизвести папку в KRAI PLAYER"; Tasks: contextmenu; Flags: uninsdeletekey
Root: HKCR; Subkey: "Directory\shell\KraiPlayerPlayFolder\command"; ValueType: string; ValueName: ""; ValueData: """{app}\KRAI_PLAYER.exe"" ""%1"""; Tasks: contextmenu
Root: HKCR; Subkey: "KraiPlayer.MediaFile"; ValueType: string; ValueName: ""; ValueData: "Медиафайл KRAI PLAYER"; Tasks: associate; Flags: uninsdeletekey
Root: HKCR; Subkey: "KraiPlayer.MediaFile\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\KRAI_PLAYER.exe"",0"; Tasks: associate
Root: HKCR; Subkey: "KraiPlayer.MediaFile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\KRAI_PLAYER.exe"" ""%1"""; Tasks: associate
#define AssocExt ".mp4;.mkv;.avi;.mov;.webm;.mp3;.flac;.wav;.aac;.m4a;.ogg;.opus;.wmv;.mpeg;.mpg;.m4v;.ts"
; File associations are registered individually to keep Windows Explorer integration standard.
Root: HKCR; Subkey: ".mp4\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".mkv\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".avi\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".mov\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".webm\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".mp3\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".flac\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".wav\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".aac\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".m4a\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".ogg\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".opus\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".wmv\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".mpeg\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".mpg\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".m4v\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate
Root: HKCR; Subkey: ".ts\OpenWithProgids"; ValueType: string; ValueName: "KraiPlayer.MediaFile"; ValueData: ""; Tasks: associate

[Run]
Filename: "{tmp}\vc_redist.x64.exe"; Parameters: "/install /quiet /norestart"; StatusMsg: "Установка системной библиотеки Microsoft Visual C++..."; Flags: waituntilterminated; Check: not IsVCRedistInstalled
Filename: "{app}\KRAI_PLAYER.exe"; Description: "Запустить KRAI PLAYER"; Flags: nowait postinstall skipifsilent

[Code]
function IsVCRedistInstalled: Boolean;
var Version: String;
begin
  Result := RegQueryStringValue(HKLM64, 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\X64', 'Version', Version);
end;
