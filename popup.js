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

textInput.addEventListener('input', updateAllMetrics);
refreshBtn.addEventListener('click', syncFromActiveTab);
