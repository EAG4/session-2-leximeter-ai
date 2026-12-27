/* LexiMeter MV3 Popup Script */
const vocabSelect = document.getElementById('vocabSelect');
const customRatioInput = document.getElementById('customRatioInput');
const textInput = document.getElementById('textInput');
const refreshBtn = document.getElementById('refreshBtn');
const showHudToggle = document.getElementById('showHudToggle');
const badgeSelect = document.getElementById('badgeSelect');

const mChars = document.getElementById('mChars');
const mNoSpaces = document.getElementById('mNoSpaces');
const mTokens = document.getElementById('mTokens');
const mTokenLabel = document.getElementById('mTokenLabel');
const mWords = document.getElementById('mWords');
const mLines = document.getElementById('mLines');
const mBytes = document.getElementById('mBytes');
const ratioStat = document.getElementById('ratioStat');
const vocabSizeStat = document.getElementById('vocabSizeStat');
const tokenChips = document.getElementById('tokenChips');

// AI Insights elements
const BACKEND_BASE_URL = 'http://127.0.0.1:8000';
const backendStatus = document.getElementById('backendStatus');
const analyseBtn = document.getElementById('analyseBtn');
const aiStatusMsg = document.getElementById('aiStatusMsg');
const aiErrorBox = document.getElementById('aiErrorBox');
const aiProvisionalWrap = document.getElementById('aiProvisionalWrap');
const aiProvisionalLabel = document.getElementById('aiProvisionalLabel');
const aiProvisionalText = document.getElementById('aiProvisionalText');
const aiRetryWrap = document.getElementById('aiRetryWrap');
const aiRetryLabel = document.getElementById('aiRetryLabel');
const aiRetryText = document.getElementById('aiRetryText');
const aiResultCard = document.getElementById('aiResultCard');
const aiLanguage = document.getElementById('aiLanguage');
const aiContentType = document.getElementById('aiContentType');
const aiSummary = document.getElementById('aiSummary');
const aiKeyPoints = document.getElementById('aiKeyPoints');
const aiKeyTerms = document.getElementById('aiKeyTerms');
const aiEfficiencyTip = document.getElementById('aiEfficiencyTip');

let isAiRunning = false;

const encoder = new TextEncoder();

function updateAllMetrics() {
  const text = textInput.value || '';
  const chars = text.length;
  const noSpaces = text.replace(/\s/g, '').length;
  const trimmed = text.trim();
  const words = trimmed ? trimmed.split(/\s+/).length : 0;
  const lines = text ? text.split(/\r\n|\r|\n/).length : 0;
  const bytes = encoder.encode(text).length;

  mChars.textContent = chars.toLocaleString();
  mNoSpaces.textContent = noSpaces.toLocaleString();
  mWords.textContent = words.toLocaleString();
  mLines.textContent = lines.toLocaleString();
  mBytes.textContent = bytes.toLocaleString();

  const vocab = vocabSelect.value;
  customRatioInput.classList.toggle('hidden', vocab !== 'custom_ratio');
  mTokenLabel.textContent = `Tokens (${vocab.replace('_base', '')})`;

  chrome.runtime.sendMessage(
    {
      type: 'TOKENIZE_TEXT',
      text,
      vocab,
      customRatio: parseFloat(customRatioInput.value) || 4.0,
      includePieces: true,
    },
    (res) => {
      if (chrome.runtime.lastError || !res || !res.ok) return;
      const { tokenCount, exact, tokens, vocabSize, charsPerToken } = res.result;
      mTokens.textContent = exact ? tokenCount.toLocaleString() : `~${tokenCount.toLocaleString()}`;
      ratioStat.textContent = `${charsPerToken.toFixed(2)} chars/tok`;
      vocabSizeStat.textContent = vocabSize ? `Vocab: ${vocabSize.toLocaleString()}` : 'Custom ratio';

      tokenChips.innerHTML = '';
      if (!text) {
        tokenChips.textContent = 'Select text on a webpage or type above.';
        return;
      }
      if (tokens && tokens.length > 0) {
        tokens.forEach((piece, i) => {
          const span = document.createElement('span');
          span.className = `tok tok-${i % 4}`;
          span.textContent = piece.replace(/\n/g, '↵\n');
          tokenChips.appendChild(span);
        });
      } else {
        tokenChips.textContent =
          'Subword chip breakdown is displayed for exact BPE vocabs (o200k_base, cl100k_base, p50k_base).';
      }
    },
  );
}

function syncFromActiveTab() {
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    const tab = tabs[0];
    if (!tab || !tab.id) return;

    chrome.tabs.sendMessage(tab.id, { type: 'GET_SELECTION' }, (res) => {
      if (!chrome.runtime.lastError && res && typeof res.text === 'string' && res.text) {
        textInput.value = res.text;
        updateAllMetrics();
        updateAnalyseButtonState();
        return;
      }

      // Fallback via scripting.executeScript for tabs opened prior to extension load
      if (chrome.scripting && chrome.scripting.executeScript) {
        chrome.scripting.executeScript(
          {
            target: { tabId: tab.id },
            func: () => {
              const active = document.activeElement;
              if (
                active &&
                (active.tagName === 'TEXTAREA' || active.tagName === 'INPUT') &&
                typeof active.selectionStart === 'number'
              ) {
                // Exclude password-field selections from AI analysis workflow.
                if (active.tagName === 'INPUT' && /^password$/i.test(active.type || '')) {
                  return '';
                }
                return active.value.slice(active.selectionStart, active.selectionEnd);
              }
              return window.getSelection()?.toString() || '';
            },
          },
          (results) => {
            if (chrome.runtime.lastError || !results || !results[0]) return;
            if (results[0].result) {
              textInput.value = results[0].result;
              updateAllMetrics();
              updateAnalyseButtonState();
            }
          },
        );
      }
    });
  });
}

chrome.storage.sync.get(
  {
    vocab: 'o200k_base',
    customRatio: 4.0,
    showHud: true,
    badgeMetric: 'chars',
  },
  (stored) => {
    vocabSelect.value = stored.vocab;
    customRatioInput.value = stored.customRatio;
    showHudToggle.checked = stored.showHud;
    badgeSelect.value = stored.badgeMetric;
    updateAllMetrics();
    syncFromActiveTab();
  },
);

vocabSelect.addEventListener('change', () => {
  chrome.storage.sync.set({ vocab: vocabSelect.value });
  updateAllMetrics();
});

customRatioInput.addEventListener('input', () => {
  chrome.storage.sync.set({ customRatio: parseFloat(customRatioInput.value) || 4.0 });
  updateAllMetrics();
});

showHudToggle.addEventListener('change', () => {
  chrome.storage.sync.set({ showHud: showHudToggle.checked });
});

badgeSelect.addEventListener('change', () => {
  chrome.storage.sync.set({ badgeMetric: badgeSelect.value });
});

textInput.addEventListener('input', () => {
  updateAllMetrics();
  updateAnalyseButtonState();
});
refreshBtn.addEventListener('click', syncFromActiveTab);

// --- AI Insights Integration (Phase 4) ---

function updateAnalyseButtonState() {
  const hasText = Boolean((textInput.value || '').trim());
  analyseBtn.disabled = !hasText || isAiRunning;
}

function setBackendOnline(online) {
  backendStatus.textContent = online ? 'Online' : 'Offline';
  backendStatus.classList.toggle('status-pill--online', online);
  backendStatus.classList.toggle('status-pill--offline', !online);
}

function resetAiOutput() {
  aiStatusMsg.classList.add('hidden');
  aiStatusMsg.textContent = '';
  aiErrorBox.classList.add('hidden');
  aiErrorBox.textContent = '';
  aiProvisionalWrap.classList.add('hidden');
  aiProvisionalText.textContent = '';
  aiProvisionalLabel.textContent = 'Generating — not yet validated';
  aiRetryWrap.classList.add('hidden');
  aiRetryText.textContent = '';
  aiRetryLabel.textContent = 'Response validation failed — correcting response';
  aiResultCard.classList.add('hidden');
}

function showAiStatus(msg) {
  aiStatusMsg.textContent = msg;
  aiStatusMsg.classList.remove('hidden');
}

function showAiError(msg) {
  aiErrorBox.textContent = msg;
  aiErrorBox.classList.remove('hidden');
  // Never leave unvalidated provisional output presented as a result.
  aiResultCard.classList.add('hidden');
}

function renderInsightCard(data) {
  aiProvisionalWrap.classList.add('hidden');
  aiRetryWrap.classList.add('hidden');
  aiErrorBox.classList.add('hidden');

  aiLanguage.textContent = data.language || 'Unknown';
  aiContentType.textContent = data.content_type || 'text';
  aiSummary.textContent = data.summary || '';

  aiKeyPoints.textContent = '';
  (data.key_points || []).forEach((point) => {
    const li = document.createElement('li');
    li.textContent = point;
    aiKeyPoints.appendChild(li);
  });

  aiKeyTerms.textContent = '';
  (data.key_terms || []).forEach((item) => {
    const row = document.createElement('div');
    row.className = 'ai-term-row';
    const dt = document.createElement('dt');
    dt.className = 'ai-term-name';
    dt.textContent = `${item.term}:`;
    const dd = document.createElement('dd');
    dd.className = 'ai-term-desc';
    dd.textContent = item.explanation;
    row.appendChild(dt);
    row.appendChild(dd);
    aiKeyTerms.appendChild(row);
  });

  aiEfficiencyTip.textContent = data.token_efficiency_tip || '';
  aiResultCard.classList.remove('hidden');
}

async function checkBackendHealth() {
  try {
    const resp = await fetch(`${BACKEND_BASE_URL}/health`, { method: 'GET' });
    if (!resp.ok) {
      setBackendOnline(false);
      return false;
    }
    const body = await resp.json();
    const ok = body && body.status === 'ok';
    setBackendOnline(ok);
    return ok;
  } catch {
    setBackendOnline(false);
    return false;
  }
}

function handleSseEvent(eventName, data) {
  if (eventName === 'status') {
    if (data && data.attempt === 2) {
      showAiStatus('Response validation failed — correcting response');
      aiProvisionalLabel.textContent = 'Attempt 1 (failed validation)';
      aiRetryWrap.classList.remove('hidden');
      aiRetryLabel.textContent = 'Response validation failed — correcting response';
    } else if (data && data.message) {
      showAiStatus(data.message);
    }
    return;
  }

  if (eventName === 'chunk') {
    const chunkText = (data && data.text) || '';
    if (data && data.attempt === 2) {
      aiRetryWrap.classList.remove('hidden');
      aiRetryText.textContent += chunkText;
    } else {
      aiProvisionalWrap.classList.remove('hidden');
      aiProvisionalText.textContent += chunkText;
    }
    return;
  }

  if (eventName === 'result') {
    renderInsightCard(data || {});
    showAiStatus('Analysis complete — validated JSON');
    return;
  }

  if (eventName === 'error') {
    const errMsg = (data && data.message) || 'AI analysis failed.';
    const errCode = (data && data.error_code) ? `[${data.error_code}] ` : '';
    showAiError(`${errCode}${errMsg}`);
    return;
  }

  if (eventName === 'done') {
    if (data && data.ok === false && aiErrorBox.classList.contains('hidden')) {
      showAiError('AI analysis did not complete successfully.');
    }
  }
}

async function analyseWithAi() {
  const text = (textInput.value || '').trim();
  if (!text || isAiRunning) return;

  isAiRunning = true;
  updateAnalyseButtonState();
  resetAiOutput();
  showAiStatus('Connecting to local backend...');

  try {
    const response = await fetch(`${BACKEND_BASE_URL}/api/insights/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    });

    if (!response.ok) {
      setBackendOnline(false);
      showAiError(`Backend returned HTTP ${response.status}.`);
      return;
    }

    if (!response.body) {
      showAiError('Streaming response body is unavailable.');
      return;
    }

    setBackendOnline(true);
    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const frames = buffer.split('\n\n');
      buffer = frames.pop() || '';

      for (const frame of frames) {
        if (!frame.trim()) continue;
        let eventName = 'message';
        let dataRaw = '';
        for (const line of frame.split('\n')) {
          if (line.startsWith('event: ')) {
            eventName = line.slice(7).trim();
          } else if (line.startsWith('data: ')) {
            dataRaw = line.slice(6).trim();
          }
        }
        if (dataRaw) {
          try {
            handleSseEvent(eventName, JSON.parse(dataRaw));
          } catch {
            // Ignore malformed SSE frame safely
          }
        }
      }
    }
  } catch {
    setBackendOnline(false);
    showAiError(
      'Local backend is offline. Start FastAPI on http://127.0.0.1:8000 to use AI Insights.',
    );
  } finally {
    isAiRunning = false;
    updateAnalyseButtonState();
  }
}

analyseBtn.addEventListener('click', analyseWithAi);

// Check backend health without blocking offline token counting.
updateAnalyseButtonState();
checkBackendHealth();
