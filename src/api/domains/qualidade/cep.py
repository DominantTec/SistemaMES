"""Controle Estatístico de Processo (cartas de indivíduos I-MR) e capabilidade — lógica PURA.

- σ dentro do subgrupo estimado pela amplitude móvel média: σ = MRbar / 1,128 (padrão para cartas I-MR);
- limites de controle = média ± 3σ; Cp/Cpk contra os limites de especificação (LIE/LSE) informados;
- regras de Western Electric: (1) ponto além de 3σ · (2) 8 pontos seguidos do mesmo lado da média ·
  (3) 6 pontos seguidos crescendo ou decrescendo · (4) 2 de 3 pontos além de 2σ no mesmo lado.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

D2 = 1.128
MIN_PONTOS = 8


def _classe(cpk: Optional[float]) -> Optional[str]:
    if cpk is None:
        return None
    return "capaz" if cpk >= 1.33 else "marginal" if cpk >= 1.0 else "incapaz"


def cep_individuais(valores: Sequence[float], lie: Optional[float] = None, lse: Optional[float] = None) -> dict:
    v = [float(x) for x in valores]
    n = len(v)
    if n < 2:
        return {"n": n, "suficiente": False, "mensagem": "Preciso de ao menos 2 medições para calcular limites de controle."}
    media = sum(v) / n
    mr = [abs(v[i] - v[i - 1]) for i in range(1, n)]
    mrbar = sum(mr) / len(mr)
    sigma = mrbar / D2
    desvio = math.sqrt(sum((x - media) ** 2 for x in v) / (n - 1))
    ucl, lcl = media + 3 * sigma, media - 3 * sigma

    alertas: list[dict] = []
    if sigma > 0:
        z = [(x - media) / sigma for x in v]
        for i, zi in enumerate(z):
            if abs(zi) > 3:
                alertas.append({"regra": 1, "indice": i, "descricao": "ponto além de 3σ (fora de controle)"})
        for i in range(7, n):
            w = z[i - 7:i + 1]
            if all(x > 0 for x in w) or all(x < 0 for x in w):
                alertas.append({"regra": 2, "indice": i, "descricao": "8 pontos seguidos do mesmo lado da média (deslocamento do processo)"})
        for i in range(5, n):
            w = v[i - 5:i + 1]
            if all(w[k] < w[k + 1] for k in range(5)) or all(w[k] > w[k + 1] for k in range(5)):
                alertas.append({"regra": 3, "indice": i, "descricao": "6 pontos seguidos em tendência (desgaste/deriva)"})
        for i in range(2, n):
            w = z[i - 2:i + 1]
            if sum(1 for x in w if x > 2) >= 2 or sum(1 for x in w if x < -2) >= 2:
                alertas.append({"regra": 4, "indice": i, "descricao": "2 de 3 pontos além de 2σ do mesmo lado (alerta precoce)"})

    cp = cpk = None
    if sigma > 0:
        if lie is not None and lse is not None:
            cp = (lse - lie) / (6 * sigma)
        lados = []
        if lse is not None:
            lados.append((lse - media) / (3 * sigma))
        if lie is not None:
            lados.append((media - lie) / (3 * sigma))
        cpk = min(lados) if lados else None
    fora = sum(1 for x in v if (lie is not None and x < lie) or (lse is not None and x > lse))
    r = lambda x, c=4: None if x is None else round(x, c)
    return {"n": n, "suficiente": n >= MIN_PONTOS, "media": r(media), "sigma": r(sigma), "desvio_padrao": r(desvio), "ucl": r(ucl), "lcl": r(lcl),
            "lie": lie, "lse": lse, "cp": r(cp, 3), "cpk": r(cpk, 3), "capacidade": _classe(cpk), "fora_de_especificacao": fora,
            "alertas": alertas, "em_controle": not any(a["regra"] == 1 for a in alertas),
            "mensagem": None if n >= MIN_PONTOS else f"Poucos pontos ({n}): os limites são preliminares (ideal ≥ {MIN_PONTOS}, melhor ≥ 25)."}
