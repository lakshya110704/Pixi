param([string]$Name)
$apps = @(Get-StartApps)
$q = $Name.Trim().ToLower()
$hits = @($apps | Where-Object { $_.Name.ToLower() -eq $q })
if (-not $hits) { $hits = @($apps | Where-Object { $_.Name.ToLower().Contains($q) } | Sort-Object { $_.Name.Length }) }
if (-not $hits) {   # every word of the request appears in the app name
    $words = $q -split '\s+' | Where-Object { $_ }
    $hits = @($apps | Where-Object { $n = $_.Name.ToLower(); -not ($words | Where-Object { -not $n.Contains($_) }) } | Sort-Object { $_.Name.Length })
}
if (-not $hits) {
    "No installed app matches '$Name'. Installed apps include: " + (($apps | Select-Object -First 60 | ForEach-Object { $_.Name }) -join ', ')
    exit
}
$app = $hits[0]
Start-Process explorer.exe ("shell:AppsFolder\" + $app.AppID)
$msg = "Opened " + $app.Name + "."
if ($hits.Count -gt 1) { $msg += " Other matches: " + (($hits | Select-Object -Skip 1 -First 3 | ForEach-Object { $_.Name }) -join ', ') + "." }
$msg
