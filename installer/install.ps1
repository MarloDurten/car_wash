# Установка или обновление CRM. Повторный запуск безопасен: база, фото и .env сохраняются.
# -Unattended: запуск из обновления (update.ps1) — без вопросов в конце и без открытия браузера.
param([int]$Port = 8000, [switch]$Unattended)
. (Join-Path $PSScriptRoot 'common.ps1')

$App     = Join-Path $Root 'app'
$PyDir   = Join-Path $Root 'python'
$Python  = Join-Path $PyDir 'python.exe'
$PgDir   = Join-Path $Root 'pgsql'
$PgBin   = Join-Path $PgDir 'bin'
$PgData  = Join-Path $Root 'data'
$Media   = Join-Path $Root 'media'
$Logs    = Join-Path $Root 'logs'
$Backups = Join-Path $Root 'backups'
$Secrets = Join-Path $Root 'secrets'
$Manuals = Join-Path $Root 'manuals'
$SuperPass = Join-Path $Secrets 'postgres.txt'
$Tools   = Join-Path $App 'installer\crm_tools.py'

# Учётные записи по SID: на русской Windows их имена переведены.
$Sid = @{ System = '*S-1-5-18'; Local = '*S-1-5-19'; Network = '*S-1-5-20'; Admins = '*S-1-5-32-544'; Users = '*S-1-5-32-545' }
$Me = '*' + [Security.Principal.WindowsIdentity]::GetCurrent().User.Value

function Test-PortFree([int]$Number) {
    return -not (Get-NetTCPConnection -State Listen -LocalPort $Number -ErrorAction SilentlyContinue)
}

function Find-FreePort([int]$First) {
    foreach ($n in $First..($First + 50)) { if (Test-PortFree $n) { return $n } }
    throw "Нет свободного порта рядом с $First."
}

function Read-EnvValue([string]$Name) {
    $line = Select-String -Path (Join-Path $App '.env') -Pattern "^$Name=(.*)$" | Select-Object -First 1
    if ($line) { return $line.Matches[0].Groups[1].Value }
    return ''
}

function Stop-Web {
    $task = Get-ScheduledTask -TaskName $WebTask -ErrorAction SilentlyContinue
    if (-not $task) { return }
    Stop-ScheduledTask -TaskName $WebTask -ErrorAction SilentlyContinue
    # Ждём, пока Python отпустит свои файлы: иначе их нельзя заменить.
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.ExecutablePath -eq $Python } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
}

$identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Запустите installer\install.bat: он попросит права администратора.'
}
Assert-Windows
$env:PYTHONUTF8 = '1'
if ($Source -eq $App) { throw 'Запустите install.bat из папки проекта, а не из установленной программы.' }
# Отметка ставится в самом конце, поэтому прерванную установку можно просто запустить ещё раз.
$InstalledMark = Join-Path $Root 'installed.txt'
# После uninstall данные остаются, а службы базы нет: это установка заново на старые данные, не обновление.
$upgrade = (Test-Path $InstalledMark) -and [bool](Get-Service $PgService -ErrorAction SilentlyContinue)

Write-Step '1/8 Файлы для установки'
Get-AllPackages

Write-Step '2/8 Папка программы'
New-Item -ItemType Directory -Force $Root | Out-Null
Invoke-Tool 'icacls.exe' @($Root, '/inheritance:r', '/grant:r',
    "$($Sid.System):(OI)(CI)F", "$($Sid.Admins):(OI)(CI)F", "${Me}:(OI)(CI)F",
    "$($Sid.Local):(OI)(CI)RX", "$($Sid.Network):(OI)(CI)RX", '/Q') -Quiet
foreach ($dir in $App, $Media, $Logs, $Backups, $Secrets, $Manuals) { New-Item -ItemType Directory -Force $dir | Out-Null }
# Копия файлов установки остаётся на компьютере: обновлению через интернет не придётся качать их заново.
if ($Packages -ne $PackageCache) {
    & robocopy.exe $Packages $PackageCache /E /NFL /NDL /NJH /NJS /NP /R:2 /W:2 /XD 'python_tmp' | Out-Null
    if ($LASTEXITCODE -ge 8) { Write-Host "Не удалось сохранить файлы установки в $PackageCache (robocopy $LASTEXITCODE). Программа ставится дальше." -ForegroundColor Yellow }
}
# Веб-сервер работает без прав администратора и пишет только фото и журнал.
Invoke-Tool 'icacls.exe' @($Media, '/grant:r', "$($Sid.Local):(OI)(CI)M", '/Q') -Quiet
Invoke-Tool 'icacls.exe' @($Logs, '/grant:r', "$($Sid.Local):(OI)(CI)M", '/Q') -Quiet
Invoke-Tool 'icacls.exe' @($Manuals, '/grant:r', "$($Sid.Users):(OI)(CI)RX", '/Q') -Quiet
Invoke-Tool 'icacls.exe' @($Secrets, '/inheritance:r', '/grant:r',
    "$($Sid.System):(OI)(CI)F", "$($Sid.Admins):(OI)(CI)F", "${Me}:(OI)(CI)F", '/Q') -Quiet

if ($upgrade) {
    Write-Step 'Обновление: сначала копия базы'
    Start-Service $PgService
    Invoke-Tool $Python @($Tools, 'backup')
}
Stop-Web

Write-Step '3/8 Программа'
& robocopy.exe $Source $App /MIR /NFL /NDL /NJH /NJS /NP /R:2 /W:2 `
    /XD "$Source\installer\packages" "$Source\media" "$Source\_backup" "$Source\vendor" "$Source\.git" "$Source\.cursor" "$Source\.venv" "$App\staticfiles" "$Source\staticfiles" '__pycache__' `
    /XF '.env'
if ($LASTEXITCODE -ge 8) { throw "Не удалось скопировать программу (robocopy $LASTEXITCODE)." }
if (Test-Path "$Source\docs\manuals") { Copy-Item "$Source\docs\manuals\*" $Manuals -Force }

Write-Step '4/8 Python'
if (-not (Test-Path $Python)) {
    Invoke-Tool "$env:SystemRoot\System32\tar.exe" @('-xzf', (Join-Path $Packages $PythonPackage.File), '-C', $Root)
}
Invoke-Tool $Python @('-m', 'pip', 'install', '--disable-pip-version-check', '--no-warn-script-location', '--quiet',
    '--no-index', '--find-links', (Join-Path $Packages 'wheels'), '--requirement', (Join-Path $App 'requirements-windows.txt'))

Write-Step '5/8 PostgreSQL'
if (-not (Test-Path (Join-Path $PgBin 'postgres.exe'))) {
    $unpack = Join-Path $Root 'pg_unpack'
    Remove-Item $unpack -Recurse -Force -ErrorAction SilentlyContinue
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $Packages $PostgresPackage.File), $unpack)
    $exe = Get-ChildItem $unpack -Recurse -Filter 'postgres.exe' | Select-Object -First 1
    if (-not $exe) { throw 'В архиве PostgreSQL нет postgres.exe.' }
    Move-Item $exe.Directory.Parent.FullName $PgDir
    Remove-Item $unpack -Recurse -Force -ErrorAction SilentlyContinue
}
& (Join-Path $PgBin 'postgres.exe') --version
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Ставлю библиотеку Microsoft Visual C++...'
    $setup = Start-Process $VcRedistPath -ArgumentList '/install', '/quiet', '/norestart' -Wait -PassThru
    if ($setup.ExitCode -notin 0, 1638, 3010) { throw "Visual C++ не установилась (код $($setup.ExitCode))." }
    Invoke-Tool (Join-Path $PgBin 'postgres.exe') @('--version')
}

if (-not (Test-Path (Join-Path $App '.env'))) {
    # На компьютере точки порт 5432 может быть занят базой действующей программы.
    $pgPort = Find-FreePort 5433
    $webPort = Find-FreePort $Port
    Invoke-Tool $Python @($Tools, 'env', '--port', "$webPort", '--pg-port', "$pgPort",
        '--media', $Media, '--pg-bin', $PgBin, '--backups', $Backups)
}
$webPort = [int](Read-EnvValue 'CRM_PORT')
$pgPort = [int](Read-EnvValue 'PGPORT')

if (-not (Test-Path (Join-Path $PgData 'PG_VERSION'))) {
    $bytes = New-Object byte[] 24
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    $generator.GetBytes($bytes)
    [IO.File]::WriteAllText($SuperPass, ([BitConverter]::ToString($bytes) -replace '-', ''))
    New-Item -ItemType Directory -Force $PgData | Out-Null
    Invoke-Tool 'icacls.exe' @($PgData, '/grant:r', "$($Sid.Network):(OI)(CI)F", '/Q') -Quiet
    Invoke-Tool (Join-Path $PgBin 'initdb.exe') @('--pgdata', $PgData, '--username', 'postgres',
        '--pwfile', $SuperPass, '--auth', 'scram-sha-256', '--encoding', 'UTF8',
        # Русская локаль нужна, чтобы поиск клиентов не зависел от регистра букв.
        '--locale', 'ru-RU', '--lc-messages', 'C') -Quiet
    # База доступна только с этого компьютера.
    [IO.File]::AppendAllText((Join-Path $PgData 'postgresql.conf'),
        "`nlisten_addresses = '127.0.0.1'`nport = $pgPort`nlogging_collector = on`nlog_filename = 'postgresql-%a.log'`nlog_truncate_on_rotation = on`nlog_rotation_age = 1d`n")
}
if (-not (Get-Service $PgService -ErrorAction SilentlyContinue)) {
    Invoke-Tool (Join-Path $PgBin 'pg_ctl.exe') @('register', '-N', $PgService, '-U', 'NT AUTHORITY\NetworkService', '-D', $PgData, '-S', 'auto')
}
Start-Service $PgService
$ready = $false
foreach ($i in 1..60) {
    & (Join-Path $PgBin 'pg_isready.exe') -h 127.0.0.1 -p $pgPort -q
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    Start-Sleep -Seconds 1
}
if (-not $ready) { throw "PostgreSQL не запустился. Журнал: $PgData\log" }

Write-Step '6/8 База данных'
$env:CRM_PG_SUPERPASS = [IO.File]::ReadAllText($SuperPass)
try { Invoke-Tool $Python @($Tools, 'database') } finally { Remove-Item Env:\CRM_PG_SUPERPASS }
Invoke-Tool $Python @($Tools, 'owner')

Write-Step '7/8 Автозапуск и резервные копии'
# Если запуск вместе с Windows выключили в «Настройке компьютера мойки», обновление его не включает.
$autostartOff = (Get-ScheduledTask -TaskName $WebTask -ErrorAction SilentlyContinue).State -eq 'Disabled'
$always = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$webAction = New-ScheduledTaskAction -Execute $Python -WorkingDirectory $App `
    -Argument ('-X utf8 -B "{0}" serve --log "{1}"' -f $Tools, (Join-Path $Logs 'crm.log'))
Register-ScheduledTask -TaskName $WebTask -Force -Action $webAction -Settings $always `
    -Trigger (New-ScheduledTaskTrigger -AtStartup) `
    -Principal (New-ScheduledTaskPrincipal -UserId 'S-1-5-19' -LogonType ServiceAccount) | Out-Null

$nightly = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$backupAction = New-ScheduledTaskAction -Execute $Python -WorkingDirectory $App -Argument ('-X utf8 -B "{0}" backup' -f $Tools)
Register-ScheduledTask -TaskName $BackupTask -Force -Action $backupAction -Settings $nightly `
    -Trigger (New-ScheduledTaskTrigger -Daily -At '04:00') `
    -Principal (New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest) | Out-Null

# Доступ только из локальной сети точки.
Remove-NetFirewallRule -DisplayName $FirewallRule -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName $FirewallRule -Direction Inbound -Action Allow -Protocol TCP -LocalPort $webPort -RemoteAddress LocalSubnet | Out-Null
Start-ScheduledTask -TaskName $WebTask

Write-Step '8/8 Проверка'
$url = "http://localhost:$webPort/"
$ok = $false
foreach ($i in 1..60) {
    try {
        if ((Invoke-WebRequest "${url}login/" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200) { $ok = $true; break }
    } catch { Start-Sleep -Seconds 2 }
}
if (-not $ok) { throw "Программа не ответила. Журнал: $Logs\crm.log" }
Invoke-Tool $Python @($Tools, 'backup')
if ($autostartOff) {
    Disable-ScheduledTask -TaskName $WebTask | Out-Null
    Write-Host 'Запуск вместе с Windows оставлен выключенным, как было.'
}

$desktop = [Environment]::GetFolderPath('CommonDesktopDirectory')
[IO.File]::WriteAllText((Join-Path $desktop 'Автомойка.url'), "[InternetShortcut]`r`nURL=$url`r`n", [Text.Encoding]::Default)
foreach ($old in 'CRM автомойки.url', 'Инструкции CRM.lnk') { Remove-Item (Join-Path $desktop $old) -ErrorAction SilentlyContinue }
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path $desktop 'Инструкции для автомойки.lnk'))
$link.TargetPath = $Manuals
$link.Save()
# Ярлык запускает настройку с правами администратора; сам файл обычному пользователю не нужен.
$link = $shell.CreateShortcut((Join-Path $desktop $SettingsLink))
$link.TargetPath = Join-Path $PSHOME 'powershell.exe'
$link.Arguments = '-NoProfile -WindowStyle Hidden -Command "Start-Process -Verb RunAs -FilePath ''{0}''"' -f (Join-Path $App 'installer\settings.bat')
$link.IconLocation = "$env:SystemRoot\System32\shell32.dll,21"
$link.WindowStyle = 7
$link.Save()

Write-Host "`nГотово. Программа работает: $url" -ForegroundColor Green
$addresses = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway } | ForEach-Object { $_.IPv4Address.IPAddress }
foreach ($ip in $addresses) { Write-Host "С телефона в том же Wi-Fi: http://${ip}:$webPort/" }
Write-Host "Копии базы каждую ночь: $Backups"
Set-Content $InstalledMark (Get-Date -Format s)
Write-Host "Версия программы: $(Get-InstalledVersion)"
if ($Unattended) { exit 0 }
# Через explorer, чтобы браузер открылся с обычными правами, а не администратора.
explorer.exe $url

Write-Host "`nЗапуск вместе с Windows, сон, выключение на ночь, включение утром и обновление программы"
Write-Host 'настраиваются ярлыком «Настройка компьютера мойки» на рабочем столе.'
if ((Read-Host 'Настроить сейчас? 1 — да, Enter — позже').Trim() -eq '1') {
    try { & (Join-Path $PSScriptRoot 'settings.ps1') }
    catch { Write-Host "Настройка не завершилась: $($_.Exception.Message). Откройте ярлык позже." -ForegroundColor Yellow }
}
exit 0
