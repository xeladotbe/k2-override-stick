# Installs or updates k2-overrides over SSH (Windows 10/11). The USB stick has to be in the printer.
# Usage: irm https://github.com/xeladotbe/k2-override-stick/releases/latest/download/install.ps1 | iex
#    or: powershell -ExecutionPolicy Bypass -File install.ps1 [-Printer <ip>] [-Version v0.9.0-beta.2] [-Zip <file>]
# The environment variable K2_SSH_PASSWORD skips the password question.
param([string]$Printer, [string]$Version, [string]$Zip)

# A block of its own: with "irm | iex" everything else would change the user's session.
$Install = {
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$DefaultPassword = 'creality_2024'
$Releases = 'https://github.com/xeladotbe/k2-override-stick/releases'

function Stop-Install([string]$Message) {
    throw $Message
}

$Ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
if (-not (Test-Path $Ssh)) {
    $found = Get-Command ssh.exe -ErrorAction SilentlyContinue
    if (-not $found) { Stop-Install 'ssh is missing. Install "OpenSSH Client" in the Windows optional features.' }
    $Ssh = $found.Source
}
$Tar = Join-Path $env:SystemRoot 'System32\tar.exe'
if (-not (Test-Path $Tar)) { Stop-Install 'tar.exe is missing, Windows 10 1803 or newer is needed.' }

if (-not $Printer) { $Printer = (Read-Host 'Printer IP address').Trim() }
if ($Printer -notmatch '^[A-Za-z0-9][A-Za-z0-9.:_-]*$') { Stop-Install "'$Printer' is not a valid address." }

$OldPassword = $env:K2_SSH_PASSWORD
if (-not $env:K2_SSH_PASSWORD) {
    $secure = Read-Host "SSH password for root [$DefaultPassword]" -AsSecureString
    $env:K2_SSH_PASSWORD = (New-Object Net.NetworkCredential('', $secure)).Password
    if (-not $env:K2_SSH_PASSWORD) { $env:K2_SSH_PASSWORD = $DefaultPassword }
}

$Remote = @'
#!/bin/sh
# Runs on the printer, from the unpacked folder in /tmp.
HERE="$(cd "$(dirname "$0")" && pwd)"
STICK=/mnt/exUDISK
cd /
trap 'rm -rf "$HERE"' EXIT

if ! grep -q " $STICK " /proc/mounts; then
    echo "No USB stick found in the printer. Plug one in (FAT32 or exFAT) and start again."
    exit 10
fi

echo "Copying the files to the stick ..."
rm -f "$HERE/k2-overrides/00_user_config.cfg"
if ! mkdir -p "$STICK/k2-overrides" || ! cp -r "$HERE/k2-overrides/." "$STICK/k2-overrides/"; then
    echo "Could not write to the stick. Is it full or write-protected?"
    exit 11
fi
sync

echo "Running the bootstrap, this takes up to a minute ..."
mark="installer run $$ $(date +%s)"
logger -t k2-overrides "$mark"
sh "$STICK/k2-overrides/scripts/bootstrap.sh"
log=$(logread | grep k2-overrides | sed -n "/$mark/,\$p" | sed 1d)
echo "$log"
echo "$log" | grep -q "Overrides active" || exit 12
'@

$Work = Join-Path ([IO.Path]::GetTempPath()) ('k2-install-' + [guid]::NewGuid())
$Files = Join-Path $Work 'files'
New-Item -ItemType Directory $Files | Out-Null
try {
    $ZipFile = Join-Path $Work 'k2.zip'
    if ($Zip) {
        Copy-Item -LiteralPath $Zip $ZipFile
    } else {
        $url = "$Releases/latest/download/k2-overrides.zip"
        if ($Version) { $url = "$Releases/download/$Version/k2-overrides.zip" }
        Write-Host "Downloading $url"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        try { Invoke-WebRequest -UseBasicParsing $url -OutFile $ZipFile }
        catch { Stop-Install "Download failed: $($_.Exception.Message)" }
    }
    Expand-Archive -LiteralPath $ZipFile -DestinationPath $Files
    if (-not (Test-Path (Join-Path $Files 'k2-overrides\scripts\bootstrap.sh'))) {
        Stop-Install 'The ZIP does not contain k2-overrides.'
    }
    [IO.File]::WriteAllText((Join-Path $Files 'remote.sh'), $Remote.Replace("`r", '') + "`n")

    # ssh takes no password as an argument, it asks this helper instead.
    $AskPass = Join-Path $Work 'askpass.cmd'
    [IO.File]::WriteAllText($AskPass,
        "@powershell -NoProfile -Command `"[Console]::Out.Write(`$env:K2_SSH_PASSWORD)`"`r`n")
    $env:SSH_ASKPASS = $AskPass
    $env:SSH_ASKPASS_REQUIRE = 'force'

    $TarFile = Join-Path $Work 'k2.tar'
    & $Tar --format ustar -C $Files -cf $TarFile remote.sh k2-overrides
    if ($LASTEXITCODE -ne 0) { Stop-Install 'Could not pack the files.' }

    $sshVersion = (Get-Item $Ssh).VersionInfo
    if ($sshVersion.FileMajorPart -lt 8 -or ($sshVersion.FileMajorPart -eq 8 -and $sshVersion.FileMinorPart -lt 6)) {
        Write-Host "Your ssh is older than 8.6 and asks for the password itself, please enter it again (default: $DefaultPassword)."
    }
    Write-Host "Connecting to $Printer ..."
    $command = 'd=/tmp/k2-overrides-install && rm -rf $d && mkdir $d && tar -xf - -C $d && sh $d/remote.sh'
    $sshArgs = "-o StrictHostKeyChecking=accept-new -o NumberOfPasswordPrompts=1 -o ConnectTimeout=10 -o ServerAliveInterval=15 -o IdentityAgent=none root@$Printer `"$command`""
    # A file as stdin: a PowerShell pipe would damage the binary data.
    $process = Start-Process $Ssh $sshArgs -NoNewWindow -Wait -PassThru -RedirectStandardInput $TarFile
    switch ($process.ExitCode) {
        0 { Write-Host 'Done. Next step: the slicer, see https://github.com/xeladotbe/k2-override-stick/blob/main/docs/quick-start.md#3-set-up-the-slicer' -ForegroundColor Green }
        255 { Stop-Install "No SSH connection. Is root access enabled, are address and password right? After a factory reset, 'ssh-keygen -R $Printer' removes the printer's old key." }
        12 { Stop-Install 'The overrides are not active, the messages above say why.' }
        default { Stop-Install "The installation did not finish (code $($process.ExitCode)), see above." }
    }
} finally {
    $env:K2_SSH_PASSWORD = $OldPassword
    $env:SSH_ASKPASS = $null
    $env:SSH_ASKPASS_REQUIRE = $null
    Remove-Item -Recurse -Force $Work -ErrorAction SilentlyContinue
}
}

try { & $Install }
catch {
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    # exit would close the window of someone who used "irm | iex".
    if ($PSCommandPath) { exit 1 }
}
