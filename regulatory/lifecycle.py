"""Exclusão de registros e limpeza limitada aos exemplos gerados."""
import json

from regulatory import db

PURGE_ORDER = ("activities", "projects", "labels", "findings", "checklist", "versions",
               "documents", "chapters", "requirements", "certificates", "processes", "products", "manufacturers")
ARCHIVABLE = {"products": "Produto", "manufacturers": "Fabricante", "versions": "Versão"}

DEPENDENCIES = {
    "products": (
        ("processes", "product_id"), ("chapters", "product_id"), ("documents", "product_id"),
        ("findings", "product_id"), ("labels", "product_id"), ("projects", "product_id"),
        ("analysis_runs", "product_id"), ("communications", "product_id"), ("product_grants", "product_id"),
        ("anvisa_registrations", "product_id"), ("anvisa_registration_events", "product_id"),
        ("calendar_events", "product_id"), ("product_models", "product_id"), ("site_products", "product_id"),
    ),
    "manufacturers": (("products", "manufacturer_id"), ("certificates", "manufacturer_id"), ("communications", "manufacturer_id"),
                      ("manufacturing_sites", "manufacturer_id"), ("cbpf_requests", "manufacturer_id"),
                      ("manufacturer_profiles", "manufacturer_id")),
    "versions": (("findings", "version_a"), ("findings", "version_b"), ("labels", "version_id"), ("annexes", "version_id")),
}


def remove(entity, record_id, actor, reason):
    if entity not in ARCHIVABLE or not reason.strip() or not actor.strip():
        raise ValueError("Informe o motivo e o responsável pela exclusão.")
    with db.connect() as con:
        db.lock_write(con, f"remove:{entity}:{record_id}")
        current = con.execute(f"SELECT * FROM {entity} WHERE id = ?", (record_id,)).fetchone()
        if not current:
            raise ValueError("O registro foi removido ou não está disponível.")
        if entity == "manufacturers" and con.execute(
            """SELECT 1 FROM products p WHERE manufacturer_id = ? AND NOT EXISTS (
                   SELECT 1 FROM removed_records r WHERE r.entity = 'products' AND r.record_id = p.id
               ) LIMIT 1""", (record_id,)
        ).fetchone():
            raise ValueError("O fabricante ainda tem produtos ativos. Atualize os vínculos antes de excluir.")
        dependencies = any(
            con.execute(f"SELECT 1 FROM {table} WHERE {column} = ? LIMIT 1", (record_id,)).fetchone()
            for table, column in DEPENDENCIES[entity]
        )
        if entity == "versions" and not dependencies:
            dependencies = any(
                any(item["id"] == record_id for item in json.loads(row["sources"]))
                for row in con.execute("SELECT sources FROM analysis_runs")
            )
        audit_entity = entity if dependencies else f"{entity}_deleted"
        con.execute(
            """INSERT INTO removed_records(entity, record_id, actor, reason, removed_at)
               VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            (audit_entity, record_id, actor.strip(), reason.strip(), db.timestamp()),
        )
        if dependencies:
            con.execute("DELETE FROM demo_records WHERE entity = ? AND record_id = ?", (entity, record_id))
            return "Arquivo ou cadastro retirado de uso. As relações e o histórico foram preservados."
        if entity == "versions":
            con.execute("DELETE FROM synthetic_versions WHERE version_id = ?", (record_id,))
        con.execute(f"DELETE FROM {entity} WHERE id = ?", (record_id,))
        con.execute("DELETE FROM demo_records WHERE entity = ? AND record_id = ?", (entity, record_id))
        if entity == "versions":
            con.execute(
                "DELETE FROM documents WHERE id = ? AND NOT EXISTS (SELECT 1 FROM versions WHERE document_id = ?)",
                (current["document_id"], current["document_id"]),
            )
        return "Exclusão concluída."


def restore(entity, record_id):
    if entity not in ARCHIVABLE:
        raise ValueError("Registro inválido.")
    with db.connect() as con:
        db.lock_write(con, f"remove:{entity}:{record_id}")
        if not con.execute(f"SELECT 1 FROM {entity} WHERE id = ?", (record_id,)).fetchone():
            raise ValueError("A exclusão definitiva já foi concluída.")
        if entity == "products" and con.execute(
            """SELECT 1 FROM products p JOIN removed_records r ON r.record_id = p.manufacturer_id
               WHERE r.entity = 'manufacturers' AND p.id = ?""", (record_id,)
        ).fetchone():
            raise ValueError("Restaure o fabricante antes do produto.")
        con.execute("DELETE FROM removed_records WHERE entity = ? AND record_id = ?", (entity, record_id))


def purge_demo():
    count = 0
    with db.connect() as con:
        db.lock_write(con, "ram_schema")
        marker = con.execute("SELECT value FROM settings WHERE key = 'initialized'").fetchone()
        if not marker or marker["value"] != "demo":
            raise ValueError("A limpeza de exemplos está disponível somente no ambiente demonstrativo.")
        version_ids = {row["record_id"] for row in con.execute("SELECT record_id FROM demo_records WHERE entity = 'versions'")}
        if any(any(item["id"] in version_ids for item in json.loads(run["sources"]))
               for run in con.execute("SELECT sources FROM analysis_runs")):
            raise ValueError("Uma análise criada na demonstração usa arquivos de exemplo. A limpeza preservou todos os registros.")
        con.execute(
            """DELETE FROM annexes WHERE chapter_id IN (SELECT record_id FROM demo_records WHERE entity='chapters')
               AND version_id IN (SELECT record_id FROM demo_records WHERE entity='versions')"""
        )
        con.execute("DELETE FROM synthetic_versions WHERE version_id IN (SELECT record_id FROM demo_records WHERE entity='versions')")
        for entity in PURGE_ORDER:
            count += con.execute(
                f"DELETE FROM {entity} WHERE id IN (SELECT record_id FROM demo_records WHERE entity = ?)", (entity,)
            ).rowcount
        con.execute("DELETE FROM demo_records")
        con.execute("UPDATE settings SET value = 'demo_limbo' WHERE key = 'initialized'")
    return count


def company_uploads_authorized():
    setting = db.rows("SELECT value FROM settings WHERE key = 'company_uploads'")
    return bool(setting and setting[0]["value"] == "1")


def authorize_company_uploads(enabled, user):
    from regulatory import auth

    with db.connect() as con:
        db.lock_write(con, "company_uploads")
        auth.validate_admin(con, user)
        con.execute(
            """INSERT INTO settings(key, value) VALUES ('company_uploads', ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value""", ("1" if enabled else "0",)
        )
        auth.audit(con, user.id, user.id, "Ambiente autorizado para arquivos reais" if enabled else "Autorização de arquivos reais retirada")


def validate_upload(synthetic):
    from regulatory import auth

    setting = db.rows("SELECT value FROM settings WHERE key = 'initialized'")[0]["value"]
    if setting.startswith("demo"):
        if not synthetic:
            raise ValueError("Use somente arquivos fictícios na demonstração. Confirme a natureza fictícia do upload.")
        return
    if synthetic and auth.production_mode():
        raise ValueError("Arquivos fictícios devem ser carregados no ambiente demonstrativo separado.")
    if not synthetic and auth.production_mode() and not company_uploads_authorized():
        raise ValueError("O administrador precisa registrar a autorização da empresa antes de receber arquivos reais.")
