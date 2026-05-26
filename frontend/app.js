/* ── CodeCrak AI — Frontend Application ─────────────────────── */

// ── State ──────────────────────────────────────────────────────
let currentReview = null;
let chartCategory = null;
let chartSeverity = null;
let selectedFile = null;
let useStreaming = true; // Toggle SSE streaming mode

// ── Navigation ─────────────────────────────────────────────────
document.querySelectorAll('.nav-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
    btn.classList.add('active');
    const section = document.getElementById(`section-${btn.dataset.section}`);
    if (section) section.classList.add('active');
    if (btn.dataset.section === 'history') loadHistory();
  });
});

// ── Input Tabs ─────────────────────────────────────────────────
document.querySelectorAll('.input-tab').forEach(tab => {
  tab.addEventListener('click', () => {
    document.querySelectorAll('.input-tab').forEach(t => t.classList.remove('active'));
    document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
    tab.classList.add('active');
    const content = document.getElementById(`content-${tab.dataset.tab}`);
    if (content) content.classList.add('active');
  });
});

// ── File Upload ────────────────────────────────────────────────
const uploadZone = document.getElementById('upload-zone');
const fileInput = document.getElementById('file-input');
const uploadFilename = document.getElementById('upload-filename');

if (uploadZone) {
  uploadZone.addEventListener('dragover', e => { e.preventDefault(); uploadZone.classList.add('dragover'); });
  uploadZone.addEventListener('dragleave', () => uploadZone.classList.remove('dragover'));
  uploadZone.addEventListener('drop', e => {
    e.preventDefault(); uploadZone.classList.remove('dragover');
    if (e.dataTransfer.files.length) { fileInput.files = e.dataTransfer.files; handleFileSelect(); }
  });
}
if (fileInput) fileInput.addEventListener('change', handleFileSelect);

function handleFileSelect() {
  const file = fileInput.files[0];
  if (file) {
    selectedFile = file;
    uploadFilename.textContent = `📎 ${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
    uploadFilename.style.display = 'inline-block';
  }
}

// ── Toast Notifications ────────────────────────────────────────
function showToast(message, type = 'error') {
  const container = document.getElementById('toast-container');
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.textContent = message;
  container.appendChild(toast);
  const duration = type === 'warning' ? 8000 : 3500;
  setTimeout(() => { toast.style.opacity = '0'; toast.style.transform = 'translateX(100px)'; }, duration);
  setTimeout(() => toast.remove(), duration + 500);
}

// ── Loading State ──────────────────────────────────────────────
function setLoading(loading, subtext = 'Running AST analysis & LLM review') {
  const overlay = document.getElementById('loading-overlay');
  const sub = document.getElementById('loading-subtext');
  if (loading) { overlay.classList.add('active'); sub.textContent = subtext; }
  else { overlay.classList.remove('active'); }
  document.querySelectorAll('.analyze-btn').forEach(btn => {
    btn.disabled = loading; btn.classList.toggle('loading', loading);
  });
}

// ── Streaming Progress ─────────────────────────────────────────
function showStreamProgress() {
  const el = document.getElementById('stream-progress');
  el.style.display = 'block';
  document.querySelectorAll('.stream-stage').forEach(s => {
    s.classList.remove('active', 'done');
    s.querySelector('.stage-icon').style.display = '';
  });
}

function updateStreamStage(stage) {
  const stageMap = {
    detecting: 'stage-detect', detected: 'stage-detect',
    ast: 'stage-ast', llm: 'stage-llm',
    report: 'stage-report',
  };
  const elId = stageMap[stage];
  if (!elId) return;

  // Mark previous stages as done
  const allStages = ['stage-detect', 'stage-ast', 'stage-llm', 'stage-report'];
  const idx = allStages.indexOf(elId);
  allStages.forEach((id, i) => {
    const el = document.getElementById(id);
    if (i < idx) { el.classList.remove('active'); el.classList.add('done'); el.querySelector('.stage-icon').textContent = '✅'; }
    else if (i === idx) { el.classList.add('active'); el.classList.remove('done'); }
  });

  // Also update loading subtext
  const messages = {
    detecting: 'Detecting language...', detected: 'Language detected!',
    ast: 'Running AST static analysis...', llm: 'Running AI deep review (this may take a moment)...',
    report: 'Generating report...',
  };
  document.getElementById('loading-subtext').textContent = messages[stage] || '';
}

function hideStreamProgress() {
  document.querySelectorAll('.stream-stage').forEach(s => {
    s.classList.remove('active'); s.classList.add('done');
    s.querySelector('.stage-icon').textContent = '✅';
  });
  setTimeout(() => { document.getElementById('stream-progress').style.display = 'none'; }, 1500);
}

// ── Streaming API Call ─────────────────────────────────────────
async function analyzeCodeStreaming() {
  const code = document.getElementById('code-input').value.trim();
  if (!code) { showToast('Please paste some code to analyze'); return; }
  const language = document.getElementById('lang-select').value || null;

  setLoading(true, 'Starting analysis...');
  const container = document.getElementById('results-container');
  container.style.display = 'block';
  showStreamProgress();
  container.scrollIntoView({ behavior: 'smooth', block: 'start' });

  try {
    const resp = await fetch('/api/review/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code, language }),
    });

    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      throw new Error(err.detail || `Server error: ${resp.status}`);
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      // Parse SSE events from buffer
      const lines = buffer.split('\n');
      buffer = lines.pop() || ''; // Keep incomplete line

      let eventType = '';
      let eventData = '';

      for (const line of lines) {
        if (line.startsWith('event: ')) {
          eventType = line.slice(7).trim();
        } else if (line.startsWith('data: ')) {
          eventData = line.slice(6);
          try {
            const data = JSON.parse(eventData);
            handleStreamEvent(eventType, data);
          } catch (e) { /* ignore parse errors on partial data */ }
          eventType = '';
          eventData = '';
        }
      }
    }
  } catch (e) {
    showToast(e.message);
  } finally {
    setLoading(false);
    hideStreamProgress();
  }
}

function handleStreamEvent(event, data) {
  switch (event) {
    case 'status':
      updateStreamStage(data.stage);
      break;
    case 'ast_complete':
      updateStreamStage('ast');
      document.getElementById('loading-subtext').textContent =
        `AST found ${data.count} issues. Starting AI review...`;
      break;
    case 'llm_complete':
      document.getElementById('loading-subtext').textContent =
        `AI found ${data.count} additional issues. Generating report...`;
      break;
    case 'complete':
      renderResults(data);
      showToast('Review complete!', 'success');
      break;
  }
}

// ── Standard API Calls ─────────────────────────────────────────
async function analyzeCode() {
  if (useStreaming) return analyzeCodeStreaming();

  const code = document.getElementById('code-input').value.trim();
  if (!code) { showToast('Please paste some code to analyze'); return; }
  const language = document.getElementById('lang-select').value || null;
  setLoading(true, 'Parsing code & running AI review...');
  try {
    const resp = await fetch('/api/review/code', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code, language }),
    });
    if (!resp.ok) { const err = await resp.json().catch(() => ({})); throw new Error(err.detail || `Server error: ${resp.status}`); }
    renderResults(await resp.json());
    showToast('Review complete!', 'success');
  } catch (e) { showToast(e.message); }
  finally { setLoading(false); }
}

async function analyzeFile() {
  if (!selectedFile) { showToast('Please select a file first'); return; }
  setLoading(true, `Analyzing ${selectedFile.name}...`);
  try {
    const formData = new FormData();
    formData.append('file', selectedFile);
    const resp = await fetch('/api/review/file', { method: 'POST', body: formData });
    if (!resp.ok) { const err = await resp.json().catch(() => ({})); throw new Error(err.detail || `Server error: ${resp.status}`); }
    renderResults(await resp.json());
    showToast('File review complete!', 'success');
  } catch (e) { showToast(e.message); }
  finally { setLoading(false); }
}

async function analyzeGitHub() {
  const url = document.getElementById('gh-url').value.trim();
  if (!url) { showToast('Please enter a GitHub PR URL'); return; }
  if (!url.includes('github.com') || !url.includes('/pull/')) { showToast('Invalid GitHub PR URL format'); return; }
  setLoading(true, 'Fetching PR from GitHub & analyzing...');
  try {
    const resp = await fetch('/api/review/github', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pr_url: url }),
    });
    if (!resp.ok) { const err = await resp.json().catch(() => ({})); throw new Error(err.detail || `Server error: ${resp.status}`); }
    renderResults(await resp.json());
    showToast('PR review complete!', 'success');
  } catch (e) { showToast(e.message); }
  finally { setLoading(false); }
}

// ── Render Results ─────────────────────────────────────────────
function renderResults(result) {
  currentReview = result;
  const container = document.getElementById('results-container');
  container.style.display = 'block';
  container.scrollIntoView({ behavior: 'smooth', block: 'start' });

  // Summary
  document.getElementById('review-summary').textContent = result.summary;

  // Export bar
  document.getElementById('export-bar').style.display = result.id ? 'flex' : 'none';

  // Cards
  animateCounter('card-total', result.findings.length);
  animateCounter('card-critical', result.stats?.critical_count || 0);
  document.getElementById('card-language').textContent = result.language.toUpperCase();

  // Health Ring
  renderHealthRing(result.health_score);

  // Charts
  renderCharts(result.stats);

  // Diff view (for GitHub PRs)
  renderDiff(result.diff_patch);

  // Code Display (with syntax highlighting)
  renderCode(result.code, result.findings, result.highlighted_lines);

  // Findings List
  renderFindings(result.findings);
  document.getElementById('finding-count-badge').textContent = `${result.findings.length} issues`;

  // Show warnings (e.g. LLM skipped)
  const warningBanner = document.getElementById('warning-banner');
  const warningMessage = document.getElementById('warning-message');
  if (result.warnings && result.warnings.length) {
    warningBanner.style.display = 'flex';
    warningMessage.textContent = result.warnings.join(' ');
    result.warnings.forEach(w => showToast(w, 'warning'));
  } else {
    warningBanner.style.display = 'none';
  }
}

// ── Animated Counter ───────────────────────────────────────────
function animateCounter(elementId, target) {
  const el = document.getElementById(elementId);
  if (!el) return;
  let current = 0;
  const step = Math.max(1, Math.ceil(target / 30));
  const interval = setInterval(() => {
    current = Math.min(current + step, target);
    el.textContent = current;
    if (current >= target) clearInterval(interval);
  }, 30);
}

// ── Health Ring ────────────────────────────────────────────────
function renderHealthRing(score) {
  const circle = document.getElementById('health-ring-fill');
  const text = document.getElementById('health-score-text');
  const circumference = 2 * Math.PI * 34;
  const offset = circumference - (score / 100) * circumference;

  let color;
  if (score >= 80) color = 'var(--sev-low)';
  else if (score >= 60) color = 'var(--sev-medium)';
  else if (score >= 40) color = 'var(--sev-high)';
  else color = 'var(--sev-critical)';

  circle.style.stroke = color;
  text.style.color = color;
  setTimeout(() => { circle.style.strokeDashoffset = offset; }, 100);
  animateCounter('health-score-text', score);
}

// ── Charts ─────────────────────────────────────────────────────
function renderCharts(stats) {
  if (!stats) return;
  if (chartCategory) chartCategory.destroy();
  if (chartSeverity) chartSeverity.destroy();

  const catData = stats.by_category || {};
  const sevData = stats.by_severity || {};

  chartCategory = new Chart(document.getElementById('chart-category').getContext('2d'), {
    type: 'doughnut',
    data: {
      labels: Object.keys(catData),
      datasets: [{ data: Object.values(catData),
        backgroundColor: ['rgba(255,82,82,0.8)', 'rgba(255,110,64,0.8)', 'rgba(255,171,64,0.8)', 'rgba(64,196,255,0.8)', 'rgba(105,240,174,0.8)'],
        borderColor: 'rgba(0,0,0,0.3)', borderWidth: 2 }],
    },
    options: { responsive: true, maintainAspectRatio: false, cutout: '65%',
      plugins: { legend: { position: 'bottom', labels: { color: '#8a8f98', font: { size: 11, family: 'Inter' }, padding: 12 } } } },
  });

  const sevLabels = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
  const sevColors = ['rgba(255,23,68,0.8)', 'rgba(255,145,0,0.8)', 'rgba(255,234,0,0.8)', 'rgba(0,230,118,0.8)'];
  chartSeverity = new Chart(document.getElementById('chart-severity').getContext('2d'), {
    type: 'bar',
    data: { labels: sevLabels, datasets: [{ data: sevLabels.map(s => sevData[s] || 0), backgroundColor: sevColors, borderRadius: 6, borderSkipped: false }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: '#8a8f98', font: { size: 11 } }, grid: { display: false }, border: { display: false } },
        y: { beginAtZero: true, ticks: { color: '#5a5f68', stepSize: 1, font: { size: 11 } }, grid: { color: 'rgba(255,255,255,0.03)' }, border: { display: false } },
      },
    },
  });
}

// ── Code Display (with Pygments highlighting) ──────────────────
function renderCode(code, findings, highlightedLines) {
  const container = document.getElementById('code-display');
  if (!code) { container.innerHTML = '<div style="padding:2rem;color:var(--text-dim);">No code to display</div>'; return; }

  const lines = code.split('\n');
  const hasHighlight = highlightedLines && highlightedLines.length > 0;

  // Build line→findings map
  const lineFindings = {};
  findings.forEach(f => {
    for (let l = f.line_start; l <= f.line_end; l++) {
      if (!lineFindings[l]) lineFindings[l] = [];
      lineFindings[l].push(f);
    }
  });

  let html = '';
  lines.forEach((line, idx) => {
    const lineNum = idx + 1;
    const finding = lineFindings[lineNum];
    let lineClass = 'code-line';
    let markerHtml = '';

    if (finding) {
      const severities = finding.map(f => f.severity);
      const sevOrder = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
      const highest = sevOrder.find(s => severities.includes(s)) || 'LOW';
      lineClass += ' highlighted';
      if (highest === 'HIGH') lineClass += ' highlighted-high';
      else if (highest === 'MEDIUM') lineClass += ' highlighted-medium';
      markerHtml = `<div class="line-marker ${highest.toLowerCase()}"></div>`;
    }

    // Use highlighted HTML if available, otherwise escape plain text
    const lineContent = hasHighlight && highlightedLines[idx] !== undefined
      ? highlightedLines[idx]
      : escapeHtml(line) || ' ';

    html += `<div class="${lineClass}" data-line="${lineNum}">
      <div class="line-gutter">${markerHtml}${lineNum}</div>
      <div class="line-content">${lineContent}</div>
    </div>`;
  });

  container.innerHTML = html;
}

function escapeHtml(text) {
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}

// ── Diff View ──────────────────────────────────────────────────
function renderDiff(diffPatch) {
  const panel = document.getElementById('diff-panel');
  const display = document.getElementById('diff-display');

  if (!diffPatch) { panel.style.display = 'none'; return; }

  panel.style.display = 'block';
  const lines = diffPatch.split('\n');
  let html = '';

  lines.forEach(line => {
    let cls = 'diff-line';
    let marker = ' ';

    if (line.startsWith('+++') || line.startsWith('---')) {
      cls += ' hunk'; marker = '';
    } else if (line.startsWith('@@')) {
      cls += ' hunk'; marker = '@@';
    } else if (line.startsWith('+')) {
      cls += ' added'; marker = '+';
    } else if (line.startsWith('-')) {
      cls += ' removed'; marker = '-';
    }

    html += `<div class="${cls}">
      <span class="diff-marker">${marker}</span>
      <span class="diff-text">${escapeHtml(line)}</span>
    </div>`;
  });

  display.innerHTML = html;
}

// ── Findings List ──────────────────────────────────────────────
function renderFindings(findings) {
  const list = document.getElementById('findings-list');
  if (!findings.length) {
    list.innerHTML = `<div style="text-align:center;padding:3rem;color:var(--text-dim);">
      <div style="font-size:3rem;margin-bottom:1rem;">✅</div>
      <div>No issues found — great code!</div></div>`;
    return;
  }

  let html = '';
  findings.forEach((f, idx) => {
    const sevClass = f.severity.toLowerCase();
    const catIcons = { BUG: '🐛', SECURITY: '🔒', PERFORMANCE: '⚡', STYLE: '🎨', SUGGESTION: '💡' };
    const confidencePct = Math.round(f.confidence * 100);

    html += `<div class="finding-card sev-${sevClass}" onclick="scrollToLine(${f.line_start})" id="finding-${idx}">
      <div class="finding-header">
        <span class="badge badge-${sevClass}">${f.severity}</span>
        <span class="badge-cat">${catIcons[f.category] || '📌'} ${f.category}</span>
        <span class="finding-title">${escapeHtml(f.title)}</span>
        <span class="finding-line">L${f.line_start}${f.line_end !== f.line_start ? '-' + f.line_end : ''}</span>
      </div>
      <div class="finding-message">${escapeHtml(f.message)}</div>
      <div class="finding-confidence">
        <span>${confidencePct}% confidence</span>
        <div class="confidence-bar"><div class="confidence-fill" style="width:${confidencePct}%"></div></div>
        <span style="margin-left:0.5rem;opacity:0.6;">via ${f.source}</span>
      </div>`;

    if (f.suggested_fix) {
      html += `<button class="fix-toggle" onclick="event.stopPropagation();toggleFix(${idx})">🔧 Suggested Fix</button>
      <div class="fix-content" id="fix-${idx}">
        <div class="fix-code">
          <button class="copy-btn" onclick="event.stopPropagation();copyFix(${idx})">📋 Copy</button>
          <code id="fix-code-${idx}">${escapeHtml(f.suggested_fix)}</code>
        </div>
      </div>`;
    }
    html += `</div>`;
  });
  list.innerHTML = html;
}

// ── Interactions ───────────────────────────────────────────────
function scrollToLine(lineNum) {
  const codePanel = document.getElementById('code-panel');
  const line = codePanel.querySelector(`.code-line[data-line="${lineNum}"]`);
  if (line) {
    line.scrollIntoView({ behavior: 'smooth', block: 'center' });
    line.style.background = 'rgba(0,229,255,0.12)';
    setTimeout(() => { line.style.background = ''; }, 2000);
  }
}

function toggleFix(idx) { document.getElementById(`fix-${idx}`)?.classList.toggle('open'); }

function copyFix(idx) {
  const code = document.getElementById(`fix-code-${idx}`);
  if (code) navigator.clipboard.writeText(code.textContent).then(() => showToast('Fix copied!', 'success'));
}

// ── Export Functions ────────────────────────────────────────────
function exportMarkdown() {
  if (!currentReview?.id) { showToast('No review to export'); return; }
  window.open(`/api/reviews/${currentReview.id}/export/markdown`, '_blank');
}

function exportHTML() {
  if (!currentReview?.id) { showToast('No review to export'); return; }
  window.open(`/api/reviews/${currentReview.id}/export/html`, '_blank');
}

// ── History ────────────────────────────────────────────────────
async function loadHistory() {
  const list = document.getElementById('history-list');
  try {
    const resp = await fetch('/api/reviews?limit=30');
    if (!resp.ok) throw new Error('Failed to load history');
    const reviews = await resp.json();

    if (!reviews.length) {
      list.innerHTML = `<div class="history-empty"><div class="history-empty-icon">📭</div><div>No reviews yet.</div></div>`;
      return;
    }

    let html = '';
    reviews.forEach(r => {
      let scoreColor;
      if (r.health_score >= 80) scoreColor = 'var(--sev-low)';
      else if (r.health_score >= 60) scoreColor = 'var(--sev-medium)';
      else if (r.health_score >= 40) scoreColor = 'var(--sev-high)';
      else scoreColor = 'var(--sev-critical)';
      const sourceIcons = { code_paste: '📝', file_upload: '📁', github_pr: '🐙' };
      const date = r.created_at ? new Date(r.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';

      html += `<div class="history-card glass" onclick="loadReview('${r.id}')">
        <div class="history-score" style="background:${scoreColor}22;color:${scoreColor};border:1px solid ${scoreColor}44;">${r.health_score}</div>
        <div class="history-info">
          <div class="history-title">${escapeHtml(r.filename || r.source_type)}</div>
          <div class="history-meta">
            <span>${sourceIcons[r.source_type] || '📄'} ${r.source_type}</span>
            <span>🧬 ${r.language}</span>
            <span>🔎 ${r.finding_count} issues</span>
            ${r.critical_count ? `<span style="color:var(--sev-critical);">🚨 ${r.critical_count} critical</span>` : ''}
            <span>📅 ${date}</span>
          </div>
        </div>
      </div>`;
    });
    list.innerHTML = html;
  } catch (e) { showToast(e.message); }
}

async function loadReview(reviewId) {
  setLoading(true, 'Loading review...');
  try {
    const resp = await fetch(`/api/reviews/${reviewId}`);
    if (!resp.ok) throw new Error('Review not found');
    document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
    document.getElementById('nav-review').classList.add('active');
    document.getElementById('section-review').classList.add('active');
    renderResults(await resp.json());
  } catch (e) { showToast(e.message); }
  finally { setLoading(false); }
}

// ── Keyboard Shortcuts ─────────────────────────────────────────
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    const activeTab = document.querySelector('.input-tab.active');
    if (activeTab) {
      const tab = activeTab.dataset.tab;
      if (tab === 'paste') analyzeCode();
      else if (tab === 'upload') analyzeFile();
      else if (tab === 'github') analyzeGitHub();
    }
  }
});
