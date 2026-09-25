# Derruba / religa o CLP virtual da Bausano — para mostrar ao vivo o que o Coletor faz quando
# uma máquina some da rede e volta.
#   powershell -ExecutionPolicy Bypass -File demo\clp.ps1 parar
#   powershell -ExecutionPolicy Bypass -File demo\clp.ps1 ligar
param([Parameter(Mandatory = $true)][ValidateSet("parar", "ligar")][string]$acao)
$bausano = Join-Path (Split-Path -Parent $PSScriptRoot) "virtualizacao\extrusora_bausano"

if ($acao -eq "parar") {
    $c = Get-NetTCPConnection -State Listen -LocalPort 5033 -ErrorAction SilentlyContinue
    if (-not $c) { Write-Host "O CLP virtual já está parado."; exit }
    Stop-Process -Id $c.OwningProcess -Force
    Write-Host "CLP derrubado. O Coletor marca a máquina OFFLINE em segundos e mantém o último valor."
} else {
    if (Get-NetTCPConnection -State Listen -LocalPort 5033 -ErrorAction SilentlyContinue) { Write-Host "O CLP virtual já está no ar."; exit }
    Start-Process python -ArgumentList "clp\mock_clp_bausano.py" -WorkingDirectory $bausano -WindowStyle Minimized
    Write-Host "CLP religado. O Coletor reconecta sozinho (até ~30 s). Dê a Partida de novo no twin 3D."
}
