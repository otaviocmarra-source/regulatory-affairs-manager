"""Referências oficiais e materiais internos versionados."""

import json
import re
from urllib.parse import urlsplit

import requests
import streamlit as st
from lxml import html

from regulatory import db, ui

KINDS = ["Norma complementar", "Manual", "Orientação oficial", "Procedimento interno"]
VERIFY_HOSTS = {"www.gov.br", "gov.br", "www.in.gov.br", "in.gov.br", "bvsms.saude.gov.br",
                "anvisalegis.datalegis.net", "www.planalto.gov.br", "planalto.gov.br"}


def verify_law(current):
    parts = urlsplit(current["url"])
    if parts.scheme != "https" or parts.hostname not in VERIFY_HOSTS or parts.port not in (None, 443):
        raise ValueError("Use um domínio oficial cadastrado para verificação automática.")
    try:
        with requests.get(current["url"], timeout=(6, 12), allow_redirects=False, stream=True) as response:
            if response.status_code != 200:
                raise ValueError(f'A fonte respondeu com HTTP {response.status_code}. Abra o link para verificar manualmente.')
            content = response.raw.read(1_500_000, decode_content=True)
    except requests.RequestException as exc:
        raise ValueError("A fonte oficial está indisponível para verificação.") from exc
    if parts.hostname != "anvisalegis.datalegis.net":
        raise ValueError("Link oficial acessível. A vigência desta fonte requer validação manual.")
    doc = html.fromstring(content)
    title = doc.xpath("string(//title)")
    parts = current["identifier"].split()
    number = parts[1].split("/", 1)[0] if len(parts) > 1 else ""
    if not number or not re.search(rf"\b{re.escape(number)}\b", title):
        raise ValueError("A fonte respondeu, mas o título do ato não corresponde ao número cadastrado.")
    for element in doc.xpath("//script|//style"):
        element.drop_tree()
    text = " ".join(doc.text_content().split())
    header = text.split("+ | -", 1)[-1][:180]
    options = ("Vigente com alterações", "Revogado", "Suspenso", "Alterador", "Vigente")
    status = next((value for value in options if header.casefold().startswith(value.casefold())), None)
    if not status:
        raise ValueError("A fonte está acessível. Confira manualmente a situação e os prazos da norma.")
    content = {key: current[key] for key in db.TABLES["laws"]}
    content.update(status=status, verified=db.today().isoformat())
    db.save("laws", content, current["id"])


def library(admin):
    st.subheader("Manuais, orientações e procedimentos")
    items = db.rows(
        "SELECT k.*, l.identifier AS law FROM knowledge k LEFT JOIN laws l ON l.id = k.law_id ORDER BY k.id DESC"
    )
    search = st.text_input("Buscar na base de conhecimento", key="know_search",
                           placeholder="Assunto, classe ou dispositivo").strip().casefold()
    visible = [item for item in items if search in f'{item["title"]} {item["applicability"]} {item["body"]}'.casefold()]
    for item in visible:
        with st.expander(f'{item["kind"]} · {item["title"]}'):
            st.caption(f'{item["edition"] or "Edição não informada"} · Atualizado em {ui.friendly_date(item["updated_at"])}')
            st.text(item["applicability"])
            st.text(item["body"])
            if item["law"]:
                st.caption(f'Norma vinculada — {item["law"]}')
            if item["source_url"]:
                st.link_button("Consultar fonte oficial", item["source_url"])
            history = db.rows("SELECT * FROM knowledge_history WHERE knowledge_id = ? ORDER BY id DESC", (item["id"],))
            if history:
                ui.table([json.loads(row["snapshot"]) | {"archived": row["captured_at"]} for row in history],
                         {"archived": "Data da alteração", "title": "Título anterior", "edition": "Edição", "body": "Conteúdo anterior"})
    if not visible:
        st.info("Nenhum material cadastrado para esta busca.")
    if not admin:
        return
    with st.expander("Cadastrar ou atualizar material"):
        item = ui.edit_picker(items, lambda row: row["title"], "knowledge_edit", create="Novo material")
        laws = db.rows("SELECT * FROM laws ORDER BY identifier")
        with st.form(f'knowledge_form_{item.get("id", "new")}'):
            title = ui.text_input("Título *", item, "title")
            kind = ui.select_value("Tipo", KINDS, item, "kind")
            edition = ui.text_input("Edição, versão ou referência", item, "edition")
            applicability = ui.text_input("Aplicabilidade · classes, tipo ou etapa *", item, "applicability", max_chars=600)
            url = ui.text_input("Link oficial", item, "source_url", max_chars=500)
            law = ui.record_picker("Norma relacionada", laws, lambda row: row["identifier"], "knowledge_law",
                                   selected=item.get("law_id"), placeholder="Opcional")
            body = ui.text_input("Conteúdo ou resumo *", item, "body", area=True, max_chars=12_000)
            if st.form_submit_button("Salvar material", type="primary"):
                try:
                    ui.required(dict(title=title, applicability=applicability, body=body), ("title", "applicability", "body"))
                    ui.valid_url(url)
                    if kind != "Procedimento interno" and not url and not law:
                        raise ValueError("Vincule uma norma ou informe o link de uma fonte oficial.")
                    if url and urlsplit(url).hostname not in VERIFY_HOSTS:
                        raise ValueError("Informe uma fonte oficial cadastrada.")
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    values = (title, kind, applicability, body, law["id"] if law else None, url, edition, db.timestamp())
                    with db.connect() as con:
                        db.lock_write(con, "knowledge")
                        if item:
                            current = con.execute("SELECT * FROM knowledge WHERE id = ?", (item["id"],)).fetchone()
                            con.execute("INSERT INTO knowledge_history(knowledge_id, snapshot, captured_at) VALUES (?, ?, ?)",
                                        (item["id"], json.dumps(dict(current), ensure_ascii=False), db.timestamp()))
                            con.execute(
                                """UPDATE knowledge SET title = ?, kind = ?, applicability = ?, body = ?, law_id = ?,
                                   source_url = ?, edition = ?, updated_at = ? WHERE id = ?""", (*values, item["id"]),
                            )
                        else:
                            con.execute(
                                """INSERT INTO knowledge(title, kind, applicability, body, law_id, source_url, edition, updated_at)
                                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", values,
                            )
                    ui.flash("Material salvo.")
