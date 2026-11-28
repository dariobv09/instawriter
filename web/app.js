'use strict';
const $ = id => document.getElementById(id);
const onboard = ['welcome', 'how', 'sheets', 'result'];
let side = 'odd', files = [];
let authMode = 'login';
const state = {
  user: null,
  profile: null,
  library: null,
  lastDoc: null,
};
const margins = {
  odd: { top: 22, bottom: 10, left: 25, right: 10 },
  even: { top: 22, bottom: 10, left: 10, right: 25 },
};

function toast(message) {
  $('toast').textContent = message;
  $('toast').style.display = 'block';
  setTimeout(() => ($('toast').style.display = 'none'), 3500);
}

async function api(path, opts = {}) {
  const init = { credentials: 'same-origin', ...opts };
  if (init.body && !(init.body instanceof FormData) && typeof init.body !== 'string') {
    init.headers = { 'Content-Type': 'application/json', ...(init.headers || {}) };
    init.body = JSON.stringify(init.body);
  }
  const res = await fetch(path, init);
  let data = null;
  const ct = res.headers.get('content-type') || '';
  if (ct.includes('application/json')) {
    data = await res.json();
  }
  if (!res.ok) {
    const detail = data?.detail;
    const msg =
      typeof detail === 'string'
        ? detail
        : detail?.message || 'Ha ocurrido un error al conectar con el servidor.';
    const err = new Error(msg);
    err.status = res.status;
    err.detail = detail;
    throw err;
  }
  return data;
}

function hasReadyLibrary() {
  return Boolean(state.library && state.library.status === 'ready');
}

function updateUserUI() {
  const loggedIn = Boolean(state.user);
  const ready = hasReadyLibrary();
  $('mode-badge').hidden = !loggedIn;
  $('mode-badge').textContent = loggedIn ? state.user.email : '';
  if ($('home-editor-btn')) {
    $('home-editor-btn').disabled = !ready;
    $('home-lock-note').hidden = ready;
  }
  if ($('sheets-status')) {
    if (ready) {
      $('sheets-status').textContent = 'Tu biblioteca ya está lista. Puedes repetir fichas si quieres actualizarla.';
    } else {
      $('sheets-status').textContent = 'Sube tus 7 fotos para procesar y guardar tu biblioteca personal.';
    }
  }
}

function go(route) {
  if (location.hash === '#' + route) routeView();
  else location.hash = route;
}

function routeView() {
  let route = location.hash.slice(1) || 'login';
  if (!state.user && route !== 'login') {
    route = 'login';
    if (location.hash !== '#login') {
      location.hash = 'login';
      return;
    }
  }
  if (state.user && ['editor', 'format', 'download'].includes(route) && !hasReadyLibrary()) {
    toast('Primero debes enviar y procesar tus 7 fichas.');
    if (location.hash !== '#sheets') {
      location.hash = 'sheets';
      return;
    }
    route = 'sheets';
  }
  document.body.classList.toggle('login-page', route === 'login');
  const screen = onboard.includes(route) ? 'onboarding' : route;
  if (!$(screen)?.classList.contains('screen')) {
    go(state.user ? 'home' : 'login');
    return;
  }
  document.querySelectorAll('dialog[open]').forEach(d => d.close());
  document.querySelectorAll('main>.screen').forEach(s => (s.hidden = s.id !== screen));
  $('top-action').href = route === 'settings' ? '#home' : '#settings';
  $('top-action').textContent = route === 'settings' ? '⌂' : '⚙';
  $('top-action').setAttribute('aria-label', route === 'settings' ? 'Menú principal' : 'Ajustes');
  document.title =
    'InstaWriter · ' +
    ({
      login: 'Acceso',
      home: 'Tu espacio',
      editor: 'Tu texto',
      format: 'Formato',
      download: 'Descarga',
      settings: 'Ajustes',
    }[route] || 'Tu letra');
  if (onboard.includes(route)) {
    requestAnimationFrame(() => $(route).scrollIntoView({ behavior: 'instant', block: 'start' }));
  } else {
    window.scrollTo(0, 0);
  }
  if (route === 'editor') requestAnimationFrame(resizeEditor);
  if (route === 'format') updatePreview();
  if (route === 'download' && state.lastDoc) {
    $('pdf-filename').textContent = `instawriter-${state.lastDoc.id.slice(0, 8)}.pdf`;
    $('pdf-detail').textContent = `${state.lastDoc.page_count} página(s) · Tu letra real`;
  }
}

window.addEventListener('hashchange', routeView);
document.querySelectorAll('[data-go]').forEach(b => (b.onclick = () => go(b.dataset.go)));
document.querySelectorAll('[data-scroll]').forEach(b => (b.onclick = () => $(b.dataset.scroll).scrollIntoView({ behavior: 'smooth' })));
document.querySelectorAll('[data-close]').forEach(b => (b.onclick = () => b.closest('dialog').close()));
document.querySelectorAll('[data-policy]').forEach(b => (b.onclick = () => $('policy-dialog').showModal()));

// --- Auth ---
document.querySelectorAll('[data-auth-mode]').forEach(btn => {
  btn.onclick = () => {
    authMode = btn.dataset.authMode;
    document.querySelectorAll('[data-auth-mode]').forEach(b => {
      b.classList.toggle('active', b === btn);
      b.setAttribute('aria-pressed', String(b === btn));
    });
    $('auth-submit').textContent = authMode === 'signup' ? 'Crear cuenta' : 'Entrar';
    $('password').autocomplete = authMode === 'signup' ? 'new-password' : 'current-password';
    $('auth-status').textContent = '';
  };
});

async function loadLibraries() {
  const data = await api('/api/libraries');
  const libs = data.libraries || [];
  state.library = libs.find(l => l.status === 'ready') || libs[0] || null;
  updateUserUI();
}

$('login-form').onsubmit = async e => {
  e.preventDefault();
  const email = $('email').value.trim();
  const password = $('password').value;
  $('auth-status').textContent = '';
  $('auth-submit').disabled = true;
  try {
    const endpoint = authMode === 'signup' ? '/api/auth/signup' : '/api/auth/login';
    const data = await api(endpoint, { method: 'POST', body: { email, password } });
    $('password').value = '';
    if (data.requires_email_confirmation) {
      $('auth-status').textContent = data.message || 'Revisa tu correo para confirmar tu cuenta.';
      return;
    }
    state.user = data.user;
    state.profile = data.profile;
    await loadLibraries();
    if (state.profile?.policy_accepted_at) $('consent').checked = true;
    go(state.library?.status === 'ready' ? 'home' : 'welcome');
  } catch (err) {
    $('auth-status').textContent = err.message;
  } finally {
    $('auth-submit').disabled = false;
  }
};

$('forgot-password').onclick = async () => {
  const email = $('email').value.trim();
  if (!email) {
    $('auth-status').textContent = 'Escribe tu correo arriba para enviarte el enlace de recuperación.';
    $('email').focus();
    return;
  }
  try {
    const data = await api('/api/auth/forgot-password', { method: 'POST', body: { email } });
    $('auth-status').textContent = data.message;
  } catch (err) {
    $('auth-status').textContent = err.message;
  }
};

$('welcome-next').onclick = async () => {
  if (!$('consent').checked) {
    $('consent-error').textContent = 'Marca la casilla para aceptar y continuar.';
    return;
  }
  $('consent-error').textContent = '';
  $('welcome-next').disabled = true;
  try {
    const res = await api('/api/auth/consent', {
      method: 'PUT',
      body: { policy_version: 'borrador-2026-11' },
    });
    state.profile = res.profile;
  } catch (err) {
    $('consent-error').textContent = err.message;
    $('welcome-next').disabled = false;
    return;
  }
  $('welcome-next').disabled = false;
  $('how').scrollIntoView({ behavior: 'smooth' });
};

// --- Plantilla y subida de 7 fichas ---
$('templates').onclick = () => toast('Descargando plantilla-instawriter.pdf (7 páginas)…');
$('photos').onchange = () => {
  files = Array.from($('photos').files);
  $('file-list').replaceChildren();
  files.forEach(f => {
    const li = document.createElement('li');
    li.textContent = f.name + ' · ' + (f.size / 1024 / 1024).toFixed(1) + ' MB';
    $('file-list').append(li);
  });
};

function result(issue, message) {
  $('result-mark').textContent = issue ? '!' : '✓';
  $('result-title').textContent = issue ? 'Vamos a revisar tus fichas.' : 'Tu letra, lista para empezar.';
  $('result-message').textContent = message;
  $('go-home-btn').hidden = issue || !hasReadyLibrary();
  $('retry-sheets').hidden = !issue;
  go('result');
}

$('retry-sheets').onclick = () => go('sheets');

$('send-sheets').onclick = async () => {
  const bad = files.some(
    f => !['image/jpeg', 'image/png', 'image/webp'].includes(f.type) || f.size > 15 * 1024 * 1024
  );
  if (files.length !== 7 || bad) {
    result(
      true,
      bad
        ? 'Hay un archivo incompatible o de más de 15 MB. Selecciona siete imágenes JPG, PNG o WebP.'
        : 'Has seleccionado ' + files.length + ' fotos. Necesitamos siete, una por página.'
    );
    return;
  }

  const btn = $('send-sheets');
  btn.disabled = true;
  try {
    if (!state.library) {
      $('sheets-status').textContent = 'Creando tu biblioteca personal…';
      const created = await api('/api/libraries', { method: 'POST', body: { name: 'Mi letra' } });
      state.library = created.library;
    }
    const libId = state.library.id;
    for (let i = 0; i < files.length; i++) {
      $('sheets-status').textContent = `Subiendo ficha ${i + 1} de 7…`;
      const form = new FormData();
      form.append('sheet_number', String(i + 1));
      form.append('file', files[i]);
      await api(`/api/libraries/${libId}/sheets`, { method: 'POST', body: form });
    }
    $('sheets-status').textContent = 'Procesando y vectorizando tus trazos…';
    let { job } = await api(`/api/libraries/${libId}/process`, {
      method: 'POST',
      body: { run_in_background: false },
    });
    while (job && (job.status === 'queued' || job.status === 'processing')) {
      await new Promise(r => setTimeout(r, 1500));
      job = (await api(`/api/jobs/${job.id}`)).job;
    }
    const detail = await api(`/api/libraries/${libId}`);
    state.library = detail.library;
    updateUserUI();
    if (detail.library.status === 'ready') {
      result(false, `Biblioteca lista con ${detail.sample_summary.accepted} muestras aceptadas.`);
    } else {
      const badSheets = (detail.sheets || [])
        .filter(s => s.status !== 'accepted')
        .map(s => `Ficha ${s.sheet_number}: ${s.review_notes || 'revisar nitidez'}`)
        .join(' · ');
      result(true, badSheets || 'Algunas fichas necesitan una foto más nítida.');
    }
  } catch (err) {
    $('sheets-status').textContent = err.message;
    toast(err.message);
  } finally {
    btn.disabled = false;
  }
};

// --- Editor y formato ---
function resizeEditor() {
  const t = $('text');
  t.style.height = 'auto';
  t.style.height = Math.min(Math.max(t.scrollHeight, 64), 420) + 'px';
}
function wordCount() {
  return $('text').value.trim().split(/\s+/).filter(Boolean).length;
}
$('text').oninput = () => {
  $('word-count').textContent = wordCount() + ' palabras';
  $('text-error').textContent = '';
  resizeEditor();
};
$('example').onclick = () => {
  $('text').value =
    '1\n\nGalicia ten un clima oceánico, con temperaturas suaves e chuvias abundantes ao longo do ano.\n\nO mar suaviza as temperaturas da costa, mentres que no interior hai máis contraste entre o inverno e o verán.\n\n2\n\nNas Canarias as temperaturas son máis cálidas e as precipitacións son menores, aínda que varían segundo a altitude e a orientación das illas.';
  $('text').oninput();
};
$('text-next').onclick = () => {
  if (!$('text').value.trim()) {
    $('text-error').textContent = 'Escribe un texto o carga el ejemplo para continuar.';
    $('text').focus();
    return;
  }
  go('format');
};

function readMargins() {
  for (const key of ['top', 'bottom', 'left', 'right']) {
    margins[side][key] = Number($('margin-' + key).value);
  }
}

function setMarginSide(nextSide) {
  side = nextSide;
  document.querySelectorAll('[data-side]').forEach(t => {
    const active = t.dataset.side === side;
    t.classList.toggle('active', active);
    t.setAttribute('aria-pressed', String(active));
  });
  for (const key in margins[side]) $('margin-' + key).value = margins[side][key];
}

document.querySelectorAll('[data-side]').forEach(
  b =>
    (b.onclick = () => {
      readMargins();
      setMarginSide(b.dataset.side);
      updatePreview();
    })
);

function updatePreview() {
  readMargins();
  const size = Number($('size').value);
  const gap = Number(document.querySelector('[name=spacing]:checked').value);
  $('size-label').textContent = size + ' pt';
  const p = $('paper-text'),
    m = margins[side],
    scale = $('paper-text').parentElement.clientWidth / 210;
  p.style.padding = `${m.top * scale}px ${m.right * scale}px ${m.bottom * scale}px ${m.left * scale}px`;
  p.style.fontSize = (size * 25.4) / 72 * scale + 'px';
  p.style.lineHeight = gap * scale + 'px';
  p.style.color = document.querySelector('[name=ink]:checked').value === 'blue' ? '#153f91' : '#202020';
  p.textContent =
    $('text').value || 'Tu letra empieza aquí.\n\nEsta vista te ayuda a imaginar la distribución de tu documento.';
}

$('format-form').oninput = updatePreview;
$('format-form').onsubmit = async e => {
  e.preventDefault();
  readMargins();
  if (!$('text').value.trim()) $('example').click();
  $('format-error').textContent = '';

  if (!state.library || state.library.status !== 'ready') {
    $('format-error').textContent = 'Primero debes subir y procesar tus 7 fichas para generar un PDF con tu letra.';
    return;
  }
  const submitBtn = $('format-form').querySelector('button[type="submit"]');
  submitBtn.disabled = true;
  try {
    const res = await api('/api/documents/generate', {
      method: 'POST',
      body: {
        library_id: state.library.id,
        title: 'Documento InstaWriter',
        text: $('text').value.trim(),
        size_pt: Number($('size').value),
        ink: document.querySelector('[name=ink]:checked').value,
        spacing_mm: Number(document.querySelector('[name=spacing]:checked').value),
        margins_odd: margins.odd,
        margins_even: margins.even,
      },
    });
    state.lastDoc = {
      id: res.document.id,
      page_count: res.page_count,
      download_url: res.download_url,
    };
    go('download');
  } catch (err) {
    $('format-error').textContent = err.message;
  } finally {
    submitBtn.disabled = false;
  }
};
window.addEventListener('resize', () => {
  if (!$('format').hidden) updatePreview();
});

$('download-pdf').onclick = () => {
  if (!state.lastDoc?.id) {
    toast('Genera primero un documento desde tu texto.');
    return;
  }
  window.open(`/api/documents/${state.lastDoc.id}/download?direct=1`, '_blank', 'noopener');
  toast('Descargando PDF con tu letra…');
};

// --- Ajustes, cierre de sesión y borrado ---
$('logout-btn').onclick = async () => {
  try {
    await api('/api/auth/logout', { method: 'POST' });
  } catch (_) {}
  state.user = null;
  state.profile = null;
  state.library = null;
  state.lastDoc = null;
  updateUserUI();
  go('login');
  toast('Sesión cerrada.');
};

$('delete-data').onclick = () => $('delete-dialog').showModal();
$('confirm-delete').onclick = async () => {
  const password = $('delete-password').value;
  if (!password || password.length < 8) {
    toast('Introduce tu contraseña para confirmar la eliminación.');
    return;
  }
  try {
    await api('/api/auth/account', { method: 'DELETE', body: { password } });
  } catch (err) {
    toast(err.message);
    return;
  }
  state.user = null;
  state.profile = null;
  state.library = null;
  state.lastDoc = null;
  $('delete-password').value = '';
  files = [];
  $('photos').value = '';
  $('file-list').replaceChildren();
  $('text').value = '';
  $('text').oninput();
  $('email').value = '';
  $('password').value = '';
  $('consent').checked = false;
  $('format-form').reset();
  margins.odd = { top: 22, bottom: 10, left: 25, right: 10 };
  margins.even = { top: 22, bottom: 10, left: 10, right: 25 };
  setMarginSide('odd');
  $('delete-dialog').close();
  updateUserUI();
  go('login');
  toast('Cuenta y datos eliminados.');
};

async function init() {
  try {
    const data = await api('/api/auth/me');
    if (data?.authenticated) {
      state.user = data.user;
      state.profile = data.profile;
      if (state.profile?.policy_accepted_at) $('consent').checked = true;
      await loadLibraries();
      if (!location.hash || location.hash === '#login') {
        location.hash = state.library?.status === 'ready' ? 'home' : 'welcome';
      }
    }
  } catch (_) {
    state.user = null;
  }
  updateUserUI();
  routeView();
}

init();
