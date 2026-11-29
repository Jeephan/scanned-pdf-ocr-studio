/* ================= 状态 ================= */
const S = {
  jobs: [],
  selected: null,       // 当前选中任务 id
  page: 0,
  pages: 1,
  tab: 'preview',
  textLoaded: {},
  engine: 'rapidocr',
  jobsCount: 2,
  filter: 'all',        // all / active / done / error / skipped
  wantJob: null,
  limit: 10,
  polling: null,
  lastLogSig: '',
  cfg: null,
  apiModels: [],
  apiConfigured: false,
};

const $ = (id) => document.getElementById(id);
const api = {
  get: (u) => fetch(u).then(r => r.ok ? r.json() : r.json().then(e => Promise.reject(e))),
  post: (u, body) => fetch(u, { method: 'POST', headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : null })
    .then(r => r.ok ? r.json() : r.json().then(e => Promise.reject(e))),
  del: (u) => fetch(u, { method: 'DELETE' }).then(r => r.ok ? r.json() : r.json().then(e => Promise.reject(e))),
};

const fmt = {
  size: (b) => !b ? '—' : b > 1048576 ? (b / 1048576).toFixed(2) + ' MB' : (b / 1024).toFixed(0) + ' KB',
  sec: (s) => s == null ? '—' : s < 60 ? s.toFixed(1) + ' s' : Math.floor(s / 60) + ' 分 ' + Math.round(s % 60) + ' 秒',
  num: (n) => (n ?? 0).toLocaleString('zh-CN'),
};
const STATUS_TXT = { queued: '排队中', running: '识别中', done: '已完成', error: '失败', skipped: '已跳过' };

function toast(msg, kind = 'info', ms = 3200) {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = msg;
  $('toasts').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transform = 'translateY(6px)'; setTimeout(() => el.remove(), 250); }, ms);
}

/* ================= 主题 ================= */
const savedTheme = localStorage.getItem('ocr-theme') || 'dark';
document.documentElement.dataset.theme = savedTheme;
$('btnTheme').onclick = () => {
  const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = t;
  localStorage.setItem('ocr-theme', t);
};

/* ================= 设置项 ================= */
const ENGINE_HINT = { rapidocr: '本地 · 中文优先', tesseract: '本地 · 速度优先', api: '云端 · 最新模型' };
$('segEngine').querySelectorAll('.seg-item').forEach(btn => {
  btn.onclick = () => {
    $('segEngine').querySelectorAll('.seg-item').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    S.engine = btn.dataset.engine;
    syncEngineUI();
  };
});

function syncEngineUI() {
  $('engineHint').textContent = ENGINE_HINT[S.engine] || '';
  const isApi = S.engine === 'api';
  $('apiPanel').hidden = !isApi;
  $('selOutput').disabled = isApi;
  $('selLang').disabled = isApi;
  $('selOutput').closest('div').classList.toggle('dim', isApi);
  if (!isApi) return;
  const model = $('selApiModel').value || '';
  const isDoc = (S.apiModels.find(m => m.id === model) || {}).task === 'doc';
  $('apiNote').innerHTML = S.apiConfigured
    ? `<i class="ok-dot"></i>已连接官方 API　·　${isDoc ? '输出 Markdown（表格/公式已结构化），不生成文本层 PDF' : '输出可搜索文本层 PDF，排版与原页一致'}`
    : `<i class="warn-dot"></i>尚未配置令牌，<button class="link-btn" id="lnkCfg">去设置</button> 后即可使用（免费额度按天计）`;
  const lnk = $('lnkCfg');
  if (lnk) lnk.onclick = openCfg;
}

$('jobsMinus').onclick = () => { S.jobsCount = Math.max(1, S.jobsCount - 1); $('jobsVal').textContent = S.jobsCount; };
$('jobsPlus').onclick = () => { S.jobsCount = Math.min(4, S.jobsCount + 1); $('jobsVal').textContent = S.jobsCount; };

/* ================= PaddleOCR API 设置 ================= */
function modelOptions(selected) {
  const ocr = S.apiModels.filter(m => m.task === 'ocr');
  const doc = S.apiModels.filter(m => m.task === 'doc');
  const opt = (m) => `<option value="${m.id}" data-task="${m.task}"${m.id === selected ? ' selected' : ''}>${esc(m.label)}</option>`;
  return `<optgroup label="OCR · 生成可搜索 PDF">${ocr.map(opt).join('')}</optgroup>` +
         `<optgroup label="文档解析 · 输出 Markdown">${doc.map(opt).join('')}</optgroup>`;
}

async function loadConfig() {
  try {
    const c = await api.get('/api/config');
    S.cfg = c;
    S.apiModels = c.models || [];
    S.apiConfigured = !!c.configured;
    const savedModel = localStorage.getItem('api-model') || c.paddle.model;
    $('selApiModel').innerHTML = modelOptions(savedModel);
    $('cfgModel').innerHTML = modelOptions(c.paddle.model);
    $('cfgBase').value = c.paddle.base_url || c.default_base_url;
    $('cfgReqTime').value = c.paddle.request_timeout;
    $('cfgPollTime').value = c.paddle.poll_timeout;
    $('cfgOrient').checked = !!c.paddle.orientation;
    $('cfgUnwarp').checked = !!c.paddle.unwarp;
    $('cfgVisualize').checked = !!c.paddle.visualize;
    $('cfgToken').placeholder = c.paddle.has_token
      ? `已保存：${c.paddle.token_masked}（留空则不修改）`
      : '粘贴令牌；留空则沿用已保存的令牌';
    $('btnSettings').classList.toggle('has-api', S.apiConfigured);
    syncEngineUI();
  } catch (e) { /* 服务未启动时静默 */ }
}

function openCfg() {
  $('cfgMask').hidden = false;
  $('cfgState').className = 'cfg-state';
  $('cfgState').textContent = S.apiConfigured ? '当前已保存令牌，可直接测试连接' : '尚未保存令牌';
}
function closeCfg() { $('cfgMask').hidden = true; }

$('btnSettings').onclick = openCfg;
$('cfgClose').onclick = closeCfg;
$('cfgMask').onclick = (e) => { if (e.target === $('cfgMask')) closeCfg(); };
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('cfgMask').hidden) closeCfg(); });
$('cfgEye').onclick = () => {
  const t = $('cfgToken');
  t.type = t.type === 'password' ? 'text' : 'password';
};
$('selApiModel').onchange = () => {
  localStorage.setItem('api-model', $('selApiModel').value);
  syncEngineUI();
};
$('cfgModel').onchange = () => { /* 保存时生效 */ };

function cfgBody() {
  return {
    base_url: $('cfgBase').value.trim(),
    model: $('cfgModel').value,
    token: $('cfgToken').value.trim(),
    orientation: $('cfgOrient').checked,
    unwarp: $('cfgUnwarp').checked,
    visualize: $('cfgVisualize').checked,
    request_timeout: Number($('cfgReqTime').value || 180),
    poll_timeout: Number($('cfgPollTime').value || 1800),
  };
}

$('cfgSave').onclick = async () => {
  const body = cfgBody();
  $('cfgState').className = 'cfg-state';
  $('cfgState').textContent = '保存中…';
  try {
    await fetch('/api/config', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    }).then(r => r.ok ? r.json() : r.json().then(e => Promise.reject(e)));
    $('cfgToken').value = '';
    await loadConfig();
    const sel = $('cfgModel').value;
    $('selApiModel').innerHTML = modelOptions(sel);
    localStorage.setItem('api-model', sel);
    $('cfgState').className = 'cfg-state ok';
    $('cfgState').textContent = '已保存。建议点「测试连接」确认令牌可用。';
    toast('API 设置已保存', 'ok');
    syncEngineUI();
  } catch (e) {
    $('cfgState').className = 'cfg-state bad';
    $('cfgState').textContent = '保存失败：' + (e.detail || e.message || e);
  }
};

$('cfgTest').onclick = async () => {
  const tok = $('cfgToken').value.trim();
  $('cfgState').className = 'cfg-state';
  if (tok) {                       // 先保存新令牌，否则测的是旧值
    await fetch('/api/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: tok, base_url: $('cfgBase').value.trim() }) });
  }
  $('cfgState').textContent = '连接中…';
  try {
    const r = await api.post('/api/config/test');
    $('cfgState').className = 'cfg-state ' + (r.ok ? 'ok' : 'bad');
    $('cfgState').textContent = `${r.ok ? '✓ ' : '✗ '}${r.message}（${r.latency}s）`;
    if (r.ok) { $('cfgToken').value = ''; await loadConfig(); toast('令牌校验通过', 'ok'); }
  } catch (e) {
    $('cfgState').className = 'cfg-state bad';
    $('cfgState').textContent = '测试失败：' + (e.detail || e.message || e);
  }
};
/* ================= 上传 ================= */
const dropzone = $('dropzone');
const fileInput = $('fileInput');
dropzone.onclick = () => fileInput.click();
fileInput.onchange = () => { if (fileInput.files.length) uploadFiles([...fileInput.files]); fileInput.value = ''; };

['dragenter', 'dragover'].forEach(ev => document.addEventListener(ev, (e) => {
  if (!e.dataTransfer?.types?.includes('Files')) return;
  e.preventDefault(); $('dragOverlay').classList.add('on');
}));
['dragleave', 'drop'].forEach(ev => document.addEventListener(ev, (e) => {
  if (ev === 'dragleave' && e.relatedTarget) return;
  e.preventDefault(); $('dragOverlay').classList.remove('on');
}));
document.addEventListener('drop', (e) => {
  const files = [...(e.dataTransfer?.files || [])].filter(f => f.name.toLowerCase().endsWith('.pdf'));
  if (!files.length) return toast('只支持 PDF 文件', 'err');
  uploadFiles(files);
});

async function uploadFiles(files) {
  if (S.engine === 'api' && !S.apiConfigured) {
    toast('先在「API 设置」里填入 PaddleOCR 访问令牌', 'err', 4200);
    openCfg();
    return;
  }
  const settings = {
    engine: S.engine,
    output_type: $('selOutput').value,
    lang: $('selLang').value,
    jobs: S.jobsCount,
    sidecar: $('optSidecar').checked,
    redo: $('optRedo').checked,
    force: $('optForce').checked,
    api_model: S.engine === 'api' ? $('selApiModel').value : '',
  };
  for (const f of files) {
    const fd = new FormData();
    fd.append('file', f);
    Object.entries(settings).forEach(([k, v]) => fd.append(k, v));
    try {
      const job = await fetch('/api/jobs', { method: 'POST', body: fd }).then(r => r.ok ? r.json() : r.json().then(x => Promise.reject(x)));
      toast(`已提交：${job.name}`, 'ok');
      S.jobs.unshift(job);
      selectJob(job.id);
      renderJobs();
    } catch (err) {
      toast(`${f.name} 提交失败：${err.detail || err.message || err}`, 'err', 5000);
    }
  }
  pollOnce();
}

/* ================= 列表渲染 ================= */
const FILTERS = {
  all: () => true,
  active: (j) => j.status === 'running' || j.status === 'queued',
  done: (j) => j.status === 'done',
  error: (j) => j.status === 'error',
  skipped: (j) => j.status === 'skipped',
};
const FILTER_EMPTY = {
  all: ['还没有任务', '先在左侧添加 PDF 文件'],
  active: ['当前没有进行中的任务', '提交文件后这里会显示排队与识别进度'],
  done: ['还没有完成的任务', '识别完成后可按引擎、页数、字符数复核'],
  error: ['没有失败任务', '若有任务失败，这里会列出原因与建议'],
  skipped: ['没有被跳过的任务', '已含文本层的 PDF 会跳过并记在这里'],
};

function setFilter(f) {
  if (!FILTERS[f]) f = 'all';
  S.filter = f;
  document.querySelectorAll('#filters .chip[data-filter]').forEach(c => c.classList.toggle('active', c.dataset.filter === f));
  document.querySelectorAll('.stat.clickable').forEach(c => c.classList.toggle('active', c.dataset.filter === f));
  renderJobs();
}

document.querySelectorAll('#filters .chip[data-filter]').forEach(c => c.onclick = () => setFilter(c.dataset.filter));
document.querySelectorAll('.stat.clickable').forEach(c => c.onclick = () => {
  setFilter(c.dataset.filter);
  $('jobList').scrollTop = 0;
});

function renderJobs() {
  const list = $('jobList');
  const c = {
    all: S.jobs.length,
    active: S.jobs.filter(j => j.status === 'running' || j.status === 'queued').length,
    done: S.jobs.filter(j => j.status === 'done').length,
    error: S.jobs.filter(j => j.status === 'error').length,
    skipped: S.jobs.filter(j => j.status === 'skipped').length,
  };
  $('fAll').textContent = c.all;
  $('fActive').textContent = c.active;
  $('fDone').textContent = c.done;
  $('fError').textContent = c.error;
  $('fSkip').textContent = c.skipped;
  const btnRF = $('btnRetryFailed');
  btnRF.hidden = c.error === 0;
  btnRF.textContent = `↻ 一键重跑失败 (${c.error})`;

  const vis = S.jobs.filter(FILTERS[S.filter] || FILTERS.all);
  $('jobCount').textContent = S.filter === 'all' ? c.all : `${vis.length} / ${c.all}`;
  if (!vis.length) {
    const [t1, t2] = FILTER_EMPTY[S.filter] || FILTER_EMPTY.all;
    list.innerHTML = `<div class="empty"><svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h10"/></svg><b>${t1}</b><span>${t2}</span></div>`;
    return;
  }
  list.innerHTML = vis.map(j => {
    const pct = j.status === 'done' ? 100 : Math.round((j.progress || 0) * 100);
    const sub = j.status === 'done'
      ? `${j.pages_out || 0} 页 · ${fmt.sec(j.duration)} · ${fmt.size(j.size_out)}`
      : j.status === 'running'
        ? `${j.stage || '识别中'} · ${pct}%`
        : j.status === 'error'
          ? `${j.error || '失败'}${j.error_hint ? ' · 可重跑' : ''}`
          : j.status === 'skipped' ? (j.error || '已含文本层') : '等待处理';
    return `<div class="job ${S.selected === j.id ? 'selected' : ''}" data-id="${j.id}">
      <div class="job-top">
        <div style="min-width:0">
          <div class="job-name" title="${esc(j.name)}">${esc(j.name)}</div>
          <div class="job-sub" title="${esc(sub)}">${esc(sub)}</div>
        </div>
        <span class="badge ${j.status}">${STATUS_TXT[j.status] || j.status}</span>
      </div>
      <div class="job-prog ${j.status === 'running' ? 'run' : ''} ${j.status === 'error' ? 'bad' : ''}" ${j.status === 'error' ? 'hidden' : ''}><i style="width:${pct}%"></i></div>
    </div>`;
  }).join('');
  list.querySelectorAll('.job').forEach(el => el.onclick = () => selectJob(el.dataset.id));
}

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/* ================= 选中 & 详情 ================= */
function selectJob(id) {
  if (S.selected === id) return;
  S.selected = id;
  S.page = 0;
  S.textLoaded = {};
  S.lastLogSig = '';
  renderJobs();
  const j = S.jobs.find(x => x.id === id);
  if (!j) return;
  $('detailEmpty').hidden = true;
  $('detailBody').hidden = false;
  $('dName').textContent = j.name;
  $('dName').title = j.name;
  setTab(S.tab);
  refreshDetail(true);
}

function refreshDetail(force = false) {
  const j = S.jobs.find(x => x.id === S.selected);
  if (!j) return;
  $('dBadge').className = 'badge ' + j.status;
  $('dBadge').textContent = STATUS_TXT[j.status] || j.status;
  const bits = [];
  if (j.pages) bits.push(`原 ${j.pages} 页`);
  if (j.engine === 'api') {
    bits.push(`PaddleOCR API · ${j.api_model || '云端模型'}`);
  } else if (j.engine) {
    bits.push(j.engine === 'rapidocr' ? 'RapidOCR' : 'Tesseract');
  }
  if (j.engine !== 'api' && j.output_type) bits.push(j.output_type === 'pdfa' ? 'PDF/A-2b' : 'PDF');
  if (j.size_in) bits.push('输入 ' + fmt.size(j.size_in));
  if (j.status === 'done') bits.push('输出 ' + fmt.size(j.size_out), '耗时 ' + fmt.sec(j.duration), (j.chars || 0).toLocaleString() + ' 字符');
  $('dMeta').innerHTML = bits.map(b => `<span>${esc(b)}</span>`).join('<i class="sep">·</i>');

  const pct = j.status === 'done' ? 100 : Math.round((j.progress || 0) * 100);
  $('dBar').style.width = pct + '%';
  $('dStage').textContent = j.status === 'running' ? `${j.stage || '识别中'} ${pct}%` : (j.stage || STATUS_TXT[j.status] || '');

  const isMd = j.out_kind === 'md';
  $('btnDownload').hidden = !(j.status === 'done' && !isMd);
  $('btnDownloadMd').hidden = !(j.status === 'done' && isMd);
  $('btnDownloadTxt').hidden = !(j.status === 'done' && j.sidecar);
  if (j.status === 'error' && j.error) $('dStage').textContent = j.error;

  // 失败原因：一句话 + 原始报错 + 建议 + 一键重跑
  const showErr = (j.status === 'error' || j.status === 'skipped') && (j.error || j.error_detail);
  $('dErrBox').hidden = !showErr;
  if (showErr) {
    $('dErrTitle').textContent = j.error || '任务未完成';
    const det = (j.error_detail || '').trim();
    $('dErrDetail').hidden = !det;
    $('dErrDetail').textContent = det;
    const hint = (j.error_hint || '').trim();
    $('dErrHint').hidden = !hint;
    $('dErrHint').textContent = hint ? '建议：' + hint : '';
    const isErr = j.status === 'error';
    $('btnErrRetry').hidden = !isErr;
    $('btnErrRetry').textContent = '重跑这个任务';
    $('btnErrLocal').hidden = !isErr;
    $('btnErrLocal').textContent = j.engine === 'api' ? '改用本地引擎重跑'
      : (j.engine === 'rapidocr' ? '改用 Tesseract 重跑' : '改用 RapidOCR 重跑');
  }
  $('btnRetry').style.display = (j.status === 'error' || j.status === 'skipped' || j.status === 'done') ? '' : 'none';
  $('btnRetry').textContent = j.status === 'skipped' ? '勾选重做后重跑' : '重跑';

  if (j.status === 'done') {
    S.pages = j.pages_out || j.pages || 1;
    if (S.tab === 'preview') loadThumbs(force);
    if (S.tab === 'text') loadText(force);
  }
  // 日志：列表接口只带 log_tail，详情接口才有完整 log
  const lines = (j.log && j.log.length) ? j.log : (j.log_tail || []);
  const sig = lines.slice(-4).join('|');
  if (sig !== S.lastLogSig) {
    S.lastLogSig = sig;
    $('logBody').textContent = lines.join('\n') || '（暂无输出）';
    autoScrollLog();
  }
}

$('btnDownload').onclick = () => { if (S.selected) location.href = `/api/jobs/${S.selected}/download?kind=pdf`; };
$('btnDownloadMd').onclick = () => { if (S.selected) location.href = `/api/jobs/${S.selected}/download?kind=md`; };
$('btnDownloadTxt').onclick = () => { if (S.selected) location.href = `/api/jobs/${S.selected}/download?kind=txt`; };
async function retryOne(engine = '', extra = {}) {
  if (!S.selected) return;
  const q = engine ? `?engine=${encodeURIComponent(engine)}` : '';
  const body = Object.keys(extra).length ? extra : null;
  try {
    await api.post(`/api/jobs/${S.selected}/retry${q}`, body);
    toast(engine ? '已换引擎，重新排队' : (body && body.redo ? '已开启“重做文本层”，重新排队' : '已重新排队'), 'info');
    setFilter('all');
    await pollOnce(); await refreshStatus();
  } catch (e) { toast(e.detail || '重跑失败', 'err'); }
}
$('btnRetry').onclick = () => {
  const j = S.jobs.find(x => x.id === S.selected);
  retryOne('', j && j.status === 'skipped' ? { redo: true } : {});
};
$('btnErrRetry').onclick = () => {
  const j = S.jobs.find(x => x.id === S.selected);
  retryOne('', j && j.status === 'skipped' ? { redo: true } : {});
};
$('btnErrLocal').onclick = () => {
  const j = S.jobs.find(x => x.id === S.selected);
  retryOne(j && j.engine === 'rapidocr' ? 'tesseract' : 'rapidocr');
};
$('btnErrLog').onclick = () => setTab('log');

$('btnRetryFailed').onclick = async () => {
  const n = S.jobs.filter(j => j.status === 'error').length;
  if (!n) return toast('当前没有失败任务', 'info');
  if (!confirm(`将把 ${n} 个失败任务重新放回队列（原文件保留，从头识别）。继续吗？`)) return;
  try {
    const r = await api.post('/api/jobs/retry-failed', {});
    toast(`已重新排队 ${r.queued} 个任务` + (r.skipped && r.skipped.length ? `，${r.skipped.length} 个跳过` : ''), 'ok', 4200);
    setFilter('active');
    await pollOnce(); await refreshStatus();
  } catch (e) { toast(e.detail || '批量重跑失败', 'err'); }
};
$('btnDelete').onclick = async () => {
  if (!S.selected) return;
  try {
    await api.del(`/api/jobs/${S.selected}`);
    S.jobs = S.jobs.filter(j => j.id !== S.selected);
    S.selected = null;
    $('detailBody').hidden = true; $('detailEmpty').hidden = false;
    renderJobs(); toast('已删除', 'ok');
  } catch (e) { toast(e.detail || '删除失败', 'err'); }
};

/* ================= Tabs ================= */
function autoScrollLog() {
  const box = $('logBody');
  // 用户正在往上翻看时不要抢滚动位置
  if (box.scrollHeight - box.scrollTop - box.clientHeight < 40) box.scrollTop = box.scrollHeight;
}

async function loadLog() {
  if (!S.selected) return;
  try {
    const d = await api.get(`/api/jobs/${S.selected}`);
    const lines = d.log || d.log_tail || [];
    $('logBody').textContent = lines.join('\n') || '（暂无输出）';
    autoScrollLog();
  } catch (e) { /* 忽略：状态轮询会补 */ }
}

function setTab(name) {
  S.tab = name;
  document.querySelectorAll('#tabs .tab').forEach(t => t.classList.toggle('active', t.dataset.tab === name));
  document.querySelectorAll('.tab-pane').forEach(p => p.classList.toggle('active', p.dataset.pane === name));
  if (name === 'preview') loadThumbs(true);
  if (name === 'text') loadText(true);
  if (name === 'log') loadLog();
}
document.querySelectorAll('#tabs .tab').forEach(t => t.onclick = () => setTab(t.dataset.tab));

/* ================= 缩略图 ================= */
function loadThumbs(force = false) {
  const j = S.jobs.find(x => x.id === S.selected);
  if (!j || j.status !== 'done') {
    $('imgOrig').removeAttribute('src');
    $('imgOcr').removeAttribute('src');
    return;
  }
  const isMd = j.out_kind === 'md';
  $('mdNote').hidden = !isMd;
  const ocrFig = document.querySelector('.ocr-fig');
  if (ocrFig) ocrFig.hidden = isMd;
  if ($('ocrCap')) $('ocrCap').textContent = isMd ? '解析结果' : 'OCR 结果';
  if ($('ocrCapSub')) $('ocrCapSub').textContent = isMd ? 'Markdown（无文本层）' : '已叠加隐藏文本层';
  const stamp = j.finished || '';
  $('imgOrig').src = `/api/jobs/${j.id}/thumb?page=${S.page}&kind=orig&w=1000&t=${encodeURIComponent(stamp)}`;
  if (!isMd) {
    $('imgOcr').src = `/api/jobs/${j.id}/thumb?page=${S.page}&kind=ocr&w=1000&t=${encodeURIComponent(stamp)}`;
  } else {
    $('imgOcr').removeAttribute('src');
  }
  $('pageInfo').textContent = `第 ${S.page + 1} / ${S.pages} 页`;
  $('imgOcr').onerror = () => { $('imgOcr').alt = '该页暂无输出'; };
}
$('pagePrev').onclick = () => { if (S.page > 0) { S.page--; loadThumbs(); } };
$('pageNext').onclick = () => { if (S.page < S.pages - 1) { S.page++; loadThumbs(); } };

/* ================= 文本层 ================= */
async function loadText(force = false) {
  const j = S.jobs.find(x => x.id === S.selected);
  if (!j) return;
  if (j.status !== 'done') { $('textBody').innerHTML = '<span class="muted">任务完成后可查看文本层</span>'; $('textStat').textContent = '—'; return; }
  if (S.textLoaded[j.id] && !force) return;
  $('textBody').innerHTML = '<span class="muted">加载中…</span>';
  try {
    const r = await api.get(`/api/jobs/${j.id}/text`);
    S.textLoaded[j.id] = r;
    $('textStat').textContent = `${r.pages.length} 页 · ${fmt.num(r.chars)} 字符可检索`;
    $('textBody').innerHTML = r.pages.map(p =>
      `<span class="pg-mark">—— 第 ${p.page} 页 ——</span>${esc(p.text.trim() || '（本页未识别到文字）')}`
    ).join('\n');
  } catch (e) {
    $('textBody').innerHTML = `<span class="muted">${esc(e.detail || '读取失败')}</span>`;
  }
}
$('btnCopyText').onclick = async () => {
  const j = S.jobs.find(x => x.id === S.selected);
  const t = S.textLoaded[j?.id];
  if (!t) return toast('先打开“文本层”加载内容', 'err');
  try { await navigator.clipboard.writeText(t.pages.map(p => p.text).join('\n')); toast('全文已复制', 'ok'); }
  catch { toast('复制失败，请手动选择文本', 'err'); }
};

/* ================= 检索测试 ================= */
$('btnSearch').onclick = async () => {
  if (!S.selected) return toast('先选中一个任务', 'err');
  const raw = $('kwInput').value
    .split(/\r?\n|；|;|，|,(?!\d)/)          // 不在数字中间的逗号才作为分隔符，避免拆散 1,234,500.00
    .map(s => s.trim()).filter(Boolean);
  if (!raw.length) return toast('请输入至少一个关键词', 'err');
  $('searchResult').innerHTML = '<div class="empty small"><b>检索中…</b></div>';
  try {
    const r = await api.post(`/api/jobs/${S.selected}/search`, { keywords: raw });
    renderSearch(r);
  } catch (e) {
    $('searchResult').innerHTML = `<div class="empty small"><b>检索失败</b><span>${esc(e.detail || '')}</span></div>`;
  }
};

function renderSearch(r) {
  const color = r.rate >= 90 ? 'var(--ok)' : r.rate >= 60 ? 'var(--warn)' : 'var(--bad)';
  const dash = 2 * Math.PI * 22;
  const off = dash * (1 - r.rate / 100);
  const rows = r.results.map(x => `
    <div class="kw-row ${x.hit ? 'hit' : 'miss'}">
      <div class="mark">${x.hit ? '✓' : '✕'}</div>
      <div class="kw-txt">
        <b>${esc(x.keyword)}</b>
        <span>${esc(x.context || (x.hit ? '' : '全文未找到该关键词'))}</span>
      </div>
      <div class="kw-meta">${x.hit ? x.count + ' 次<br>第 ' + x.pages.slice(0, 6).join(',') + ' 页' : '未命中'}</div>
    </div>`).join('');
  $('searchResult').innerHTML = `
    <div class="rate-card">
      <div class="donut">
        <svg viewBox="0 0 54 54">
          <circle cx="27" cy="27" r="22" stroke="var(--line)" stroke-width="5" fill="none"/>
          <circle cx="27" cy="27" r="22" stroke="${color}" stroke-width="5" fill="none" stroke-linecap="round"
                  stroke-dasharray="${dash}" stroke-dashoffset="${off}" transform="rotate(-90 27 27)"/>
        </svg>
        <b style="color:${color}">${r.rate}%</b>
      </div>
      <div class="rate-txt">
        <b>命中 ${r.hit} / ${r.total}</b>
        <span>${r.rate >= 90 ? '文本层质量良好，可直接用于全文检索' : r.rate >= 60 ? '多数可检索，建议复核未命中项（数字/编号易错）' : '命中偏低，建议改用另一种引擎或提高扫描质量'}</span>
      </div>
    </div>
    <div class="kw-list">${rows}</div>`;
}

/* ================= 轮询 ================= */
async function pollOnce() {
  try {
    const jobs = await api.get('/api/jobs');
    const prevDone = new Set((S.jobs || []).filter(j => j.status === 'done').map(j => j.id));
    S.jobs = jobs;
    renderJobs();
    if (S.wantJob) {
      const want = S.wantJob;
      S.wantJob = null;
      if (jobs.some(j => j.id === want)) selectJob(want);
    }
    if (S.selected) {
      const j = jobs.find(x => x.id === S.selected);
      if (j) {
        refreshDetail();
        if (j.status === 'done' && !prevDone.has(j.id)) {
          toast(`已完成：${j.name}`, 'ok');
        }
      }
    }
    const running = jobs.filter(j => j.status === 'running').length;
    const queued = jobs.filter(j => j.status === 'queued').length;
    const pill = $('queuePill');
    pill.textContent = (running || queued) ? `执行 ${running} · 排队 ${queued} · 上限 ${S.limit}` : `空闲 · 上限 ${S.limit}`;
    pill.classList.toggle('busy', running > 0 || queued > 0);
  } catch {
    $('serverPill').className = 'pill off';
    $('serverPill').querySelector('span').textContent = '连接中断';
  }
}

async function refreshStatus() {
  try {
    const st = await api.get('/api/status');
    S.limit = (st.queue && st.queue.limit) || S.limit;
    const freeMb = st.mem && st.mem.free_mb;
    const memTxt = freeMb == null ? '' : ` · 可用 ${(freeMb / 1024).toFixed(1)} GB`;
    $('serverPill').className = 'pill on';
    $('serverPill').querySelector('span').textContent = `服务运行中${memTxt}`;
    $('serverPill').title = `并发上限 ${S.limit} · 单任务线程 ${(st.queue && st.queue.threads) || 2}`
      + (freeMb == null ? '' : ` · 当前可用内存 ${freeMb} MB`);
    $('stTotal').textContent = fmt.num(st.stats.total);
    $('stDone').textContent = fmt.num(st.stats.done);
    $('stError').textContent = fmt.num(st.stats.error);
    $('stPages').textContent = fmt.num(st.stats.pages);
    $('stChars').textContent = fmt.num(st.stats.chars);
    $('cardError').classList.toggle('alert', (st.stats.error || 0) > 0);
    $('outDir').textContent = st.out_dir;
    $('outDir').title = st.out_dir;
    const v = st.versions;
    $('versions').innerHTML = [
      ['OCRmyPDF', v.ocrmypdf], ['Tesseract', v.tesseract], ['Ghostscript', v.ghostscript], ['qpdf', v.qpdf],
    ].map(([k, val]) => `<div class="kv-row"><span>${k}</span><code>${esc(String(val).slice(0, 28))}</code></div>`).join('')
      + `<div class="kv-row"><span>PaddleOCR API</span><code>${st.api && st.api.configured ? '已配置 · ' + esc(st.api.model || '') : '未配置'}</code></div>`;
  } catch {
    $('serverPill').className = 'pill off';
    $('serverPill').querySelector('span').textContent = '服务未启动';
  }
}

$('btnRefresh').onclick = async () => { await pollOnce(); await refreshStatus(); toast('已刷新', 'info', 1800); };
$('btnOpenOut').onclick = async () => {
  try { await api.post('/api/open-output'); toast('已在资源管理器打开', 'ok'); }
  catch { toast('打开失败', 'err'); }
};

/* ================= 启动 ================= */
const QS = new URLSearchParams(location.search);
S.wantJob = QS.get('job') || null;

(async function init() {
  const qf = QS.get('filter');
  if (qf && FILTERS[qf]) setFilter(qf);
  await refreshStatus();
  await loadConfig();
  await pollOnce();
  setInterval(pollOnce, 1500);
  setInterval(refreshStatus, 6000);
})();
