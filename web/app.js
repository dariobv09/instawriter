'use strict';
const $ = id => document.getElementById(id);
const TOTAL_SHEETS = 5;
const pendingFiles = new Array(TOTAL_SHEETS).fill(null);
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
  return Boolean(state.library?.status === 'ready' && state.library.storage_path?.includes('/ink-v1/bank-'));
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
      $('sheets-status').textContent = 'Sube tus cinco fotos para procesar y guardar tu biblioteca personal.';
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
  if (['editor', 'format'].includes(route)) {
    go('home');
    return;
  }
  if (state.user && ['format', 'download'].includes(route) && !hasReadyLibrary()) {
    toast('Primero debes enviar y procesar tus cinco fichas.');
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
  state.library = libs.find(l => l.status === 'ready' && l.storage_path?.includes('/ink-v1/bank-')) || libs[0] || null;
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
    btn.textContent = 'Descargar PDF';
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

// --- Plantilla y subida de cinco fichas ---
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

async function preparePhoto(file) {
  const maxBytes = 3500000;
  if (file.size <= maxBytes) return file;
  const bitmap = await createImageBitmap(file);
  try {
    const canvas = document.createElement('canvas');
    const scale = Math.min(1, 2000 / Math.max(bitmap.width, bitmap.height));
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.85));
    if (!blob || blob.size > maxBytes) throw new Error('No se pudo preparar la foto. Usa una imagen más ligera.');
    return new File([blob], 'muestra.jpg', { type: 'image/jpeg' });
  } finally {
    bitmap.close();
  }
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

$('templates').onclick = () => toast('Descargando plantilla-instawriter.pdf (5 páginas)…');
if ($('photos')) {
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
}
for (const side of ['odd', 'even']) {
  const input = $('natural-' + side);
  const nameEl = $(`natural-${side}-name`);
  if (input && nameEl) {
    input.onchange = () => {
      nameEl.textContent = input.files?.[0]?.name || 'Ningún archivo seleccionado';
    };
  }
}

function applyModelProfile(profile) {
  state.modelProfile = profile || null;
  const noteEl = $('model-active-note');
  const comb = profile?.combined;
  const estSize = profile?.estimated_size_pt;
  if (!comb) {
    state.sizePt = estSize || 15;
    state.spacingOverride = null;
    if ($('spacing-mm')) $('spacing-mm').value = 10;
    state.wordSpacingFactor = 1.0;
    state.letterSpacingFactor = 1.0;
    if (noteEl) {
      noteEl.hidden = !estSize;
      if (estSize) {
        noteEl.textContent = `Tamaño natural detectado en tus fichas: ${estSize} pt.`;
      }
    }
    return;
  }

  state.sizePt = comb.size_pt || estSize || 15;
  if (comb.spacing_mm) {
    state.spacingOverride = comb.spacing_mm;
    if ($('spacing-mm')) $('spacing-mm').value = comb.spacing_mm;
  }
  state.wordSpacingFactor = comb.word_spacing_factor || 1.0;
  state.letterSpacingFactor = comb.letter_spacing_factor || 1.0;

  if (noteEl) {
    noteEl.hidden = false;
    noteEl.textContent =
      `Medidas automáticas: ${state.sizePt} pt · interlineado ${comb.spacing_mm} mm.`;
  }

}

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

  const naturalFiles = ['odd', 'even'].flatMap(side => {
    const file = $('natural-' + side).files[0];
    return file ? [{ side, file }] : [];
  });
  for (const { file } of naturalFiles) {
    const error = validateSheetFile(file);
    if (error) {
      $('natural-status').textContent = error;
      return;
    }
  }
  $('natural-status').textContent = '';
  const btn = $('send-sheets');
  btn.disabled = true;
  try {
    if (!state.library) {
      setSheetsProgress(5, 'Creando tu biblioteca personal…');
      const created = await api('/api/libraries', { method: 'POST', body: { name: 'Mi letra' } });
      state.library = created.library;
    }
    const libId = state.library.id;
    const currentBank = hasReadyLibrary();
    const uploadedSet = new Set(toUpload.map(u => u.sheetNumber));
    for (let i = 0; i < toUpload.length; i++) {
      const { sheetNumber, file } = toUpload[i];
      const pct = 10 + Math.round(((i + 1) / Math.max(1, toUpload.length)) * 35);
      setSheetsProgress(pct, `Subiendo página ${sheetNumber} (${i + 1}/${toUpload.length})…`);
      const form = new FormData();
      form.append('sheet_number', String(sheetNumber));
      form.append('file', await preparePhoto(file));
      await api(`/api/libraries/${libId}/sheets`, { method: 'POST', body: form });
      pendingFiles[sheetNumber - 1] = null;
    }
    if ($('photos')) $('photos').value = '';

    const toProcess = [];
    for (let n = 1; n <= TOTAL_SHEETS; n++) {
      const existing = byNum.get(n);
      if (uploadedSet.has(n) || !existing || existing.status !== 'accepted' || !existing.storage_path?.split('/').pop().match(/^sheet-\d+-[a-f0-9]{32}\./)) {
        toProcess.push(n);
      }
    }
    for (let i = 0; i < toProcess.length; i++) {
      const n = toProcess[i];
      const pct = 45 + Math.round(((i + 1) / Math.max(1, toProcess.length)) * 45);
      setSheetsProgress(pct, `Procesando página ${n} (${i + 1}/${toProcess.length})…`);
      await api(`/api/libraries/${libId}/process-sheet/${n}`, { method: 'POST' });
    }

    setSheetsProgress(95, 'Finalizando biblioteca…');
    const warnings = [];
    for (const { side, file } of naturalFiles) {
      const form = new FormData();
      form.append('side', side);
      try {
        form.append('file', await preparePhoto(file));
        await api(`/api/libraries/${libId}/model-sheets`, { method: 'POST', body: form });
        $('natural-' + side).value = '';
        if ($(`natural-${side}-name`)) $(`natural-${side}-name`).textContent = 'Ningún archivo seleccionado';
      } catch (error) {
        warnings.push(error.message);
      }
    }
    $('natural-status').textContent = warnings.join(' ');
    const detail = currentBank && !toProcess.length
      ? await api(`/api/libraries/${libId}`)
      : await api(`/api/libraries/${libId}/finalize`, { method: 'POST' });
    state.library = detail.library;
    state.sheets = detail.sheets || [];
    if (detail.model_profile) applyModelProfile(detail.model_profile);
    renderSheetSlots();
    updateUserUI();
    setSheetsProgress(100, detail.library.status === 'ready' ? 'Biblioteca completada.' : 'Revisión necesaria en algunas fichas.');
    if (detail.library.status === 'ready') {
      result(false, warnings.length ? 'Tu banco está listo. Revisa el aviso de tus fotos opcionales en Fichas.' : 'Tu banco de trazos está listo.');
    } else {
      const badSheets = state.sheets
        .filter(s => s.status !== 'accepted')
        .map(s => `Página ${s.sheet_number}: ${s.review_notes || 'revisar nitidez'}`)
        .join(' · ');
      result(true, badSheets || 'Algunas fichas necesitan una foto más nítida.');
    }
  } catch (err) {
    await loadLibraries().catch(() => {});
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

function invalidatePreview() {
  $('preview-stale').hidden = !state.lastDoc;
  $('editor-download').hidden = true;
  if ($('report-error-btn')) $('report-error-btn').hidden = true;
  $('text-next').textContent = state.lastDoc ? 'Actualizar vista previa' : 'Pasar a mi letra';
}

let previewZoom = 1;
let previewExpanded = false;

function applyPreviewZoom() {
  const stage = $('paper-stage');
  const box = $('paper-preview');
  const pct = `${Math.round(previewZoom * 100)}%`;
  if (stage) stage.style.width = previewZoom > 1 ? `${previewZoom * 100}%` : '';
  if (box) box.classList.toggle('is-zoomed', previewZoom > 1);
  if ($('zoom-indicator')) $('zoom-indicator').textContent = pct;
  if ($('report-zoom-level')) $('report-zoom-level').textContent = pct;
  if ($('zoom-out')) $('zoom-out').disabled = previewZoom <= 1;
  if ($('report-zoom-out')) $('report-zoom-out').disabled = previewZoom <= 1;
  if ($('zoom-in')) $('zoom-in').disabled = previewZoom >= 3;
  if ($('report-zoom-in')) $('report-zoom-in').disabled = previewZoom >= 3;
}

function setPreviewZoom(next) {
  previewZoom = Math.max(1, Math.min(3, Math.round(next * 2) / 2));
  applyPreviewZoom();
}

function setPreviewExpanded(on) {
  previewExpanded = Boolean(on);
  document.body.classList.toggle('is-expanded', previewExpanded);
  if ($('zoom-expand')) {
    $('zoom-expand').textContent = previewExpanded ? '✕' : '⤢';
    $('zoom-expand').title = previewExpanded ? 'Cerrar vista ampliada' : 'Ampliar vista';
  }
  $('spotlight-backdrop').hidden = !(previewExpanded || reportState.active);
}

function clearPreview() {
  exitReportMode();
  setPreviewExpanded(false);
  setPreviewZoom(1);
  $('paper-stage').hidden = true;
  $('preview-img').hidden = true;
  $('preview-img').removeAttribute('src');
  $('preview-pager').hidden = true;
  $('preview-empty').hidden = false;
  invalidatePreview();
}

function loadPreviewPage(pageNum) {
  if (!state.lastDoc?.id) return;
  const total = state.lastDoc.page_count || 1;
  const page = Math.max(1, Math.min(total, pageNum));
  state.previewPage = page;
  const ver = state.previewVersion || Date.now();
  const img = $('preview-img');
  img.src = `/api/documents/${state.lastDoc.id}/preview-image?page=${page}&v=${ver}`;
  $('paper-stage').hidden = false;
  img.hidden = false;
  $('preview-empty').hidden = true;
  $('preview-pager').hidden = false;
  $('page-indicator').textContent = `${page} / ${total}`;
  $('prev-page').disabled = page <= 1;
  $('next-page').disabled = page >= total;
  applyPreviewZoom();
}

$('prev-page').onclick = () => loadPreviewPage((state.previewPage || 1) - 1);
$('next-page').onclick = () => loadPreviewPage((state.previewPage || 1) + 1);
$('zoom-in').onclick = () => setPreviewZoom(previewZoom + 0.5);
$('zoom-out').onclick = () => setPreviewZoom(previewZoom - 0.5);
$('zoom-expand').onclick = () => setPreviewExpanded(!previewExpanded);

const reportState = { active: false, tool: 'pen', drawing: false, bbox: null, lastPt: null };

function setReportTool(tool) {
  reportState.tool = tool;
  $('tool-pen').classList.toggle('active', tool === 'pen');
  $('tool-pen').setAttribute('aria-pressed', String(tool === 'pen'));
  $('tool-eraser').classList.toggle('active', tool === 'eraser');
  $('tool-eraser').setAttribute('aria-pressed', String(tool === 'eraser'));
}

function enterReportMode() {
  if (!state.lastDoc?.id) return;
  setPreviewExpanded(false);
  reportState.active = true;
  reportState.bbox = null;
  document.body.classList.add('is-reporting');
  $('spotlight-backdrop').hidden = false;
  $('report-toolbar').hidden = false;
  $('report-popover').hidden = true;
  $('report-comment').value = '';
  const canvas = $('draw-canvas');
  const box = $('paper-stage').getBoundingClientRect();
  canvas.width = Math.max(1, Math.round(box.width));
  canvas.height = Math.max(1, Math.round(box.height));
  canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height);
  canvas.hidden = false;
  setReportTool('pen');
  applyPreviewZoom();
}

function exitReportMode() {
  reportState.active = false;
  reportState.drawing = false;
  reportState.bbox = null;
  document.body.classList.remove('is-reporting');
  $('spotlight-backdrop').hidden = !previewExpanded;
  $('report-toolbar').hidden = true;
  $('draw-canvas').hidden = true;
  $('report-popover').hidden = true;
  $('report-comment').value = '';
}

function canvasNormPoint(e) {
  const rect = $('draw-canvas').getBoundingClientRect();
  const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
  const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / Math.max(1, rect.height)));
  return { nx, ny, x: nx * $('draw-canvas').width, y: ny * $('draw-canvas').height };
}

$('report-error-btn').onclick = enterReportMode;
$('tool-pen').onclick = () => setReportTool('pen');
$('tool-eraser').onclick = () => setReportTool('eraser');
$('report-zoom-in').onclick = () => setPreviewZoom(previewZoom + 0.5);
$('report-zoom-out').onclick = () => setPreviewZoom(previewZoom - 0.5);
$('tool-cancel').onclick = exitReportMode;
$('spotlight-backdrop').onclick = e => {
  e.stopPropagation();
  if (previewExpanded && !reportState.active) setPreviewExpanded(false);
};
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    if (reportState.active) exitReportMode();
    else if (previewExpanded) setPreviewExpanded(false);
  }
});

$('draw-canvas').addEventListener('pointerdown', e => {
  if (!reportState.active) return;
  e.preventDefault();
  $('draw-canvas').setPointerCapture(e.pointerId);
  reportState.drawing = true;
  const pt = canvasNormPoint(e);
  reportState.lastPt = pt;
  if (reportState.tool === 'pen') {
    if (!reportState.bbox) {
      reportState.bbox = { x0: pt.nx, y0: pt.ny, x1: pt.nx, y1: pt.ny };
    } else {
      reportState.bbox.x0 = Math.min(reportState.bbox.x0, pt.nx);
      reportState.bbox.y0 = Math.min(reportState.bbox.y0, pt.ny);
      reportState.bbox.x1 = Math.max(reportState.bbox.x1, pt.nx);
      reportState.bbox.y1 = Math.max(reportState.bbox.y1, pt.ny);
    }
  }
});

$('draw-canvas').addEventListener('pointermove', e => {
  if (!reportState.drawing) return;
  const pt = canvasNormPoint(e);
  const ctx = $('draw-canvas').getContext('2d');
  ctx.save();
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  if (reportState.tool === 'eraser') {
    ctx.globalCompositeOperation = 'destination-out';
    ctx.lineWidth = 20;
  } else {
    ctx.strokeStyle = '#c93b2b';
    ctx.lineWidth = 3;
    if (reportState.bbox) {
      reportState.bbox.x0 = Math.min(reportState.bbox.x0, pt.nx);
      reportState.bbox.y0 = Math.min(reportState.bbox.y0, pt.ny);
      reportState.bbox.x1 = Math.max(reportState.bbox.x1, pt.nx);
      reportState.bbox.y1 = Math.max(reportState.bbox.y1, pt.ny);
    }
  }
  ctx.beginPath();
  ctx.moveTo(reportState.lastPt.x, reportState.lastPt.y);
  ctx.lineTo(pt.x, pt.y);
  ctx.stroke();
  ctx.restore();
  reportState.lastPt = pt;
});

function finishStroke() {
  if (!reportState.drawing) return;
  reportState.drawing = false;
  if (reportState.tool === 'pen' && reportState.bbox) {
    $('report-popover').hidden = false;
    $('report-comment').focus();
  }
}

$('draw-canvas').addEventListener('pointerup', finishStroke);
$('draw-canvas').addEventListener('pointercancel', finishStroke);

function buildCropDataUrl(bbox) {
  const img = $('preview-img');
  if (!img.naturalWidth || !img.naturalHeight) return null;
  const pad = 0.04;
  const x0 = Math.max(0, bbox.x0 - pad);
  const y0 = Math.max(0, bbox.y0 - pad);
  const x1 = Math.min(1, bbox.x1 + pad);
  const y1 = Math.min(1, bbox.y1 + pad);
  const sx = Math.floor(x0 * img.naturalWidth);
  const sy = Math.floor(y0 * img.naturalHeight);
  const sw = Math.max(24, Math.ceil((x1 - x0) * img.naturalWidth));
  const sh = Math.max(24, Math.ceil((y1 - y0) * img.naturalHeight));
  const off = document.createElement('canvas');
  off.width = sw;
  off.height = sh;
  off.getContext('2d').drawImage(img, sx, sy, sw, sh, 0, 0, sw, sh);
  return off.toDataURL('image/png');
}

async function submitReportFix() {
  const comment = $('report-comment').value.trim();
  if (!reportState.bbox) {
    toast('Rodea primero la zona con el bolígrafo.');
    return;
  }
  if (comment.length < 2) {
    toast('Escribe brevemente cuál es el error.');
    $('report-comment').focus();
    return;
  }
  const btn = $('report-submit');
  btn.disabled = true;
  btn.textContent = 'Arreglando…';
  try {
    const res = await api(`/api/documents/${state.lastDoc.id}/fix`, {
      method: 'POST',
      body: {
        page: state.previewPage || 1,
        bbox: reportState.bbox,
        comment,
        crop_data_url: buildCropDataUrl(reportState.bbox),
      },
    });
    state.previewVersion = Date.now();
    if (res.page_count) state.lastDoc.page_count = res.page_count;
    loadPreviewPage(state.previewPage || 1);
    exitReportMode();
    toast(res.message || 'Error corregido en tu biblioteca.');
  } catch (err) {
    toast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Arreglar';
  }
}

$('report-submit').onclick = submitReportFix;
$('report-comment').addEventListener('keydown', e => {
  if (e.key === 'Enter') {
    e.preventDefault();
    submitReportFix();
  }
});

$('format-form').oninput = invalidatePreview;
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
    $('format-error').textContent = 'Primero debes subir y procesar tus cinco fichas para generar un PDF con tu letra.';
    return;
  }
  const submitBtn = $('text-next');
  const formState = new FormData($('format-form'));
  const snapshot = JSON.stringify([$('text').value, margins, Array.from(formState), $('doc-title').value]);
  submitBtn.disabled = true;
  submitBtn.textContent = 'Generando…';
  try {
    const docTitle = ($('doc-title')?.value || '').trim() || 'Documento InstaWriter';
    const spacingInput = Number($('spacing-mm')?.value);
    const spacingMm = Number.isFinite(spacingInput) && spacingInput >= 2 ? spacingInput : (state.spacingOverride ?? 10);
    const res = await api('/api/documents/generate', {
      method: 'POST',
      body: {
        library_id: state.library.id,
        title: docTitle,
        text: $('text').value.trim(),
        size_pt: state.sizePt || 15,
        ink: document.querySelector('[name=ink]:checked').value,
        spacing_mm: spacingMm,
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
    state.previewVersion = Date.now();
    loadPreviewPage(1);
    $('editor-download').href = res.download_url;
    readMargins();
    const fresh = snapshot === JSON.stringify([$('text').value, margins, Array.from(new FormData($('format-form'))), $('doc-title').value]);
    $('editor-download').hidden = !fresh;
    $('report-error-btn').hidden = !fresh;
    $('preview-stale').hidden = fresh;
    await loadDocuments().catch(() => {});
  } catch (err) {
    $('format-error').textContent = err.message;
  } finally {
    submitBtn.disabled = !hasReadyLibrary();
    submitBtn.textContent = state.lastDoc ? 'Actualizar vista previa' : 'Pasar a mi letra';
  }
};

$('download-pdf').onclick = () => {
  if (!state.lastDoc?.id) {
    toast('Genera primero un documento desde tu texto.');
    return;
  }
  window.open(`/api/documents/${state.lastDoc.id}/download?direct=1`, '_blank', 'noopener');
  toast('Descargando PDF con tu letra…');
};

const notebookDraft = { odd: null, even: null, spacingMm: null };

function notebookStorageKey() {
  return `iw_notebooks_${state.user?.id || 'local'}`;
}

function loadSavedNotebooks() {
  try {
    return JSON.parse(localStorage.getItem(notebookStorageKey()) || '[]');
  } catch (_) {
    return [];
  }
}

function saveNotebooksList(items) {
  localStorage.setItem(notebookStorageKey(), JSON.stringify(items));
}

function applyNotebookClone(item) {
  if (item.odd?.margins) margins.odd = { ...margins.odd, ...item.odd.margins };
  if (item.even?.margins) margins.even = { ...margins.even, ...item.even.margins };
  syncMarginInputs();
  if (item.spacingMm && $('spacing-mm')) $('spacing-mm').value = item.spacingMm;
  const preview = item.odd?.preview_data_url || item.even?.preview_data_url || '';
  if ($('notebook-bg')) {
    if (preview) {
      $('notebook-bg').src = preview;
      $('notebook-bg').hidden = false;
    } else {
      $('notebook-bg').hidden = true;
    }
  }
  invalidatePreview();
  $('notebook-status').textContent = `Plantilla "${item.name}" aplicada.`;
}

function renderSavedNotebooks() {
  const list = $('saved-notebooks-list');
  if (!list) return;
  const items = loadSavedNotebooks();
  list.replaceChildren();
  items.forEach((item, idx) => {
    const li = document.createElement('li');
    li.className = 'doc-item';
    const info = document.createElement('div');
    const title = document.createElement('strong');
    title.textContent = item.name;
    const meta = document.createElement('span');
    const faces = [item.odd ? 'impar' : null, item.even ? 'par' : null].filter(Boolean).join(' y ');
    meta.textContent = `${faces ? 'Caras: ' + faces : 'Márgenes'}${item.spacingMm ? ' · ' + item.spacingMm + ' mm' : ''}`;
    info.append(title, meta);

    const actions = document.createElement('div');
    actions.className = 'notebook-item-actions';
    const useBtn = document.createElement('button');
    useBtn.type = 'button';
    useBtn.className = 'slot-pick';
    useBtn.textContent = 'Usar';
    useBtn.onclick = () => applyNotebookClone(item);
    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'text-link';
    delBtn.textContent = 'Borrar';
    delBtn.onclick = () => {
      const next = loadSavedNotebooks().filter((_, i) => i !== idx);
      saveNotebooksList(next);
      renderSavedNotebooks();
    };
    actions.append(useBtn, delBtn);
    li.append(info, actions);
    list.append(li);
  });
}

for (const side of ['odd', 'even']) {
  const input = $(`notebook-${side}`);
  if (!input) continue;
  input.onchange = async () => {
    const file = input.files?.[0];
    if (!file) return;
    const err = validateSheetFile(file);
    if (err) {
      toast(err);
      input.value = '';
      return;
    }
    const label = side === 'odd' ? 'Hoja impar' : 'Hoja par';
    $('notebook-status').textContent = `Analizando ${label.toLowerCase()}…`;
    try {
      const form = new FormData();
      form.append('side', side);
      form.append('file', await preparePhoto(file));
      const res = await api('/api/documents/analyze-notebook', { method: 'POST', body: form });
      notebookDraft[side] = { margins: res.margins, preview_data_url: res.preview_data_url };
      if (res.grid_mm) notebookDraft.spacingMm = res.grid_mm;
      if (res.margins) {
        margins[side] = { ...margins[side], ...res.margins };
        syncMarginInputs();
      }
      if (res.grid_mm && $('spacing-mm')) {
        $('spacing-mm').value = res.grid_mm;
      }
      if (res.preview_data_url && $('notebook-bg')) {
        $('notebook-bg').src = res.preview_data_url;
        $('notebook-bg').hidden = false;
      }
      invalidatePreview();
      $('notebook-status').textContent = `${label} analizada: cuadrícula ~${res.grid_mm} mm y márgenes aplicados.`;
    } catch (e) {
      $('notebook-status').textContent = e.message;
    } finally {
      input.value = '';
    }
  };
}

if ($('save-notebook')) {
  $('save-notebook').onclick = () => {
    const name = ($('notebook-name')?.value || '').trim();
    if (!name) {
      toast('Ponle un nombre a la clonación (ej: Hoja de libreta Oxford).');
      $('notebook-name')?.focus();
      return;
    }
    readMargins();
    const spacingInput = Number($('spacing-mm')?.value);
    const entry = {
      name,
      odd: notebookDraft.odd || { margins: { ...margins.odd }, preview_data_url: '' },
      even: notebookDraft.even || { margins: { ...margins.even }, preview_data_url: '' },
      spacingMm: Number.isFinite(spacingInput) ? spacingInput : notebookDraft.spacingMm,
    };
    const items = loadSavedNotebooks().filter(i => i.name.toLowerCase() !== name.toLowerCase());
    items.unshift(entry);
    saveNotebooksList(items.slice(0, 15));
    if ($('notebook-name')) $('notebook-name').value = '';
    renderSavedNotebooks();
    $('notebook-status').textContent = `Clonación "${name}" guardada.`;
  };
}
renderSavedNotebooks();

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
  $('text').value = '';
  $('word-count').textContent = '0 palabras';
  $('format-form').reset();
  for (const slot of ['odd', 'even']) {
    $('natural-' + slot).value = '';
    if ($(`natural-${slot}-name`)) $(`natural-${slot}-name`).textContent = 'Ningún archivo seleccionado';
  }
  $('natural-status').textContent = '';
  clearPreview();
  pendingFiles.fill(null);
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
  for (const slot of ['odd', 'even']) {
    $('natural-' + slot).value = '';
    if ($(`natural-${slot}-name`)) $(`natural-${slot}-name`).textContent = 'Ningún archivo seleccionado';
  }
  $('natural-status').textContent = '';
  clearPreview();
  $('delete-password').value = '';
  pendingFiles.fill(null);
  if ($('photos')) $('photos').value = '';
  renderSheetSlots();
  renderSavedDocuments();
  $('text').value = '';
  $('text').oninput();
  $('email').value = '';
  $('password').value = '';
  $('consent').checked = false;
  $('format-form').reset();
  state.sizePt = 15;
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
  renderSavedNotebooks();
  routeView();
}

init();
