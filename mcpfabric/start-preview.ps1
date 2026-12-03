$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$modId = ((Select-String -Path (Join-Path $projectRoot 'gradle.properties') -Pattern '^mod_id=' | Select-Object -First 1).Line -split '=')[1].Trim()
$runDirectory = Join-Path $projectRoot 'run/mcpfabricPreview'
$pidFile = Join-Path $runDirectory 'mcpfabric-preview.pid'
$logs = Join-Path $projectRoot 'build/mcpfabricPreview'
New-Item -ItemType Directory -Force $logs | Out-Null

# Identify preview clients by their run-config marker, not by the NeoForge version: the pin moves
# and a version that no longer matches would let a second client start alongside the first.
function Get-McpfabricPreviewProcesses {
    Get-CimInstance Win32_Process | Where-Object {
        $_.Name -eq 'java.exe' -and
        $_.CommandLine -like '*net.neoforged.fml.startup.Client*' -and
        $_.CommandLine -like "*$projectRoot\build*classes*java*main*" -and
        $_.CommandLine -like "*$modId.dev_preview=true*"
    }
}

# A launcher that is still starting up holds the build lock and would deadlock against a second one.
# 必须按本检出过滤：三个检出各有自己的 runClient，按关键字匹配会把别人的启动算成"我自己有一份在跑"，
# 于是这边永远起不来（真实撞过：家具mod2 的 runClient 让家具mod 的启动直接拒绝）。
function Get-McpfabricPreviewLaunchers {
    Get-CimInstance Win32_Process | Where-Object {
        $_.CommandLine -like '*runClient*' -and $_.CommandLine -like '*mcpfabricPreview=true*' -and
        $_.CommandLine -like "*$projectRoot\*"
    }
}

if (Test-Path $pidFile) {
    $oldPid = [int](Get-Content -LiteralPath $pidFile -Raw).Trim()
    $old = Get-CimInstance Win32_Process -Filter "ProcessId=$oldPid" -ErrorAction SilentlyContinue
    if ($old -and $old.CommandLine -like '*net.neoforged.fml.startup.Client*' -and
        $old.CommandLine -like "*$projectRoot\build*classes*java*main*" -and
        $old.CommandLine -like "*$modId.dev_preview=true*") {
        throw "The isolated MCPFabric preview client is already running (PID $oldPid)."
    }
    Remove-Item -LiteralPath $pidFile
}
$existing = @(Get-McpfabricPreviewProcesses)
if ($existing.Count -gt 0) {
    $pids = ($existing | ForEach-Object { $_.ProcessId }) -join ', '
    throw "Found an existing isolated preview client (PID $pids); refusing to start a duplicate. Run stop-preview first."
}
$launchers = @(Get-McpfabricPreviewLaunchers)
if ($launchers.Count -gt 0) {
    $pids = ($launchers | ForEach-Object { $_.ProcessId }) -join ', '
    throw "A preview launch is still running (PID $pids); two launchers on one project deadlock on the build lock. Wait for it or stop it first."
}

Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class McpPreviewWindow {
    [DllImport("user32.dll")]
    public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")]
    public static extern bool IsIconic(IntPtr hWnd);
}
'@

$wrapper = Join-Path $projectRoot 'gradlew.bat'
$stdout = Join-Path $logs 'gradle.stdout.log'
$stderr = Join-Path $logs 'gradle.stderr.log'
$gameLog = Join-Path $runDirectory 'logs/latest.log'
# The preview client never needs a network fetch: every dependency is already in the Gradle cache,
# and leaving it online only lets NeoGradle block on piston-meta when the host has no proxy running.
$gradle = Start-Process -FilePath $wrapper `
    -ArgumentList @('runClient', '-PmcpfabricPreview=true', '--console=plain', '--offline') `
    -WorkingDirectory $projectRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput $stdout `
    -RedirectStandardError $stderr `
    -PassThru

$deadline = (Get-Date).AddMinutes(20)
while ((Get-Date) -lt $deadline) {
    $candidates = @(Get-McpfabricPreviewProcesses)
    foreach ($candidate in $candidates) {
        $game = Get-Process -Id $candidate.ProcessId -ErrorAction SilentlyContinue
        $gameLogInfo = Get-Item -LiteralPath $gameLog -ErrorAction SilentlyContinue
        $titleScreenReady = $gameLogInfo -and $gameLogInfo.LastWriteTime -gt $game.StartTime -and
            (Select-String -Path $gameLog -Pattern 'Created: \d+x\d+x\d+ jei:textures/atlas/gui\.png-atlas' -Quiet)
        if ($game -and $game.MainWindowHandle -ne [IntPtr]::Zero -and $titleScreenReady) {
            Set-Content -LiteralPath $pidFile -Value $game.Id -Encoding ascii
            # Do not minimize the loading splash; wait until Minecraft has completed
            # its initial atlas reload while still in the title screen.
            [void][McpPreviewWindow]::ShowWindowAsync($game.MainWindowHandle, 6)
            Start-Sleep -Milliseconds 250
            if (-not [McpPreviewWindow]::IsIconic($game.MainWindowHandle)) {
                Stop-Process -Id $game.Id -Force
                Remove-Item -LiteralPath $pidFile
                throw 'Could not minimize the preview window safely; the preview client was stopped.'
            }
            [pscustomobject]@{
                clientPid = $game.Id
                gradlePid = $gradle.Id
                runDirectory = $runDirectory
                windowMinimized = $true
                audioMuted = $true
                log = $stdout
            } | ConvertTo-Json -Compress
            exit 0
        }
    }
    $gradle.Refresh()
    if ($gradle.HasExited) {
        foreach ($candidate in (Get-McpfabricPreviewProcesses)) {
            Stop-Process -Id $candidate.ProcessId -Force -ErrorAction SilentlyContinue
        }
        $tail = if (Test-Path $stderr) { (Get-Content $stderr -Tail 30) -join "`n" } else { '' }
        throw "Gradle exited before the Minecraft window was ready. See $stdout and $stderr. $tail"
    }
    Start-Sleep -Milliseconds 250
}
foreach ($candidate in (Get-McpfabricPreviewProcesses)) {
    Stop-Process -Id $candidate.ProcessId -Force -ErrorAction SilentlyContinue
}
if ($gradle -and -not $gradle.HasExited) { Stop-Process -Id $gradle.Id -Force -ErrorAction SilentlyContinue }
throw "Timed out waiting for the isolated client window. See $stdout and $stderr."
