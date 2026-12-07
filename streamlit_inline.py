"""Mount the original React web surface directly in a Streamlit-owned document."""
from http.cookies import SimpleCookie
from json import dumps, loads
from pathlib import Path
from re import fullmatch
from time import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import streamlit as st


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def origin(value):
    u = urlsplit(value)
    if u.scheme != 'https' or not u.hostname or u.port or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:
        raise ValueError('Invalid configured origin')
    return f'https://{u.hostname}'


def request(base, route, method='GET', headers=None):
    # Identify this server integration explicitly rather than using urllib's default signature.
    req = Request(base + route, method=method, headers={
        'Accept': 'application/json', 'User-Agent': 'Oneulhere-Streamlit-Session/1.0', **(headers or {}),
    })
    with build_opener(NoRedirect).open(req, timeout=12) as r:
        return loads(r.read()), r.headers


@st.cache_data(show_spinner=False)
def load_manifest():
    # Pin the browser asset listing to the verified build, so anonymous rendering
    # does not depend on an outbound request or on private authentication settings.
    data = loads(Path(__file__).with_name('streamlit_inline_release.json').read_text(encoding='utf-8'))
    base = origin(data['backend'])
    app_origin = origin(data['streamlit_origin'])
    for key, suffix in [('entry','.js'), ('css','.css')]:
        url = data.get(key, '')
        if not url.startswith(base + '/assets/') or not url.endswith(suffix):
            raise ValueError('Untrusted asset manifest')
        if not fullmatch(r'https://[A-Za-z0-9.-]+/assets/[A-Za-z0-9_.-]+', url):
            raise ValueError('Untrusted asset URL')
    return base, app_origin, data


class SessionConnectionError(ValueError):
    pass


def backend_session(base, bridge):
    if not getattr(st.user, 'is_logged_in', False):
        return None
    subject = st.user.get('sub')
    access = st.user.tokens.get('access')
    if not subject or not access:
        raise SessionConnectionError('카카오 토큰을 받지 못했어요. 다시 로그인해 주세요.')
    old = st.session_state.get('inline_session')
    if old and old['subject'] == subject and old['expires_at'] > time()*1000:
        return old['token']
    try:
        result, headers = request(base, '/api/auth/streamlit-session', 'POST', {
            'Authorization': 'Bearer ' + access, 'X-Oneulhere-Streamlit-Key': bridge,
        })
    except HTTPError as exc:
        known = {
            'BRIDGE_DISABLED', 'NOT_AUTHORIZED', 'KAKAO_TOKEN_EXPIRED',
            'KAKAO_TOKEN_INVALID', 'KAKAO_UNAVAILABLE', 'KAKAO_IDENTITY_MISMATCH',
            'BRIDGE_UNAVAILABLE', 'API_UNAVAILABLE',
        }
        try:
            code = loads(exc.read(8192)).get('error', {}).get('code')
        except (ValueError, AttributeError, OSError):
            code = None
        detail = code if isinstance(code, str) and code in known else f'HTTP {exc.code}'
        raise SessionConnectionError(f'여행 서버가 연결을 완료하지 못했어요. ({detail})') from None
    except (URLError, TimeoutError):
        raise SessionConnectionError('Streamlit에서 여행 서버에 연결하지 못했어요. (NETWORK)') from None
    except ValueError:
        raise SessionConnectionError('여행 서버가 올바른 응답을 주지 않았어요. (RESPONSE)') from None
    jar = SimpleCookie()
    for item in headers.get_all('Set-Cookie', []):
        jar.load(item)
    cookie = jar.get('__Host-oneulhere_session')
    if not cookie or not fullmatch(r'[A-Za-z0-9_-]{40,64}', cookie.value):
        raise SessionConnectionError('여행 서버가 세션을 발급하지 못했어요. (SESSION_COOKIE)')
    token = cookie.value
    st.session_state['inline_session'] = {'subject': subject, 'token': token, 'expires_at': result['expiresAt']}
    return token


SCRIPT = r"""
(() => {
  const options = __INLINE_CONFIG__;
  let host = window;
  try {
    if (window.frameElement?.title === 'streamlitApp' && window.parent.location.origin === options.origin) host = window.parent;
  } catch (e) { if (e.name !== 'SecurityError') throw e; }
  if (host.location.origin !== options.origin) throw new Error('Unexpected Streamlit origin');
  const doc = host.document;
  if (doc.getElementById('oneulhere-inline-root')) return;
  for (const [name,value] of Object.entries(options.assets.attrs)) {
    if (name === 'lang' || name.startsWith('data-')) doc.documentElement.setAttribute(name, value);
  }
  let preference = 'system';
  try { const saved = host.localStorage.getItem('oneulhere.web-theme'); if (['light','dark'].includes(saved)) preference = saved; } catch {}
  const dark = preference === 'dark' || (preference === 'system' && host.matchMedia('(prefers-color-scheme: dark)').matches);
  const theme = dark ? 'dark' : 'light';
  doc.documentElement.dataset.oneulhereTheme = theme;
  doc.documentElement.dataset.oneulhereThemePreference = preference;
  doc.documentElement.dataset.seedColorMode = dark ? 'dark-only' : 'light-only';
  doc.documentElement.dataset.seedUserColorScheme = theme;
  doc.documentElement.style.colorScheme = theme;
  const marker = 'react-check';
  const carry = (candidate) => {
    if (candidate === undefined || candidate === null) return candidate;
    const u = new URL(String(candidate), host.location.href);
    if (u.origin !== options.origin) return candidate;
    if (u.pathname.startsWith('/trips/')) {
      u.searchParams.delete('view');
      const route = u.pathname + u.search + u.hash;
      return '/?' + new host.URLSearchParams({view: marker, route}).toString();
    }
    u.searchParams.set('view', marker);
    return u.pathname + u.search + u.hash;
  };
  for (const method of ['pushState','replaceState']) {
    const original = host.history[method].bind(host.history);
    host.history[method] = (state, unused, target) => original(state,unused,carry(target));
  }
  if (options.session) {
    const prior = host.sessionStorage.getItem('oneulhere-inline-return');
    host.sessionStorage.removeItem('oneulhere-inline-return');
    if (prior && prior.startsWith('/') && !prior.startsWith('//') && !prior.includes('\\')) host.history.replaceState(null,'',prior);
  }
  const originalFetch = host.fetch.bind(host);
  host.fetch = (input, init) => {
    const address = typeof input === 'string' || input instanceof host.URL ? String(input) : input?.url;
    if (!address) return originalFetch(input, init);
    const url = new URL(address, host.location.href);
    if (url.origin !== options.origin || !url.pathname.startsWith('/api/')) return originalFetch(input, init);
    const requestInput = typeof input === 'string' || input instanceof host.URL ? null : input;
    const headers = new host.Headers(init?.headers ?? requestInput?.headers);
    headers.delete('authorization');
    if (options.session) headers.set('Authorization', 'Bearer ' + options.session);
    const method = init?.method ?? requestInput?.method ?? 'GET';
    const payload = { ...init, method, headers, credentials:'omit', redirect:'error' };
    if (requestInput && (method !== 'GET' && method !== 'HEAD') && !init?.body) {
      payload.body = requestInput.body; payload.duplex = 'half';
    }
    return originalFetch(options.backend + url.pathname + url.search, payload);
  };
  const css = doc.createElement('link'); css.rel='stylesheet'; css.href=options.assets.css; css.crossOrigin='anonymous';
  const root = doc.createElement('div'); root.id='oneulhere-inline-root';
  const visibility = doc.createElement('style');
  visibility.textContent = '#root[hidden]{display:none!important}';
  doc.head.append(css, visibility); doc.body.append(root);
  const script = doc.createElement('script'); script.type='module'; script.src=options.assets.entry; script.crossOrigin='anonymous';
  script.addEventListener('load', () => {const old=doc.getElementById('root'); if(old && old!==root) old.hidden=true;});
  doc.head.append(script);
})()
"""


def render_inline():
    if st.query_params.get('logout') == '1':
        st.session_state.pop('inline_session', None)
        if getattr(st.user, 'is_logged_in', False):
            st.logout()
        del st.query_params['logout']
        st.rerun()
    if st.query_params.get('login') == '1' and not getattr(st.user, 'is_logged_in', False):
        st.login('kakao')
        st.stop()
    try:
        backend, app_origin, assets = load_manifest()
    except (KeyError, ValueError, OSError):
        st.error('원본 여행 화면을 불러오지 못했어요. 공개 기본 화면은 그대로 이용할 수 있어요.')
        return
    try:
        session = None
        if getattr(st.user, 'is_logged_in', False):
            cfg = st.secrets['native_trips']
            if origin(cfg['backend_origin']) != backend or origin(cfg['streamlit_origin']) != app_origin:
                raise ValueError('Authentication origins differ from the verified release')
            session = backend_session(backend, cfg['bridge_key'])
    except (KeyError, ValueError, OSError) as error:
        st.error('카카오 로그인은 됐지만 여행 서버에 연결하지 못했어요.')
        st.caption(str(error) if isinstance(error, SessionConnectionError) else 'Streamlit 여행 서버 연결 설정을 확인해 주세요. (CONFIG)')
        if st.button('다시 로그인'):
            st.logout()
        return
    options = dumps({'origin': app_origin, 'backend': backend, 'assets': assets, 'session': session})
    st.html('<script>' + SCRIPT.replace('__INLINE_CONFIG__', options.replace('<',r'\u003c')) + '</script>', unsafe_allow_javascript=True)
