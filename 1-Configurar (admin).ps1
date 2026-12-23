# EasyRGB - configuração do Windows, como administrador. Roda na primeira vez e quando a pessoa liga ou desliga o
# "Restaurar ao ligar o PC". Pode rodar de novo à vontade: só faz o que falta.
# Só o OpenRGB roda como administrador, de C:\Program Files\EasyRGB, onde um programa comum não troca nada.
# O EasyRGB roda comum e abre o OpenRGB por uma tarefa do Windows, sem pedir permissão a cada vez.
# 1) Instala as bibliotecas em app\lib\pyXY (só para quem roda pelo código)
# 2) Pergunta se pode desligar (NÃO apagar) a inicialização do ASRock Polychrome, que briga com o OpenRGB
# 3) Instala o driver PawnIO (assinado; usado pelo OpenRGB para falar com o chip RGB da placa e das RAMs)
# 4) Instala o OpenRGB 1.1 oficial: o que veio no pacote ou o de codeberg.org/OpenRGB, conferido por SHA-256
# Para desfazer: "Desfazer tudo" no EasyRGB, ou "Voltar para ASRock (admin).ps1"
param(
    [ValidateSet('', 'on', 'off')][string]$Autostart = '',       # restaurar as cores ao ligar o PC ('' = como está)
    [string]$User = "$env:USERDOMAIN\$env:USERNAME",             # quem usa o EasyRGB: o administrador pode ser outra conta
    [string]$Settings = (Join-Path $env:APPDATA 'OpenRGB'),
    [switch]$Quiet                                               # sem janela e sem perguntas
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$env:PSModulePath = "$PSHOME\Modules;$env:PSModulePath"   # os do Windows primeiro: os do PowerShell 7, se veio dele, não abrem aqui
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $again = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -User `"$User`" -Settings `"$Settings`""
    if ($Autostart) { $again += " -Autostart $Autostart" }
    if ($Quiet) { $again += ' -Quiet' }
    # -Wait: quem chamou (o EasyRGB, o EasyRGB.bat ou um agente de IA) espera a instalação terminar
    Start-Process powershell -Verb RunAs -Wait -WindowStyle $(if ($Quiet) { 'Hidden' } else { 'Normal' }) -ArgumentList $again
    exit
}
$openrgbHash = '96a8ad02593ea83d7dcf0470a9dd253656f2f09741f5c159feb2939a710f0bed'   # Get-FolderHash da pasta oficial
$pawnioHash = '1f519a22e47187f70a1379a48ca604981c4fcf694f4e65b734aaa74a9fba3032'
$base = Split-Path -Parent $PSCommandPath
$safe = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'EasyRGB'
$openrgb = Join-Path $safe 'OpenRGB 1.1'
$config = Join-Path $safe 'config'
$dl = Join-Path $safe 'download'      # copia para cá antes de conferir: em outra pasta o arquivo poderia mudar no meio
$pt = (Get-UICulture).TwoLetterISOLanguageName -eq 'pt'

function Show-Box($text, $buttons, $icon) { Add-Type -AssemblyName System.Windows.Forms; [Windows.Forms.MessageBox]::Show($text, 'EasyRGB', $buttons, $icon, 'Button1', 'DefaultDesktopOnly') }

# Um número só para a pasta inteira: um arquivo diferente, a mais ou a menos muda o resultado
function Get-FolderHash($dir) {
    $all = Get-ChildItem -LiteralPath $dir -Recurse -File | ForEach-Object { (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash } | Sort-Object
    [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::ASCII.GetBytes($all -join "`n"))) -replace '-'
}

# O arquivo oficial na pasta protegida: o que veio no pacote ou, se faltar ou não conferir, baixado
function Get-Official($url, $sha) {
    $name = Split-Path -Leaf $url
    $file = Join-Path $dl $name
    $ours = Join-Path $base "download\$name"
    if (Test-Path -LiteralPath $ours) { Copy-Item -LiteralPath $ours -Destination $file }
    if (-not (Test-Path -LiteralPath $file) -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $sha) {
        Invoke-WebRequest -UseBasicParsing $url -OutFile $file
    }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $sha) { throw "$name is not the official file (different SHA-256)." }
    $file
}

function Add-Task($name, $level, $exe, $arg, $dir, $more = @{}) {
    $action = New-ScheduledTaskAction -Execute $exe -Argument $arg -WorkingDirectory $dir
    $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -Priority 4
    $who = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel $level
    Register-ScheduledTask -TaskName $name -Action $action -Settings $set -Principal $who -Force @more | Out-Null
}

try {
    if ($Autostart -eq 'off') {
        Unregister-ScheduledTask -TaskName 'EasyRGB' -Confirm:$false
        return
    }
    Write-Host "`nEasyRGB setup`n" -ForegroundColor White
    New-Item -ItemType Directory -Force $dl | Out-Null

    Write-Host "[1/4] Libraries..." -ForegroundColor Cyan
    $app = Join-Path $base 'EasyRGB.exe'
    $appArg = '--background'
    if (Test-Path -LiteralPath $app) { Write-Host "      included in EasyRGB.exe." }
    else {
        # usa o Python que existir: "python" ou o lançador "py" do python.org
        $py = if (Get-Command python -ErrorAction SilentlyContinue) { 'python' } elseif (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { $null }
        if (-not $py) { throw "Python 3 not found. Install it from https://www.python.org/downloads/ and run this again." }
        & $py (Join-Path $base 'app\rgb_controller.py') bibliotecas
        if ($LASTEXITCODE -ne 0) { throw "Could not install the libraries (this step needs internet)." }
        # o pyw.exe acha o Python instalado na hora: trocar ou atualizar o Python não quebra a inicialização
        $app = Join-Path $env:WINDIR 'pyw.exe'
        if (-not (Test-Path -LiteralPath $app)) { $app = (Get-Command pythonw).Source }
        $appArg = "`"$(Join-Path $base 'app\rgb_controller.py')`" --background"
        Write-Host "      OK" -ForegroundColor Green
    }

    Write-Host "[2/4] ASRock Polychrome..." -ForegroundColor Cyan
    $asr = Get-ScheduledTask -TaskName AsrPolychromeRGB -ErrorAction SilentlyContinue
    if ($Quiet -or -not $asr -or $asr.State -eq 'Disabled') { Write-Host "      nothing to do." }
    else {
        $ask = if ($pt) { "O ASRock Polychrome também controla as luzes e troca as cores do EasyRGB.`n`nPosso desligar a inicialização automática dele? Nada é apagado, e o `"Desfazer tudo`" do EasyRGB liga de novo." }
               else { "ASRock Polychrome also controls the lights and replaces EasyRGB's colors.`n`nTurn off its automatic startup? Nothing is deleted, and `"Undo everything`" in EasyRGB turns it back on." }
        if ("$(Show-Box $ask 'YesNo' 'Question')" -eq 'Yes') {
            Get-Process AsrPolychromeRGB -ErrorAction SilentlyContinue | Stop-Process -Force
            Disable-ScheduledTask -TaskName AsrPolychromeRGB | Out-Null
            Write-Host "      OK - its startup is off (nothing deleted)." -ForegroundColor Green
        } else { Write-Host "      kept as it is." }
    }

    Write-Host "[3/4] PawnIO driver..." -ForegroundColor Cyan
    if (Get-Service PawnIO -ErrorAction SilentlyContinue) { Write-Host "      already installed." }
    else {
        $p = Start-Process (Get-Official 'https://github.com/namazso/PawnIO.Setup/releases/download/2.2.0/PawnIO_setup.exe' $pawnioHash) -ArgumentList '-install', '-silent' -Wait -PassThru
        Write-Host "      OK (code $($p.ExitCode))" -ForegroundColor Green
    }

    Write-Host "[4/4] OpenRGB..." -ForegroundColor Cyan
    if (Test-Path -LiteralPath $openrgb) { Write-Host "      already here." }
    else {
        $new = Join-Path $dl 'OpenRGB'
        $ours = Join-Path $base 'OpenRGB\OpenRGB Windows 64-bit'
        if (Test-Path -LiteralPath $ours) { Copy-Item -LiteralPath $ours -Destination $new -Recurse }
        if (-not (Test-Path -LiteralPath $new) -or (Get-FolderHash $new) -ne $openrgbHash) {
            $zip = Get-Official 'https://codeberg.org/OpenRGB/OpenRGB/releases/download/release_1.1/OpenRGB_1.1_Windows_64_8e16de2.zip' '63291726c6fc84eb479ef2ee752e97e1187f6ce9c49fd27eee40ded588a8172a'
            Expand-Archive -LiteralPath $zip -DestinationPath "$dl\zip"
            $new = "$dl\zip\OpenRGB Windows 64-bit"
        }
        Move-Item -LiteralPath $new -Destination $openrgb   # por último: a pasta só existe se está completa
        Write-Host "      OK" -ForegroundColor Green
    }
    # Ajustes numa pasta protegida também: o OpenRGB carrega os plugins (programas) que achar ao lado deles
    if (-not (Test-Path -LiteralPath $config)) {
        New-Item -ItemType Directory $config | Out-Null
        foreach ($name in 'OpenRGB.json', 'Configuration.json') {   # aparelhos desligados e tamanho das fitas de LED
            $old = Join-Path $Settings $name
            if ((Test-Path -LiteralPath $old -PathType Leaf) -and -not (Get-Item -LiteralPath $old -Force).LinkType) { Copy-Item -LiteralPath $old -Destination $config }
        }
    }

    # O administrador é de outra conta: uma tarefa em nome da pessoa não daria administrador. O OpenRGB abre com pedido
    if ($User -eq $id.Name) {
        Add-Task 'EasyRGB OpenRGB' 'Highest' (Join-Path $openrgb 'OpenRGB.exe') "--server --noautoconnect --config `"$config`"" $openrgb
        try {   # a pessoa pode rodar e parar a tarefa (nunca mudar)
            $svc = New-Object -ComObject Schedule.Service
            $svc.Connect()
            $task = $svc.GetFolder('\').GetTask('EasyRGB OpenRGB')
            $task.SetSecurityDescriptor($task.GetSecurityDescriptor(4) + "(A;;GRGX;;;$($id.User.Value))", 0)
        } catch { Write-Host "      ($($_.Exception.Message))" }
    }
    # a que já existe é refeita: até a 1.4 ela abria o EasyRGB como administrador
    if ($Autostart -eq 'on' -or (Get-ScheduledTask -TaskName 'EasyRGB' -ErrorAction SilentlyContinue)) {
        Add-Task 'EasyRGB' 'Limited' $app $appArg (Join-Path $base 'app') @{ Trigger = New-ScheduledTaskTrigger -AtLogOn -User $User }
    }

    # "Controlar pelo celular" (vem desligado): deixa a porta dele passar só em rede privada e só da rede local
    Get-NetFirewallApplicationFilter -Program (Join-Path $base 'EasyRGB.exe') -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    netsh advfirewall firewall delete rule name='EasyRGB (celular)' | Out-Null
    netsh advfirewall firewall add rule name='EasyRGB (celular)' dir=in action=allow protocol=TCP localport=6751 profile=private remoteip=localsubnet | Out-Null

    Write-Host "`nDone! EasyRGB is ready." -ForegroundColor Green
}
catch {
    Write-Host "`nERROR: $($_.Exception.Message)" -ForegroundColor Red
    Show-Box "$(if ($pt) { 'A configuração do EasyRGB não terminou' } else { "EasyRGB's setup didn't finish" }): $($_.Exception.Message)" 'OK' 'Error' | Out-Null
}
finally { Remove-Item -LiteralPath $dl -Recurse -Force -ErrorAction SilentlyContinue }
