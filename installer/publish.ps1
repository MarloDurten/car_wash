# Выпуск новой версии: отправляет программу в закрытый репозиторий GitHub.
# Запускается на компьютере разработчика двойным щелчком по publish.bat в папке проекта.
# Права администратора не нужны. Компьютер мойки потом ставит эту версию пунктом «Обновить программу».
$ErrorActionPreference = 'Stop'
$Project = Split-Path -Parent $PSScriptRoot
Set-Location $Project

function Write-Step([string]$Text) { Write-Host "`n=== $Text" -ForegroundColor Cyan }

function Invoke-Git {
    & git @args
    if ($LASTEXITCODE -ne 0) { throw "Команда git $($args[0]) завершилась с ошибкой. Подробности выше." }
}

# Для команд, которые пишут в поток ошибок обычные сообщения: в Windows PowerShell 5.1 это иначе остановило бы скрипт.
function Invoke-GitQuiet {
    $ErrorActionPreference = 'Continue'
    & git @args 2>&1 | Out-Null
    return $LASTEXITCODE
}

# Здесь же при необходимости открывается окно входа в GitHub, поэтому сообщения git не прячутся.
function Get-RemoteRefs {
    $ErrorActionPreference = 'Continue'
    Write-Host 'Связываюсь с GitHub. Если откроется окно входа — войдите.'
    $lines = @(& git ls-remote origin)
    if ($LASTEXITCODE -ne 0) { throw 'GitHub не ответил или не пустил. Причина — в строках от git выше.' }
    foreach ($line in $lines) {
        $parts = $line -split '\s+'
        if ($parts.Count -ge 2) { [pscustomobject]@{ Sha = $parts[0]; Name = $parts[1] } }
    }
}

function Get-RepoPage { return ((& git remote get-url origin) -replace '\.git$', '') }

function Read-Line([string]$Prompt) { return ([string](Read-Host $Prompt)).Trim() }

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw 'Не найден Git. Установите его с https://git-scm.com/download/win (все настройки по умолчанию) и запустите publish.bat снова.'
}

# --- Первый запуск: папка ещё не связана с репозиторием ---
if (-not (Test-Path (Join-Path $Project '.git'))) {
    Write-Step 'Первый выпуск: связываю папку с репозиторием GitHub'
    $url = Read-Line 'Адрес репозитория, например https://github.com/ivanov/car-wash-crm'
    if ($url -notmatch '^https://github\.com/[^/\s]+/[^/\s]+?(\.git)?/?$') { throw 'Нужен адрес вида https://github.com/владелец/репозиторий' }
    $url = $url.TrimEnd('/')
    if ($url -notlike '*.git') { $url += '.git' }
    Invoke-Git init --quiet '--initial-branch=main'
    Invoke-Git remote add origin $url
}
if (-not (& git config user.name)) {
    Write-Host 'Git спрашивает, от чьего имени сохранять изменения (латиницей, это видно только в истории репозитория).'
    Invoke-Git config user.name (Read-Line 'Имя, например Ivan Ivanov')
    Invoke-Git config user.email (Read-Line 'Почта, с которой вы зарегистрированы на GitHub')
}

# --- Сверка с GitHub ---
$remote = @(Get-RemoteRefs)
$taken = @($remote | Where-Object { $_.Name -like 'refs/tags/v*' } | ForEach-Object { $_.Name.Substring(10) -replace '\^\{\}$', '' } | Select-Object -Unique)
$remoteMain = ($remote | Where-Object { $_.Name -eq 'refs/heads/main' } | Select-Object -First 1).Sha
$localMain = ''
if ((Invoke-GitQuiet rev-parse --verify --quiet HEAD) -eq 0) { $localMain = (& git rev-parse HEAD).Trim() }

if ($localMain -and $remoteMain -and $localMain -ne $remoteMain) {
    if ((Invoke-GitQuiet cat-file -e "$remoteMain^{commit}") -ne 0) { Invoke-Git fetch --quiet origin main }
    $localIsOld = (Invoke-GitQuiet merge-base --is-ancestor $localMain $remoteMain) -eq 0
    $remoteIsOld = (Invoke-GitQuiet merge-base --is-ancestor $remoteMain $localMain) -eq 0
    if (-not $localIsOld) {
        if ($remoteIsOld) {
            # Сохранено здесь, но не дошло до GitHub (например, не прошёл вход).
            Write-Step 'Отправляю на GitHub то, что не дошло в прошлый раз'
            Invoke-Git push --quiet -u origin main
            Write-Host "`nГотово. GitHub проверит программу тестами и выпустит версию. Следить: $(Get-RepoPage)/actions" -ForegroundColor Green
            exit 0
        }
        Write-Host 'История на GitHub и здесь разошлась. Беру историю с GitHub; файлы в этой папке остаются как есть.' -ForegroundColor Yellow
    }
    # На GitHub есть изменения истории, которых здесь нет. Файлы в папке не трогаются.
    Invoke-Git reset --quiet $remoteMain
} elseif ($localMain -and -not $remoteMain) {
    Write-Step 'Отправляю на GitHub то, что не дошло в прошлый раз'
    Invoke-Git push --quiet -u origin main
    Write-Host "`nГотово. GitHub проверит программу тестами и выпустит версию. Следить: $(Get-RepoPage)/actions" -ForegroundColor Green
    exit 0
}

# --- Номер версии ---
$versionFile = Join-Path $Project 'VERSION'
$current = (Get-Content $versionFile -TotalCount 1).Trim()
$suggest = $current
if ($taken -contains "v$current") {
    $parts = $current.Split('.')
    $parts[-1] = [string]([int]$parts[-1] + 1)
    $suggest = $parts -join '.'
}
Write-Step 'Номер версии'
if ($taken) { Write-Host "Уже выпущены: $($taken -join ', ')" }
$version = Read-Line "Номер новой версии (Enter — $suggest)"
if (-not $version) { $version = $suggest }
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Номер версии пишется тремя числами через точку, например 1.0.1' }
if ($taken -contains "v$version") { throw "Версия $version уже выпущена. Возьмите следующий номер." }

# --- Что нового: в Блокноте, потому что русский текст в этом окне вводится ненадёжно ---
Write-Step 'Что нового'
$notesFile = Join-Path $env:TEMP 'carwash_release_notes.txt'
[IO.File]::WriteAllText($notesFile, "Версия ${version}:`r`n- `r`n", (New-Object Text.UTF8Encoding($false)))
Write-Host 'Откроется Блокнот. Коротко напишите, что изменилось (это увидит тот, кто нажмёт «Обновить» на мойке),'
Write-Host 'сохраните файл (Ctrl+S) и закройте Блокнот.'
Start-Process notepad.exe -ArgumentList "`"$notesFile`""
Read-Host 'Когда сохраните и закроете Блокнот, нажмите Enter' | Out-Null
$notes = (Get-Content $notesFile -Raw -Encoding UTF8).Trim()
Remove-Item $notesFile -ErrorAction SilentlyContinue
if (-not $notes -or $notes -match '^Версия [\d.]+:\s*-?\s*$') { throw 'Описание изменений пустое. Ничего не отправлено.' }

# --- Сохранение и отправка ---
Write-Step "Отправляю версию $version на GitHub"
[IO.File]::WriteAllText($versionFile, "$version`n")
Invoke-Git add --all
$changed = @(& git diff --cached --name-only).Count
Write-Host "Изменённых файлов: $changed"
# Текст передаётся файлом: так русские буквы доходят до git без искажений.
$messageFile = Join-Path $env:TEMP 'carwash_release_message.txt'
try {
    [IO.File]::WriteAllText($messageFile, $notes, (New-Object Text.UTF8Encoding($false)))
    # Описание версии на GitHub берётся из сообщения этого коммита.
    Invoke-Git commit --quiet --allow-empty --file $messageFile
} finally { Remove-Item $messageFile -ErrorAction SilentlyContinue }
Write-Host 'Если откроется окно входа в GitHub — войдите: это нужно один раз.'
Invoke-Git push --quiet -u origin main

$repo = Get-RepoPage
Write-Host "`nГотово. GitHub проверит программу тестами и примерно через 5 минут выпустит версию $version." -ForegroundColor Green
Write-Host "Следить за проверкой: $repo/actions"
Write-Host "Выпущенные версии:    $repo/releases"
Write-Host 'После этого на компьютере мойки: ярлык «Настройка компьютера мойки» → 8 — обновить программу.'
