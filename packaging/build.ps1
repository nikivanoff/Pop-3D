# Build the Windows release of Pop 3D: dist\Pop 3D\ (the app folder) and dist\Pop-3D-Setup-<version>.exe.
#
#   pwsh packaging\build.ps1                       # unsigned, for testing
#   pwsh packaging\build.ps1 -SignScript <path>    # signed release
#
# What it puts together:
#   Pop 3D.exe   a small launcher compiled from launcher.cs with the C# compiler that ships with Windows
#   python\      the official Python from nuget.org (version and hash pinned below), plus requirements.txt
#   app\         pop3d*.py, calibrate.html and the icon
#
# Needs: Inno Setup 6 (winget install JRSoftware.InnoSetup) and internet on the first run (downloads are
# cached in build\cache). -SignScript is a script that signs the files it is given, e.g. a signtool wrapper;
# load its credentials in this shell first. It is called for Pop 3D.exe, the uninstaller and the installer.
# Nothing about the signing identity is stored in this repository.
param(
  [string]$Version = "",
  [string]$SignScript = "",
  [switch]$NoInstaller,
  [switch]$Test   # installer with its own identity, safe to install next to a real Pop 3D
)
$ErrorActionPreference = "Stop"
$PythonVersion = "3.13.17"
$PythonSha256 = "dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5"

$root = Split-Path $PSScriptRoot -Parent
if (-not $Version) { $Version = (Select-String -Path "$root\pop3d.py" -Pattern '^RELEASE = "([\d.]+)"').Matches[0].Groups[1].Value }
if ($Test -and $SignScript) { throw "-Test builds are never signed." }
if ($SignScript) { $SignScript = (Resolve-Path $SignScript).Path }
$cache = "$root\build\cache"
$stage = "$root\dist\Pop 3D"
$py = "$stage\python\python.exe"
Write-Host "== Pop 3D $Version" -ForegroundColor Cyan

# ---- Python
New-Item -ItemType Directory -Force $cache | Out-Null
$nupkg = "$cache\python.$PythonVersion.nupkg"
if (-not (Test-Path $nupkg)) {
  Write-Host "Downloading Python $PythonVersion from nuget.org ..."
  Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/python/$PythonVersion/python.$PythonVersion.nupkg" -OutFile $nupkg
}
if ((Get-FileHash $nupkg -Algorithm SHA256).Hash -ne $PythonSha256) { throw "Python package hash mismatch: delete $nupkg and check `$PythonSha256." }
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
$unpack = "$root\build\python-unpack"
if (Test-Path $unpack) { Remove-Item $unpack -Recurse -Force }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::ExtractToDirectory($nupkg, $unpack)
New-Item -ItemType Directory -Force $stage | Out-Null
Move-Item "$unpack\tools" "$stage\python"
Remove-Item $unpack -Recurse -Force
foreach ($extra in "include", "libs", "Lib\idlelib", "Lib\tkinter", "Lib\turtledemo", "Lib\test") {
  if (Test-Path "$stage\python\$extra") { Remove-Item "$stage\python\$extra" -Recurse -Force }
}
$sig = Get-AuthenticodeSignature $py
if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "CN=Python Software Foundation") { throw "python.exe isn't signed by the Python Software Foundation." }

# ---- the app window's libraries, into the bundled Python
$env:PYTHONNOUSERSITE = "1"; Remove-Item env:PYTHONHOME, env:PYTHONPATH -ErrorAction SilentlyContinue
& $py -m ensurepip | Out-Null
& $py -m pip install --disable-pip-version-check --no-warn-script-location -q -r "$PSScriptRoot\requirements.txt"
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
& $py -c "import webview, clr_loader; print('window libraries ok: pywebview', webview.__version__ if hasattr(webview, '__version__') else '')"
if ($LASTEXITCODE -ne 0) { throw "the app window's libraries don't import" }
Get-ChildItem "$stage\python" -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
# pip writes command stubs into Scripts\ with this PC's build path inside them; nothing uses them
if (Test-Path "$stage\python\Scripts") { Remove-Item "$stage\python\Scripts" -Recurse -Force }
$leak = Get-ChildItem $stage -Recurse -File | Select-String -SimpleMatch -List $root | Select-Object -First 3
if ($leak) { throw "the build folder's path is written inside: $($leak.Path -join ', ')" }

# ---- the app
New-Item -ItemType Directory -Force "$stage\app\assets" | Out-Null
Copy-Item "$root\pop3d.py", "$root\pop3d_app.py", "$root\pop3d_run.py", "$root\pop3d_sample.py", "$root\pop3d_glasses.py", "$root\calibrate.html" "$stage\app"
Copy-Item "$root\assets\pop3d.ico", "$root\assets\calibrate-clip.mp4" "$stage\app\assets"
Copy-Item "$root\README.txt", "$root\LICENSE", "$root\NOTICE" $stage

# ---- the launcher
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) { throw "C# compiler not found at $csc" }
$src = "$root\build\launcher.cs"
(Get-Content "$PSScriptRoot\launcher.cs" -Raw).Replace("@VERSION@", $Version) | Set-Content $src -Encoding UTF8
& $csc /nologo /target:winexe /optimize+ /platform:anycpu "/win32icon:$root\assets\pop3d.ico" /r:System.Windows.Forms.dll "/out:$stage\Pop 3D.exe" $src
if ($LASTEXITCODE -ne 0) { throw "launcher build failed" }
if ($SignScript) { & $SignScript "$stage\Pop 3D.exe" }

# ---- the installer
$setup = "$root\dist\Pop-3D-Setup-$Version.exe"
if (-not $NoInstaller) {
  $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
  if (-not $iscc) { throw "Inno Setup 6 not found: winget install JRSoftware.InnoSetup" }
  $isccArgs = @("/Qp", "/DAppVersion=$Version")
  if ($Test) { $isccArgs += "/DTestBuild"; $setup = $setup.Replace(".exe", "-test.exe") }
  if ($SignScript) {
    # Inno calls this for the uninstaller and for the finished installer
    $shell = (Get-Process -Id $PID).Path
    $isccArgs += "/DSign", "/Spopsign=`$q$shell`$q -NoProfile -ExecutionPolicy Bypass -File `$q$SignScript`$q `$f"
  }
  # antivirus scanning the half-written installer can make the first try fail, so try up to three times
  foreach ($try in 1..3) {
    & $iscc @isccArgs "$PSScriptRoot\pop3d.iss"
    if ($LASTEXITCODE -eq 0) { break }
    if ($try -eq 3) { throw "installer build failed" }
    Start-Sleep -Seconds 3
  }
}

# ---- report
$made = @("$stage\Pop 3D.exe") + $(if (-not $NoInstaller) { $setup })
foreach ($f in $made) {
  $s = Get-AuthenticodeSignature $f
  "{0}  {1:N1} MB  signature: {2} {3}" -f (Split-Path $f -Leaf), ((Get-Item $f).Length / 1MB), $s.Status, $s.SignerCertificate.Subject
  if ($SignScript -and ($s.Status -ne "Valid" -or -not $s.TimeStamperCertificate)) { throw "$f isn't properly signed and timestamped" }
}
"app folder: {0:N0} MB in {1} files" -f ((Get-ChildItem $stage -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), (Get-ChildItem $stage -Recurse -File).Count
if (-not $NoInstaller) { "sha256 " + (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower() + "  " + (Split-Path $setup -Leaf) }
