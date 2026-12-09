"""Biblioteca de treinamento para usuários autenticados."""

import base64
import json
import re
from pathlib import Path
from uuid import uuid4

import streamlit as st

from regulatory import auth, db, ui

ROOT = Path(__file__).with_name("training")
MAX_VIDEO = 20 * 1024 * 1024
CAPTIONS_MAX = 150_000


def catalog():
    index = ROOT / "catalog.json"
    files = json.loads(index.read_text(encoding="utf-8")) if index.is_file() else []
    content = {
        item["slug"]: item | {"mime": "video/mp4", "roles": item.get("roles", list(auth.ROLES)), "hidden": False, "bundled": True}
        for item in files
    }
    for row in db.rows("SELECT slug, title, description, roles, position, mime, hidden FROM training_assets"):
        previous = content.get(row["slug"], {})
        content[row["slug"]] = (previous | row) | {
            "bundled": bool(previous) and not row["mime"], "roles": json.loads(row["roles"])
        }
    return sorted(content.values(), key=lambda item: (item["position"], item["title"]))


def contents(item):
    if item["bundled"]:
        video = ROOT / f'{item["slug"]}.mp4'
        captions = ROOT / f'{item["slug"]}.vtt'
        override = db.rows("SELECT captions FROM training_assets WHERE slug = ?", (item["slug"],))
        text = override[0]["captions"] if override and override[0]["captions"] else (
            captions.read_text(encoding="utf-8") if captions.is_file() else ""
        )
        return video.read_bytes(), "video/mp4", text
    row = db.rows("SELECT video, mime, captions FROM training_assets WHERE slug = ? AND hidden = 0", (item["slug"],))[0]
    return bytes(row["video"]), row["mime"], row["captions"]


def player(video, mime, captions, lesson):
    from streamlit.components.v1 import html

    payload = base64.b64encode(video).decode("ascii")
    label = base64.b64encode(captions.encode("utf-8")).decode("ascii")
    html(
        f"""<html lang="pt-BR"><body style="margin:0;background:#102737;display:grid;place-items:center">
        <video aria-label="Vídeo de treinamento" data-lesson="{ui.h(lesson)}" controls playsinline preload="metadata"
        style="display:block;width:100%;max-height:455px;aspect-ratio:16/9;background:#102737">
        Seu navegador precisa de suporte a vídeo HTML5.</video>"""
        f'<div id="asset" hidden data-video="{payload}" data-subtitles="{label}" data-mime="{ui.h(mime)}"></div>'
        """<script>
        const asset=document.getElementById("asset").dataset;
        const video=document.querySelector("video");
        const blob=(data,type)=>URL.createObjectURL(new Blob([Uint8Array.from(atob(data),c=>c.charCodeAt(0))],{type}));
        video.src=blob(asset.video,asset.mime);
        if(asset.subtitles){
          const track=document.createElement("track");
          track.kind="captions";track.label="Português (Brasil)";track.srclang="pt-BR";track.default=true;
          track.src=blob(asset.subtitles,"text/vtt");video.appendChild(track);
        }
        </script></body></html>""",
        height=456,
        scrolling=False,
    )


def lesson_file(upload, subtitles):
    video, mime = None, ""
    if upload:
        data = upload.getvalue()
        if len(data) > MAX_VIDEO:
            raise ValueError("O vídeo pode ter até 20 MB. Comprima ou divida a gravação.")
        name = upload.name.lower()
        if name.endswith(".mp4") and data[4:8] == b"ftyp":
            mime = "video/mp4"
        elif name.endswith(".webm") and data[:4] == b"\x1a\x45\xdf\xa3":
            mime = "video/webm"
        else:
            raise ValueError("Selecione um vídeo MP4 ou WebM válido.")
        video = data
    captions = None
    if subtitles:
        raw = subtitles.getvalue()
        if len(raw) > CAPTIONS_MAX:
            raise ValueError("A legenda deve ter até 150 KB.")
        try:
            captions = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("Salve o arquivo de legendas em UTF-8.") from exc
        if not re.match(r"^WEBVTT(?:\s|$)", captions):
            raise ValueError("Selecione um arquivo de legendas WEBVTT válido.")
    return video, mime, captions


def management(items, user):
    st.subheader("Gerenciar vídeos")
    mapping = {item["slug"]: item for item in items}
    slug = st.selectbox("Vídeo a gerenciar", [None, *mapping], format_func=lambda key: mapping[key]["title"] if key else "Novo vídeo")
    item = mapping.get(slug, {})
    with st.form(f"training_form_{slug}"):
        title = st.text_input("Título *", item.get("title", ""), max_chars=150).strip()
        description = st.text_area("Descrição", item.get("description", ""), max_chars=1000).strip()
        roles = st.multiselect("Perfis autorizados *", auth.ROLES, default=item.get("roles", list(auth.ROLES)))
        rank = st.number_input("Ordem no catálogo", min_value=1, max_value=1000, value=item.get("position", 90))
        video = st.file_uploader("Vídeo MP4 ou WebM · até 20 MB", type=["mp4", "webm"])
        subtitles = st.file_uploader("Legendas WebVTT", type=["vtt"])
        palette = st.columns(2)
        save = palette[0].form_submit_button("Salvar vídeo", type="primary")
        confirm = st.checkbox("Confirmo a exclusão deste vídeo") if slug and not item["hidden"] else False
        delete = palette[1].form_submit_button("Excluir vídeo") if slug and not item["hidden"] else False
    if not save and not delete:
        return
    try:
        if delete and not confirm:
            raise ValueError("Confirme a exclusão.")
        if not delete and (not title or not roles or (not slug and not video)):
            raise ValueError("Informe o título, os perfis autorizados e o arquivo de um vídeo novo.")
        raw, mime, text = lesson_file(video, subtitles)
        identifier = slug or f"video-{uuid4().hex[:12]}"
        with db.connect() as con:
            db.lock_write(con, f"training:{identifier}")
            if user:
                auth.validate_admin(con, user)
            current = con.execute("SELECT mime, video, captions FROM training_assets WHERE slug = ?", (identifier,)).fetchone()
            if not delete and raw is None and (not item.get("bundled") and (not current or current["video"] is None)):
                raise ValueError("Selecione um vídeo para reativar o item.")
            saved_subtitles = text if text is not None else (current["captions"] if current and raw is None else "")
            values = (identifier, title or item.get("title", ""), description, json.dumps(roles), rank,
                      "" if delete else (mime or (current["mime"] if current else "")),
                      None if delete else (raw if raw is not None else (current["video"] if current else None)),
                      "" if delete else saved_subtitles,
                      int(delete), user.id if user else None, db.timestamp())
            con.execute(
                """INSERT INTO training_assets(slug,title,description,roles,position,mime,video,captions,hidden,updated_by,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO UPDATE
                   SET title=excluded.title, description=excluded.description, roles=excluded.roles, position=excluded.position,
                       mime=excluded.mime, video=excluded.video, captions=excluded.captions, hidden=excluded.hidden,
                       updated_by=excluded.updated_by, updated_at=excluded.updated_at""", values,
            )
    except ValueError as exc:
        st.error(str(exc))
    else:
        ui.flash("Vídeo excluído do catálogo." if delete else "Vídeo salvo.")


def page(user):
    ui.heading("Central de Ajuda e Treinamento", "Assista aos tutoriais e consulte o manual de utilização.")
    items = catalog()
    role = user.role if user else "Administrador"
    admin = user is None or user.can_admin
    labels = ["Vídeos", "Manual"] + (["Gerenciar vídeos"] if admin else [])
    tabs = st.tabs(labels, key="training_tabs", on_change="rerun")
    with tabs[0]:
        visible = {item["slug"]: item for item in items if not item["hidden"] and role in item["roles"]}
        if visible:
            slug = st.selectbox("Escolha um tutorial", visible, format_func=lambda key: visible[key]["title"], key="training_lesson")
            item = visible[slug]
            st.caption(item["description"])
            key = f"player_{item['slug']}"
            if st.button("Carregar vídeo", key=key, type="primary", icon=":material/play_circle:"):
                st.session_state["training_loaded"] = slug
            if st.session_state.get("training_loaded") == slug:
                try:
                    data, mime, subtitles = contents(item)
                    player(data, mime, subtitles, slug)
                except (OSError, IndexError):
                    st.error("O vídeo está temporariamente indisponível.")
            st.caption("Use os controles do player para avançar, pausar, ajustar o volume, ativar legendas ou abrir em tela cheia.")
        else:
            st.info("Nenhum vídeo disponível para este perfil.")
    with tabs[1]:
        manual = ROOT / "manual.md"
        if manual.is_file():
            st.markdown(manual.read_text(encoding="utf-8"))
    if admin:
        with tabs[2]:
            management(items, user)
