# LexiMeter Chrome Extension (Manifest V3)

Instant character, word, UTF-8 byte, and exact model-specific token counting for selected text on any website.

## Features
- **Works on any webpage & inside `<textarea>` / `<input>` fields**
- **Isolated Shadow DOM floating HUD** that appears near your selection without breaking host page styles
- **Real offline BPE tokenizers** (`o200k_base`, `cl100k_base`, `p50k_base`) running inside the MV3 background service worker—no external API calls, zero page bloat
- **Model estimators & custom ratio**: Gemini SentencePiece (~256k), Claude BPE (~65k), or custom chars-per-token ratio
- **Keyboard shortcut (`Alt+Shift+L`)** & right-click context menu (`Count Characters & Tokens with LexiMeter`)

## Install in Chrome (`Load unpacked`)
1. Unzip this folder to a permanent location on your computer.
2. Open Chrome and navigate to `chrome://extensions`.
3. Enable **Developer mode** (toggle in the top-right corner).
4. Click **Load unpacked** and select the unzipped folder containing `manifest.json`.
5. Highlight text on any website to see the floating counter, or click the **LexiMeter** toolbar icon.
