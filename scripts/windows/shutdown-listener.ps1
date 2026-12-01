# VoiceOrb shutdown listener for the Windows PC.
#
# Waits for "SHUTDOWN <secret>" over the Ethernet cable from the Raspberry Pi, then shuts the
# PC down in 10 seconds (cancel with: shutdown /a). It listens only on the cable's address
# (192.168.77.2), answers only the Pi (192.168.77.1), and needs the shared secret.
#
# Installed by install-shutdown-listener.ps1, which runs it at startup as SYSTEM.
# Log: C:\ProgramData\VoiceOrb\shutdown-listener.log
param(
    [string]$ListenIp = "192.168.77.2",
    [string]$PiIp = "192.168.77.1",
    [int]$Port = 47800,
    [string]$SecretFile = "$env:ProgramData\VoiceOrb\shutdown-secret.txt",
    [string]$LogFile = "$env:ProgramData\VoiceOrb\shutdown-listener.log",
    [switch]$DryRun  # for testing: answer as usual, but don't shut down
)

function Log($message) { Add-Content -Path $LogFile -Value "$(Get-Date -Format s) $message" }

$secret = (Get-Content -Raw $SecretFile).Trim()
$expected = [Text.Encoding]::UTF8.GetBytes("SHUTDOWN $secret")

function Same-Bytes([byte[]]$a, [byte[]]$b) {
    # compares every byte, so the time taken doesn't hint at how much of the secret was right
    $diff = $a.Length -bxor $b.Length
    for ($i = 0; $i -lt [Math]::Min($a.Length, $b.Length); $i++) { $diff = $diff -bor ($a[$i] -bxor $b[$i]) }
    return $diff -eq 0
}

while ($true) {
    try {
        # The cable's address only exists while the cable is connected: keep trying until it does.
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse($ListenIp), $Port)
        $listener.Start()
    } catch {
        Start-Sleep -Seconds 10
        continue
    }
    Log "listening on ${ListenIp}:$Port"
    try {
        while ($true) {
            $client = $listener.AcceptTcpClient()  # sleeps until the Pi connects
            try {
                $remote = $client.Client.RemoteEndPoint.Address.ToString()
                if ($remote -ne $PiIp) { Log "ignored a connection from $remote"; continue }
                $client.ReceiveTimeout = 3000
                $stream = $client.GetStream()
                $reader = [System.IO.StreamReader]::new($stream)
                $writer = [System.IO.StreamWriter]::new($stream)
                $writer.AutoFlush = $true
                $line = $reader.ReadLine()
                if ($line -and (Same-Bytes ([Text.Encoding]::UTF8.GetBytes($line)) $expected)) {
                    $writer.WriteLine("OK")
                    Log "shutdown requested by the Pi"
                    if ($DryRun) { Log "dry run: not shutting down" }
                    else { shutdown.exe /s /t 10 /c "Shutting down: asked by VoiceOrb on the Raspberry Pi." }
                } else {
                    $writer.WriteLine("DENIED")
                    Log "wrong secret from $remote"
                    Start-Sleep -Seconds 2  # slows down guessing
                }
            } catch {
                Log "error: $_"
            } finally {
                $client.Close()
            }
        }
    } catch {
        Log "listener stopped ($_); restarting"
        $listener.Stop()
        Start-Sleep -Seconds 5
    }
}
