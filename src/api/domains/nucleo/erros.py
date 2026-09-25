"""Erros de negócio: os serviços levantam estes; o handler global os traduz em HTTP (400/404/409/422).
Assim o router não precisa de try/except e o serviço não conhece HTTP."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class ErroNegocio(Exception):
    status = 400

    def __init__(self, mensagem: str, **detalhes):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.detalhes = detalhes


class NaoEncontrado(ErroNegocio):
    status = 404


class Conflito(ErroNegocio):
    status = 409


class RegraViolada(ErroNegocio):
    status = 422


def instalar_handlers(app: FastAPI) -> None:
    async def _handler(_: Request, exc: ErroNegocio):
        corpo = {"detail": exc.mensagem}
        if exc.detalhes:
            corpo["detalhes"] = exc.detalhes
        return JSONResponse(corpo, status_code=exc.status)

    app.add_exception_handler(ErroNegocio, _handler)

    # Rede de segurança: erro do banco que escapou das validações vira resposta de negócio, não 500 "Internal Server Error".
    from sqlalchemy.exc import DataError, IntegrityError, OperationalError

    async def _dados(_: Request, exc: DataError):
        return JSONResponse({"detail": "Valor numérico ou de texto fora do limite aceito pelo cadastro"}, status_code=422)

    async def _integridade(_: Request, exc: IntegrityError):
        return JSONResponse({"detail": "A operação viola uma regra de integridade dos dados (valor inválido ou registro duplicado)"}, status_code=409)

    async def _operacional(_: Request, exc: OperationalError):
        msg = str(getattr(exc, "orig", exc)).lower()
        if "deadlock" in msg or "could not serialize" in msg or "lock timeout" in msg:
            return JSONResponse({"detail": "Outra operação está mexendo nos mesmos registros — tente novamente"}, status_code=503,
                                headers={"Retry-After": "1"})
        raise exc

    app.add_exception_handler(DataError, _dados)
    app.add_exception_handler(IntegrityError, _integridade)
    app.add_exception_handler(OperationalError, _operacional)
