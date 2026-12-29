param(
    [string]$AstraApp,
    [string]$MakeNsis,
    [switch]$Check
)
$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$src=Join-Path $root 'hud/dot'
$out=Join-Path $root 'installer/dist/dot'
New-Item -Path $out -ItemType Directory -Force | Out-Null
if (!$AstraApp) {
    $reg=Get-ItemProperty 'HKCU:/Software/Microsoft/Windows/CurrentVersion/Uninstall/Astra_Take_me_away'
    $AstraApp=Join-Path $reg.InstallLocation 'app'
}
$icon=(Resolve-Path -LiteralPath "$AstraApp/_internal/astra.ico").Path
$fw=Join-Path $env:SystemRoot 'Microsoft.NET/Framework64/v4.0.30319'
$refs=@('System','System.Core','System.Xaml','System.Xml','System.Web.Extensions','System.Windows.Forms',
    'WPF/WindowsBase','WPF/PresentationCore','WPF/PresentationFramework') |
    ForEach-Object { '/reference:'+(Join-Path $fw "$_.dll") }

# Embed the exact Astra question without requiring Python at runtime.
$code=Get-Content -Raw -Encoding UTF8 -LiteralPath "$root/hud/astra_watch.py"
$parts=[regex]::Match($code,"(?s)QUESTION = \((.*?)\)\s*QUESTION_PATTERN =")
$template=([regex]::Matches($parts.Groups[1].Value,"'([^']+)'") | ForEach-Object { $_.Groups[1].Value }) -join ''
if (!$template.Contains('{n}')) { throw 'Astra question template changed' }
[IO.File]::WriteAllText("$out\question.txt",$template)
$compiler=@('/nologo','/noconfig','/optimize+','/platform:x64','/codepage:65001','/warnaserror',
    "/win32icon:$icon","/resource:$src\Panel.xaml,panel","/resource:$out\question.txt,question")+
    $refs
$files=@("$src\Panel.cs","$src\DirectSample.cs","$src\LocalScore.cs")
& "$fw/csc.exe" @compiler /target:winexe /main:AstraDot.Panel "/out:$out\AstraDot.exe" @files
if ($LASTEXITCODE) { throw 'AstraDot build failed' }
if ($Check) {
    & "$fw/csc.exe" @compiler /target:exe /main:AstraDot.Checks "/out:$out\DotChecks.exe" @files "$src\Checks.cs"
    if ($LASTEXITCODE) { throw 'Dot checks build failed' }
}
if ($MakeNsis) {
    & $MakeNsis /V2 /INPUTCHARSET UTF8 "/DPRODUCT=$out" "/DICON=$icon" "$PSScriptRoot\Setup.nsi"
    if ($LASTEXITCODE) { throw 'Dot setup build failed' }
}
Write-Output $out
