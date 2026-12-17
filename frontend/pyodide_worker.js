/* ==================== 雀神スタジオ Pyodide + MIAI (WebGPU / WASM) Worker ==================== */
/*
 * GitHub Pages / Android PWA 単体実行用 ES Module Web Worker:
 * 1. Pyodide (Python WASM) で backend / mahjong を実行
 * 2. Mikiri Web (WebGPU + WASM SIMD128) で MIAI 4人麻雀モデル (51.5MB) をローカル推論
 *    - 初回ダウンロード後 OPFS / Cache API へ永続キャッシュ（2回目以降はオフライン即起動）
 *    - Galaxy S24 FE 等の WebGPU 対応端末では GPU 推論、非対応端末は WASM SIMD128 へ自動切替
 *    - オフライン未キャッシュ時やモデル取得失敗時は自動で軽量フォールバックAIへ切替
 */

import { MiaiBrowserEngine, MIAI_4P_EXPECTED_SHA256 } from "./miai_web/miai_browser_engine.js?v=20261216q";

const PYODIDE_INDEX_URL = "https://cdn.jsdelivr.net/pyodide/v0.27.5/full/";
const PYODIDE_MODULE_URL = PYODIDE_INDEX_URL + "pyodide.mjs";

let pyodide = null;
let bridgeModule = null;
let miaiEngine = null;
let initPromise = null;
let apiQueue = Promise.resolve();

function postProgress(percent, message) {
  self.postMessage({ type: "progress", percent, message });
}

function formatMb(bytes) {
  return (bytes / (1024 * 1024)).toFixed(1);
}

async function initWorker({
  bundleUrl,
  miaiModelUrl,
  miaiWasmUrl,
  miaiWgslUrl,
  enableMiai = true,
  progressJson,
  paifuFilesJson,
  matchStateJson,
}) {
  if (initPromise) return initPromise;

  initPromise = (async () => {
    postProgress(8, "Pythonランタイム（Pyodide WASM）を読み込み中...");
    const { loadPyodide } = await import(PYODIDE_MODULE_URL);

    postProgress(22, "WebAssemblyエンジンを初期化中...");
    pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX_URL });

    postProgress(34, "バックエンド（backend / mahjong）を取得中...");
    const resp = await fetch(bundleUrl, { cache: "no-cache" });
    if (!resp.ok) {
      throw new Error(`py_bundle.zip の取得に失敗しました (HTTP ${resp.status})`);
    }
    const zipBuffer = await resp.arrayBuffer();

    postProgress(42, "バックエンドを展開中...");
    pyodide.unpackArchive(zipBuffer, "zip");

    pyodide.runPython(`
import os, sys
cwd = os.getcwd()
if cwd not in sys.path:
    sys.path.insert(0, cwd)
`);

    postProgress(48, "対局エンジンを初期化＆学習データを復元中...");
    bridgeModule = pyodide.pyimport("backend.web_bridge");
    bridgeModule.hydrate_storage(progressJson || null, paifuFilesJson || null, matchStateJson || null);

    // MIAI ブラウザ推論エンジン (WebGPU + WASM SIMD128) を初期化
    let miaiStatus = {
      available: false,
      engine: "Browser AI (Fallback)",
      backend: "fallback",
    };

    if (enableMiai && miaiModelUrl && miaiWasmUrl && miaiWgslUrl) {
      try {
        miaiEngine = new MiaiBrowserEngine();
        miaiStatus = await miaiEngine.init({
          modelUrl: miaiModelUrl,
          wasmUrl: miaiWasmUrl,
          wgslUrl: miaiWgslUrl,
          expectedSha256: MIAI_4P_EXPECTED_SHA256,
          preferWebGpu: true,
          onProgress: (stage, loaded, total, fromCache) => {
            if (stage === "download") {
              if (fromCache) {
                postProgress(80, "MIAI 4麻モデルを端末キャッシュから読み込み中...");
              } else if (total && total > 0) {
                const ratio = Math.min(1, loaded / total);
                const pct = Math.round(50 + ratio * 32);
                postProgress(
                  pct,
                  `MIAI 4麻モデルをダウンロード中... ${formatMb(loaded)} / ${formatMb(total)} MB（初回のみ・次回オフライン起動）`,
                );
              } else {
                postProgress(65, `MIAI 4麻モデルをダウンロード中... ${formatMb(loaded)} MB`);
              }
            } else if (stage === "init_wasm") {
              postProgress(86, "MIAI 推論コア（WASM SIMD128）を初期化中...");
            } else if (stage === "init_webgpu") {
              postProgress(92, "WebGPU GPUアクセラレーションを検証中...");
            }
          },
        });
        bridgeModule.register_miai_bridge(miaiEngine);
      } catch (miaiErr) {
        console.warn("[MIAI Browser] 初期化に失敗したため軽量AIへフォールバックします:", miaiErr);
        miaiEngine = null;
        miaiStatus = {
          available: false,
          engine: "Browser AI (Fallback)",
          backend: "fallback",
          error: miaiErr && miaiErr.message ? miaiErr.message : String(miaiErr),
        };
      }
    }

    const readyLabel = miaiStatus.available
      ? `準備完了！（${miaiStatus.engine}）`
      : "準備完了！（軽量AIモード）";
    postProgress(100, readyLabel);
    self.postMessage({ type: "ready", aiStatus: miaiStatus });
  })();

  return initPromise;
}

async function processApiRequest(msg) {
  const { id, method, url, bodyText } = msg;
  try {
    if (!bridgeModule) {
      if (initPromise) {
        await initPromise;
      } else {
        throw new Error("Pyodide が初期化されていません。");
      }
    }
    let rawResult;
    if (typeof bridgeModule.handle_api_request_async === "function") {
      rawResult = await bridgeModule.handle_api_request_async(
        method || "GET",
        url || "/",
        bodyText != null ? String(bodyText) : null,
      );
    } else {
      rawResult = bridgeModule.handle_api_request(
        method || "GET",
        url || "/",
        bodyText != null ? String(bodyText) : null,
      );
    }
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

self.onmessage = (event) => {
  const msg = event.data || {};

  if (msg.type === "init") {
    initWorker({
      bundleUrl: msg.bundleUrl,
      miaiModelUrl: msg.miaiModelUrl,
      miaiWasmUrl: msg.miaiWasmUrl,
      miaiWgslUrl: msg.miaiWgslUrl,
      enableMiai: msg.enableMiai !== false,
      progressJson: msg.progressJson,
      paifuFilesJson: msg.paifuFilesJson,
      matchStateJson: msg.matchStateJson,
    }).catch((err) => {
      initPromise = null;
      self.postMessage({
        type: "init_error",
        error: err && err.message ? err.message : String(err),
      });
    });
    return;
  }

  if (msg.type === "api_request") {
    apiQueue = apiQueue.then(() => processApiRequest(msg)).catch(() => {});
  }
};
