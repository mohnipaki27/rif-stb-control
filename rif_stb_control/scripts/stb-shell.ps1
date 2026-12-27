param(
    [Parameter(Mandatory = $true)][string]$Serial,
    [string]$Mode = "auto",
    [string]$DeviceName = "STB Android",
    [string]$AdbBin = "adb"
)

$Host.UI.RawUI.WindowTitle = "RIF STB Control — $DeviceName ($Serial)"
Clear-Host

Write-Host "──────────────────────────────────────────────────────────────────" -ForegroundColor DarkGray
Write-Host -NoNewline "  RIF STB Control" -ForegroundColor White
Write-Host -NoNewline "  •  " -ForegroundColor DarkGray
Write-Host "Developed by Ruang Rifai" -ForegroundColor Cyan
Write-Host -NoNewline "  Perangkat: " -ForegroundColor DarkGray
Write-Host -NoNewline "$DeviceName" -ForegroundColor White
Write-Host -NoNewline "  │  " -ForegroundColor DarkGray
Write-Host "$Serial" -ForegroundColor Cyan
Write-Host "  Perintah cepat: ll  •  ts status  •  df -h  •  top  •  exit" -ForegroundColor DarkGray
Write-Host "──────────────────────────────────────────────────────────────────" -ForegroundColor DarkGray
Write-Host ""

& $AdbBin connect $Serial *> $null
$state = (& $AdbBin -s $Serial get-state 2>$null)
if ($LASTEXITCODE -ne 0 -or $state -notmatch "device") {
    Write-Host "Gagal terhubung ke $Serial." -ForegroundColor Red
    Write-Host "Pastikan STB menyala dan koneksi Wi-Fi / LAN / Tailscale aktif." -ForegroundColor DarkGray
    Read-Host "Tekan Enter untuk menutup"
    exit 1
}

$useRoot = $false
if ($Mode -eq "root" -or $Mode -eq "auto") {
    $rootCheck = (& $AdbBin -s $Serial shell "su -c id 2>/dev/null" 2>$null) -join "`n"
    if ($rootCheck -match "uid=0") {
        $useRoot = $true
    }
}

$mkshrc = @'
export TERM=xterm-256color
export HOME=/data/local/tmp
alias ll="ls -la"
if [ -x /data/adb/tailscale/tailscale ]; then
  alias ts="/data/adb/tailscale/tailscale --socket=/data/adb/tailscale/tailscaled.sock"
fi
ESC=$(printf "\033")
if [ "$(id -u)" = "0" ]; then
  PS1="${ESC}[1;37mrif-stb${ESC}[90m:${ESC}[1;36m\$PWD ${ESC}[1;32m# ${ESC}[0m"
else
  PS1="${ESC}[1;37mrif-stb${ESC}[90m:${ESC}[1;36m\$PWD ${ESC}[90m\$ ${ESC}[0m"
fi
'@

$b64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes(($mkshrc -replace "`r`n", "`n")))
& $AdbBin -s $Serial shell "echo '$b64' | base64 -d > /data/local/tmp/.rif_mkshrc" *> $null

if ($useRoot) {
    Write-Host "[ROOT Magisk aktif]" -ForegroundColor Green
    Write-Host ""
    & $AdbBin -s $Serial shell -t 'su -c "ENV=/data/local/tmp/.rif_mkshrc TERM=xterm-256color /system/bin/sh -i"'
} else {
    Write-Host "[Shell User]" -ForegroundColor Cyan
    Write-Host ""
    & $AdbBin -s $Serial shell -t 'ENV=/data/local/tmp/.rif_mkshrc TERM=xterm-256color /system/bin/sh -i'
}

Write-Host ""
Read-Host "Sesi berakhir. Tekan Enter untuk menutup"
