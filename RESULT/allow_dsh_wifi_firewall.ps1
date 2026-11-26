$ErrorActionPreference = 'Stop'
$log = 'D:\混沌与分形小组作业\_dsh_wifi_firewall_result.txt'
try {
    $rule = Get-NetFirewallRule -DisplayName 'DSH Web 50437 WiFi' -ErrorAction SilentlyContinue
    if (-not $rule) {
        New-NetFirewallRule -DisplayName 'DSH Web 50437 WiFi' `
            -Direction Inbound -Action Allow -Protocol TCP `
            -LocalPort 50437 -Profile Any `
            -RemoteAddress 10.198.0.0/16 | Out-Null
    }
    'OK' | Set-Content -Path $log -Encoding UTF8
} catch {
    ('ERROR: ' + $_.Exception.Message) | Set-Content -Path $log -Encoding UTF8
    exit 1
}
