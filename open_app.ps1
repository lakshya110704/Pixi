param([string]$Name)
$apps = @(Get-StartApps)
$q = $Name.Trim().ToLower()
$hits = @($apps | Where-Object { $_.Name.ToLower() -eq $q })
if (-not $hits) { $hits = @($apps | Where-Object { $_.Name.ToLower().Contains($q) } | Sort-Object { $_.Name.Length }) }
if (-not $hits) {   # every word of the request appears in the app name
    $words = $q -split '\s+' | Where-Object { $_ }
    $hits = @($apps | Where-Object { $n = $_.Name.ToLower(); -not ($words | Where-Object { -not $n.Contains($_) }) } | Sort-Object { $_.Name.Length })
}
if (-not $hits) {   # Office is often installed but missing from the Start app list: look for its program file by name
    $office = @{ powerpoint='POWERPNT.EXE'; 'power point'='POWERPNT.EXE'; word='WINWORD.EXE'; excel='EXCEL.EXE'; outlook='OUTLOOK.EXE'; onenote='ONENOTE.EXE'; access='MSACCESS.EXE' }
    if ($office.ContainsKey($q)) {
        $exe = Get-ChildItem 'C:\Program Files\Microsoft Office','C:\Program Files (x86)\Microsoft Office' -Recurse -Filter $office[$q] -EA 0 | Select-Object -First 1
        if ($exe) { Start-Process explorer.exe $exe.FullName;  # via explorer like the Start apps: a direct start left PowerPoint running with no window
             "Opened $Name."; exit }
    }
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
