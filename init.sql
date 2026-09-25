/* =========================================================
   DB: MES_Core  (SQL Server 2022)

   Cria só o banco vazio. O schema é responsabilidade do Alembic a partir daqui
   (src/alembic/versions/) — rode `alembic upgrade head` depois que o banco subir.
   Dados de exemplo (linha/IHM/turnos de demonstração) NÃO são mais automáticos:
   ver src/scripts/seed_dev_acm.sql para rodar manualmente, se quiser.
   ========================================================= */

IF DB_ID(N'MES_Core') IS NULL
BEGIN
    CREATE DATABASE [MES_Core];
END
GO
