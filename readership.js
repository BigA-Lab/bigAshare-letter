(() => {
  const site = new URL('https://biga-lab.github.io/bigAshare-letter/');
  if (location.origin !== site.origin || !location.pathname.startsWith(site.pathname)) return;

  const presenceKey = 'bigalab4cc50c6d';
  const online = document.getElementById('onlineReaders');
  const dot = document.querySelector('.reader-dot');
  const format = new Intl.NumberFormat('zh-CN');
  const validCount = n => Number.isSafeInteger(n) && n >= 0;

  async function fetchJSON(url, options = {}) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 5000);
    try {
      const response = await fetch(url, {
        ...options, signal: controller.signal, cache: 'no-store',
        credentials: 'omit', referrerPolicy: 'no-referrer'
      });
      if (!response.ok) throw new Error('Counter unavailable');
      return await response.json();
    } finally {
      clearTimeout(timeout);
    }
  }

  function cookie(name) {
    return document.cookie.split('; ').find(part => part.startsWith(name + '='))?.slice(name.length + 1);
  }

  // Serialize first visits from simultaneous tabs before calling either service.
  function withCookieLock(name, update) {
    return navigator.locks ? navigator.locks.request(name, update) : update();
  }

  async function loadTotals() {
    // Keep the host-wide marker used by the original Vercount client.
    const name = 'vercount_uv_' + site.host.replace(/[^a-zA-Z0-9_-]/g, '_');
    const isNewUv = await withCookieLock(name, () => {
      if (cookie(name) === '1') return false;
      document.cookie = name + '=1; Path=/; Max-Age=31536000; SameSite=Lax; Secure';
      return cookie(name) === '1';
    });
    const result = await fetchJSON('https://events.vercount.one/api/v2/log', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({url: site.href, isNewUv})
    });
    if (result.status !== 'success') return;
    const {site_uv, site_pv} = result.data;
    if (validCount(site_uv)) {
      const uv = format.format(site_uv);
      const totalEl = document.getElementById('totalReaders');
      if (totalEl) totalEl.textContent = uv;
      const uvEl = document.getElementById('vercount_value_site_uv');
      if (uvEl) uvEl.textContent = uv;
    }
    const pvEl = document.getElementById('vercount_value_site_pv');
    if (validCount(site_pv) && pvEl) pvEl.textContent = format.format(site_pv);
  }

  function presenceId() {
    const name = 'biga_letter_presence';
    return withCookieLock(name, () => {
      // Only correlate tabs during this active window. Keep the ID on the project path.
      let id = cookie(name);
      if (!/^[a-f0-9]{32}$/.test(id || '')) id = crypto.randomUUID().replaceAll('-', '');
      document.cookie = name + '=' + id + '; Path=' + site.pathname + '; Max-Age=90; SameSite=Lax; Secure';
      return cookie(name);
    });
  }

  let generation = 0;
  let timer;
  function showOnline(count) {
    online.textContent = validCount(count) ? format.format(count) : '—';
    dot.classList.toggle('live', validCount(count) && count > 0);
  }

  async function heartbeat(current) {
    try {
      const id = await presenceId();
      if (current !== generation) return;
      if (!id) throw new Error('Visitor storage unavailable');
      const url = new URL('https://meusonline.com/ping.php');
      url.search = new URLSearchParams({site: presenceKey, v: id});
      const stats = await fetchJSON(url);
      if (current === generation) showOnline(stats.site === presenceKey && !stats.error ? stats.active_now : null);
    } catch {
      if (current === generation) showOnline(null);
    } finally {
      if (current === generation) timer = setTimeout(() => heartbeat(current), 30000);
    }
  }

  function refreshPresence() {
    clearTimeout(timer);
    generation++;
    showOnline(null);
    if (!document.hidden) heartbeat(generation);
  }

  loadTotals().catch(() => {}); // Unavailable totals retain their placeholders.
  document.addEventListener('visibilitychange', refreshPresence);
  refreshPresence();
})();
