# Collect every engine listed in engines.json into axiom-studio\engines\<id> for the installer (runs on the Windows build runner)
# Every download is checked against a sha256: the pinned value in engines.json and, for GitHub assets, GitHub's own digest
param(
    [string]$WslRootfsDir = "",       # folder with the downloaded Linux root file system parts and SHA256SUMS (empty = no WSL engines)
    [switch]$AllowUnpinned,           # allow downloads that have no known checksum yet (the computed one is recorded as UNPINNED)
    [string]$Only = ""                # comma-separated engine ids to bundle (empty = all), for quick local runs
)
$ErrorActionPreference = "Stop"  # stop on the first unhandled error
$ProgressPreference = "SilentlyContinue"  # Invoke-WebRequest is very slow with its progress bar
$here = $PSScriptRoot  # packaging folder
$root = [IO.Path]::GetFullPath((Join-Path $here "..\engines"))  # axiom-studio\engines
$work = Join-Path ([IO.Path]::GetTempPath()) "axiom-bundle"  # downloads and unpacking
New-Item -ItemType Directory -Force $root, $work | Out-Null  # make both folders
$manifest = Get-Content -Raw (Join-Path $here "engines.json") | ConvertFrom-Json  # what to bundle
$headers = @{ "User-Agent" = "axiom-studio-build" }  # GitHub API wants a user agent
if ($env:GH_TOKEN) { $headers["Authorization"] = "Bearer $env:GH_TOKEN" }  # avoid API rate limits in CI
$bundled = @()  # one record per engine for BUNDLED.json and the notices

function Get-Sha256($path) {  # sha256 of a file, lower case
    return (Get-FileHash -Algorithm SHA256 $path).Hash.ToLower()  # hash
}

function Get-Engine($e) {  # download one engine's file and verify it; returns @{file; sha256; url; version; pinned}
    $d = $e.download  # download description
    $version = $e.version  # version from the manifest (may be "latest")
    $expected = @()  # checksums the file must match
    if ($e.sha256) { $expected += $e.sha256.ToLower() }  # pinned in engines.json
    if ($d.kind -eq "github") {  # GitHub release asset
        $api = if ($d.tag -eq "latest") { "https://api.github.com/repos/$($d.repo)/releases/latest" } else { "https://api.github.com/repos/$($d.repo)/releases/tags/$($d.tag)" }  # release API URL
        $rel = Invoke-RestMethod -Headers $headers $api  # release details
        $asset = $rel.assets | Where-Object { $_.name -like $d.asset } | Select-Object -First 1  # matching asset
        if (-not $asset) { throw "$($e.id): no asset like '$($d.asset)' in $($d.repo) $($rel.tag_name)" }  # stop with a clear message
        $url = $asset.browser_download_url  # download URL
        $file = Join-Path $work $asset.name  # local file
        $version = $rel.tag_name  # real version
        if ($asset.digest -and $asset.digest -like "sha256:*") { $expected += $asset.digest.Substring(7).ToLower() }  # GitHub's own sha256 of the asset
    } elseif ($d.kind -eq "url") {  # plain URL
        $url = $d.url  # download URL
        $file = Join-Path $work $d.file  # local file
    } else {  # choco and anything else is handled by the caller
        return $null  # nothing downloaded here
    }
    if (-not (Test-Path $file)) { curl.exe -sSfL --retry 3 -o $file $url; if ($LASTEXITCODE) { throw "$($e.id): download failed ($url)" } }  # download once
    $got = Get-Sha256 $file  # checksum of what we got
    $pinned = $expected.Count -gt 0  # any checksum to compare with?
    foreach ($want in ($expected | Select-Object -Unique)) {  # every known checksum must match
        if ($got -ne $want) { throw "$($e.id): CHECKSUM MISMATCH for $url (expected $want, got $got)" }  # never ship a changed file
    }
    if (-not $pinned -and -not $AllowUnpinned) { throw "$($e.id): no checksum known for $url (got $got). Pin it in engines.json or pass -AllowUnpinned." }  # refuse unknown files by default
    if (-not $pinned) { Write-Warning "$($e.id): UNPINNED download $url sha256 $got (pin it in engines.json)" }  # loud note in the build log
    return @{ file = $file; sha256 = $got; url = $url; version = $version; pinned = $pinned }  # record
}

function Expand-Engine($e, $file) {  # unpack or silently install into a fresh staging folder; returns the folder
    $stage = Join-Path $work "stage-$($e.id)"  # staging folder
    if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }  # start clean
    New-Item -ItemType Directory -Force $stage | Out-Null  # make it
    switch ($e.unpack) {  # how to get the files out
        "7z"   { 7z x -y "-o$stage" $file | Out-Null; if ($LASTEXITCODE) { throw "$($e.id): 7z failed" } }  # 7-Zip archive
        "zip"  { 7z x -y "-o$stage" $file | Out-Null; if ($LASTEXITCODE) { throw "$($e.id): unzip failed" } }  # zip (7-Zip handles long paths better than Expand-Archive)
        "nsis" {  # NSIS silent install into the staging folder
            $silent = if ($e.silent_args) { $e.silent_args } else { "/S" }  # per-engine switches (KiCad needs /allusers, else its UAC plugin exits 666660)
            $p = Start-Process -Wait -PassThru -FilePath $file -ArgumentList "$silent /D=$stage"  # /D must be last and unquoted
            if ($p.ExitCode) { throw "$($e.id): installer exit $($p.ExitCode)" }  # stop on failure
        }
        default { throw "$($e.id): unknown unpack '$($e.unpack)'" }  # manifest error
    }
    return $stage  # unpacked files
}

function Resolve-From($stage, $from) {  # folder inside the staging folder that a copy rule names
    if ($from -eq ".") { return $stage }  # the whole thing
    if ($from -eq "*") {  # strip one top folder if the archive has exactly one
        $items = @(Get-ChildItem $stage)  # top-level entries
        if ($items.Count -eq 1 -and $items[0].PSIsContainer) { return $items[0].FullName }  # the single folder
        return $stage  # no single top folder: use the root
    }
    return Join-Path $stage $from  # a named sub-folder
}

function Copy-Rules($e, $src) {  # apply the manifest copy rules into engines\<id>
    $dest = Join-Path $root $e.id  # engines\<id>
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }  # replace an older copy
    foreach ($c in $e.copies) {  # each rule
        $from = Resolve-From $src $c.from  # source folder
        $to = if ($c.to) { Join-Path $dest $c.to } else { $dest }  # target folder
        New-Item -ItemType Directory -Force $to | Out-Null  # make it
        robocopy $from $to /E /NFL /NDL /NJH /NJS /NP | Out-Null  # copy everything (robocopy handles long paths)
        if ($LASTEXITCODE -ge 8) { throw "$($e.id): copy from $from failed (robocopy $LASTEXITCODE)" }  # 0-7 mean success
        $global:LASTEXITCODE = 0  # robocopy's 1 = "copied files" is success
    }
    return $dest  # final folder
}

function Get-FolderBytes($path) {  # size of a folder
    return (Get-ChildItem -Recurse -File $path -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum  # total bytes
}

$want = if ($Only) { $Only.Split(",") } else { @() }  # optional filter
foreach ($e in $manifest.engines) {  # each engine
    if ($want.Count -and $want -notcontains $e.id) { continue }  # filtered out
    Write-Host "=== $($e.id): $($e.title)"  # build log heading
    try {  # optional engines may fail without stopping the build
        if ($e.download.kind -eq "choco") {  # Chocolatey package (choco verifies the package checksum itself)
            choco install -y --no-progress $e.download.package | Out-Null  # install on the runner
            if ($LASTEXITCODE) { throw "$($e.id): choco install failed" }  # stop
            $ver = ((choco list --exact $e.download.package --limit-output) -split "\|")[1]  # installed version
            $rec = @{ file = ""; sha256 = "checked by Chocolatey"; url = "https://community.chocolatey.org/packages/$($e.download.package)/$ver"; version = $ver; pinned = $true }  # record
            $dest = Copy-Rules $e $e.download.path  # copy from its install folder
        } else {  # downloaded file
            $rec = Get-Engine $e  # download and verify
            $stage = Expand-Engine $e $rec.file  # unpack
            $dest = Copy-Rules $e $stage  # copy into engines\<id>
            Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue  # free disk space
            Remove-Item -Force $rec.file -ErrorAction SilentlyContinue  # free disk space
        }
        $bytes = Get-FolderBytes $dest  # installed size
        $bundled += [ordered]@{ id = $e.id; title = $e.title; version = $rec.version; licence = $e.licence; homepage = $e.homepage; source = $e.source; used_by = $e.used_by; url = $rec.url; sha256 = $rec.sha256; pinned = $rec.pinned; bytes = $bytes; status = "bundled" }  # record
        Write-Host ("    bundled {0} ({1:N0} MB, sha256 {2})" -f $rec.version, ($bytes / 1MB), $rec.sha256)  # log line
    } catch {  # this engine failed
        if ($e.required) { throw }  # required: stop the build
        Write-Warning "$($e.id) NOT bundled: $_"  # optional: note it
        $bundled += [ordered]@{ id = $e.id; title = $e.title; version = $e.version; licence = $e.licence; homepage = $e.homepage; source = $e.source; used_by = $e.used_by; url = ""; sha256 = ""; pinned = $false; bytes = 0; status = "NOT bundled: $_" }  # record the failure
    }
}

if ($WslRootfsDir) {  # Linux engines for WSL 2
    Write-Host "=== wsl: $($manifest.wsl.title)"  # build log heading
    $sums = Get-Content (Join-Path $WslRootfsDir "SHA256SUMS")  # "hash  file" lines written by the Linux build job
    foreach ($line in $sums) {  # check every part
        $hash, $name = $line -split "\s+\*?", 2  # split hash and file name
        $got = Get-Sha256 (Join-Path $WslRootfsDir $name)  # actual hash
        if ($got -ne $hash.ToLower()) { throw "wsl: CHECKSUM MISMATCH for $name" }  # stop on a damaged download
    }
    $wslDir = Join-Path $root "wsl"  # engines\wsl
    New-Item -ItemType Directory -Force "$wslDir\rootfs", "$wslDir\bin" | Out-Null  # folders
    $tar = Join-Path "$wslDir\rootfs" "axiom-wsl.tar.gz"  # joined file
    $out = [IO.File]::Create($tar)  # write the parts back into one file
    foreach ($part in (Get-ChildItem (Join-Path $WslRootfsDir "axiom-wsl.tar.gz.part*") | Sort-Object Name)) {  # parts in order
        $in = [IO.File]::OpenRead($part.FullName); $in.CopyTo($out); $in.Close()  # append the part
    }
    $out.Close()  # done joining
    $info = Get-Content -Raw (Join-Path $WslRootfsDir "rootfs-info.json") | ConvertFrom-Json  # size and checksum of the whole file
    if ((Get-Sha256 $tar) -ne $info.sha256) { throw "wsl: joined root file system checksum mismatch" }  # verify the join
    Copy-Item (Join-Path $WslRootfsDir "rootfs-info.json") "$wslDir\rootfs\rootfs-info.json"  # the setup window reads it
    Copy-Item (Join-Path $WslRootfsDir "WSL_PACKAGES.txt") "$wslDir\WSL_PACKAGES.txt"  # package list for the notices
    foreach ($tool in $manifest.wsl.tools) {  # one Windows wrapper per Linux tool
        $cmd = "@echo off`r`n" + "rem Runs '$tool' inside the AxiomStudio WSL 2 distro; /opt/axiom/run turns Windows paths in the arguments into /mnt/c paths`r`n" + "wsl.exe -d AxiomStudio --cd `"%CD%`" --exec /opt/axiom/run $tool %*`r`n" + "rem The exit code of the Linux tool is passed back to the caller`r`n" + "exit /b %ERRORLEVEL%`r`n"  # wrapper text
        Set-Content -NoNewline -Encoding ascii "$wslDir\bin\$tool.cmd" $cmd  # engines\wsl\bin\<tool>.cmd
    }
    $bundled += [ordered]@{ id = "wsl"; title = $manifest.wsl.title; version = $info.created; licence = $manifest.wsl.licence; homepage = $manifest.wsl.homepage; source = "Ubuntu and ROS 2 apt archives (deb-src)"; used_by = $manifest.wsl.used_by; url = "built by .github/workflows/axiom-release.yml from packaging/wsl/Dockerfile"; sha256 = $info.sha256; pinned = $true; bytes = (Get-Item $tar).Length; status = "bundled" }  # record
}

Copy-Item (Join-Path $here "engines.json") (Join-Path $root "engines.json")  # self-check reads the bundled manifest
$bundled | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 (Join-Path $root "BUNDLED.json")  # machine-readable list
$bundled | ForEach-Object { "{0,-12} {1,-14} {2,10:N0} MB  {3}" -f $_.id, $_.version, ($_.bytes / 1MB), $_.status } | Set-Content (Join-Path $root "BUNDLED.txt")  # readable list (kept from the first installer)
Get-Content (Join-Path $root "BUNDLED.txt")  # show it in the build log
