/* ─────────────────────────────────────────────────────────
   LTA Converter – Frontend Logic
   ───────────────────────────────────────────────────────── */

// ── State ──────────────────────────────────────────────────────────────────
const state = {
  currentStep: 'login',
  mode: null,           // 'LOCAL' or 'REMOTE'
  filename: null,       // remote filename on server
  ltaData: null,        // parsed ltahdr data
  outFilename: null,    // xtract output filename
  sseSource: null,      // EventSource for log streaming
};

const STEPS = ['login', 'mode', 'files', 'info', 'convert', 'download'];
const STEP_LABELS = {
  login:    'Login',
  mode:     'Mode',
  files:    'Files',
  info:     'Info',
  convert:  'Convert',
  download: 'Download',
};

// ── Init ───────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  setupDropzone();
  checkStatus();
  setInterval(checkStatus, 10000);

  // Press Enter to Login
  ['inp-host', 'inp-user', 'inp-pass'].forEach(id => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener('keydown', e => {
        if (e.key === 'Enter') {
          e.preventDefault();
          doConnect();
        }
      });
    }
  });
});

// ── Navigation ─────────────────────────────────────────────────────────────
function goStep(step) {
  if (!STEPS.includes(step)) return;

  document.querySelectorAll('.step-section').forEach(s => s.classList.remove('active'));
  document.getElementById('step-' + step).classList.add('active');

  // Update sidebar nav
  document.querySelectorAll('.nav-item').forEach(el => {
    el.classList.remove('active');
    if (el.dataset.step === step) el.classList.add('active');
  });

  // Update step labels
  const idx = STEPS.indexOf(step);
  document.querySelectorAll('.step-label').forEach((el, i) => {
    el.classList.remove('active', 'done');
    if (i < idx)  el.classList.add('done');
    if (i === idx) el.classList.add('active');
  });

  // Update progress bar
  const pct = (idx / (STEPS.length - 1)) * 100;
  document.getElementById('step-fill').style.width = pct + '%';

  state.currentStep = step;
}

function unlockStep(step) {
  const el = document.querySelector(`.nav-item[data-step="${step}"]`);
  if (el) {
    el.classList.remove('locked');
    el.onclick = () => goStep(step);
  }
}

function markStepDone(step) {
  const el = document.querySelector(`.nav-item[data-step="${step}"]`);
  if (el) el.classList.add('done');
}

// ── Status Check ───────────────────────────────────────────────────────────
async function checkStatus() {
  try {
    const r = await fetch('/api/status');
    const d = await r.json();
    setConnectionUI(d.connected);
  } catch {
    setConnectionUI(false);
  }
}

function setConnectionUI(connected) {
  const dot  = document.getElementById('status-dot');
  const text = document.getElementById('status-text');
  const btn  = document.getElementById('btn-disconnect');

  dot.className = 'status-dot ' + (connected ? 'connected' : 'disconnected');
  text.textContent = connected ? 'Connected' : 'Not Connected';
  btn.classList.toggle('hidden', !connected);
}

// ── Login ───────────────────────────────────────────────────────────────────
function togglePass() {
  const inp = document.getElementById('inp-pass');
  const ico = document.getElementById('eye-icon');
  const show = inp.type === 'password';
  inp.type = show ? 'text' : 'password';
  ico.className = show ? 'fa-solid fa-eye-slash' : 'fa-solid fa-eye';
}

async function doConnect() {
  const host = document.getElementById('inp-host').value.trim();
  const user = document.getElementById('inp-user').value.trim();
  const pass = document.getElementById('inp-pass').value;
  const errEl = document.getElementById('login-error');
  const btn   = document.getElementById('btn-connect');

  if (!host || !user) {
    showAlert(errEl, 'Hostname and username are required.');
    return;
  }

  errEl.classList.add('hidden');
  btn.disabled = true;
  btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Connecting…';

  const dot  = document.getElementById('status-dot');
  const text = document.getElementById('status-text');
  dot.className = 'status-dot connecting';
  text.textContent = 'Connecting…';

  try {
    const r = await fetch('/api/connect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ host, username: user, password: pass }),
    });
    const d = await r.json();

    if (d.ok) {
      setConnectionUI(true);
      markStepDone('login');
      unlockStep('mode');
      goStep('mode');
    } else {
      showAlert(errEl, d.error || 'Connection failed.');
      dot.className = 'status-dot error';
      text.textContent = 'Connection failed';
    }
  } catch (e) {
    showAlert(errEl, 'Network error: ' + e.message);
    dot.className = 'status-dot error';
  } finally {
    btn.disabled = false;
    btn.innerHTML = '<i class="fa-solid fa-plug"></i> Connect to Server';
  }
}

async function doDisconnect() {
  await fetch('/api/disconnect', { method: 'POST' });
  setConnectionUI(false);
  // Reset to login
  state.mode = null;
  state.filename = null;
  state.ltaData = null;
  STEPS.slice(1).forEach(s => {
    const el = document.querySelector(`.nav-item[data-step="${s}"]`);
    if (el) { el.classList.add('locked'); el.onclick = null; el.classList.remove('done'); }
  });
  goStep('login');
}
document.getElementById('btn-disconnect').onclick = doDisconnect;

// ── Nav click bindings ──────────────────────────────────────────────────────
document.querySelectorAll('.nav-item:not(.locked)').forEach(el => {
  el.onclick = () => goStep(el.dataset.step);
});

// ── Mode Selection ─────────────────────────────────────────────────────────
function selectMode(mode) {
  state.mode = mode;
  markStepDone('mode');
  unlockStep('files');
  goStep('files');

  const localPanel  = document.getElementById('local-files-panel');
  const remotePanel = document.getElementById('remote-files-panel');

  if (mode === 'LOCAL') {
    localPanel.classList.remove('hidden');
    remotePanel.classList.add('hidden');
  } else {
    localPanel.classList.add('hidden');
    remotePanel.classList.remove('hidden');
    listRemoteFiles();
  }
}

// ── Dropzone ───────────────────────────────────────────────────────────────
function setupDropzone() {
  const dz = document.getElementById('dropzone');
  dz.addEventListener('dragover', e => { e.preventDefault(); dz.classList.add('drag-over'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('drag-over'));
  dz.addEventListener('drop', e => {
    e.preventDefault();
    dz.classList.remove('drag-over');
    const files = e.dataTransfer.files;
    if (files.length) handleFileSelect(files[0]);
  });
}

function fileSelected(input) {
  if (input.files.length) handleFileSelect(input.files[0]);
}

function handleFileSelect(file) {
  document.getElementById('dropzone').classList.add('hidden');
  const fp = document.getElementById('file-preview');
  fp.classList.remove('hidden');
  document.getElementById('fp-name').textContent = file.name;
  document.getElementById('fp-size').textContent = formatBytes(file.size);
  document.getElementById('btn-upload').disabled = false;
  document.getElementById('btn-upload')._file = file;
}

function clearFile() {
  document.getElementById('dropzone').classList.remove('hidden');
  document.getElementById('file-preview').classList.add('hidden');
  document.getElementById('file-input').value = '';
  document.getElementById('btn-upload').disabled = true;
  document.getElementById('btn-upload')._file = null;
}

async function doUpload() {
  const btn  = document.getElementById('btn-upload');
  const file = btn._file;
  if (!file) return;

  const errEl = document.getElementById('upload-error');
  errEl.classList.add('hidden');

  const xhr = new XMLHttpRequest();
  const fd  = new FormData();
  fd.append('file', file);

  const pwrap = document.getElementById('upload-progress-wrap');
  const pfill = document.getElementById('upload-fill');
  const ppct  = document.getElementById('upload-pct');
  pwrap.classList.remove('hidden');
  btn.disabled = true;
  btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Uploading…';

  xhr.upload.onprogress = e => {
    if (e.lengthComputable) {
      const pct = Math.round((e.loaded / e.total) * 100);
      pfill.style.width = pct + '%';
      ppct.textContent = pct + '%';
    }
  };

  xhr.onload = async () => {
    pwrap.classList.add('hidden');
    btn.disabled = false;
    btn.innerHTML = '<i class="fa-solid fa-cloud-arrow-up"></i> Upload & Continue';
    if (xhr.status === 200) {
      const d = JSON.parse(xhr.responseText);
      if (d.ok) {
        state.filename = d.filename;
        await runLtahdr(d.filename);
      } else {
        showAlert(errEl, d.error || 'Upload failed.');
      }
    } else {
      showAlert(errEl, 'Upload failed: HTTP ' + xhr.status);
    }
  };
  xhr.onerror = () => {
    btn.disabled = false;
    btn.innerHTML = '<i class="fa-solid fa-cloud-arrow-up"></i> Upload & Continue';
    pwrap.classList.add('hidden');
    showAlert(errEl, 'Network error during upload.');
  };

  xhr.open('POST', '/api/upload');
  xhr.send(fd);
}

// ── Remote File Browser ────────────────────────────────────────────────────
async function listRemoteFiles() {
  const dirInp = document.getElementById('remote-dir-inp');
  const dir    = dirInp ? dirInp.value.trim() || '.' : '.';
  const loading = document.getElementById('files-loading');
  const table   = document.getElementById('files-table');
  const tbody   = document.getElementById('files-tbody');

  loading.classList.remove('hidden');
  table.classList.add('hidden');
  tbody.innerHTML = '';

  try {
    const r = await fetch('/api/list-files', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dir }),
    });
    const d = await r.json();
    if (!d.ok) { loading.textContent = 'Error: ' + d.error; return; }

    d.files.forEach(f => {
      const tr = document.createElement('tr');
      const icon = f.is_dir
        ? '<i class="fa-solid fa-folder" style="color:#f59e0b"></i>'
        : '<i class="fa-solid fa-file-waveform"></i>';
      const badge = f.is_lta ? '<span class="lta-badge">LTA</span>' : '';
      
      let actions = '';
      const fullPath = (d.cwd === '.' || d.cwd === '') ? f.name : d.cwd.replace(/\/$/, '') + '/' + f.name;
      
      if (f.is_dir) {
        actions = `<button class="btn-select-file" style="background:var(--text-muted)" onclick="browseDir('${escHtml(f.name)}')">Open</button>`;
      } else {
        actions = `
          <div style="display:flex; gap:8px;">
            <button class="btn-select-file" onclick="selectRemoteFile('${escHtml(fullPath)}')">Select</button>
            <button class="btn-icon" style="color:var(--accent3); font-size:14px;" title="Download" onclick="downloadManual('${escHtml(fullPath)}')">
              <i class="fa-solid fa-download"></i>
            </button>
          </div>
        `;
      }

      tr.innerHTML = `
        <td>${icon}</td>
        <td class="file-name-cell">${escHtml(f.name)}${badge}</td>
        <td>${escHtml(f.size)}</td>
        <td>${escHtml(f.modified)}</td>
        <td>${actions}</td>`;
      tbody.appendChild(tr);
    });

    // Update input with current directory from server
    if (d.cwd) {
      document.getElementById('remote-dir-inp').value = d.cwd;
    }

    loading.classList.add('hidden');
    table.classList.remove('hidden');
  } catch (e) {
    loading.textContent = 'Error: ' + e.message;
  }
}

function browseDir(name) {
  const inp = document.getElementById('remote-dir-inp');
  const cur = (inp.value || '.').replace(/\/$/, '');
  inp.value = cur === '.' ? name : cur + '/' + name;
  listRemoteFiles();
}

function jumpToPath(path) {
  const inp = document.getElementById('remote-dir-inp');
  if (inp) {
    inp.value = path;
    listRemoteFiles();
  }
}

async function selectRemoteFile(filename) {
  state.filename = filename;
  await runLtahdr(filename);
}

// ── ltahdr ─────────────────────────────────────────────────────────────────
async function runLtahdr(filename) {
  // Show brief loading overlay on files step
  markStepDone('files');
  unlockStep('info');

  document.getElementById('info-filename-label').textContent = filename;
  document.getElementById('convert-filename-label').textContent = filename;
  document.getElementById('disp-in-file').value = filename;

  const logEl = document.getElementById('ltahdr-log');
  logEl.innerHTML = '<span class="log-line log-info">Running ltahdr on ' + escHtml(filename) + '…</span>';

  try {
    const r = await fetch('/api/ltahdr', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename }),
    });
    const d = await r.json();
    if (!d.ok) {
      logEl.innerHTML += `<span class="log-line log-error">Error: ${escHtml(d.error)}</span>`;
      return;
    }

    state.ltaData = d.data;
    renderLtahdrInfo(d.data);
    markStepDone('info');
    unlockStep('convert');
    goStep('info');
  } catch (e) {
    logEl.innerHTML += `<span class="log-line log-error">Network error: ${escHtml(e.message)}</span>`;
  }
}

function renderLtahdrInfo(data) {
  // Stats
  document.getElementById('stat-scans').textContent    = data.scans.length;
  document.getElementById('stat-antennas').textContent = data.antennas.length;
  document.getElementById('stat-objects').textContent  = data.objects.length;

  // Tags – antennas
  const tagAnt = document.getElementById('tag-antennas');
  tagAnt.innerHTML = data.antennas.length
    ? data.antennas.map(a => `<span class="tag antenna">${escHtml(a)}</span>`).join('')
    : '<span style="color:var(--text-muted);font-size:12px">None detected</span>';

  // Tags – objects
  const tagObj = document.getElementById('tag-objects');
  tagObj.innerHTML = data.objects.length
    ? data.objects.map(o => `<span class="tag object">${escHtml(o)}</span>`).join('')
    : '<span style="color:var(--text-muted);font-size:12px">None detected</span>';

  // Raw log
  const logEl = document.getElementById('ltahdr-log');
  const logLines = data.raw ? data.raw.split('\n') : data.info_lines;
  logEl.innerHTML = logLines
    .map(l => `<span class="log-line log-stdout">${escHtml(l)}</span>`)
    .join('');
  if (data.stderr) {
    logEl.innerHTML += `<span class="log-line log-stderr">STDERR: ${escHtml(data.stderr)}</span>`;
  }
  logEl.scrollTop = logEl.scrollHeight;

  // Populate quick-select tags in convert form
  populateQuickTags('scan-quick-tags',   data.scans.map(String),    'inp-scans');
  populateQuickTags('object-quick-tags', data.objects,               'inp-objects');
  populateQuickTags('antenna-quick-tags', data.antennas,             'inp-antennas');

  // Default output filename
  const base = (state.filename || 'output').replace(/\.lta$/i, '');
  document.getElementById('inp-outfile').value = base + '_converted.txt';
}

function populateQuickTags(containerId, values, targetId) {
  const container = document.getElementById(containerId);
  container.innerHTML = '';
  if (!values || !values.length) return;
  values.slice(0, 10).forEach(v => {
    const span = document.createElement('span');
    span.className = 'quick-tag';
    span.textContent = v;
    span.onclick = () => {
      document.getElementById(targetId).value = v;
    };
    container.appendChild(span);
  });
}

// ── Conversion ─────────────────────────────────────────────────────────────
async function doConvert() {
  const outFile = document.getElementById('inp-outfile').value.trim();
  const errEl   = document.getElementById('convert-error');
  const btn     = document.getElementById('btn-convert');

  if (!outFile) { showAlert(errEl, 'Output file name is required.'); return; }
  if (!state.filename) { showAlert(errEl, 'No input file selected.'); return; }

  errEl.classList.add('hidden');
  state.outFilename = outFile;

  const logEl = document.getElementById('convert-log');
  logEl.innerHTML = '';
  document.getElementById('convert-progress-wrap').classList.remove('hidden');
  btn.disabled = true;
  btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Running…';

  // Close any previous SSE
  if (state.sseSource) { state.sseSource.close(); }

  try {
    const r = await fetch('/api/convert', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        in_file:    state.filename,
        out_file:   outFile,
        scans:      document.getElementById('inp-scans').value.trim(),
        objects:    document.getElementById('inp-objects').value.trim(),
        baselines:  document.getElementById('inp-baselines').value.trim(),
        antennas:   document.getElementById('inp-antennas').value.trim(),
        chan_start: document.getElementById('inp-chan-start').value,
        chan_stop:  document.getElementById('inp-chan-stop').value,
        chan_step:  document.getElementById('inp-chan-step').value,
        integ:      document.getElementById('inp-integ').value.trim(),
        norm:       document.getElementById('inp-norm').value,
        fmt:        document.getElementById('inp-fmt').value.trim(),
      }),
    });
    const d = await r.json();
    if (!d.ok) { showAlert(errEl, d.error); btn.disabled = false; btn.innerHTML = '<i class="fa-solid fa-play-circle"></i> Run Conversion'; return; }

    // Open SSE stream
    state.sseSource = new EventSource('/api/logs');
    state.sseSource.onmessage = e => {
      let msg = e.data;
      if (msg === '__HEARTBEAT__') return;

      // The server sends JSON strings, so we must parse them
      try {
        msg = JSON.parse(msg);
      } catch (err) {
        console.error("Error parsing log msg:", err);
      }

      if (msg.startsWith('__DONE__')) {
        state.sseSource.close();
        const parts = msg.split(':');
        const code  = parseInt(parts[1], 10);
        document.getElementById('convert-progress-wrap').classList.add('hidden');
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-play-circle"></i> Run Conversion';
        
        const finalMsg = document.createElement('div');
        finalMsg.style.marginTop = '20px';
        finalMsg.style.padding = '15px';
        finalMsg.style.borderRadius = '8px';
        
        if (code === 0) {
          markStepDone('convert');
          unlockStep('download');
          finalMsg.style.background = 'rgba(16,185,129,0.1)';
          finalMsg.style.border = '1px solid var(--green)';
          finalMsg.innerHTML = `
            <div style="color:var(--green); font-weight:bold; margin-bottom:10px;">✔ Conversion Successful!</div>
            <p style="font-size:13px; margin-bottom:15px;">Output file <strong>${state.outFilename}</strong> is ready.</p>
            <button class="btn btn-accent btn-sm" onclick="goStep('download')">
              <i class="fa-solid fa-cloud-arrow-down"></i> Go to Download Section
            </button>
          `;
          document.getElementById('dl-filename-desc').textContent = `Output file: ${state.outFilename} is ready on the server.`;
        } else {
          finalMsg.style.background = 'rgba(239,68,68,0.1)';
          finalMsg.style.border = '1px solid var(--red)';
          finalMsg.innerHTML = `
            <div style="color:var(--red); font-weight:bold; margin-bottom:5px;">✖ Conversion Failed</div>
            <p style="font-size:13px;">Check the logs above for "###Error" messages.</p>
          `;
        }
        logEl.appendChild(finalMsg);
        logEl.scrollTop = logEl.scrollHeight;
        return;
      }

      appendLog(logEl, msg);
    };
    state.sseSource.onerror = () => {
      document.getElementById('convert-progress-wrap').classList.add('hidden');
      btn.disabled = false;
      btn.innerHTML = '<i class="fa-solid fa-play-circle"></i> Run Conversion';
    };
  } catch (e) {
    showAlert(errEl, 'Error: ' + e.message);
    btn.disabled = false;
    btn.innerHTML = '<i class="fa-solid fa-play-circle"></i> Run Conversion';
  }
}

function appendLog(el, msg) {
  let cls = 'log-stdout';
  if (msg.startsWith('[INFO]'))    cls = 'log-info';
  else if (msg.startsWith('[CMD]')) cls = 'log-cmd';
  else if (msg.startsWith('[STDOUT]')) cls = 'log-stdout';
  else if (msg.startsWith('[STDERR]')) cls = 'log-stderr';
  else if (msg.startsWith('[SUCCESS]')) cls = 'log-success';
  else if (msg.startsWith('[ERROR]'))   cls = 'log-error';

  const span = document.createElement('span');
  span.className = 'log-line ' + cls;
  span.textContent = msg;
  el.appendChild(span);
  el.scrollTop = el.scrollHeight;
}

// ── Download ────────────────────────────────────────────────────────────────
async function doDownload() {
  if (!state.outFilename) return;
  downloadManual(state.outFilename);
}

function downloadManual(filename) {
  const errEl = document.getElementById('dl-error');
  const sucEl = document.getElementById('dl-success');
  const btn = document.getElementById('btn-download');

  if (errEl) errEl.classList.add('hidden');
  if (sucEl) sucEl.classList.add('hidden');

  const url = '/api/download?filename=' + encodeURIComponent(filename);
  
  if (btn) btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Initializing Download…';
  
  setTimeout(() => {
    if (btn) btn.innerHTML = '<i class="fa-solid fa-download"></i> Download to Local Machine';
    if (sucEl) showAlert(sucEl, `✔ Download of "${filename}" initiated.`, 'success');
  }, 2000);

  window.location.href = url;
}

function doAnotherFile() {
  state.filename   = null;
  state.ltaData    = null;
  state.outFilename = null;
  clearFile();
  // Lock steps beyond mode
  ['info', 'convert', 'download'].forEach(s => {
    const el = document.querySelector(`.nav-item[data-step="${s}"]`);
    if (el) { el.classList.add('locked'); el.classList.remove('done'); el.onclick = null; }
  });
  goStep('files');
}

// ── Helpers ─────────────────────────────────────────────────────────────────
function showAlert(el, msg) {
  el.textContent = msg;
  el.classList.remove('hidden');
}

function applyFmtPreset(val) {
  if (val) {
    document.getElementById('inp-fmt').value = val;
  }
}

function formatBytes(bytes) {
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 ** 2) return (bytes / 1024).toFixed(1) + ' KB';
  if (bytes < 1024 ** 3) return (bytes / 1024 ** 2).toFixed(1) + ' MB';
  return (bytes / 1024 ** 3).toFixed(2) + ' GB';
}

function escHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}
