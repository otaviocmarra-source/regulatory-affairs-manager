"""Shared provider controls for an authorized ChatGPT plan."""

import streamlit as st

from regulatory import siwc, siwc_plan


def available(user):
    settings = siwc.client()
    if not user or not settings or not settings.plan_enabled:
        return False
    link = siwc.link_info(user, settings)
    return bool(link and link["plan"])


def model_picker(user, key):
    state = f"chatgpt_models_{key}_{user.id}"
    if st.button("Consultar modelos da assinatura", key=f"{state}_refresh"):
        try:
            with st.spinner("Consultando os modelos liberados para sua conta…"):
                st.session_state[state] = siwc_plan.catalog(user)
        except ValueError as error:
            st.session_state.pop(state, None)
            st.error(str(error))
    models = st.session_state.get(state, {})
    if not models:
        st.caption("Consulte os modelos da conta vinculada para escolher um antes de usar a assinatura.")
        return None
    return st.selectbox("Modelo da assinatura", list(models), format_func=models.get, key=f"{state}_model")
