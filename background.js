/* LexiMeter MV3 Background Service Worker */
try {
  importScripts('tokenizer-bundle.js');
} catch (err) {
  console.error('LexiMeter failed to load tokenizer bundle:', err);
}

const DEFAULT_SETTINGS = {
  enabled: true,
  showHud: true,
  vocab: 'p50k_base',
  customRatio: 4.0,
  badgeMetric: 'chars', // 'chars' | 'tokens' | 'off'
  theme: 'auto', // 'auto' | 'light' | 'dark'
};

function formatBadgeCount(n) {
  if (!n || n <= 0) return '';
  if (n < 1000) return String(n);
  if (n < 10000) return `${(n / 1000).toFixed(1)}k`;
  if (n < 1000000) return `${Math.round(n / 1000)}k`;
  return '999k+';
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.sync.get(DEFAULT_SETTINGS, (stored) => {
    chrome.storage.sync.set({ ...DEFAULT_SETTINGS, ...stored });
  });

  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: 'leximeter-inspect-selection',
      title: 'Count Characters & Tokens with LexiMeter',
      contexts: ['selection'],
    });
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId === 'leximeter-inspect-selection' && tab && tab.id) {
    chrome.tabs.sendMessage(
      tab.id,
      { type: 'FORCE_SHOW_HUD', text: info.selectionText || '' },
      () => void chrome.runtime.lastError,
    );
  }
});

chrome.commands.onCommand.addListener((command) => {
  if (command === 'inspect-selection') {
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      const tab = tabs[0];
      if (tab && tab.id) {
        chrome.tabs.sendMessage(
          tab.id,
          { type: 'TOGGLE_FORCE_HUD' },
          () => void chrome.runtime.lastError,
        );
      }
    });
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || typeof message !== 'object') return;

  if (message.type === 'TOKENIZE_TEXT') {
    try {
      const api = globalThis.LexiMeterTokenizer;
      if (!api || typeof api.tokenizeText !== 'function') {
        sendResponse({ ok: false, error: 'Tokenizer unavailable' });
        return;
      }
      const result = api.tokenizeText(
        message.text || '',
        message.vocab || 'o200k_base',
        message.customRatio || 4.0,
        Boolean(message.includePieces),
      );
      sendResponse({ ok: true, result });
    } catch (err) {
      sendResponse({ ok: false, error: String(err) });
    }
    return;
  }

  if (message.type === 'UPDATE_BADGE' && sender.tab && sender.tab.id) {
    const tabId = sender.tab.id;
    const text = formatBadgeCount(message.count || 0);
    chrome.action.setBadgeText({ tabId, text });
    if (text) {
      chrome.action.setBadgeBackgroundColor({ tabId, color: '#2563EB' });
      chrome.action.setBadgeTextColor({ tabId, color: '#FFFFFF' });
    }
    sendResponse({ ok: true });
  }
});
