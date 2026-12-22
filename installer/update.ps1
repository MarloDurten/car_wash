# Обновление программы из закрытого репозитория GitHub. Запускается только вручную:
# пункт «Обновить программу» в «Настройке компьютера мойки» или installer\update.bat.
param([switch]$Configure)
. (Join-Path $PSScriptRoot 'common.ps1')
Add-Type -AssemblyName System.Security
$App = Join-Path $Root 'app'
$Python = Join-Path $Root 'python\python.exe'
$Tools = Join-Path $App 'installer\crm_tools.py'
$Cache = $PackageCache
$Secrets = Join-Path $Root 'secrets'
$Log = Join-Path $Root 'logs\update.log'
$Previous = Join-Path $UpdatesDir 'previous_app'

$identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Запустите ярлык «Настройка компьютера мойки» или installer\update.bat: он попросит права администратора.'
}
if (-not (Test-Path (Join-Path $Root 'installed.txt'))) {
    throw 'Программа ещё не установлена. Сначала запустите installer\install.bat.'
}

function Write-UpdateLog([string]$Text) {
    Add-Content -Path $Log -Encoding UTF8 -Value ('{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $Text)
}

# Ключ хранится зашифрованным средствами Windows для этого компьютера, в папке, открытой только администраторам.
function Protect-Text([string]$Text) {
    $bytes = [Text.Encoding]::UTF8.GetBytes($Text)
    $sealed = [Security.Cryptography.ProtectedData]::Protect($bytes, $null, 'LocalMachine')
    return [Convert]::ToBase64String($sealed)
}

function Unprotect-Text([string]$Text) {
    $bytes = [Security.Cryptography.ProtectedData]::Unprotect([Convert]::FromBase64String($Text), $null, 'LocalMachine')
    return [Text.Encoding]::UTF8.GetString($bytes)
}

function Read-UpdateConfig {
    if (-not (Test-Path $UpdateConfigFile)) { return $null }
    $data = Get-Content $UpdateConfigFile -Raw -Encoding UTF8 | ConvertFrom-Json
    return [pscustomobject]@{ Repo = $data.Repo; Token = (Unprotect-Text $data.Token) }
}

function Get-GitHubHeaders($Config) {
    return @{
        Authorization = "Bearer $($Config.Token)"
        Accept = 'application/vnd.github+json'
        'User-Agent' = 'CarWashCRM-updater'
        'X-GitHub-Api-Version' = '2022-11-28'
    }
}

function Invoke-GitHub([string]$Path, $Config) {
    try {
        return Invoke-RestMethod -Uri "https://api.github.com$Path" -Headers (Get-GitHubHeaders $Config) -UseBasicParsing -TimeoutSec 30
    } catch {
        $status = 0
        if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
        if ($status -eq 401) { throw 'GitHub не принял ключ: он неверный или срок его действия истёк. Задайте новый: пункт «Настроить обновления».' }
        if ($status -eq 403) { throw 'GitHub отказал в доступе. Проверьте, что у ключа есть право «Contents: Read-only» для этого репозитория.' }
        if ($status -eq 404) { throw 'NOT_FOUND' }
        throw "Не удалось связаться с GitHub: $($_.Exception.Message). Проверьте интернет."
    }
}

function Set-UpdateConfig {
    Write-Step 'Настройка обновлений'
    Write-Host 'Нужны название репозитория и ключ доступа только на чтение (как их получить — installer\README.md).'
    $repo = (Read-Host 'Репозиторий, например ivanov/car-wash-crm').Trim()
    if ($repo -match '^https?://github\.com/([^/]+/[^/]+?)(\.git)?/?$') { $repo = $Matches[1] }
    if ($repo -notmatch '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$') { throw 'Не понял название. Нужно так: владелец/репозиторий.' }
    $secure = Read-Host 'Ключ доступа (на экране не виден)' -AsSecureString
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $token = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer).Trim() }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    if (-not $token) { throw 'Ключ пустой. Ничего не сохранено.' }
    $config = [pscustomobject]@{ Repo = $repo; Token = $token }
    try { Invoke-GitHub "/repos/$repo" $config | Out-Null }
    catch {
        if ($_.Exception.Message -eq 'NOT_FOUND') { throw "Репозиторий $repo не найден или ключ к нему не подходит. Ничего не сохранено." }
        throw
    }
    [IO.File]::WriteAllText($UpdateConfigFile, (@{ Repo = $repo; Token = (Protect-Text $token) } | ConvertTo-Json))
    Write-UpdateLog "Настроены обновления из $repo."
    Write-Host "Готово: обновления будут браться из $repo." -ForegroundColor Green
}

function Get-ShiftStatus {
    $ErrorActionPreference = 'Continue'
    return ((& $Python -X utf8 -B $Tools shift-status 2>&1 | Out-String).Trim())
}

function Test-Web {
    $port = 8000
    $line = Select-String -Path (Join-Path $App '.env') -Pattern '^CRM_PORT=(\d+)' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($line) { $port = [int]$line.Matches[0].Groups[1].Value }
    foreach ($i in 1..30) {
        try { if ((Invoke-WebRequest "http://localhost:$port/login/" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200) { return $true } }
        catch { Start-Sleep -Seconds 2 }
    }
    return $false
}

function Restore-PreviousApp {
    Stop-ScheduledTask -TaskName $WebTask -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.ExecutablePath -eq $Python } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
    & robocopy.exe $Previous $App /MIR /NFL /NDL /NJH /NJS /NP /R:2 /W:2 | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Не удалось вернуть прежнюю версию (robocopy $LASTEXITCODE). Запустите install.bat из папки прежней версии." }
    Start-ScheduledTask -TaskName $WebTask
    if (-not (Test-Web)) { throw "Прежняя версия тоже не запустилась. Позвоните разработчику; журнал: $Log" }
}

New-Item -ItemType Directory -Force $UpdatesDir, $Cache, $Secrets | Out-Null

if ($Configure) { Set-UpdateConfig; return }

$config = Read-UpdateConfig
if (-not $config) {
    Write-Host 'Обновления ещё не настроены.' -ForegroundColor Yellow
    Set-UpdateConfig
    $config = Read-UpdateConfig
}

Write-Step 'Проверяю, есть ли новая версия'
try { $release = Invoke-GitHub "/repos/$($config.Repo)/releases/latest" $config }
catch {
    if ($_.Exception.Message -eq 'NOT_FOUND') { Write-Host 'В репозитории ещё нет ни одной выпущенной версии (Release).' -ForegroundColor Yellow; return }
    throw
}
$tag = [string]$release.tag_name
$latest = $tag -replace '^[vV]', ''
$current = Get-InstalledVersion
Write-Host "Сейчас установлена версия $current, последняя — $latest."
if ($latest -eq $current) { Write-Host 'Обновлять нечего: стоит последняя версия.' -ForegroundColor Green; return }

if ($release.body) {
    Write-Host "`nЧто нового:"
    ($release.body -split "`r?`n" | Select-Object -First 15) | ForEach-Object { Write-Host "  $_" }
}
$shift = Get-ShiftStatus
if ($shift -match 'open\s*$') {
    Write-Host "`nСейчас открыта смена. Программа будет недоступна несколько минут, данные смены сохранятся." -ForegroundColor Yellow
}
if ((Read-Host "`nУстановить версию $latest? 1 — да, Enter — нет").Trim() -ne '1') { Write-Host 'Отменено.'; return }

Write-UpdateLog "Обновление $current -> $latest начато."
Write-Step 'Скачиваю'
$zip = Join-Path $UpdatesDir ("{0}.zip" -f ($tag -replace '[^\w.-]', '_'))
$unpack = Join-Path $UpdatesDir ($tag -replace '[^\w.-]', '_')
Invoke-WebRequest -Uri $release.zipball_url -Headers (Get-GitHubHeaders $config) -OutFile $zip -UseBasicParsing -TimeoutSec 600
Remove-Item $unpack -Recurse -Force -ErrorAction SilentlyContinue
Expand-Archive -Path $zip -DestinationPath $unpack -Force
$source = Get-ChildItem $unpack -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'installer\install.ps1') } | Select-Object -First 1
if (-not $source) { throw "В скачанной версии нет installer\install.ps1. Ничего не изменено." }

Write-Step 'Сохраняю текущую версию на случай отката'
& robocopy.exe $App $Previous /MIR /NFL /NDL /NJH /NJS /NP /R:2 /W:2 /XD '__pycache__' | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Не удалось сохранить текущую версию (robocopy $LASTEXITCODE). Ничего не изменено." }

Write-Step 'Устанавливаю'
# Python, PostgreSQL и библиотеки берутся из общего запаса: второй раз они не скачиваются.
$env:CRM_PACKAGES = $Cache
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $source.FullName 'installer\install.ps1') -Unattended
$code = $LASTEXITCODE
Remove-Item Env:\CRM_PACKAGES -ErrorAction SilentlyContinue
if ($code -eq 0 -and -not (Test-Web)) { $code = -1 }

if ($code -ne 0) {
    Write-UpdateLog "Обновление до $latest не удалось (код $code). Возвращаю $current."
    Write-Host "`nНовая версия не установилась. Возвращаю прежнюю..." -ForegroundColor Yellow
    Restore-PreviousApp
    throw "Прежняя версия $current снова работает. Перед обновлением была сделана копия базы; если что-то работает со сбоями, верните базу через restore.bat. Журнал: $Log"
}

# Прежняя версия остаётся в updates\previous_app до следующего обновления; скачанное больше не нужно.
Get-ChildItem $UpdatesDir | Where-Object { $_.FullName -ne $Previous } |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
Write-UpdateLog "Обновление до $latest завершено."
Write-Host "`nГотово: установлена версия $(Get-InstalledVersion)." -ForegroundColor Green
