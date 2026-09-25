"""Conexões compartilhadas entre os scripts de telemetria (backfill e validação de
paridade). Carrega o mesmo src/.env usado pela API e pelo monitoramento."""

import os
from pathlib import Path

import psycopg
import pyodbc
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def connect_sqlserver():
    driver   = os.getenv("DB_DRIVER") or "{ODBC Driver 17 for SQL Server}"
    host     = os.getenv("DB_HOST", "localhost")
    port     = os.getenv("DB_PORT", "1433")
    database = os.getenv("DB_NAME")
    user     = os.getenv("DB_USER")
    password = os.getenv("DB_PASSWORD")

    # FreeTDS aceita PORT= separado; ODBC Driver 17/18 exige porta embutida no SERVER.
    server_str = f"SERVER={host};PORT={port};" if "FreeTDS" in driver else f"SERVER={host},{port};"

    conn_str = (
        f"DRIVER={driver};{server_str}DATABASE={database};UID={user};PWD={password};"
        "TrustServerCertificate=yes;Encrypt=no;"
    )
    return pyodbc.connect(conn_str)


def connect_timescale():
    return psycopg.connect(
        host=os.getenv("TS_DB_HOST", "localhost"),
        port=os.getenv("TS_DB_PORT", "5432"),
        dbname=os.getenv("TS_DB_NAME"),
        user=os.getenv("TS_DB_USER"),
        password=os.getenv("TS_DB_PASSWORD"),
    )
