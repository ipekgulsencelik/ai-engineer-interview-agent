from __future__ import annotations

import streamlit as st

from src.ui.auth_state import pop_notice, sign_in
from src.ui.exceptions.api_client_error import APIClientError
from src.ui.services.api_client import APIClient


class LoginPage:
    """Sign in or create an account; shown until the user is signed in."""

    @staticmethod
    def render() -> None:
        st.title("AI Engineer Interview")
        notice = pop_notice()
        if notice:
            st.warning(notice)
        st.write(
            "Sign in to analyse your CV and practise adaptive interviews. "
            "Your interviews are private to your account."
        )
        sign_in_tab, register_tab = st.tabs(["Sign in", "Create account"])

        with sign_in_tab, st.form("sign_in"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", type="primary"):
                LoginPage._submit(APIClient.login, username, password)

        with register_tab, st.form("register"):
            st.caption(
                "Username: 3-32 lowercase letters, digits, '.', '_' or '-'. "
                "Password: at least 10 characters. Use a pseudonym if you prefer."
            )
            new_username = st.text_input("Username", key="register_username")
            new_password = st.text_input("Password", type="password", key="register_password")
            confirm = st.text_input("Repeat password", type="password", key="register_confirm")
            if st.form_submit_button("Create account", type="primary"):
                if new_password != confirm:
                    st.error("Passwords do not match.")
                else:
                    LoginPage._submit(APIClient.register, new_username, new_password)

    @staticmethod
    def _submit(action, username: str, password: str) -> None:
        if not username.strip() or not password:
            st.error("Enter a username and a password.")
            return
        try:
            sign_in(action(username=username, password=password))
        except APIClientError as exc:
            st.error(str(exc))
            return
        st.rerun()
