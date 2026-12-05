# Collect the open-source engines into axiom-studio\engines\<name>\bin so the installer ships them (run on the Windows build runner)
$ErrorActionPreference = "Stop"  # stop on the first error inside a required step
$root = Join-Path $PSScriptRoot "..\engines"  # engines folder next to dist
New-Item -ItemType Directory -Force $root | Out-Null  # make it
$tmp = $env:RUNNER_TEMP  # download folder
$report = @()  # what was bundled

# ngspice program and shared library (official SourceForge builds)
curl.exe -sSL -o "$tmp\ng.7z" "https://sourceforge.net/projects/ngspice/files/ng-spice-rework/47/ngspice-47_64.7z/download"  # program
curl.exe -sSL -o "$tmp\ngdll.7z" "https://sourceforge.net/projects/ngspice/files/ng-spice-rework/47/ngspice-47_dll_64.7z/download"  # library
7z x -y "-o$tmp\ng" "$tmp\ng.7z" | Out-Null  # unpack program
7z x -y "-o$tmp\ngdll" "$tmp\ngdll.7z" | Out-Null  # unpack library
Copy-Item -Recurse "$tmp\ng\Spice64" "$root\ngspice"  # engines\ngspice\bin\ngspice_con.exe
New-Item -ItemType Directory -Force "$root\ngspice-dll" | Out-Null  # library folder
Copy-Item -Recurse "$tmp\ngdll\Spice64_dll\dll-vs" "$root\ngspice-dll\bin"  # engines\ngspice-dll\bin\ngspice.dll
Copy-Item -Recurse "$tmp\ngdll\Spice64_dll\lib" "$root\ngspice-dll\lib"  # code models next to it
$report += "ngspice 47"  # note it

# Arm GNU Toolchain (GCC and GDB) from the toolchain action already on PATH
$gcc = (Get-Command arm-none-eabi-gcc).Source  # compiler path
$armRoot = Split-Path (Split-Path $gcc)  # toolchain root
Copy-Item -Recurse $armRoot "$root\arm-gcc"  # engines\arm-gcc\bin\arm-none-eabi-gcc.exe
$report += "Arm GNU Toolchain from $armRoot"  # note it

# OpenOCD (xPack build, latest release from GitHub)
$rel = Invoke-RestMethod -Headers @{Authorization = "Bearer $env:GH_TOKEN"} "https://api.github.com/repos/xpack-dev-tools/openocd-xpack/releases/latest"  # latest release
$asset = $rel.assets | Where-Object { $_.name -like "*win32-x64.zip" } | Select-Object -First 1  # Windows zip
curl.exe -sSL -o "$tmp\openocd.zip" $asset.browser_download_url  # download
Expand-Archive -Force "$tmp\openocd.zip" "$tmp\openocd"  # unpack
$ocdDir = Get-ChildItem "$tmp\openocd" -Directory | Select-Object -First 1  # xpack-openocd-<version>
Copy-Item -Recurse $ocdDir.FullName "$root\openocd"  # engines\openocd\bin\openocd.exe
$report += "OpenOCD $($rel.tag_name)"  # note it

# QEMU (installed by Chocolatey; all its files sit in one folder)
choco install -y --no-progress qemu | Out-Null  # install
New-Item -ItemType Directory -Force "$root\qemu" | Out-Null  # folder
Copy-Item -Recurse "C:\Program Files\qemu" "$root\qemu\bin"  # engines\qemu\bin\qemu-system-arm.exe
$report += "QEMU (Chocolatey)"  # note it

# sigrok-cli (official installer; optional, the built-in decoders work without it)
try {  # sigrok.org can be down
    curl.exe -sSL -o "$tmp\sigrok.exe" "https://sigrok.org/download/binary/sigrok-cli/sigrok-cli-0.7.2-x86_64-installer.exe"  # download
    Start-Process -Wait -FilePath "$tmp\sigrok.exe" -ArgumentList "/S"  # silent install
    New-Item -ItemType Directory -Force "$root\sigrok" | Out-Null  # folder
    Copy-Item -Recurse "C:\Program Files\sigrok\sigrok-cli" "$root\sigrok\bin"  # engines\sigrok\bin\sigrok-cli.exe
    $report += "sigrok-cli 0.7.2"  # note it
} catch { $report += "sigrok-cli NOT bundled: $_" }  # say so

$report | Set-Content "$root\BUNDLED.txt"  # list of bundled engines, installed with the app
$report  # show in the build log
