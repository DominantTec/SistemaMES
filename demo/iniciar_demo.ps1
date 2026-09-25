# Sobe a demonstração completa (instância Dominant + Extrusora Bausano virtual) e abre as telas.
# Idempotente: pode rodar de novo sem duplicar nada.
#   powershell -ExecutionPolicy Bypass -File demo\iniciar_demo.ps1
$ErrorActionPreference = "Stop"
$raiz    = Split-Path -Parent $PSScriptRoot
$src     = Join-Path $raiz "src"
$bausano = Join-Path $raiz "virtualizacao\extrusora_bausano"

function Porta-Aberta($p) { [bool](Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue) }
function Esperar($url, $nome, $seg = 120) {
    $fim = (Get-Date).AddSeconds($seg)
    while ((Get-Date) -lt $fim) {
        try { if ((Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) { Write-Host "  ok  $nome"; return } } catch {}
        Start-Sleep 2
    }
    throw "$nome não respondeu em $seg s ($url)"
}

Write-Host "1/4 Docker"
try { docker info *> $null; if ($LASTEXITCODE -ne 0) { throw } } catch { throw "Docker Desktop não está rodando. Abra o Docker Desktop e espere ficar verde." }

Write-Host "2/4 Máquina virtual (CLP + twin 3D)"
if (-not (Porta-Aberta 5033)) { Start-Process python -ArgumentList "clp\mock_clp_bausano.py" -WorkingDirectory $bausano -WindowStyle Minimized; Start-Sleep 2 }
if (-not (Porta-Aberta 8013)) { Start-Process python -ArgumentList "twin3d\bridge.py"        -WorkingDirectory $bausano -WindowStyle Minimized; Start-Sleep 2 }
if (-not (Porta-Aberta 5033)) { throw "O CLP virtual não subiu na porta 5033 (python instalado? pymodbus?)" }

Write-Host "3/4 Stack (MES + Coletor + bancos) - o primeiro boot demora ~1 min"
Push-Location $src
docker compose -p pcp-dominant -f docker-compose.dominant.yml --env-file .env.dominant up -d
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "docker compose falhou" }
Pop-Location
Esperar "http://localhost:8002/health" "API do MES"
Esperar "http://localhost:8101/health" "Coletor"
Esperar "http://localhost:3001"        "Frontend"
Esperar "http://localhost:8013"        "Twin 3D"

Write-Host "4/4 Abrindo as telas"
$chave = ((Get-Content (Join-Path $src ".env.dominant")) | Where-Object { $_ -match '^COLETOR_READ_KEY=' }) -replace '^COLETOR_READ_KEY=', ''
$painel = "file:///" + ((Join-Path $raiz "coletor\examples\painel_terceiros.html") -replace '\\', '/') + "?key=$chave&api=http://localhost:8101&device=ihm-1"
Start-Process "http://localhost:3001"
Start-Process "http://localhost:8013"
Start-Process $painel
Write-Host ""
Write-Host "Pronto. MES: http://localhost:3001 | Twin: http://localhost:8013 | Painel de terceiros: aberto."
Write-Host "Roteiro: demo\ROTEIRO.md"
