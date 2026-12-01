'use strict';
const $ = id => document.getElementById(id);
const TOTAL_SHEETS = 7;
let side = 'odd';
const pendingFiles = new Array(TOTAL_SHEETS).fill(null);
const pendingModel = { odd: null, even: null };
let authMode = 'login';
const state = {
  user: null,
  profile: null,
  library: null,
  sheets: [],
  modelProfile: null,
  sizePt: 15,
  spacingOverride: null,
  wordSpacingFactor: 1.0,
  letterSpacingFactor: 1.0,
  documents: [],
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
  if ($('home-composer')) {
    $('home-composer').classList.toggle('is-disabled', !ready);
    $('text').disabled = !ready;
    $('text-next').disabled = !ready;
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
  if (route === 'editor') {
    go('home');
    return;
  }
  if (state.user && ['format', 'download'].includes(route) && !hasReadyLibrary()) {
    toast('Primero debes enviar y procesar tus 7 fichas.');
    if (location.hash !== '#sheets') {
      location.hash = 'sheets';
      return;
    }
    route = 'sheets';
  }
  document.body.classList.toggle('login-page', route === 'login');
  const screen = route;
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
      welcome: 'Bienvenida',
      how: 'Cómo funcionamos',
      sheets: 'Fichas',
      result: 'Tu letra lista',
      home: 'Tu espacio',
      format: 'Formato',
      download: 'Descarga',
      settings: 'Ajustes',
    }[route] || 'Tu letra');
  window.scrollTo(0, 0);
  if (route === 'home') requestAnimationFrame(resizeEditor);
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
  state.sheets = [];
  if (state.library) {
    try {
      const detail = await api(`/api/libraries/${state.library.id}`);
      state.library = detail.library;
      state.sheets = detail.sheets || [];
      applyModelProfile(detail.model_profile || null);
    } catch (_) {}
  } else {
    applyModelProfile(null);
  }
  renderSheetSlots();
  await loadDocuments();
  updateUserUI();
}

async function loadDocuments() {
  try {
    const data = await api('/api/documents');
    state.documents = data.documents || [];
  } catch (_) {
    state.documents = [];
  }
  renderSavedDocuments();
}

function renderSavedDocuments() {
  const wrap = $('saved-docs-wrap');
  const list = $('saved-docs-list');
  if (!wrap || !list) return;
  const readyDocs = (state.documents || []).filter(d => d.status === 'ready');
  if (!readyDocs.length) {
    wrap.hidden = true;
    list.replaceChildren();
    return;
  }
  wrap.hidden = false;
  list.replaceChildren();
  readyDocs.slice(0, 10).forEach(doc => {
    const li = document.createElement('li');
    li.className = 'doc-item';
    const info = document.createElement('div');
    const title = document.createElement('strong');
    title.textContent = doc.title || 'Documento InstaWriter';
    const meta = document.createElement('span');
    const dateStr = doc.created_at ? new Date(doc.created_at).toLocaleDateString('es-ES') : '';
    meta.textContent = `${doc.page_count || 1} página(s)${dateStr ? ' · ' + dateStr : ''}`;
    info.append(title, meta);

    const btn = document.createElement('a');
    btn.className = 'slot-pick';
    btn.href = `/api/documents/${doc.id}/download?direct=1`;
    btn.target = '_blank';
    btn.rel = 'noopener';
    btn.textContent = 'Descargar PDF ↓';
    li.append(info, btn);
    list.append(li);
  });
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
      body: { policy_version: '2026-11-30' },
    });
    state.profile = res.profile;
  } catch (err) {
    $('consent-error').textContent = err.message;
    $('welcome-next').disabled = false;
    return;
  }
  $('welcome-next').disabled = false;
  go('how');
};

// --- Plantilla y subida de 7 fichas ---
function setSheetsProgress(percent, text) {
  const wrap = $('sheets-progress-wrap');
  const bar = $('sheets-progress-bar');
  if (percent === null) {
    wrap.hidden = true;
    bar.style.width = '0%';
  } else {
    wrap.hidden = false;
    bar.style.width = Math.max(0, Math.min(100, percent)) + '%';
  }
  if (text !== undefined) $('sheets-status').textContent = text;
}

function validateSheetFile(f) {
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(f.type)) {
    return 'Formato no compatible (usa JPG, PNG o WebP).';
  }
  if (f.size > 15 * 1024 * 1024) {
    return 'Supera el máximo de 15 MB.';
  }
  return null;
}

function renderSheetSlots() {
  const list = $('sheet-slots');
  if (!list) return;
  list.replaceChildren();
  const byNum = new Map((state.sheets || []).map(s => [s.sheet_number, s]));
  for (let n = 1; n <= TOTAL_SHEETS; n++) {
    const localFile = pendingFiles[n - 1];
    const remote = byNum.get(n);
    const li = document.createElement('li');
    li.className = 'sheet-slot';
    const info = document.createElement('div');
    info.className = 'sheet-slot-info';
    const title = document.createElement('strong');
    title.textContent = `Página ${n}`;
    const sub = document.createElement('span');

    if (localFile) {
      sub.textContent = `Lista para subir: ${localFile.name} (${(localFile.size / 1024 / 1024).toFixed(1)} MB)`;
    } else if (remote) {
      if (remote.status === 'accepted') {
        li.classList.add('is-ok');
        sub.textContent = 'Aceptada ✓';
      } else if (remote.status === 'needs_review' || remote.status === 'failed') {
        li.classList.add('is-review');
        sub.textContent = `Revisar ! — ${remote.review_notes || 'Repite esta foto con buena luz.'}`;
      } else if (remote.status === 'processing') {
        sub.textContent = 'Procesando…';
      } else {
        sub.textContent = 'Subida (pendiente de procesar)';
      }
    } else {
      sub.textContent = 'Pendiente de foto';
    }
    info.append(title, sub);

    const pick = document.createElement('label');
    pick.className = 'slot-pick';
    pick.textContent = localFile || remote ? 'Cambiar' : 'Subir';
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/jpeg,image/png,image/webp';
    input.onchange = () => {
      const f = input.files?.[0];
      if (!f) return;
      const err = validateSheetFile(f);
      if (err) {
        toast(`Página ${n}: ${err}`);
        input.value = '';
        return;
      }
      pendingFiles[n - 1] = f;
      renderSheetSlots();
    };
    pick.append(input);
    li.append(info, pick);
    list.append(li);
  }
}

$('templates').onclick = () => toast('Descargando plantilla-instawriter.pdf (7 páginas)…');
$('photos').onchange = () => {
  const chosen = Array.from($('photos').files);
  if (!chosen.length) return;
  if (chosen.length > TOTAL_SHEETS) {
    toast(`Has seleccionado ${chosen.length} fotos; el máximo es ${TOTAL_SHEETS}.`);
    return;
  }
  for (let i = 0; i < chosen.length; i++) {
    const err = validateSheetFile(chosen[i]);
    if (err) {
      toast(`${chosen[i].name}: ${err}`);
      return;
    }
  }
  chosen.forEach((f, idx) => {
    pendingFiles[idx] = f;
  });
  renderSheetSlots();
};

function applyModelProfile(profile) {
  state.modelProfile = profile || null;
  const oddEl = $('model-odd-status');
  const evenEl = $('model-even-status');
  const noteEl = $('model-active-note');

  const formatSide = info => {
    const m = info.margins;
    return `A4 analizada · márgenes ${m.top}/${m.bottom}/${m.left}/${m.right} mm · interlineado ${info.spacing_mm} mm`;
  };
  if (oddEl) {
    oddEl.textContent = pendingModel.odd
      ? `Seleccionada: ${pendingModel.odd.name} (pendiente de enviar)`
      : profile?.odd
        ? formatSide(profile.odd)
        : 'Sin archivo · obligatorio A4';
  }
  if (evenEl) {
    evenEl.textContent = pendingModel.even
      ? `Seleccionada: ${pendingModel.even.name} (pendiente de enviar)`
      : profile?.even
        ? formatSide(profile.even)
        : 'Sin archivo · obligatorio A4';
  }

  const comb = profile?.combined;
  const estSize = profile?.estimated_size_pt;
  if (!comb) {
    state.sizePt = estSize || 15;
    state.spacingOverride = null;
    state.wordSpacingFactor = 1.0;
    state.letterSpacingFactor = 1.0;
    if (noteEl) {
      noteEl.hidden = !estSize;
      if (estSize) {
        noteEl.textContent = `Tamaño natural detectado en tus fichas: ${estSize} pt (puedes subir carillas A4 para ajustar también márgenes e interlineado).`;
      }
    }
    return;
  }

  if (comb.margins_odd) margins.odd = { ...comb.margins_odd };
  if (comb.margins_even) margins.even = { ...comb.margins_even };
  syncMarginInputs();

  state.sizePt = comb.size_pt || estSize || 15;
  if (comb.spacing_mm) state.spacingOverride = comb.spacing_mm;
  state.wordSpacingFactor = comb.word_spacing_factor || 1.0;
  state.letterSpacingFactor = comb.letter_spacing_factor || 1.0;

  if (noteEl) {
    noteEl.hidden = false;
    noteEl.textContent =
      `Medidas automáticas de tu libreta A4: ${state.sizePt} pt · interlineado ${comb.spacing_mm} mm · ` +
      `palabras ×${state.wordSpacingFactor} · letras ×${state.letterSpacingFactor}.`;
  }
  if (!$('format').hidden) updatePreview();
}

['odd', 'even'].forEach(modelSide => {
  const input = $('model-' + modelSide);
  if (!input) return;
  input.onchange = () => {
    const file = input.files?.[0];
    if (!file) return;
    const err = validateSheetFile(file);
    if (err) {
      toast(`${file.name}: ${err}`);
      input.value = '';
      return;
    }
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      URL.revokeObjectURL(url);
      const ratio = img.naturalHeight / Math.max(1, img.naturalWidth);
      if (ratio < 1.22 || ratio > 1.62) {
        toast('La carilla modelo debe ser una hoja A4 en vertical (proporción 210 × 297 mm).');
        input.value = '';
        return;
      }
      pendingModel[modelSide] = file;
      applyModelProfile(state.modelProfile);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      toast('No se pudo leer la imagen seleccionada.');
      input.value = '';
    };
    img.src = url;
  };
});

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
  const byNum = new Map((state.sheets || []).map(s => [s.sheet_number, s]));
  const missingNums = [];
  const toUpload = [];
  for (let n = 1; n <= TOTAL_SHEETS; n++) {
    const localFile = pendingFiles[n - 1];
    if (localFile) {
      const err = validateSheetFile(localFile);
      if (err) {
        result(true, `Página ${n}: ${err}`);
        return;
      }
      toUpload.push({ sheetNumber: n, file: localFile });
    } else if (!byNum.has(n)) {
      missingNums.push(n);
    }
  }
  if (missingNums.length > 0) {
    result(true, `Faltan fotos por seleccionar (páginas: ${missingNums.join(', ')}).`);
    return;
  }

  const btn = $('send-sheets');
  btn.disabled = true;
  try {
    if (!state.library) {
      setSheetsProgress(5, 'Creando tu biblioteca personal…');
      const created = await api('/api/libraries', { method: 'POST', body: { name: 'Mi letra' } });
      state.library = created.library;
    }
    const libId = state.library.id;
    const uploadedSet = new Set(toUpload.map(u => u.sheetNumber));
    for (let i = 0; i < toUpload.length; i++) {
      const { sheetNumber, file } = toUpload[i];
      const pct = 10 + Math.round(((i + 1) / Math.max(1, toUpload.length)) * 35);
      setSheetsProgress(pct, `Subiendo página ${sheetNumber} (${i + 1}/${toUpload.length})…`);
      const form = new FormData();
      form.append('sheet_number', String(sheetNumber));
      form.append('file', file);
      await api(`/api/libraries/${libId}/sheets`, { method: 'POST', body: form });
      pendingFiles[sheetNumber - 1] = null;
    }
    $('photos').value = '';

    const toProcess = [];
    for (let n = 1; n <= TOTAL_SHEETS; n++) {
      const existing = byNum.get(n);
      if (uploadedSet.has(n) || !existing || existing.status !== 'accepted') {
        toProcess.push(n);
      }
    }
    for (let i = 0; i < toProcess.length; i++) {
      const n = toProcess[i];
      const pct = 45 + Math.round(((i + 1) / Math.max(1, toProcess.length)) * 45);
      setSheetsProgress(pct, `Procesando página ${n} (${i + 1}/${toProcess.length})…`);
      await api(`/api/libraries/${libId}/process-sheet/${n}`, { method: 'POST' });
    }

    const modelUploads = ['odd', 'even'].filter(s => pendingModel[s]);
    for (let i = 0; i < modelUploads.length; i++) {
      const s = modelUploads[i];
      setSheetsProgress(90 + i * 2, `Analizando carilla modelo ${s === 'odd' ? 'impar' : 'par'} (A4)…`);
      const form = new FormData();
      form.append('side', s);
      form.append('file', pendingModel[s]);
      const modelRes = await api(`/api/libraries/${libId}/model-sheets`, { method: 'POST', body: form });
      pendingModel[s] = null;
      applyModelProfile(modelRes.model_profile || null);
    }

    setSheetsProgress(95, 'Finalizando biblioteca…');
    const detail = await api(`/api/libraries/${libId}/finalize`, { method: 'POST' });
    state.library = detail.library;
    state.sheets = detail.sheets || [];
    if (detail.model_profile) applyModelProfile(detail.model_profile);
    renderSheetSlots();
    updateUserUI();
    setSheetsProgress(100, detail.library.status === 'ready' ? 'Biblioteca completada.' : 'Revisión necesaria en algunas fichas.');
    if (detail.library.status === 'ready') {
      result(false, `Biblioteca lista con ${detail.sample_summary.accepted} muestras aceptadas.`);
    } else {
      const badSheets = state.sheets
        .filter(s => s.status !== 'accepted')
        .map(s => `Página ${s.sheet_number}: ${s.review_notes || 'revisar nitidez'}`)
        .join(' · ');
      result(true, badSheets || 'Algunas fichas necesitan una foto más nítida.');
    }
  } catch (err) {
    setSheetsProgress(null, err.message);
    toast(err.message);
  } finally {
    btn.disabled = false;
  }
};

// --- Editor y formato ---
function resizeEditor() {
  const t = $('text');
  if (!t) return;
  t.style.height = 'auto';
  const nextHeight = Math.min(Math.max(t.scrollHeight, 52), 340);
  t.style.height = nextHeight + 'px';
  t.style.overflowY = t.scrollHeight > 340 ? 'auto' : 'hidden';
}
if ($('home-composer')) {
  $('home-composer').onclick = e => {
    if (e.target !== $('text-next') && !$('text-next').contains(e.target) && !$('text').disabled) {
      $('text').focus();
    }
  };
}
function wordCount() {
  return $('text').value.trim().split(/\s+/).filter(Boolean).length;
}
$('text').oninput = () => {
  const cleaned = $('text').value.replace(/[;—]/g, '');
  if (cleaned !== $('text').value) {
    const pos = $('text').selectionStart;
    $('text').value = cleaned;
    if (typeof pos === 'number') $('text').setSelectionRange(pos, pos);
  }
  $('word-count').textContent = wordCount() + ' palabras';
  $('text-error').textContent = '';
  resizeEditor();
};
$('text-next').onclick = () => {
  if (!$('text').value.trim()) {
    $('text-error').textContent = 'Escribe un texto para continuar.';
    $('text').focus();
    return;
  }
  go('format');
};

function syncMarginInputs() {
  for (const s of ['odd', 'even']) {
    for (const key of ['top', 'bottom', 'left', 'right']) {
      const el = $(`margin-${s}-${key}`);
      if (el) el.value = margins[s][key];
    }
  }
}

function readMargins() {
  for (const s of ['odd', 'even']) {
    for (const key of ['top', 'bottom', 'left', 'right']) {
      const el = $(`margin-${s}-${key}`);
      if (el) margins[s][key] = Number(el.value);
    }
  }
}

['odd', 'even'].forEach(s => {
  for (const key of ['top', 'bottom', 'left', 'right']) {
    const el = $(`margin-${s}-${key}`);
    if (el) {
      el.onfocus = () => {
        side = s;
        updatePreview();
      };
    }
  }
});

function updatePreview() {
  readMargins();
  const size = state.sizePt || 15;
  const gap = state.spacingOverride ?? 10;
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
  if (!$('text').value.trim()) {
    $('format-error').textContent = 'Escribe un texto primero para generar tu PDF.';
    go('home');
    return;
  }
  $('format-error').textContent = '';

  if (!state.library || state.library.status !== 'ready') {
    $('format-error').textContent = 'Primero debes subir y procesar tus 7 fichas para generar un PDF con tu letra.';
    return;
  }
  const submitBtn = $('format-form').querySelector('button[type="submit"]');
  submitBtn.disabled = true;
  try {
    const docTitle = ($('doc-title')?.value || '').trim() || 'Documento InstaWriter';
    const res = await api('/api/documents/generate', {
      method: 'POST',
      body: {
        library_id: state.library.id,
        title: docTitle,
        text: $('text').value.trim(),
        size_pt: state.sizePt || 15,
        ink: document.querySelector('[name=ink]:checked').value,
        spacing_mm: state.spacingOverride ?? 10,
        word_spacing_factor: state.wordSpacingFactor,
        letter_spacing_factor: state.letterSpacingFactor,
        margins_odd: margins.odd,
        margins_even: margins.even,
      },
    });
    state.lastDoc = {
      id: res.document.id,
      page_count: res.page_count,
      download_url: res.download_url,
    };
    await loadDocuments();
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
  state.sheets = [];
  state.modelProfile = null;
  state.spacingOverride = null;
  state.wordSpacingFactor = 1.0;
  state.letterSpacingFactor = 1.0;
  state.documents = [];
  state.lastDoc = null;
  pendingFiles.fill(null);
  pendingModel.odd = null;
  pendingModel.even = null;
  applyModelProfile(null);
  renderSheetSlots();
  renderSavedDocuments();
  updateUserUI();
  go('login');
  toast('Sesión cerrada.');
};

$('delete-data').onclick = () => {
  $('delete-error').textContent = '';
  $('delete-password').value = '';
  $('delete-dialog').showModal();
};
$('confirm-delete').onclick = async () => {
  const password = $('delete-password').value;
  if (!password || password.length < 8) {
    $('delete-error').textContent = 'Introduce tu contraseña actual (mínimo 8 caracteres).';
    $('delete-password').focus();
    return;
  }
  $('delete-error').textContent = '';
  const btn = $('confirm-delete');
  btn.disabled = true;
  try {
    await api('/api/auth/account', { method: 'DELETE', body: { password } });
  } catch (err) {
    $('delete-error').textContent = err.message;
    btn.disabled = false;
    return;
  }
  btn.disabled = false;
  state.user = null;
  state.profile = null;
  state.library = null;
  state.sheets = [];
  state.documents = [];
  state.lastDoc = null;
  $('delete-password').value = '';
  pendingFiles.fill(null);
  $('photos').value = '';
  renderSheetSlots();
  renderSavedDocuments();
  $('text').value = '';
  $('text').oninput();
  $('email').value = '';
  $('password').value = '';
  $('consent').checked = false;
  $('format-form').reset();
  state.sizePt = 15;
  pendingModel.odd = null;
  pendingModel.even = null;
  applyModelProfile(null);
  margins.odd = { top: 22, bottom: 10, left: 25, right: 10 };
  margins.even = { top: 22, bottom: 10, left: 10, right: 25 };
  syncMarginInputs();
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
