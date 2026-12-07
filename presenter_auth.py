"""Presentation account: a separate Streamlit session, not a Oneulhere account."""

from hashlib import pbkdf2_hmac
from hmac import compare_digest
from time import monotonic

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

# OWASP password storage guidance for PBKDF2-HMAC-SHA256.
ITERATIONS = 600_000


def get_config():
    try:
        config = st.secrets['presenter_auth']
        name = config['username'].strip()
        salt = bytes.fromhex(config['salt_hex'])
        digest = bytes.fromhex(config['digest_hex'])
        cooldown = float(config['retry_seconds'])
    except (StreamlitSecretNotFoundError, KeyError, TypeError, ValueError, AttributeError):
        return None
    if not name or len(name) > 64 or len(salt) != 16 or len(digest) != 32 or not 1 <= cooldown <= 60:
        return None
    return name, salt, digest, cooldown


def password_matches(expected_name, typed_name, typed_password, salt, expected_digest):
    if not typed_name or not typed_password or len(typed_name) > 64 or len(typed_password) > 128:
        return False
    actual = pbkdf2_hmac('sha256', typed_password.encode('utf-8'), salt, ITERATIONS)
    good_name = compare_digest(expected_name.encode('utf-8'), typed_name.encode('utf-8'))
    good_password = compare_digest(expected_digest, actual)
    return good_name and good_password


def require_presenter():
    config = get_config()
    if config is None:
        st.title('오늘은여기 · 발표 계정')
        st.info('발표 계정 설정이 아직 완료되지 않았어요.')
        return False
    name, salt, digest, cooldown = config
    state = st.session_state
    session_key = 'oneulhere_presenter_session'
    if state.get(session_key) == (name, digest):
        label, control = st.columns([4, 1])
        label.caption('발표 계정 · ' + name)
        if control.button('로그아웃', key='presenter_logout'):
            state.pop(session_key, None)
            st.rerun()
        return True

    def sign_in():
        typed_name = state.pop('oneulhere_presenter_input_id', '').strip()
        typed_password = state.pop('oneulhere_presenter_input_pw', '')
        now = monotonic()
        if now < state.get('oneulhere_presenter_retry_at', 0):
            state['oneulhere_presenter_error'] = '잠시 뒤 다시 시도해 주세요.'
            return
        state['oneulhere_presenter_retry_at'] = now + cooldown
        if password_matches(name, typed_name, typed_password, salt, digest):
            state[session_key] = name, digest
            state.pop('oneulhere_presenter_error', None)
        else:
            state['oneulhere_presenter_error'] = '아이디 또는 비밀번호가 맞지 않아요.'

    st.title('오늘은여기 · 발표 계정')
    st.caption('이 계정은 발표용 Streamlit에서만 사용합니다.')
    with st.form('oneulhere_presenter_login', clear_on_submit=True):
        st.text_input('아이디', max_chars=64, key='oneulhere_presenter_input_id', autocomplete='username')
        st.text_input('비밀번호', type='password', max_chars=128, key='oneulhere_presenter_input_pw', autocomplete='current-password')
        st.form_submit_button('로그인', type='primary', on_click=sign_in)
    if state.get('oneulhere_presenter_error'):
        st.error(state['oneulhere_presenter_error'])
    return False
