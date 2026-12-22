# Общие функции установщика CRM. Подключается из install.ps1, prepare_offline.ps1 и uninstall.ps1.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Source   = Split-Path -Parent $PSScriptRoot
$Root     = 'C:\CarWashCRM'
# Запас файлов для установки на самом компьютере мойки: обновление с GitHub берёт их отсюда и не качает заново.
$PackageCache = Join-Path $Root 'packages'
$Packages = Join-Path $PSScriptRoot 'packages'
if ($env:CRM_PACKAGES) { $Packages = $env:CRM_PACKAGES }
$UpdatesDir = Join-Path $Root 'updates'
$UpdateConfigFile = Join-Path $Root 'secrets\update.json'
# Откуда по умолчанию брать новые версии: открытый репозиторий, ключ не нужен.
$DefaultUpdateRepo = 'MarloDurten/car_wash'
$PgService = 'CarWashCRM-PostgreSQL'
$WebTask    = 'CarWashCRM Web'
$BackupTask = 'CarWashCRM Backup'
$FirewallRule = 'CarWashCRM'
$OffTask  = 'CarWashCRM Night'
$WakeTask = 'CarWashCRM Morning'
$SettingsFile = Join-Path $Root 'settings.json'
$SettingsLink = 'Настройка компьютера мойки.lnk'

# Версии закреплены: файл с другой контрольной суммой установщик не примет.
$PythonPackage = @{
    File = 'python-3.12.16-windows-x64.tar.gz'
    Url  = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-pc-windows-msvc-install_only_stripped.tar.gz'
    Sha  = '51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da'
}
$PostgresPackage = @{
    File = 'postgresql-16.16-windows-x64.zip'
    Url  = 'https://github.com/theseus-rs/postgresql-binaries/releases/download/16.16.0/postgresql-16.16.0-x86_64-pc-windows-msvc.zip'
    Sha  = '9bd12299e754ff546cc4ceafb284c39fc65722cb1d930ded114077517a6ed855'
}
# У Microsoft ссылка всегда ведёт на свежую версию, поэтому проверяется цифровая подпись.
$VcRedistUrl  = 'https://aka.ms/vs/17/release/vc_redist.x64.exe'
$VcRedistPath = Join-Path $Packages 'vc_redist.x64.exe'

function Write-Step([string]$Text) { Write-Host "`n=== $Text" -ForegroundColor Cyan }

# Номер установленной версии из файла VERSION. У установок до появления обновлений его нет.
function Get-InstalledVersion {
    $file = Join-Path $Root 'app\VERSION'
    if (Test-Path $file) { return (Get-Content $file -TotalCount 1).Trim() }
    return '0.0.0'
}

# Запуск внешней программы: ненулевой код — остановка установки.
# -Quiet прячет подробный вывод; сообщения об ошибках видны всегда.
function Invoke-Tool([string]$Exe, [string[]]$Arguments, [switch]$Quiet) {
    if ($Quiet) { & $Exe @Arguments | Out-Null } else { & $Exe @Arguments }
    if ($LASTEXITCODE -ne 0) { throw "Команда завершилась с ошибкой ${LASTEXITCODE}: $Exe $($Arguments[0])" }
}

function Assert-Windows {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'Нужна 64-разрядная Windows 10 или 11.' }
    if ([Environment]::OSVersion.Version.Build -lt 17134) { throw 'Нужна Windows 10 версии 1803 или новее.' }
}

function Get-VerifiedPackage($Package) {
    $path = Join-Path $Packages $Package.File
    if (-not (Test-Path $path)) {
        Write-Host "Скачиваю $($Package.File)..."
        Invoke-WebRequest -Uri $Package.Url -OutFile "$path.part" -UseBasicParsing
        Move-Item "$path.part" $path -Force
    }
    if ((Get-FileHash $path -Algorithm SHA256).Hash -ne $Package.Sha) {
        throw "Файл $path повреждён: контрольная сумма не совпала. Удалите его и запустите снова."
    }
    return $path
}

function Assert-VcRedistSignature {
    $signature = Get-AuthenticodeSignature $VcRedistPath
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {
        throw "Файл $VcRedistPath не подписан Microsoft. Удалите его и запустите снова."
    }
}

# Всё, что нужно для установки, оказывается в installer\packages.
# Если файлы уже там (prepare_offline), интернет не используется.
function Get-AllPackages {
    New-Item -ItemType Directory -Force $Packages | Out-Null
    $python = Get-VerifiedPackage $PythonPackage
    Get-VerifiedPackage $PostgresPackage | Out-Null
    if (-not (Test-Path $VcRedistPath)) {
        Write-Host 'Скачиваю системную библиотеку Microsoft Visual C++...'
        Invoke-WebRequest -Uri $VcRedistUrl -OutFile "$VcRedistPath.part" -UseBasicParsing
        Move-Item "$VcRedistPath.part" $VcRedistPath -Force
    }
    Assert-VcRedistSignature

    $wheels = Join-Path $Packages 'wheels'
    $done = Join-Path $wheels 'complete.txt'
    # В отметке хранится отпечаток списка библиотек: новая версия программы с новой библиотекой докачает её.
    $wanted = (Get-FileHash (Join-Path $Source 'requirements-windows.txt') -Algorithm SHA256).Hash
    $have = if (Test-Path $done) { (Get-Content $done -Raw).Trim() } else { '' }
    if ($have -ne $wanted) {
        Write-Host 'Скачиваю библиотеки Python...'
        # Не %TEMP%: при русском имени пользователя там короткий путь вида C:\Users\3138~1, и Remove-Item на нём падает.
        $temp = Join-Path $Packages 'python_tmp'
        if (Test-Path $temp) { Remove-Item $temp -Recurse -Force }
        New-Item -ItemType Directory $temp | Out-Null
        try {
            Invoke-Tool "$env:SystemRoot\System32\tar.exe" @('-xzf', $python, '-C', $temp)
            New-Item -ItemType Directory -Force $wheels | Out-Null
            Invoke-Tool (Join-Path $temp 'python\python.exe') @(
                '-m', 'pip', 'download', '--disable-pip-version-check', '--only-binary=:all:',
                '--quiet', '--dest', $wheels, '--requirement', (Join-Path $Source 'requirements-windows.txt'))
            Set-Content $done $wanted
        } finally {
            try { Remove-Item $temp -Recurse -Force } catch { Write-Host "Временная папка осталась: $temp" }
        }
    }
}

# --- Настройки, которые меняет «Настройка компьютера мойки» (settings.ps1) ---

function Read-Settings {
    if (Test-Path $SettingsFile) {
        try {
            $data = Get-Content $SettingsFile -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($data) { return $data }
        } catch { }
    }
    return [pscustomobject]@{}
}

function Save-Settings($Data) {
    $Data | ConvertTo-Json -Depth 5 | Set-Content -Path $SettingsFile -Encoding UTF8
}

function Set-Setting([string]$Name, $Value) {
    $data = Read-Settings
    $data | Add-Member -NotePropertyName $Name -NotePropertyValue $Value -Force
    Save-Settings $data
}

function Remove-Setting([string]$Name) {
    $data = Read-Settings
    $data.PSObject.Properties.Remove($Name)
    Save-Settings $data
}

# Значение параметра сна из текущей схемы питания: AC — от сети, DC — от батареи. $null, если его нет.
function Get-SleepSetting([string]$Name) {
    $ErrorActionPreference = 'Continue'
    $text = (& powercfg.exe /query SCHEME_CURRENT SUB_SLEEP $Name 2>$null) -join "`n"
    $values = @([regex]::Matches($text, '0x([0-9a-fA-F]{8})') | ForEach-Object { [Convert]::ToInt64($_.Groups[1].Value, 16) })
    if ($values.Count -lt 2) { return $null }
    return [pscustomobject]@{ AC = $values[-2]; DC = $values[-1] }
}

function Set-SleepSetting([string]$Name, [long]$AC, [long]$DC) {
    Invoke-Tool 'powercfg.exe' @('/setacvalueindex', 'SCHEME_CURRENT', 'SUB_SLEEP', $Name, "$AC") -Quiet
    Invoke-Tool 'powercfg.exe' @('/setdcvalueindex', 'SCHEME_CURRENT', 'SUB_SLEEP', $Name, "$DC") -Quiet
    Invoke-Tool 'powercfg.exe' @('/setactive', 'SCHEME_CURRENT') -Quiet
}

function Test-KeepAwake {
    $standby = Get-SleepSetting 'STANDBYIDLE'
    $hibernate = Get-SleepSetting 'HIBERNATEIDLE'
    return [bool]($standby -and $standby.AC -eq 0 -and $standby.DC -eq 0 -and
        (-not $hibernate -or ($hibernate.AC -eq 0 -and $hibernate.DC -eq 0)))
}

# Запрет сна и гибернации без дела. Прежние значения запоминаются, чтобы их можно было вернуть.
function Enable-KeepAwake {
    $standby = Get-SleepSetting 'STANDBYIDLE'
    if (-not $standby) { throw 'Не удалось прочитать настройки питания Windows.' }
    $hibernate = Get-SleepSetting 'HIBERNATEIDLE'
    if (-not (Read-Settings).SleepBefore) {
        Set-Setting 'SleepBefore' ([pscustomobject]@{ Standby = $standby; Hibernate = $hibernate })
    }
    Set-SleepSetting 'STANDBYIDLE' 0 0
    if ($hibernate) { Set-SleepSetting 'HIBERNATEIDLE' 0 0 }
}

function Disable-KeepAwake {
    $saved = (Read-Settings).SleepBefore
    # Если сна не было и раньше, ставим обычные для Windows 30 минут от сети и 15 от батареи.
    $standby = [pscustomobject]@{ AC = 1800; DC = 900 }
    if ($saved -and $saved.Standby -and $saved.Standby.AC -gt 0) { $standby = $saved.Standby }
    Set-SleepSetting 'STANDBYIDLE' $standby.AC $standby.DC
    if ($saved -and $saved.Hibernate -and (Get-SleepSetting 'HIBERNATEIDLE')) {
        Set-SleepSetting 'HIBERNATEIDLE' $saved.Hibernate.AC $saved.Hibernate.DC
    }
    Remove-Setting 'SleepBefore'
}

function Remove-PowerSchedule {
    foreach ($task in $OffTask, $WakeTask) {
        Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
    }
    $unattended = (Read-Settings).UnattendBefore
    if ($unattended) {
        try { Set-SleepSetting 'UNATTENDSLEEP' $unattended.AC $unattended.DC } catch { }
        Remove-Setting 'UnattendBefore'
    }
    Remove-Setting 'Schedule'
}
