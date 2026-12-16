/* ==================== 雀神スタジオ Pyodide Web Worker ==================== */
/* GitHub Pages 等の静的ホスティング上で、既存 Python バックエンドをそのまま実行する */

const PYODIDE_INDEX_URL = "https://cdn.jsdelivr.net/pyodide/v0.27.5/full/";
const PYODIDE_SCRIPT_URL = PYODIDE_INDEX_URL + "pyodide.js";

let pyodide = null;
let bridgeModule = null;
let initPromise = null;

function postProgress(percent, message) {
  self.postMessage({ type: "progress", percent, message });
}

async function initPyodide({ bundleUrl, progressJson, paifuFilesJson, matchStateJson }) {
  if (initPromise) return initPromise;

  initPromise = (async () => {
    postProgress(15, "Pythonランタイム（Pyodide WASM）を読み込み中...");
    importScripts(PYODIDE_SCRIPT_URL);

    postProgress(40, "WebAssemblyエンジンを初期化中...");
    pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX_URL });

    postProgress(62, "麻雀AIエンジン（backend / mahjong）を取得中...");
    const resp = await fetch(bundleUrl, { cache: "no-cache" });
    if (!resp.ok) {
      throw new Error(`py_bundle.zip の取得に失敗しました (HTTP ${resp.status})`);
    }
    const zipBuffer = await resp.arrayBuffer();

    postProgress(78, "AIエンジンを展開中...");
    pyodide.unpackArchive(zipBuffer, "zip");

    // 作業ディレクトリを sys.path 先頭に追加して backend / mahjong を import 可能にする
    pyodide.runPython(`
import os, sys
cwd = os.getcwd()
if cwd not in sys.path:
    sys.path.insert(0, cwd)
`);

    postProgress(88, "AIモジュールをロード＆学習データを復元中...");
    bridgeModule = pyodide.pyimport("backend.web_bridge");
    bridgeModule.hydrate_storage(progressJson || null, paifuFilesJson || null, matchStateJson || null);

    postProgress(100, "準備完了！");
    self.postMessage({ type: "ready" });
  })();

  return initPromise;
}

self.onmessage = async (event) => {
  const msg = event.data || {};

  if (msg.type === "init") {
    try {
      await initPyodide({
        bundleUrl: msg.bundleUrl,
        progressJson: msg.progressJson,
        paifuFilesJson: msg.paifuFilesJson,
        matchStateJson: msg.matchStateJson,
      });
    } catch (err) {
      initPromise = null;
      self.postMessage({
        type: "init_error",
        error: err && err.message ? err.message : String(err),
      });
    }
    return;
  }

  if (msg.type === "api_request") {
    const { id, method, url, bodyText } = msg;
    try {
      if (!bridgeModule) {
        if (initPromise) {
          await initPromise;
        } else {
          throw new Error("Pyodide が初期化されていません。");
        }
      }
      const rawResult = bridgeModule.handle_api_request(
        method || "GET",
        url || "/",
        bodyText != null ? String(bodyText) : null
      );
      const parsed = JSON.parse(rawResult);
      self.postMessage({
        type: "api_response",
        id,
        status: parsed.status,
        contentType: parsed.content_type || "application/json; charset=utf-8",
        body: parsed.body || "",
        storageSync: parsed.storage_sync || null,
      });
    } catch (err) {
      self.postMessage({
        type: "api_response",
        id,
        status: 500,
        contentType: "application/json; charset=utf-8",
        body: JSON.stringify({
          detail: `ブラウザ内AI実行エラー: ${err && err.message ? err.message : String(err)}`,
        }),
        storageSync: null,
      });
    }
  }
};
