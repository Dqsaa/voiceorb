# Installs the VoiceOrb shutdown listener on this Windows PC. Run once, in PowerShell as Administrator:
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\install-shutdown-listener.ps1 -Mac <your-pc-mac>
#
# It:
#   1. gives the network port cabled to the Pi a fixed address, 192.168.77.2 (no gateway: no internet)
#   2. makes a random shared secret (kept where only Administrators and SYSTEM can read it)
#   3. allows that port through the firewall, only from the Pi (192.168.77.1), only on that address
#   4. starts the listener now and at every startup (a scheduled task running as SYSTEM)
# and prints the line to put in the Pi's .env. Safe to run again; the secret stays the same.
#Requires -RunAsAdministrator
param(
    [Parameter(Mandatory)][string]$Mac,  # the PC's port cabled to the Pi (getmac /v), e.g. AA-BB-CC-DD-EE-FF
    [string]$PcIp = "192.168.77.2",
    [string]$PiIp = "192.168.77.1",
    [int]$Port = 47800
)
$ErrorActionPreference = "Stop"
$dir = "$env:ProgramData\VoiceOrb"
$task = "VoiceOrb shutdown listener"

# 1. A fixed address on the cable's port
$nic = Get-NetAdapter -Physical | Where-Object { $_.MacAddress -eq $Mac.ToUpper().Replace(":", "-") }
if (-not $nic) { throw "No network adapter has MAC $Mac. Find yours with 'getmac /v' and pass -Mac." }
Set-NetIPInterface -InterfaceIndex $nic.ifIndex -AddressFamily IPv4 -Dhcp Disabled
if (-not (Get-NetIPAddress -InterfaceIndex $nic.ifIndex -IPAddress $PcIp -ErrorAction SilentlyContinue)) {
    New-NetIPAddress -InterfaceIndex $nic.ifIndex -IPAddress $PcIp -PrefixLength 24 | Out-Null
}
Write-Host "1/4 '$($nic.Name)' ($Mac) has address $PcIp"

# 2. The folder (only SYSTEM and Administrators may change it: the script in it runs as SYSTEM)
New-Item -ItemType Directory -Force -Path $dir | Out-Null
icacls $dir /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null
$secretFile = "$dir\shutdown-secret.txt"
if (-not (Test-Path $secretFile)) {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RNGCryptoServiceProvider]::new().GetBytes($bytes)
    Set-Content -Path $secretFile -Value (-join ($bytes | ForEach-Object { $_.ToString("x2") })) -NoNewline
}
$secret = (Get-Content -Raw $secretFile).Trim()
Copy-Item -Path "$PSScriptRoot\shutdown-listener.ps1" -Destination "$dir\shutdown-listener.ps1" -Force
Write-Host "2/4 Secret and listener are in $dir"

# 3. Firewall: this one port, only from the Pi, only on the cable's address
Remove-NetFirewallRule -DisplayName $task -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName $task -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port `
    -LocalAddress $PcIp -RemoteAddress $PiIp -Profile Any | Out-Null
Write-Host "3/4 Firewall allows TCP $Port from $PiIp to $PcIp"

# 4. Run at startup as SYSTEM, restart it if it ever stops
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument (
    "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden " +
    "-File `"$dir\shutdown-listener.ps1`" -ListenIp $PcIp -PiIp $PiIp -Port $Port")
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $task -Action $action -Trigger (New-ScheduledTaskTrigger -AtStartup) `
    -Settings $settings -User "SYSTEM" -RunLevel Highest -Force | Out-Null
Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName $task
Write-Host "4/4 '$task' is running and starts with Windows"

Write-Host ""
Write-Host "Put this line in the Pi's .env, then restart VoiceOrb (systemctl --user restart voiceorb):"
Write-Host "PC_SHUTDOWN_SECRET=$secret" -ForegroundColor Green
