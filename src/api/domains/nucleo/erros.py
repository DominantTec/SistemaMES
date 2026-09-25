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
