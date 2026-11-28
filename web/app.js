'use strict';
const $ = id => document.getElementById(id);
const onboard = ['welcome', 'how', 'sheets', 'result'];
let side = 'odd', files = [], pdfUrl = null;
let authMode = 'login';
const state = {
  demo: false,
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

function updateModeUI() {
  const loggedIn = Boolean(state.user && !state.demo);
  $('mode-badge').textContent = loggedIn ? state.user.email : 'DEMO VISUAL';
  $('logout-btn').hidden = !loggedIn;
  $('delete-password-wrap').hidden = !loggedIn;
  $('settings-mode-note').textContent = loggedIn
    ? 'Sesión activa con tu cuenta personal.'
    : 'Modo demo: no hay una cuenta ni datos guardados en el servidor.';
  $('delete-note').textContent = loggedIn
    ? 'Esta acción es irreversible y eliminará tu cuenta, tus fichas y tus documentos.'
    : 'En modo demo solo se vaciará el contenido de prueba de esta pestaña.';
  if ($('sheets-status')) {
    if (loggedIn && state.library?.status === 'ready') {
      $('sheets-status').textContent = 'Tu biblioteca ya está lista. Puedes repetir fichas si quieres actualizarla.';
    } else if (loggedIn) {
      $('sheets-status').textContent = 'Sube tus 7 fotos para procesar y guardar tu biblioteca personal.';
    } else {
      $('sheets-status').textContent = 'Demo: las imágenes permanecen en tu navegador y no se analizan.';
    }
  }
}

function go(route) {
  if (location.hash === '#' + route) routeView();
  else location.hash = route;
}

function routeView() {
  const route = location.hash.slice(1) || 'login';
  document.body.classList.toggle('login-page', route === 'login');
  const screen = onboard.includes(route) ? 'onboarding' : route;
  if (!$(screen)?.classList.contains('screen')) {
    go('login');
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
  if (route === 'download') {
    if (!state.demo && state.lastDoc) {
      $('pdf-filename').textContent = `instawriter-${state.lastDoc.id.slice(0, 8)}.pdf`;
      $('pdf-detail').textContent = `${state.lastDoc.page_count} página(s) · Tu letra real`;
      $('download-note').textContent = 'PDF vectorial generado con tu biblioteca personal.';
    } else {
      $('pdf-filename').textContent = 'instawriter-demo.pdf';
      $('pdf-detail').textContent = 'PDF de prueba · ' + wordCount() + ' palabras';
      $('download-note').textContent = 'PDF de prueba con texto y tipografía estándar.';
    }
  }
}

window.addEventListener('hashchange', routeView);
document.querySelectorAll('[data-go]').forEach(b => (b.onclick = () => go(b.dataset.go)));
document.querySelectorAll('[data-scroll]').forEach(b => (b.onclick = () => $(b.dataset.scroll).scrollIntoView({ behavior: 'smooth' })));
document.querySelectorAll('[data-close]').forEach(b => (b.onclick = () => b.closest('dialog').close()));
document.querySelectorAll('[data-policy]').forEach(b => (b.onclick = () => $('policy-dialog').showModal()));
$('tour-open').onclick = () => $('tour-dialog').showModal();
document.querySelectorAll('.tour-grid a').forEach(
  a =>
    (a.onclick = () => {
      $('tour-dialog').close();
      if (location.hash === a.hash) routeView();
    })
);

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
  updateModeUI();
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
    state.demo = false;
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

$('enter-demo').onclick = () => {
  state.demo = true;
  state.user = null;
  state.profile = null;
  state.library = null;
  updateModeUI();
};

$('welcome-next').onclick = async () => {
  if (!$('consent').checked) {
    $('consent-error').textContent =
      'Marca la casilla para continuar por este recorrido, o usa el explorador de pantallas.';
    return;
  }
  $('consent-error').textContent = '';
  if (state.user && !state.demo) {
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
  }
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
  $('show-issue').textContent = issue ? 'Volver a las fichas' : 'Ver ejemplo con problemas';
  $('show-issue').dataset.issue = issue ? 'true' : 'false';
  go('result');
}

$('send-sheets').onclick = async () => {
  const bad = files.some(
    f => !['image/jpeg', 'image/png', 'image/webp'].includes(f.type) || f.size > 15 * 1024 * 1024
  );
  if (files.length !== 7 || bad) {
    result(
      true,
      bad
        ? 'Hay un archivo incompatible o de más de 15 MB. Selecciona siete imágenes JPG, PNG o WebP.'
        : 'Has seleccionado ' + files.length + ' fotos. Para este recorrido necesitamos siete, una por página.'
    );
    return;
  }
  if (state.demo || !state.user) {
    result(
      false,
      'Has seleccionado siete imágenes válidas por formato y tamaño. Este éxito es simulado: no hemos comprobado su nitidez ni creado una biblioteca.'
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
    updateModeUI();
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

$('show-issue').onclick = () => {
  if ($('show-issue').dataset.issue === 'true') {
    go('sheets');
    return;
  }
  result(
    true,
    'Ejemplo simulado: las fichas 2 y 5 están desenfocadas. Repite solo esas fotos; se conservarían las muestras aprovechables.'
  );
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

  if (state.demo || !state.user) {
    go('download');
    return;
  }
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

// --- Ajustes, cierre de sesión y borrado ---
$('logout-btn').onclick = async () => {
  try {
    await api('/api/auth/logout', { method: 'POST' });
  } catch (_) {}
  state.user = null;
  state.profile = null;
  state.library = null;
  state.lastDoc = null;
  state.demo = false;
  updateModeUI();
  go('login');
  toast('Sesión cerrada.');
};

$('delete-data').onclick = () => $('delete-dialog').showModal();
$('confirm-delete').onclick = async () => {
  if (state.user && !state.demo) {
    const password = $('delete-password').value;
    if (!password || password.length < 8) {
      toast('Introduce tu contraseña para confirmar la eliminación.');
      return;
    }
    try {
      await api('/api/auth/account', { method: 'DELETE', body: { password } });
      state.user = null;
      state.profile = null;
      state.library = null;
      state.lastDoc = null;
      $('delete-password').value = '';
    } catch (err) {
      toast(err.message);
      return;
    }
  }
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
  if (pdfUrl) {
    URL.revokeObjectURL(pdfUrl);
    pdfUrl = null;
  }
  $('delete-dialog').close();
  updateModeUI();
  go('login');
  toast(state.demo ? 'Contenido de la demo eliminado.' : 'Cuenta y datos eliminados.');
};

// Self-contained text PDF for the visual demo, not the handwriting renderer.
function demoPDF() {
  const pt = Number($('size').value),
    step = Number(document.querySelector('[name=spacing]:checked').value) * 72 / 25.4,
    mm = 72 / 25.4,
    blue = document.querySelector('[name=ink]:checked').value === 'blue';
  const clean = s => s.replace(/[^\x20-\xFF\n]/g, '?');
  const escape = s => clean(s).replace(/([\\()])/g, '\\$1');
  let pages = [],
    lines = [],
    page = 0,
    y = 0,
    m;
  function start() {
    m = margins[page % 2 ? 'even' : 'odd'];
    y = 842 - m.top * mm - pt;
    lines = ['0.4 g BT /F1 8 Tf 1 0 0 1 30 18 Tm (DEMO - Tipografia estandar, no escritura personal) Tj ET'];
  }
  function finish() {
    pages.push(lines.join('\n'));
    page++;
    start();
  }
  function put(line) {
    if (y < m.bottom * mm + pt) finish();
    lines.push(
      `${blue ? '0.08 0.24 0.57' : '0.1 0.1 0.1'} rg BT /F1 ${pt} Tf 1 0 0 1 ${(m.left * mm).toFixed(2)} ${y.toFixed(2)} Tm (${escape(line)}) Tj ET`
    );
    y -= step;
  }
  start();
  let previousNumber = false;
  const blocks = ($('text').value.trim() || 'Documento de prueba de InstaWriter.').split(/\n\s*\n/);
  blocks.forEach((block, index) => {
    const isNumber = /^\d+[.)]?$/.test(block.trim());
    if (index) y -= isNumber ? 2 * step : previousNumber ? 0 : step;
    for (const raw of block.split('\n')) {
      let row = '';
      for (const word of raw.split(/\s+/)) {
        const capacity = Math.floor((595 - (m.left + m.right) * mm) / (pt * 0.56));
        if (row && row.length + word.length + 1 > capacity) {
          put(row);
          row = '';
        }
        if (word.length > capacity) {
          if (row) {
            put(row);
            row = '';
          }
          for (let i = 0; i < word.length; i += capacity) put(word.slice(i, i + capacity));
        } else row += (row ? ' ' : '') + word;
      }
      if (row) put(row);
    }
    previousNumber = isNumber;
  });
  pages.push(lines.join('\n'));
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
  ];
  const kids = [];
  pages.forEach(content => {
    const n = objects.length + 1;
    kids.push(n + ' 0 R');
    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents ${n + 1} 0 R >>`
    );
    objects.push(`<< /Length ${content.length} >>\nstream\n${content}\nendstream`);
  });
  objects[1] = `<< /Type /Pages /Count ${pages.length} /Kids [${kids.join(' ')}] >>`;
  let pdf = '%PDF-1.4\n',
    offsets = [0];
  objects.forEach((o, i) => {
    offsets.push(pdf.length);
    pdf += `${i + 1} 0 obj\n${o}\nendobj\n`;
  });
  const xref = pdf.length;
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  offsets.slice(1).forEach(o => (pdf += String(o).padStart(10, '0') + ' 00000 n \n'));
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`;
  return { blob: new Blob([Uint8Array.from(pdf, c => c.charCodeAt(0) & 255)], { type: 'application/pdf' }), pages: pages.length };
}

$('download-pdf').onclick = () => {
  if (!state.demo && state.lastDoc?.id) {
    window.open(`/api/documents/${state.lastDoc.id}/download?direct=1`, '_blank', 'noopener');
    toast('Descargando PDF con tu letra…');
    return;
  }
  const res = demoPDF();
  if (pdfUrl) URL.revokeObjectURL(pdfUrl);
  pdfUrl = URL.createObjectURL(res.blob);
  const a = document.createElement('a');
  a.href = pdfUrl;
  a.download = 'instawriter-demo.pdf';
  a.click();
  $('pdf-detail').textContent = res.pages + ' página(s) · PDF de prueba';
  toast('PDF de demostración descargado');
};

async function init() {
  routeView();
  try {
    const data = await api('/api/auth/me');
    if (data?.authenticated) {
      state.user = data.user;
      state.profile = data.profile;
      state.demo = false;
      if (state.profile?.policy_accepted_at) $('consent').checked = true;
      await loadLibraries();
      if (!location.hash || location.hash === '#login') {
        go(state.library?.status === 'ready' ? 'home' : 'welcome');
      }
    }
  } catch (_) {
    state.user = null;
  }
  updateModeUI();
}

init();
