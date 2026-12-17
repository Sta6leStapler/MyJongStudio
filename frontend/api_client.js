/* ==================== 雀神スタジオ Dual-Runtime API Client ==================== */
/*
 * - ローカルPC (FastAPI / start_studio.bat): 通常の fetch("/api/...") をそのまま実行
 * - GitHub Pages / 静的ホスティング: Pyodide Web Worker へ透過的にルーティングし、
 *   学習データ (localStorage) および牌譜履歴 (IndexedDB) を自動永続化する
 */

(function () {
  const PROGRESS_STORAGE_KEY = "janshin_user_progress_v1";
  const MATCH_STATE_STORAGE_KEY = "janshin_match_state_v1";
  const PAIFU_DB_NAME = "janshin_paifu_db_v1";
  const PAIFU_STORE_NAME = "paifu_files";

  const params = new URLSearchParams(window.location.search);
  const queryRuntime = params.get("runtime");

  const usePyodide =
    queryRuntime === "pyodide" ||
    (queryRuntime !== "server" &&
      (window.__JANSHIN_RUNTIME__ === "pyodide" ||
        window.location.hostname.endsWith(".github.io") ||
        window.location.protocol === "file:"));

  window.JANSHIN_RUNTIME_MODE = usePyodide ? "pyodide" : "server";

  if (!usePyodide) {
    return;
  }

  // ---------- IndexedDB ヘルパー（牌譜JSONのブラウザ永続化） ----------
  function openPaifuDB() {
    return new Promise((resolve, reject) => {
      if (!window.indexedDB) {
        resolve(null);
        return;
      }
      const req = indexedDB.open(PAIFU_DB_NAME, 1);
      req.onupgradeneeded = (e) => {
        const db = e.target.result;
        if (!db.objectStoreNames.contains(PAIFU_STORE_NAME)) {
          db.createObjectStore(PAIFU_STORE_NAME);
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
    });
  }

  async function loadAllPaifuFiles() {
    const db = await openPaifuDB();
    if (!db) return {};
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(PAIFU_STORE_NAME, "readonly");
        const store = tx.objectStore(PAIFU_STORE_NAME);
        const result = {};
        const cursorReq = store.openCursor();
        cursorReq.onsuccess = (e) => {
          const cursor = e.target.result;
          if (cursor) {
            result[cursor.key] = cursor.value;
            cursor.continue();
          } else {
            resolve(result);
          }
        };
        cursorReq.onerror = () => resolve(result);
      } catch (_) {
        resolve({});
      }
    });
  }

  async function applyStorageSync(sync) {
    if (!sync) return;

    if (typeof sync.progress_json === "string") {
      try {
        localStorage.setItem(PROGRESS_STORAGE_KEY, sync.progress_json);
      } catch (e) {
        console.warn("localStorage への学習データ保存に失敗しました:", e);
      }
    }

    if (typeof sync.match_state_json === "string") {
      try {
        localStorage.setItem(MATCH_STATE_STORAGE_KEY, sync.match_state_json);
      } catch (e) {
        console.warn("localStorage への対局状態保存に失敗しました:", e);
      }
    }

    const hasUpserts = sync.paifu_upserts && Object.keys(sync.paifu_upserts).length > 0;
    const hasDeletes = Array.isArray(sync.paifu_deletes) && sync.paifu_deletes.length > 0;
    if (hasUpserts || hasDeletes) {
      const db = await openPaifuDB();
      if (db) {
        try {
          const tx = db.transaction(PAIFU_STORE_NAME, "readwrite");
          const store = tx.objectStore(PAIFU_STORE_NAME);
          if (hasUpserts) {
            for (const [fn, raw] of Object.entries(sync.paifu_upserts)) {
              store.put(raw, fn);
            }
          }
          if (hasDeletes) {
            for (const fn of sync.paifu_deletes) {
              store.delete(fn);
            }
          }
        } catch (e) {
          console.warn("IndexedDB への牌譜保存に失敗しました:", e);
        }
      }
    }
  }

  // ---------- 起動ローディングオーバーレイ制御 ----------
  function updateBootOverlay(percent, message, isError = false, showSkipMiai = false) {
    const overlay = document.getElementById("pyodide-boot-overlay");
    const bar = document.getElementById("pyodide-boot-bar");
    const text = document.getElementById("pyodide-boot-status");
    const retryBtn = document.getElementById("pyodide-boot-retry");
    const skipBtn = document.getElementById("pyodide-boot-skip-miai");
    if (!overlay) return;
    overlay.classList.remove("hidden");
    if (bar && typeof percent === "number") {
      bar.style.width = `${Math.max(5, Math.min(100, percent))}%`;
    }
    if (text && message) {
      text.textContent = message;
      text.style.color = isError ? "#fda4af" : "#cbd5e1";
    }
    if (retryBtn) {
      retryBtn.classList.toggle("hidden", !isError);
    }
    if (skipBtn) {
      skipBtn.classList.toggle("hidden", !(showSkipMiai || isError));
    }
  }

  function applyAiStatusBadge(aiStatus) {
    const badge = document.getElementById("ai-engine-badge") || document.querySelector(".badge-local");
    const coachTitle = document.getElementById("coach-engine-title");
    if (aiStatus && aiStatus.available) {
      const isGpu = aiStatus.backend === "webgpu";
      const shortLabel = isGpu ? "MIAI (WebGPU)" : "MIAI (WASM)";
      if (badge) {
        badge.textContent = aiStatus.engine || shortLabel;
        badge.title = isGpu
          ? "端末のWebGPU（GPU）でMIAI 4麻モデルをオフライン推論中"
          : "端末のWASM SIMD128（CPU）でMIAI 4麻モデルをオフライン推論中";
      }
      if (coachTitle) {
        coachTitle.textContent = `🤖 リアルタイムAI検討 (${shortLabel})`;
      }
    } else {
      if (badge) {
        badge.textContent = "Browser AI (Fallback)";
        badge.title = "軽量ブラウザ内AIエンジンでオフライン計算中";
      }
      if (coachTitle) {
        coachTitle.textContent = "🤖 リアルタイムAI検討 (Fallback)";
      }
    }
  }

  function hideBootOverlay(aiStatus) {
    const overlay = document.getElementById("pyodide-boot-overlay");
    if (overlay) {
      overlay.classList.add("hidden");
    }
    applyAiStatusBadge(aiStatus);
  }

  // ---------- Pyodide + MIAI Web Worker 管理 ----------
  let worker = null;
  let readyPromise = null;
  let reqSeq = 1;
  let miaiEnabledForSession = params.get("miai") !== "0";
  const pendingMap = new Map();

  function getRelativeAssetUrl(filename) {
    const base = window.location.href.split("#")[0].split("?")[0];
    const dir = base.endsWith("/") ? base : base.substring(0, base.lastIndexOf("/") + 1);
    return dir + filename;
  }

  function startWorker() {
    if (readyPromise) return readyPromise;

    readyPromise = (async () => {
      updateBootOverlay(8, "ブラウザ内AIエンジンの準備を開始しています...", false, false);

      const savedProgress = localStorage.getItem(PROGRESS_STORAGE_KEY);
      const savedMatchState = localStorage.getItem(MATCH_STATE_STORAGE_KEY);
      const savedPaifus = await loadAllPaifuFiles();
      const paifuFilesJson = Object.keys(savedPaifus).length > 0 ? JSON.stringify(savedPaifus) : null;

      const workerUrl = getRelativeAssetUrl("pyodide_worker.js?v=20261216q");
      const bundleUrl = getRelativeAssetUrl("py_bundle.zip?v=20261216q");
      const miaiModelUrl = getRelativeAssetUrl("miai/riichi-4p-2612.safetensors");
      const miaiWasmUrl = getRelativeAssetUrl("miai_web/mikiri.mjs?v=20261216q");
      const miaiWgslUrl = getRelativeAssetUrl("miai_web/mikiri_v1.wgsl?v=20261216q");

      await new Promise((resolve, reject) => {
        worker = new Worker(workerUrl, { type: "module" });

        worker.onmessage = (event) => {
          const msg = event.data || {};
          if (msg.type === "progress") {
            const isMiaiDownload = typeof msg.percent === "number" && msg.percent >= 50 && msg.percent < 99;
            updateBootOverlay(msg.percent, msg.message, false, isMiaiDownload && miaiEnabledForSession);
          } else if (msg.type === "ready") {
            hideBootOverlay(msg.aiStatus || null);
            resolve();
          } else if (msg.type === "init_error") {
            const errMsg = msg.error || "Pyodide の起動に失敗しました。";
            updateBootOverlay(100, `起動エラー: ${errMsg}`, true, true);
            reject(new Error(errMsg));
          } else if (msg.type === "api_response") {
            const entry = pendingMap.get(msg.id);
            if (entry) {
              pendingMap.delete(msg.id);
              if (msg.storageSync) {
                applyStorageSync(msg.storageSync);
              }
              const responseObj = new Response(msg.body, {
                status: msg.status || 200,
                headers: { "Content-Type": msg.contentType || "application/json; charset=utf-8" },
              });
              entry.resolve(responseObj);
            }
          }
        };

        worker.onerror = (err) => {
          const errMsg = err && err.message ? err.message : "Web Worker の読み込みに失敗しました。";
          updateBootOverlay(100, `Workerエラー: ${errMsg}`, true, true);
          reject(new Error(errMsg));
        };

        worker.postMessage({
          type: "init",
          bundleUrl,
          miaiModelUrl,
          miaiWasmUrl,
          miaiWgslUrl,
          enableMiai: miaiEnabledForSession,
          progressJson: savedProgress,
          paifuFilesJson,
          matchStateJson: savedMatchState,
        });
      });
    })();

    return readyPromise;
  }

  // ---------- window.fetch の /api/* 透過インターセプト ----------
  const nativeFetch = window.fetch.bind(window);

  function extractApiPath(input) {
    let rawUrl = "";
    if (typeof input === "string") {
      rawUrl = input;
    } else if (input && typeof input.url === "string") {
      rawUrl = input.url;
    }
    if (!rawUrl) return null;

    if (rawUrl.startsWith("/api/")) {
      return rawUrl;
    }
    try {
      const parsed = new URL(rawUrl, window.location.href);
      if (parsed.origin === window.location.origin && parsed.pathname.startsWith("/api/")) {
        return parsed.pathname + parsed.search;
      }
    } catch (_) {
      return null;
    }
    return null;
  }

  window.fetch = async function (input, init = {}) {
    const apiPath = extractApiPath(input);
    if (!apiPath) {
      return nativeFetch(input, init);
    }

    await startWorker();

    const method = (init && init.method) || (input && input.method) || "GET";
    let bodyText = null;
    if (init && init.body != null) {
      if (typeof init.body === "string") {
        bodyText = init.body;
      } else if (init.body instanceof Blob) {
        bodyText = await init.body.text();
      } else {
        bodyText = String(init.body);
      }
    }

    return new Promise((resolve, reject) => {
      const id = reqSeq++;
      pendingMap.set(id, { resolve, reject });
      worker.postMessage({
        type: "api_request",
        id,
        method: method.toUpperCase(),
        url: apiPath,
        bodyText,
      });
    });
  };

  // ---------- アプリ内自動更新チェック（GitHub Pages / PWA キャッシュ回避） ----------
  const RELOAD_GUARD_KEY = "janshin_auto_reloaded_ver";
  let pendingUpdateVersion = null;

  function applyAppUpdate(targetVer) {
    const ver = targetVer || String(Date.now());
    try {
      sessionStorage.setItem(RELOAD_GUARD_KEY, ver);
    } catch (_) {}
    const url = new URL(window.location.href);
    url.searchParams.set("_v", ver);
    window.location.replace(url.toString());
  }

  function showUpdateBanner(remoteVer) {
    pendingUpdateVersion = remoteVer;
    const banner = document.getElementById("app-update-banner");
    if (!banner) return;
    banner.classList.remove("hidden");
  }

  async function checkForAppUpdate({ autoReloadOnStartup = false, manual = false } = {}) {
    const localVer = window.__JANSHIN_BUILD_VERSION__ || "";
    try {
      const verUrl = getRelativeAssetUrl(`version.json?_t=${Date.now()}`);
      const resp = await nativeFetch(verUrl, { cache: "no-store" });
      if (!resp.ok) {
        if (manual) alert("現在最新バージョンです（ローカル実行モードまたはバージョン情報なし）。");
        return false;
      }
      const info = await resp.json();
      const remoteVer = info && info.version ? String(info.version) : "";
      if (!remoteVer) return false;

      if (localVer && remoteVer !== localVer) {
        const alreadyTried = (() => {
          try {
            return sessionStorage.getItem(RELOAD_GUARD_KEY) === remoteVer;
          } catch (_) {
            return false;
          }
        })();

        if (manual) {
          applyAppUpdate(remoteVer);
          return true;
        }
        if (autoReloadOnStartup && !alreadyTried) {
          updateBootOverlay(12, "新しいバージョンを検出しました。自動で最新版へ更新します...");
          applyAppUpdate(remoteVer);
          return true;
        }
        showUpdateBanner(remoteVer);
        return true;
      }

      if (manual) {
        alert(`現在のバージョン (${localVer || "最新"}) は最新です！`);
      }
      return false;
    } catch (_) {
      if (manual) {
        alert("更新確認に失敗しました。通信環境をご確認ください。");
      }
      return false;
    }
  }

  window.checkForAppUpdate = (manual = false) => checkForAppUpdate({ autoReloadOnStartup: false, manual });
  window.applyAppUpdateNow = () => applyAppUpdate(pendingUpdateVersion || String(Date.now()));

  // URLに付与された一時キャッシュ回避パラメータ ?_v=... を履歴上で綺麗に消す
  if (params.has("_v") && window.history && window.history.replaceState) {
    try {
      const clean = new URL(window.location.href);
      clean.searchParams.delete("_v");
      window.history.replaceState(null, "", clean.toString());
    } catch (_) {}
  }

  // DOM準備後に自動更新チェック＋起動開始＆リトライボタン連携
  window.addEventListener("DOMContentLoaded", () => {
    const retryBtn = document.getElementById("pyodide-boot-retry");
    if (retryBtn) {
      retryBtn.addEventListener("click", () => {
        if (worker) {
          worker.terminate();
          worker = null;
        }
        readyPromise = null;
        startWorker().catch(() => {});
      });
    }

    const skipMiaiBtn = document.getElementById("pyodide-boot-skip-miai");
    if (skipMiaiBtn) {
      skipMiaiBtn.addEventListener("click", () => {
        miaiEnabledForSession = false;
        if (worker) {
          worker.terminate();
          worker = null;
        }
        readyPromise = null;
        updateBootOverlay(15, "軽量AIモードで起動しています...", false, false);
        startWorker().catch(() => {});
      });
    }

    const updateNowBtn = document.getElementById("btn-app-update-now");
    if (updateNowBtn) {
      updateNowBtn.addEventListener("click", () => window.applyAppUpdateNow());
    }
    const updateDismissBtn = document.getElementById("btn-app-update-dismiss");
    if (updateDismissBtn) {
      updateDismissBtn.addEventListener("click", () => {
        const banner = document.getElementById("app-update-banner");
        if (banner) banner.classList.add("hidden");
      });
    }

    // 起動時に最新版をチェックし、新バージョンがあれば自動リロード、なければそのまま起動
    checkForAppUpdate({ autoReloadOnStartup: true, manual: false }).then((reloading) => {
      if (!reloading) {
        startWorker().catch(() => {});
      }
    });

    // アプリをバックグラウンドから復帰させた時にも自動チェック（対局を邪魔せずバナー通知）
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") {
        checkForAppUpdate({ autoReloadOnStartup: false, manual: false });
      }
    });
  });
})();
