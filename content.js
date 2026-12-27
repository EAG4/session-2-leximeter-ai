/* LexiMeter MV3 Content Script — Shadow DOM Selection HUD */
(() => {
  if (window.__lexiMeterInitialized) return;
  window.__lexiMeterInitialized = true;

  const VOCAB_LABELS = {
    o200k_base: 'o200k (GPT-4o)',
    cl100k_base: 'cl100k (GPT-4)',
    p50k_base: 'p50k (GPT-3)',
    gemini_sp: 'Gemini ~est',
    claude_bpe: 'Claude ~est',
    custom_ratio: 'Custom ratio',
  };

  let settings = {
    enabled: true,
    showHud: true,
    vocab: 'p50k_base',
    customRatio: 4.0,
    badgeMetric: 'chars',
    theme: 'auto',
  };

  let hostEl = null;
  let shadowRoot = null;
  let hudEl = null;
  let debounceTimer = null;
  let lastSelectionText = '';
  let dismissedForText = null;
  let lastStats = null;

  const encoder = new TextEncoder();
  const graphemeSegmenter =
    typeof Intl !== 'undefined' && Intl.Segmenter
      ? new Intl.Segmenter(undefined, { granularity: 'grapheme' })
      : null;

  function loadSettings() {
    if (!chrome.storage || !chrome.storage.sync) return;
    chrome.storage.sync.get(settings, (stored) => {
      settings = { ...settings, ...stored };
      if (hudEl) applyTheme();
    });
  }

  loadSettings();

  if (chrome.storage && chrome.storage.onChanged) {
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== 'sync') return;
      for (const key of Object.keys(changes)) {
        settings[key] = changes[key].newValue;
      }
      if (!settings.enabled || !settings.showHud) {
        hideHud();
      } else if (lastSelectionText) {
        evaluateSelection(true);
      }
      if (hudEl) applyTheme();
    });
  }

  function getSelectedTextAndRect() {
    const active = document.activeElement;
    if (
      active &&
      (active.tagName === 'TEXTAREA' ||
        (active.tagName === 'INPUT' &&
          /^(text|search|url|tel|email|password)$/i.test(active.type || 'text')))
    ) {
      const start = active.selectionStart ?? 0;
      const end = active.selectionEnd ?? 0;
      if (end > start) {
        const text = active.value.slice(start, end);
        const rect = active.getBoundingClientRect();
        return { text, rect };
      }
    }

    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0 || sel.isCollapsed) {
      return { text: '', rect: null };
    }
    const text = sel.toString();
    if (!text) return { text: '', rect: null };

    const range = sel.getRangeAt(0);
    let rect = range.getBoundingClientRect();
    if (!rect || (rect.width === 0 && rect.height === 0)) {
      const rects = range.getClientRects();
      if (rects.length > 0) rect = rects[rects.length - 1];
    }
    return { text, rect };
  }

  function computeLocalStats(text) {
    const chars = text.length;
    let graphemes = chars;
    if (graphemeSegmenter) {
      let count = 0;
      for (const _ of graphemeSegmenter.segment(text)) count++;
      graphemes = count;
    }
    const charsNoSpaces = text.replace(/\s/g, '').length;
    const trimmed = text.trim();
    const words = trimmed ? trimmed.split(/\s+/).length : 0;
    const lines = text ? text.split(/\r\n|\r|\n/).length : 0;
    const bytes = encoder.encode(text).length;
    return { chars, graphemes, charsNoSpaces, words, lines, bytes };
  }

  function resolveDarkTheme() {
    if (settings.theme === 'dark') return true;
    if (settings.theme === 'light') return false;
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  }

  function applyTheme() {
    if (!hudEl) return;
    hudEl.classList.toggle('lm-dark', resolveDarkTheme());
  }

  function ensureHud() {
    if (hostEl && shadowRoot && hudEl) return;

    hostEl = document.createElement('div');
    hostEl.id = 'leximeter-hud-host';
    hostEl.style.all = 'initial';
    hostEl.style.position = 'fixed';
    hostEl.style.zIndex = '2147483647';
    hostEl.style.top = '0';
    hostEl.style.left = '0';
    hostEl.style.pointerEvents = 'none';

    shadowRoot = hostEl.attachShadow({ mode: 'closed' });
    const style = document.createElement('style');
    style.textContent = `
      :host { all: initial; }
      .lm-hud {
        position: fixed;
        pointer-events: auto;
        display: none;
        align-items: center;
        gap: 10px;
        padding: 7px 10px;
        border-radius: 10px;
        background: #ffffff;
        color: #0f172a;
        border: 1px solid #e2e8f0;
        box-shadow: 0 10px 28px -6px rgba(15, 23, 42, 0.18), 0 2px 6px rgba(15, 23, 42, 0.08);
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        font-size: 12px;
        line-height: 1.2;
        user-select: none;
        max-width: calc(100vw - 24px);
      }
      .lm-hud.lm-visible { display: flex; }
      .lm-hud.lm-dark {
        background: #0f172a;
        color: #f8fafc;
        border-color: #334155;
        box-shadow: 0 14px 32px -6px rgba(0, 0, 0, 0.45);
      }
      .lm-metrics {
        display: flex;
        align-items: center;
        gap: 10px;
      }
      .lm-metric {
        display: flex;
        align-items: baseline;
        gap: 4px;
        white-space: nowrap;
      }
      .lm-val {
        font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
        font-variant-numeric: tabular-nums;
        font-weight: 600;
        font-size: 12.5px;
      }
      .lm-lbl {
        color: #64748b;
        font-size: 11px;
      }
      .lm-dark .lm-lbl { color: #94a3b8; }
      .lm-sep {
        width: 1px;
        height: 14px;
        background: #e2e8f0;
      }
      .lm-dark .lm-sep { background: #334155; }
      .lm-select {
        appearance: none;
        border: 1px solid #cbd5e1;
        background: #f8fafc;
        color: #0f172a;
        border-radius: 6px;
        padding: 3px 6px;
        font-size: 11px;
        font-weight: 500;
        cursor: pointer;
        outline: none;
      }
      .lm-dark .lm-select {
        background: #1e293b;
        color: #f1f5f9;
        border-color: #475569;
      }
      .lm-btn {
        border: none;
        background: transparent;
        color: #64748b;
        cursor: pointer;
        padding: 3px 5px;
        border-radius: 5px;
        font-size: 11px;
        font-weight: 500;
        display: inline-flex;
        align-items: center;
        justify-content: center;
      }
      .lm-btn:hover {
        background: #f1f5f9;
        color: #0f172a;
      }
      .lm-dark .lm-btn { color: #94a3b8; }
      .lm-dark .lm-btn:hover {
        background: #1e293b;
        color: #f8fafc;
      }
      .lm-token-accent {
        color: #2563eb;
      }
      .lm-dark .lm-token-accent {
        color: #38bdf8;
      }
    `;

    hudEl = document.createElement('div');
    hudEl.className = 'lm-hud';
    hudEl.setAttribute('role', 'status');
    hudEl.innerHTML = `
      <div class="lm-metrics">
        <div class="lm-metric"><span class="lm-val" data-field="chars">0</span><span class="lm-lbl">chars</span></div>
        <div class="lm-metric"><span class="lm-val" data-field="noSpaces">0</span><span class="lm-lbl">no-sp</span></div>
        <div class="lm-metric"><span class="lm-val" data-field="words">0</span><span class="lm-lbl">words</span></div>
        <div class="lm-sep"></div>
        <div class="lm-metric"><span class="lm-val lm-token-accent" data-field="tokens">0</span><span class="lm-lbl" data-field="tokLabel">tok</span></div>
        <div class="lm-metric"><span class="lm-val" data-field="ratio">0.0</span><span class="lm-lbl">ch/tok</span></div>
      </div>
      <select class="lm-select" aria-label="Tokenizer vocabulary">
        <option value="o200k_base">o200k (GPT-4o)</option>
        <option value="cl100k_base">cl100k (GPT-4)</option>
        <option value="p50k_base">p50k (GPT-3)</option>
        <option value="gemini_sp">Gemini ~est</option>
        <option value="claude_bpe">Claude ~est</option>
        <option value="custom_ratio">Custom ratio</option>
      </select>
      <button type="button" class="lm-btn" data-action="copy" title="Copy summary">Copy</button>
      <button type="button" class="lm-btn" data-action="close" title="Dismiss (Esc)">×</button>
    `;

    const selectEl = hudEl.querySelector('.lm-select');
    selectEl.value = settings.vocab;
    selectEl.addEventListener('mousedown', (e) => e.stopPropagation());
    selectEl.addEventListener('change', (e) => {
      settings.vocab = e.target.value;
      if (chrome.storage && chrome.storage.sync) {
        chrome.storage.sync.set({ vocab: settings.vocab });
      }
      if (lastSelectionText) requestTokenCount(lastSelectionText);
    });

    const copyBtn = hudEl.querySelector('[data-action="copy"]');
    copyBtn.addEventListener('mousedown', (e) => e.stopPropagation());
    copyBtn.addEventListener('click', () => {
      if (!lastStats) return;
      const summary = `Chars: ${lastStats.chars} | No-Spaces: ${lastStats.charsNoSpaces} | Words: ${lastStats.words} | Tokens (${VOCAB_LABELS[settings.vocab] || settings.vocab}): ${lastStats.tokens ?? '—'}`;
      navigator.clipboard?.writeText(summary).then(() => {
        copyBtn.textContent = 'Copied';
        setTimeout(() => {
          copyBtn.textContent = 'Copy';
        }, 1200);
      });
    });

    const closeBtn = hudEl.querySelector('[data-action="close"]');
    closeBtn.addEventListener('mousedown', (e) => e.stopPropagation());
    closeBtn.addEventListener('click', () => {
      dismissedForText = lastSelectionText;
      hideHud();
    });

    shadowRoot.appendChild(style);
    shadowRoot.appendChild(hudEl);
    (document.body || document.documentElement).appendChild(hostEl);
    applyTheme();
  }

  function positionHud(rect) {
    if (!hudEl) return;
    hudEl.classList.add('lm-visible');
    const hudRect = hudEl.getBoundingClientRect();
    const pad = 10;

    let top = rect ? rect.bottom + 8 : window.innerHeight - hudRect.height - 20;
    let left = rect ? rect.left : window.innerWidth - hudRect.width - 20;

    if (top + hudRect.height > window.innerHeight - pad) {
      top = rect ? Math.max(pad, rect.top - hudRect.height - 8) : window.innerHeight - hudRect.height - pad;
    }
    if (left + hudRect.width > window.innerWidth - pad) {
      left = window.innerWidth - hudRect.width - pad;
    }
    left = Math.max(pad, left);
    top = Math.max(pad, top);

    hudEl.style.top = `${Math.round(top)}px`;
    hudEl.style.left = `${Math.round(left)}px`;
  }

  function hideHud() {
    if (hudEl) {
      hudEl.classList.remove('lm-visible');
    }
  }

  function updateHudNumbers(stats, tokenCount, isExact, charsPerToken) {
    if (!hudEl) return;
    hudEl.querySelector('[data-field="chars"]').textContent = stats.chars.toLocaleString();
    hudEl.querySelector('[data-field="noSpaces"]').textContent = stats.charsNoSpaces.toLocaleString();
    hudEl.querySelector('[data-field="words"]').textContent = stats.words.toLocaleString();
    hudEl.querySelector('[data-field="tokens"]').textContent =
      tokenCount !== null ? (isExact ? tokenCount.toLocaleString() : `~${tokenCount.toLocaleString()}`) : '…';
    hudEl.querySelector('[data-field="tokLabel"]').textContent = isExact ? 'tok' : 'est tok';
    if (charsPerToken !== undefined && !isNaN(charsPerToken)) {
      hudEl.querySelector('[data-field="ratio"]').textContent = charsPerToken.toFixed(1);
    } else if (tokenCount && tokenCount > 0) {
      hudEl.querySelector('[data-field="ratio"]').textContent = (stats.chars / tokenCount).toFixed(1);
    }
    const selEl = hudEl.querySelector('.lm-select');
    if (selEl && selEl.value !== settings.vocab) {
      selEl.value = settings.vocab;
    }
  }

  function updateBadge(count) {
    if (!chrome.runtime || !chrome.runtime.sendMessage) return;
    if (settings.badgeMetric === 'off') {
      chrome.runtime.sendMessage({ type: 'UPDATE_BADGE', count: 0 }, () => void chrome.runtime.lastError);
      return;
    }
    chrome.runtime.sendMessage({ type: 'UPDATE_BADGE', count }, () => void chrome.runtime.lastError);
  }

  function requestTokenCount(text) {
    if (!chrome.runtime || !chrome.runtime.sendMessage) return;
    const requestedText = text;
    chrome.runtime.sendMessage(
      {
        type: 'TOKENIZE_TEXT',
        text: requestedText,
        vocab: settings.vocab,
        customRatio: settings.customRatio,
        includePieces: false,
      },
      (response) => {
        if (chrome.runtime.lastError || !response || !response.ok) return;
        if (requestedText !== lastSelectionText) return;
        const { tokenCount, exact, charsPerToken } = response.result;
        if (lastStats) lastStats.tokens = tokenCount;
        updateHudNumbers(lastStats || computeLocalStats(requestedText), tokenCount, exact, charsPerToken);
        if (settings.badgeMetric === 'tokens') {
          updateBadge(tokenCount);
        }
      },
    );
  }

  function evaluateSelection(forceShow = false) {
    if (!settings.enabled && !forceShow) return;

    const { text, rect } = getSelectedTextAndRect();
    if (!text) {
      lastSelectionText = '';
      lastStats = null;
      dismissedForText = null;
      hideHud();
      updateBadge(0);
      return;
    }

    if (!forceShow && dismissedForText === text) {
      return;
    }

    lastSelectionText = text;
    const stats = computeLocalStats(text);
    lastStats = { ...stats, tokens: null };

    if (settings.badgeMetric === 'chars') {
      updateBadge(stats.chars);
    }

    if (settings.showHud || forceShow) {
      ensureHud();
      updateHudNumbers(stats, Math.max(1, Math.ceil(stats.chars / 4)), false);
      positionHud(rect);
    }

    requestTokenCount(text);
  }

  function scheduleEvaluation() {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => evaluateSelection(false), 60);
  }

  document.addEventListener('mouseup', scheduleEvaluation, { passive: true });
  document.addEventListener('keyup', scheduleEvaluation, { passive: true });
  document.addEventListener('selectionchange', scheduleEvaluation, { passive: true });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && hudEl && hudEl.classList.contains('lm-visible')) {
      dismissedForText = lastSelectionText;
      hideHud();
    }
  });

  if (chrome.runtime && chrome.runtime.onMessage) {
    chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
      if (!message || typeof message !== 'object') return;

      if (message.type === 'GET_SELECTION') {
        const { text } = getSelectedTextAndRect();
        sendResponse({ text: text || lastSelectionText || '' });
        return;
      }

      if (message.type === 'FORCE_SHOW_HUD' || message.type === 'TOGGLE_FORCE_HUD') {
        dismissedForText = null;
        evaluateSelection(true);
        sendResponse({ ok: true });
      }
    });
  }
})();
