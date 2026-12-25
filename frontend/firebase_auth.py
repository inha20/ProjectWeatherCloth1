"""Firebase 이메일/비밀번호 로그인 (REST API). 비밀번호는 저장하지 않는다."""

import os
import time

import requests
import streamlit as st

API_KEY = os.getenv("FIREBASE_WEB_API_KEY", "")


def _call(url: str, **kwargs):
    res = requests.post(f"{url}?key={API_KEY}", timeout=10, **kwargs)
    return res.json() if res.status_code == 200 else None


def _remember(uid: str, token: str, refresh: str, expires_in: str):
    st.session_state.auth = {"uid": uid, "token": token, "refresh": refresh,
                             "expires": time.time() + int(expires_in) - 60}


def sidebar_login():
    """로그인 화면을 그리고 (uid, 요청 헤더)를 돌려준다. 로그인 전에는 ("", {})."""
    auth = st.session_state.get("auth")
    if auth and time.time() >= auth["expires"]:
        data = _call("https://securetoken.googleapis.com/v1/token",
                     data={"grant_type": "refresh_token", "refresh_token": auth["refresh"]})
        if data:
            _remember(data["user_id"], data["id_token"], data["refresh_token"], data["expires_in"])
        else:
            del st.session_state["auth"]
        auth = st.session_state.get("auth")

    if auth:
        st.success("로그인됨")
        if st.button("로그아웃"):
            del st.session_state["auth"]
            st.rerun()
        return auth["uid"], {"Authorization": f"Bearer {auth['token']}"}

    with st.form("login"):
        email = st.text_input("이메일")
        password = st.text_input("비밀번호 (6자 이상)", type="password")
        login = st.form_submit_button("로그인")
        signup = st.form_submit_button("계정 만들기")
    if login or signup:
        action = "signUp" if signup else "signInWithPassword"
        data = _call(f"https://identitytoolkit.googleapis.com/v1/accounts:{action}",
                     json={"email": email, "password": password, "returnSecureToken": True})
        if data:
            _remember(data["localId"], data["idToken"], data["refreshToken"], data["expiresIn"])
            st.rerun()
        st.error("이메일이나 비밀번호를 확인해 주세요.")
    return "", {}
