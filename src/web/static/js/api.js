// Shared API Client & Automatic CSRF + 401 Session Interceptor

(function installApiFetchInterceptor() {
  const originalFetch = window.fetch.bind(window);
  window._rawFetch = originalFetch;

  window.fetch = async function(input, init) {
    const url = (typeof input === 'string') ? input : (input && input.url ? input.url : '');
    const isApi = url.startsWith('/api/');
    if (!isApi) {
      return originalFetch(input, init);
    }

    const opts = Object.assign({}, init || {});
    const hdrs = new Headers(opts.headers || {});
    if (!hdrs.has('X-Requested-With')) {
      hdrs.set('X-Requested-With', 'SentinelApp');
    }
    opts.headers = hdrs;
    if (!opts.credentials) {
      opts.credentials = 'same-origin';
    }

    const resp = await originalFetch(input, opts);
    if (resp.status === 401 && !url.startsWith('/api/auth/')) {
      if (typeof showAuthOverlay === 'function') {
        showAuthOverlay('세션이 만료되었거나 관리자에 의해 종료되었습니다. 다시 로그인해 주세요.');
      }
    }
    return resp;
  };
})();

async function apiFetch(url, options = {}) {
  const headers = Object.assign({}, options.headers || {});
  if (options.body && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  return fetch(url, Object.assign({}, options, { headers }));
}

async function apiJson(url, options = {}) {
  const resp = await apiFetch(url, options);
  const data = await resp.json();
  if (!resp.ok) {
    throw new Error(data.error || ('HTTP ' + resp.status));
  }
  return data;
}
