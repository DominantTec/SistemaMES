"""Domínios do PCP 2.0 (monólito modular).

Regras (ver docs/PCP2_PLANO.md):
- cada domínio é uma pasta com `models / schemas / service / router / events`;
- um domínio só usa outro pelo `service` público ou por evento (`nucleo.eventos`);
- nada de SQL em router, nada de regra de negócio em query.
"""
