"""Test que las migraciones Alembic producen el mismo esquema que los modelos SQLAlchemy.

Este test detecta drift entre modelos y migraciones:
- Levanta Postgres real (testcontainers)
- Ejecuta `alembic upgrade head` via subprocess (evita conflicto event loop)
- Compara tablas, columnas, índices, FKs, constraints vs Base.metadata
"""

from pathlib import Path
import pytest
import subprocess
import sys
import os
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.database import Base
from app.models import Conversation, Message, User  # noqa: F401


@pytest.mark.asyncio
async def test_migrations_match_models(postgres_dsn):
    """Ejecuta todas las migraciones y verifica que el esquema coincide con los modelos."""
    # Crear engine apuntando al Postgres de test
    engine = create_async_engine(postgres_dsn, pool_pre_ping=True)

    try:
        # IMPORTANTE: Droppear tablas creadas por el fixture engine (create_all)
        # para que alembic pueda crear desde cero
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)

        # 1. Ejecutar migraciones Alembic via subprocess (evita asyncio.run() en loop activo)
        python_exe = sys.executable
        env = {**os.environ, "DATABASE_URL": postgres_dsn}
        result = subprocess.run(
            [python_exe, "-m", "alembic", "upgrade", "head"],
            cwd=str(Path(__file__).resolve().parent.parent),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, f"alembic upgrade falló:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"

        # 2. Inspeccionar esquema resultante
        async with engine.begin() as conn:
            # Obtener tablas creadas por migraciones
            result = await conn.execute(
                text("""
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                    AND table_type = 'BASE TABLE'
                    ORDER BY table_name
                """)
            )
            migrated_tables = {row[0] for row in result.fetchall()}

            # Obtener tablas definidas en modelos
            model_tables = set(Base.metadata.tables.keys())

            # Verificar que coinciden (alembic_version se ignora)
            ignored = {"alembic_version"}
            assert migrated_tables - ignored == model_tables, (
                f"Tablas mismatch: "
                f"migraciones={migrated_tables - ignored}, "
                f"modelos={model_tables}"
            )

            # 3. Comparar columnas, índices, FKs tabla por tabla
            for table_name in model_tables:
                await _compare_table_schema(conn, table_name)

    finally:
        await engine.dispose()


async def _compare_table_schema(conn, table_name: str):
    """Compara una tabla específica: columnas, índices, FKs, PK."""
    from sqlalchemy import Index, ForeignKeyConstraint, PrimaryKeyConstraint

    # Obtener metadata de la tabla en modelos
    model_table = Base.metadata.tables[table_name]

    # Inspeccionar tabla en BD (usando sync inspector via run_sync)
    def inspect_sync(sync_conn):
        insp = inspect(sync_conn)
        return {
            "columns": insp.get_columns(table_name),
            "indexes": insp.get_indexes(table_name),
            "foreign_keys": insp.get_foreign_keys(table_name),
            "primary_key": insp.get_pk_constraint(table_name),
        }

    db_schema = await conn.run_sync(inspect_sync)

    # --- Comparar columnas ---
    model_columns = {c.name: c for c in model_table.columns}
    db_columns = {c["name"]: c for c in db_schema["columns"]}

    # Verificar que todas las columnas del modelo existen en BD
    for col_name, model_col in model_columns.items():
        assert col_name in db_columns, f"Tabla {table_name}: falta columna {col_name} en BD"

        db_col = db_columns[col_name]

        # Comparar tipo (aproximado, SQLAlchemy normaliza)
        _assert_column_type_match(model_col, db_col, table_name, col_name)

        # Comparar nullable
        model_nullable = model_col.nullable
        db_nullable = db_col["nullable"]
        # SQLAlchemy a veces pone nullable=True en PKs, lo normalizamos
        if model_col.primary_key:
            model_nullable = False
        assert model_nullable == db_nullable, (
            f"Tabla {table_name}.{col_name}: nullable mismatch "
            f"(modelo={model_nullable}, BD={db_nullable})"
        )

        # Comparar default (solo server_default simple)
        if model_col.server_default is not None:
            # Comparación laxa: solo verificamos que existe algún default
            assert db_col["default"] is not None, (
                f"Tabla {table_name}.{col_name}: falta server_default en BD"
            )

    # Verificar que no hay columnas extra en BD (excluyendo alembic_version)
    extra_cols = set(db_columns.keys()) - set(model_columns.keys())
    assert not extra_cols, f"Tabla {table_name}: columnas extra en BD: {extra_cols}"

    # --- Comparar Primary Key ---
    model_pk_cols = [c.name for c in model_table.columns if c.primary_key]
    db_pk_cols = db_schema["primary_key"]["constrained_columns"]
    assert sorted(model_pk_cols) == sorted(db_pk_cols), (
        f"Tabla {table_name}: PK mismatch "
        f"(modelo={model_pk_cols}, BD={db_pk_cols})"
    )

    # --- Comparar Foreign Keys ---
    model_fks = [
        (fk.parent.name, fk.target_fullname.split(".")[0], fk.target_fullname.split(".")[1], fk.ondelete)
        for fk in model_table.foreign_keys
    ]
    db_fks = [
        (fk["constrained_columns"][0], fk["referred_table"], fk["referred_columns"][0], fk["options"].get("ondelete"))
        for fk in db_schema["foreign_keys"]
    ]

    # Normalizar para comparación (orden no importa)
    model_fk_set = set(
        (col, ref_table, ref_col, ondelete or "NO ACTION")
        for col, ref_table, ref_col, ondelete in model_fks
    )
    db_fk_set = set(
        (col, ref_table, ref_col, ondelete or "NO ACTION")
        for col, ref_table, ref_col, ondelete in db_fks
    )

    assert model_fk_set == db_fk_set, (
        f"Tabla {table_name}: FK mismatch "
        f"(modelo={model_fk_set}, BD={db_fk_set})"
    )

    # --- Comparar Índices (solo los definidos explícitamente en modelo) ---
    model_indexes = set()
    for idx in model_table.indexes:
        if isinstance(idx, Index):
            cols = tuple(sorted(c.name for c in idx.columns))
            model_indexes.add((cols, idx.unique))

    db_indexes = set()
    for idx in db_schema["indexes"]:
        # Ignorar índices de PK y FKs automáticos
        if not idx["name"].startswith("pk_") and not idx["name"].startswith("fk_"):
            cols = tuple(sorted(idx["column_names"]))
            db_indexes.add((cols, idx["unique"]))

    # Los índices definidos en modelo deben existir en BD
    missing_indexes = model_indexes - db_indexes
    assert not missing_indexes, (
        f"Tabla {table_name}: índices faltantes en BD: {missing_indexes}"
    )

    # Nota: BD puede tener índices extra (ej. los que crea Postgres para FK/PK)
    # eso está OK, solo verificamos que los del modelo estén presentes


def _assert_column_type_match(model_col, db_col, table_name, col_name):
    """Compara tipos de columna de forma tolerante."""
    from sqlalchemy import (
        UUID, Integer, String, Text, Boolean, DateTime, Date, Enum, ForeignKey
    )
    from sqlalchemy.dialects.postgresql import UUID as PG_UUID

    model_type = model_col.type
    db_type = db_col["type"]

    # Normalizar tipos para comparación
    def normalize(t):
        if isinstance(t, (UUID, PG_UUID)):
            return "UUID"
        if isinstance(t, Integer):
            return "INTEGER"
        if isinstance(t, String):
            return f"VARCHAR({t.length})" if t.length else "VARCHAR"
        if isinstance(t, Text):
            return "TEXT"
        if isinstance(t, Boolean):
            return "BOOLEAN"
        if isinstance(t, DateTime):
            return "TIMESTAMP" + (" WITH TIME ZONE" if t.timezone else " WITHOUT TIME ZONE")
        if isinstance(t, Date):
            return "DATE"
        if isinstance(t, Enum):
            return f"ENUM({t.name})"
        return str(t).upper()

    model_norm = normalize(model_type)
    db_norm = normalize(db_type)

    # Comparación flexible para tipos comunes
    type_groups = [
        {"UUID", "UUID"},
        {"INTEGER", "INT4", "INT"},
        {"VARCHAR", "CHARACTER VARYING", "VARCHAR(255)"},
        {"TEXT"},
        {"BOOLEAN", "BOOL"},
        {"TIMESTAMP WITH TIME ZONE", "TIMESTAMPTZ"},
        {"TIMESTAMP WITHOUT TIME ZONE", "TIMESTAMP"},
        {"DATE"},
    ]

    matched = any(
        model_norm in group and db_norm in group
        for group in type_groups
    )

    if not matched:
        # Para ENUM y otros, comparación exacta
        assert model_norm == db_norm, (
            f"Tabla {table_name}.{col_name}: tipo mismatch "
            f"(modelo={model_norm}, BD={db_norm})"
        )