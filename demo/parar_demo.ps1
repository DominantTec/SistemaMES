# Encerra a demonstração (containers e CLP virtual). Os DADOS da instância ficam preservados.
$raiz = Split-Path -Parent $PSScriptRoot
Push-Location (Join-Path $raiz "src")
docker compose -p pcp-dominant -f docker-compose.dominant.yml --env-file .env.dominant stop
Pop-Location
foreach ($p in 5033, 8013) {
    $c = Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue
    if ($c) { Stop-Process -Id $c.OwningProcess -Force }
}
Write-Host "Demo encerrada (nada foi apagado)."
