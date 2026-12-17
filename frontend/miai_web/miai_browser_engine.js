/**
 * 雀神スタジオ ブラウザ単体（Android / Galaxy S24 FE / GitHub Pages PWA）向け
 * MIAI (Mikiri v2612) 推論エンジン（WebGPU + WASM SIMD128 ハイブリッド）
 *
 * - 4人麻雀モデル (riichi-4p-2612.safetensors, 51.5MB) を 1回のみダウンロードし、
 *   OPFS / Cache API へ SHA-256 検証付きで永続キャッシュ（2回目以降はオフライン即起動）。
 * - 共有モデル重みを 1コピーのみ保持してモバイル RAM 消費を最小化。
 * - Galaxy S24 FE (Exynos 2400e / Xclipse 940 GPU) 等では起動時セルフテスト付きで
 *   WebGPU 推論を自動有効化し、未対応端末やGPUロスト時は WASM SIMD128 へ無停止フォールバック。
 */

import { parseMikiriPackage } from "./safetensors.js";
import { WebGpuMikiriBackend } from "./webgpu_backend.js";

const MODEL_CACHE_NAME = "janshin-miai-weights-v1";
const OPFS_DIR_NAME = "mikiri-weights";
const OPFS_FILE_NAME = "riichi-4p-2612.safetensors";

export const MIAI_4P_EXPECTED_SHA256 =
  "00c647edef44bccef45b5df36ee5f2181fc6070bd26253968461dcb3892bae04";

async function sha256Hex(bytes) {
  if (!globalThis.crypto?.subtle) return null;
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const arr = new Uint8Array(digest);
  let hex = "";
  for (let i = 0; i < arr.length; i++) {
    hex += arr[i].toString(16).padStart(2, "0");
  }
  return hex;
}

async function readOpfsCache() {
  try {
    if (!globalThis.navigator?.storage?.getDirectory) return null;
    const root = await globalThis.navigator.storage.getDirectory();
    const dir = await root.getDirectoryHandle(OPFS_DIR_NAME, { create: false });
    const fh = await dir.getFileHandle(OPFS_FILE_NAME, { create: false });
    const file = await fh.getFile();
    if (!file || file.size < 1024) return null;
    return new Uint8Array(await file.arrayBuffer());
  } catch {
    return null;
  }
}

async function writeOpfsCache(bytes) {
  try {
    if (!globalThis.navigator?.storage?.getDirectory) return false;
    try {
      await globalThis.navigator.storage.persist?.();
    } catch {
      // ignore
    }
    const root = await globalThis.navigator.storage.getDirectory();
    const dir = await root.getDirectoryHandle(OPFS_DIR_NAME, { create: true });
    const fh = await dir.getFileHandle(OPFS_FILE_NAME, { create: true });
    if (typeof fh.createSyncAccessHandle === "function") {
      const access = await fh.createSyncAccessHandle();
      try {
        access.truncate(0);
        access.write(bytes, { at: 0 });
        access.flush();
      } finally {
        access.close();
      }
      return true;
    }
    if (typeof fh.createWritable === "function") {
      const writable = await fh.createWritable();
      await writable.write(bytes);
      await writable.close();
      return true;
    }
  } catch {
    // fallback to Cache API
  }
  return false;
}

async function readCacheApi(url) {
  try {
    if (typeof globalThis.caches === "undefined") return null;
    const cache = await globalThis.caches.open(MODEL_CACHE_NAME);
    const resp = await cache.match(url);
    if (!resp || !resp.ok) return null;
    const buf = await resp.arrayBuffer();
    return buf.byteLength > 1024 ? new Uint8Array(buf) : null;
  } catch {
    return null;
  }
}

async function writeCacheApi(url, bytes) {
  try {
    if (typeof globalThis.caches === "undefined") return false;
    const cache = await globalThis.caches.open(MODEL_CACHE_NAME);
    const resp = new Response(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), {
      headers: { "Content-Type": "application/octet-stream" },
    });
    await cache.put(url, resp);
    return true;
  } catch {
    return false;
  }
}

async function fetchModelWithProgress(url, onProgress) {
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`MIAIモデルの取得に失敗しました (HTTP ${resp.status})`);
  }
  const lenHeader = resp.headers.get("content-length");
  const total = lenHeader ? Number.parseInt(lenHeader, 10) : 51487700;
  if (!resp.body) {
    const buf = new Uint8Array(await resp.arrayBuffer());
    onProgress?.(buf.byteLength, buf.byteLength);
    return buf;
  }
  const reader = resp.body.getReader();
  const chunks = [];
  let loaded = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value) {
      chunks.push(value);
      loaded += value.byteLength;
      onProgress?.(loaded, Number.isFinite(total) ? total : null);
    }
  }
  const out = new Uint8Array(loaded);
  let offset = 0;
  for (const chunk of chunks) {
    out.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return out;
}

export async function loadMiaiModelBytes({ modelUrl, expectedSha256 = MIAI_4P_EXPECTED_SHA256, onProgress }) {
  const exp = expectedSha256 ? expectedSha256.toLowerCase() : null;

  // 1. OPFS キャッシュ確認
  const opfsBytes = await readOpfsCache();
  if (opfsBytes) {
    const digest = exp ? await sha256Hex(opfsBytes) : null;
    if (!exp || !digest || digest === exp) {
      onProgress?.(opfsBytes.byteLength, opfsBytes.byteLength, true);
      return opfsBytes;
    }
  }

  // 2. Cache API フォールバック確認
  const cacheBytes = await readCacheApi(modelUrl);
  if (cacheBytes) {
    const digest = exp ? await sha256Hex(cacheBytes) : null;
    if (!exp || !digest || digest === exp) {
      onProgress?.(cacheBytes.byteLength, cacheBytes.byteLength, true);
      return cacheBytes;
    }
  }

  // 3. 初回ダウンロード
  const downloaded = await fetchModelWithProgress(modelUrl, (loaded, total) => {
    onProgress?.(loaded, total, false);
  });
  if (exp) {
    const digest = await sha256Hex(downloaded);
    if (digest && digest !== exp) {
      throw new Error(`MIAIモデル検証エラー (SHA-256不一致: ${digest.slice(0, 12)})`);
    }
  }

  // 4. OPFS優先で永続保存、失敗時は Cache API へ保存
  const savedOpfs = await writeOpfsCache(downloaded);
  if (!savedOpfs) {
    await writeCacheApi(modelUrl, downloaded);
  }
  return downloaded;
}

function concatTypedArrays(Ctor, arrays) {
  let total = 0;
  for (const a of arrays) total += a.length;
  const out = new Ctor(total);
  let offset = 0;
  for (const a of arrays) {
    out.set(a, offset);
    offset += a.length;
  }
  return out;
}

export class MiaiBrowserEngine {
  constructor() {
    this.wasm = null;
    this.wasmModelPtr = 0;
    this.wasmWorkspacePtr = 0;
    this.webgpu = null;
    this.manifest = null;
    this.backendKind = null; // "webgpu" | "wasm"
    this.available = false;
    this.error = null;
    this.seats = new Map();
    this.fromCache = false;
    this.resetGeneration = 0;
  }

  getStatus() {
    if (!this.available) {
      return {
        available: false,
        engine: "Browser AI (Fallback)",
        backend: "fallback",
        models_loaded: [],
        bots: [],
        error: this.error,
      };
    }
    const label =
      this.backendKind === "webgpu"
        ? "MIAI (Mikiri WebGPU)"
        : "MIAI (Mikiri WASM SIMD128)";
    return {
      available: true,
      engine: label,
      backend: this.backendKind,
      models_loaded: ["4p"],
      bots: ["A", "B", "C", "H"],
      error: null,
      from_cache: this.fromCache,
    };
  }

  wasmLastError() {
    if (!this.wasm) return "mikiri: WASM未初期化";
    const ptr = this.wasm._mikiri_last_error();
    return ptr ? this.wasm.UTF8ToString(ptr) : "mikiri: WASM呼び出しエラー";
  }

  withCString(str, fn) {
    const wasm = this.wasm;
    const len = wasm.lengthBytesUTF8(str) + 1;
    const ptr = wasm._malloc(len);
    if (!ptr) throw new Error("mikiri: WASM malloc failed");
    try {
      wasm.stringToUTF8(str, ptr, len);
      return fn(ptr);
    } finally {
      wasm._free(ptr);
    }
  }

  async init({ modelUrl, wasmUrl, wgslUrl, expectedSha256 = MIAI_4P_EXPECTED_SHA256, preferWebGpu = true, onProgress }) {
    this.dispose();
    try {
      const rawBytes = await loadMiaiModelBytes({
        modelUrl,
        expectedSha256,
        onProgress: (loaded, total, cached) => {
          this.fromCache = Boolean(cached);
          onProgress?.("download", loaded, total, cached);
        },
      });

      onProgress?.("init_wasm", 0, 1, this.fromCache);
      const pkg = parseMikiriPackage(rawBytes);
      this.manifest = pkg.manifest;

      // 1. WASM SIMD128 モジュールをロード（MJAI射影＆CPUフォールバック兼用）
      const modFactory = (await import(wasmUrl)).default;
      const wasm = await modFactory();
      const bufPtr = wasm._malloc(rawBytes.byteLength);
      if (!bufPtr) throw new Error("mikiri: WASMモデル領域の確保に失敗しました");
      let modelPtr = 0;
      try {
        wasm.HEAPU8.set(rawBytes, bufPtr);
        modelPtr = wasm._mikiri_model_load_bytes(bufPtr, rawBytes.byteLength);
        if (!modelPtr) {
          const ePtr = wasm._mikiri_last_error();
          throw new Error(ePtr ? wasm.UTF8ToString(ePtr) : "mikiri: WASMモデルロード失敗");
        }
      } finally {
        wasm._free(bufPtr);
      }
      this.wasm = wasm;
      this.wasmModelPtr = modelPtr;
      this.wasmWorkspacePtr = wasm._mikiri_workspace_create();
      if (!this.wasmWorkspacePtr) {
        throw new Error("mikiri: WASM workspace 作成失敗");
      }
      this.backendKind = "wasm";

      // 2. WebGPU 初期化＆実機セルフテスト（Galaxy S24 FE Xclipse 940 含む安全確認）
      if (preferWebGpu) {
        onProgress?.("init_webgpu", 0, 1, this.fromCache);
        try {
          const supported = await WebGpuMikiriBackend.isSupported();
          if (supported) {
            const wgslResp = await fetch(wgslUrl);
            if (!wgslResp.ok) throw new Error(`WGSL取得失敗 (HTTP ${wgslResp.status})`);
            const wgslSource = await wgslResp.text();
            const gpu = await WebGpuMikiriBackend.create(pkg, wgslSource);

            // Androidバックグラウンド遷移等によるGPUデバイスロスト監視
            if (gpu.device && gpu.device.lost && typeof gpu.device.lost.then === "function") {
              gpu.device.lost.then(() => {
                console.warn("[MIAI] WebGPU device lost; switching seamlessly to WASM SIMD128.");
                this._fallbackToWasm();
              });
            }

            // 1フレーム実推論セルフテスト（NaN/Infinity・ドライバ不具合検知）
            const ok = await this._selfTestWebGpu(gpu);
            if (ok) {
              this.webgpu = gpu;
              this.backendKind = "webgpu";
            } else {
              console.warn("[MIAI] WebGPU self-test failed; using WASM SIMD128.");
              gpu.destroy();
            }
          }
        } catch (gpuErr) {
          console.warn("[MIAI] WebGPU unavailable, falling back to WASM SIMD128:", gpuErr);
          this._fallbackToWasm();
        }
      }

      this.available = true;
      this.error = null;
      return this.getStatus();
    } catch (err) {
      this.error = err instanceof Error ? err.message : String(err);
      this.dispose();
      this.error = err instanceof Error ? err.message : String(err);
      throw err;
    }
  }

  async _selfTestWebGpu(gpu) {
    const sessPtr = this.withCString("C", (botPtr) =>
      this.wasm._mikiri_session_create_v2(this.wasmModelPtr, 0, 0, botPtr, 16),
    );
    if (!sessPtr) return false;
    const ring = gpu.createRing();
    try {
      const sampleEvents = [
        { type: "start_game" },
        {
          type: "start_kyoku",
          bakaze: "E",
          dora_marker: "1m",
          kyoku: 1,
          honba: 0,
          kyotaku: 0,
          oya: 0,
          scores: [25000, 25000, 25000, 25000],
          tehais: [
            ["1m", "2m", "3m", "4p", "5p", "6p", "1s", "2s", "3s", "5p", "5pr", "5s", "7s"],
            ["?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "?"],
            ["?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "?"],
            ["?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "?"],
          ],
        },
        { type: "tsumo", actor: 0, pai: "8s" },
      ];
      const projected = this._projectEventsWasm(sessPtr, sampleEvents, 1);
      if (projected.frames.length !== 1) return false;
      const { cells, mask } = projected.frames[0];
      const out = await gpu.advance(ring, cells, mask, 1, true);
      if (!out || !out.logits || !out.probabilities) return false;
      let probSum = 0;
      for (let i = 0; i < out.probabilities.length; i++) {
        const p = out.probabilities[i];
        if (!Number.isFinite(p)) return false;
        probSum += p;
      }
      if (probSum < 0.9 || probSum > 1.1) return false;
      if (out.outcomeValueProbs) {
        for (let i = 0; i < out.outcomeValueProbs.length; i++) {
          if (!Number.isFinite(out.outcomeValueProbs[i])) return false;
        }
      }
      if (out.outcomeTileDanger) {
        for (let i = 0; i < out.outcomeTileDanger.length; i++) {
          if (!Number.isFinite(out.outcomeTileDanger[i])) return false;
        }
      }
      return true;
    } catch {
      return false;
    } finally {
      try {
        ring.destroy();
      } catch {
        // ignore
      }
      this.wasm._mikiri_session_destroy(sessPtr);
    }
  }

  _fallbackToWasm() {
    this.resetRound();
    this.resetGeneration += 1;
    if (this.webgpu) {
      try {
        this.webgpu.destroy();
      } catch {
        // ignore
      }
      this.webgpu = null;
    }
    if (this.wasm && this.wasmModelPtr) {
      this.backendKind = "wasm";
    }
  }

  _projectEventsWasm(sessPtr, events, tailFrames) {
    const wasm = this.wasm;
    const a = this.manifest.actor;
    const cellElems = a.keys * a.slots;
    const cellsPtr = wasm._malloc(cellElems * 2);
    const maskPtr = wasm._malloc(a.actions);
    const emitPtr = wasm._malloc(4);
    const resetPtr = wasm._malloc(4);
    const frames = [];
    let sawReset = false;

    const keepFrom =
      tailFrames > 0 ? Math.max(0, events.length - Math.max(2, tailFrames * 2 + 2)) : 0;

    try {
      for (let idx = 0; idx < events.length; idx++) {
        const evStr = JSON.stringify(events[idx]);
        const projectNow = tailFrames <= 0 || idx >= keepFrom;
        const rc = this.withCString(evStr, (evPtr) =>
          wasm._mikiri_session_apply_and_project(
            sessPtr,
            evPtr,
            projectNow ? cellsPtr : 0,
            projectNow ? maskPtr : 0,
            emitPtr,
            resetPtr,
          ),
        );
        if (rc !== 0) throw new Error(this.wasmLastError());
        if (wasm.HEAP32[resetPtr >> 2] !== 0) {
          frames.length = 0;
          sawReset = true;
        }
        if (projectNow && wasm.HEAP32[emitPtr >> 2] !== 0) {
          const cells = wasm.HEAP16.slice(cellsPtr >> 1, (cellsPtr >> 1) + cellElems);
          const mask = wasm.HEAPU8.slice(maskPtr, maskPtr + a.actions);
          frames.push({ cells, mask });
        }
      }
    } finally {
      wasm._free(cellsPtr);
      wasm._free(maskPtr);
      wasm._free(emitPtr);
      wasm._free(resetPtr);
    }

    const sliced = tailFrames > 0 && frames.length > tailFrames ? frames.slice(-tailFrames) : frames;
    return { frames: sliced, sawReset };
  }

  _advanceWasmRing(ringPtr, framesArr, withOutcome) {
    const wasm = this.wasm;
    const a = this.manifest.actor;
    const o = this.manifest.outcome;
    const nFrames = framesArr.length;
    const cellsAll = concatTypedArrays(Int16Array, framesArr.map((f) => f.cells));
    const masksAll = concatTypedArrays(Uint8Array, framesArr.map((f) => f.mask));

    const cellsPtr = wasm._malloc(cellsAll.byteLength);
    const masksPtr = wasm._malloc(masksAll.byteLength);
    const logitsPtr = wasm._malloc(nFrames * a.actions * 4);
    const probsPtr = wasm._malloc(nFrames * a.actions * 4);
    let oaPtr = 0;
    let tdPtr = 0;
    let valPtr = 0;
    let tmpPtr = 0;
    const oaElems = o ? nFrames * a.actions * o.ending_classes : 0;
    const tdElems = o
      ? nFrames * this.manifest.riichi.physical_tiles * o.opponents * o.tile_danger_classes
      : 0;
    const valElems = o ? nFrames * o.value_bins : 0;

    if (withOutcome && o) {
      oaPtr = wasm._malloc(oaElems * 4);
      tdPtr = wasm._malloc(tdElems * 4);
      valPtr = wasm._malloc(valElems * 4);
      tmpPtr = wasm._malloc(nFrames * 4);
    }

    try {
      wasm.HEAP16.set(cellsAll, cellsPtr >> 1);
      wasm.HEAPU8.set(masksAll, masksPtr);
      const rc = wasm._mikiri_advance_v2(
        this.wasmModelPtr,
        ringPtr,
        this.wasmWorkspacePtr,
        cellsPtr,
        masksPtr,
        nFrames,
        withOutcome && o ? 1 : 0,
        logitsPtr,
        probsPtr,
        oaPtr,
        tdPtr,
        valPtr,
        tmpPtr,
      );
      if (rc !== 0) throw new Error(this.wasmLastError());

      const last = nFrames - 1;
      const logits = wasm.HEAPF32.slice(
        (logitsPtr >> 2) + last * a.actions,
        (logitsPtr >> 2) + (last + 1) * a.actions,
      );
      const probabilities = wasm.HEAPF32.slice(
        (probsPtr >> 2) + last * a.actions,
        (probsPtr >> 2) + (last + 1) * a.actions,
      );

      let outcomeActionProbs;
      let outcomeTileDanger;
      let outcomeValueProbs;
      let outcomeTemperature;
      if (withOutcome && o) {
        const oaStride = a.actions * o.ending_classes;
        const tdStride = this.manifest.riichi.physical_tiles * o.opponents * o.tile_danger_classes;
        outcomeActionProbs = wasm.HEAPF32.slice((oaPtr >> 2) + last * oaStride, (oaPtr >> 2) + (last + 1) * oaStride);
        outcomeTileDanger = wasm.HEAPF32.slice((tdPtr >> 2) + last * tdStride, (tdPtr >> 2) + (last + 1) * tdStride);
        outcomeValueProbs = wasm.HEAPF32.slice((valPtr >> 2) + last * o.value_bins, (valPtr >> 2) + (last + 1) * o.value_bins);
        outcomeTemperature = wasm.HEAPF32.slice((tmpPtr >> 2) + last, (tmpPtr >> 2) + last + 1);
      }
      return { logits, probabilities, outcomeActionProbs, outcomeTileDanger, outcomeValueProbs, outcomeTemperature };
    } finally {
      wasm._free(cellsPtr);
      wasm._free(masksPtr);
      wasm._free(logitsPtr);
      wasm._free(probsPtr);
      if (oaPtr) wasm._free(oaPtr);
      if (tdPtr) wasm._free(tdPtr);
      if (valPtr) wasm._free(valPtr);
      if (tmpPtr) wasm._free(tmpPtr);
    }
  }

  _formatResultWasm(sessPtr, out, lastMask, framesConsumed, isLiveWrite) {
    const wasm = this.wasm;
    const logitsPtr = wasm._malloc(out.logits.byteLength);
    const probsPtr = wasm._malloc(out.probabilities.byteLength);
    const maskPtr = wasm._malloc(lastMask.byteLength);
    const oaPtr = out.outcomeActionProbs ? wasm._malloc(out.outcomeActionProbs.byteLength) : 0;
    const tdPtr = out.outcomeTileDanger ? wasm._malloc(out.outcomeTileDanger.byteLength) : 0;
    const valPtr = out.outcomeValueProbs ? wasm._malloc(out.outcomeValueProbs.byteLength) : 0;
    const tmpPtr = out.outcomeTemperature ? wasm._malloc(out.outcomeTemperature.byteLength) : 0;
    try {
      wasm.HEAPF32.set(out.logits, logitsPtr >> 2);
      wasm.HEAPF32.set(out.probabilities, probsPtr >> 2);
      wasm.HEAPU8.set(lastMask, maskPtr);
      if (oaPtr) wasm.HEAPF32.set(out.outcomeActionProbs, oaPtr >> 2);
      if (tdPtr) wasm.HEAPF32.set(out.outcomeTileDanger, tdPtr >> 2);
      if (valPtr) wasm.HEAPF32.set(out.outcomeValueProbs, valPtr >> 2);
      if (tmpPtr) wasm.HEAPF32.set(out.outcomeTemperature, tmpPtr >> 2);

      const outPtr = wasm._mikiri_session_format_external_result_json(
        sessPtr,
        logitsPtr,
        probsPtr,
        maskPtr,
        framesConsumed,
        isLiveWrite ? 1 : 0,
        0,
        oaPtr,
        tdPtr,
        valPtr,
        tmpPtr,
      );
      if (!outPtr) throw new Error(this.wasmLastError());
      return wasm.UTF8ToString(outPtr);
    } finally {
      wasm._free(logitsPtr);
      wasm._free(probsPtr);
      wasm._free(maskPtr);
      if (oaPtr) wasm._free(oaPtr);
      if (tdPtr) wasm._free(tdPtr);
      if (valPtr) wasm._free(valPtr);
      if (tmpPtr) wasm._free(tmpPtr);
    }
  }

  /**
   * 同期 WASM SIMD128 による単発スナップショット推論（Pyodide Python から直接同期呼び出し可能）
   */
  evalTailEventsSync(viewerSeat, botId, eastOnly, eventsJson, tailFrames, withOutcome) {
    if (!this.available || !this.wasm || !this.wasmModelPtr) return "";
    const events = JSON.parse(eventsJson);
    const sessPtr = this.withCString(botId, (bPtr) =>
      this.wasm._mikiri_session_create_v2(this.wasmModelPtr, viewerSeat, eastOnly ? 1 : 0, bPtr, 128),
    );
    if (!sessPtr) throw new Error(this.wasmLastError());
    const ringPtr = this.wasm._mikiri_ring_create(this.wasmModelPtr);
    if (!ringPtr) {
      this.wasm._mikiri_session_destroy(sessPtr);
      throw new Error(this.wasmLastError());
    }
    try {
      const { frames } = this._projectEventsWasm(sessPtr, events, tailFrames);
      if (!frames.length) return "";
      if (frames.length > 1) {
        this._advanceWasmRing(ringPtr, frames.slice(0, -1), false);
      }
      const lastFrame = frames[frames.length - 1];
      const out = this._advanceWasmRing(ringPtr, [lastFrame], Boolean(withOutcome));
      return this._formatResultWasm(sessPtr, out, lastFrame.mask, frames.length, false);
    } finally {
      this.wasm._mikiri_ring_destroy(ringPtr);
      this.wasm._mikiri_session_destroy(sessPtr);
    }
  }

  /**
   * 非同期 WebGPU（または WASM）による単発スナップショット推論
   */
  async evalTailEventsAsync(viewerSeat, botId, eastOnly, eventsJson, tailFrames, withOutcome) {
    if (!this.available || !this.wasm || !this.wasmModelPtr) return "";
    if (this.backendKind !== "webgpu" || !this.webgpu) {
      return this.evalTailEventsSync(viewerSeat, botId, eastOnly, eventsJson, tailFrames, withOutcome);
    }
    const events = JSON.parse(eventsJson);
    const sessPtr = this.withCString(botId, (bPtr) =>
      this.wasm._mikiri_session_create_v2(this.wasmModelPtr, viewerSeat, eastOnly ? 1 : 0, bPtr, 128),
    );
    if (!sessPtr) throw new Error(this.wasmLastError());
    const gpuRing = this.webgpu.createRing();
    try {
      const { frames } = this._projectEventsWasm(sessPtr, events, tailFrames);
      if (!frames.length) return "";
      if (frames.length > 1) {
        const pre = frames.slice(0, -1);
        const cPre = concatTypedArrays(Int16Array, pre.map((f) => f.cells));
        const mPre = concatTypedArrays(Uint8Array, pre.map((f) => f.mask));
        await this.webgpu.advance(gpuRing, cPre, mPre, pre.length, false);
      }
      const lastFrame = frames[frames.length - 1];
      const out = await this.webgpu.advance(gpuRing, lastFrame.cells, lastFrame.mask, 1, Boolean(withOutcome));
      return this._formatResultWasm(sessPtr, out, lastFrame.mask, frames.length, false);
    } catch (gpuErr) {
      console.warn("[MIAI] WebGPU tail inference failed, falling back to WASM:", gpuErr);
      this._fallbackToWasm();
      return this.evalTailEventsSync(viewerSeat, botId, eastOnly, eventsJson, tailFrames, withOutcome);
    } finally {
      try {
        gpuRing.destroy();
      } catch {
        // ignore
      }
      this.wasm._mikiri_session_destroy(sessPtr);
    }
  }

  _getOrCreateSeatSlot(seatKey, viewerSeat, botId, eastOnly, needFullRebuild) {
    let slot = this.seats.get(seatKey);
    const sameCfg =
      slot && slot.viewerSeat === viewerSeat && slot.botId === botId && slot.eastOnly === eastOnly;
    if (!sameCfg || needFullRebuild) {
      if (slot) {
        if (slot.gpuRing) {
          try {
            slot.gpuRing.destroy();
          } catch {
            // ignore
          }
        }
        if (slot.wasmSessionPtr && this.wasm) {
          this.wasm._mikiri_session_destroy(slot.wasmSessionPtr);
        }
      }
      const sessPtr = this.withCString(botId, (bPtr) =>
        this.wasm._mikiri_session_create_v2(this.wasmModelPtr, viewerSeat, eastOnly ? 1 : 0, bPtr, 128),
      );
      if (!sessPtr) throw new Error(this.wasmLastError());
      slot = {
        viewerSeat,
        botId,
        eastOnly,
        wasmSessionPtr: sessPtr,
        gpuRing: this.backendKind === "webgpu" && this.webgpu ? this.webgpu.createRing() : null,
      };
      this.seats.set(seatKey, slot);
    }
    return slot;
  }

  /**
   * 対局用ステートフル座席推論（同期 WASM SIMD128）
   */
  evalSeatDeltaSync(seatKey, viewerSeat, botId, eastOnly, deltaEventsJson, isFullRebuild, withOutcome) {
    if (!this.available || !this.wasm || !this.wasmModelPtr) return "";
    const delta = JSON.parse(deltaEventsJson);
    if (!Array.isArray(delta) || delta.length === 0) return "";
    const slot = this._getOrCreateSeatSlot(seatKey, viewerSeat, botId, eastOnly, Boolean(isFullRebuild));
    if (withOutcome && delta.length > 1) {
      const preStr = JSON.stringify(delta.slice(0, -1));
      this.withCString(preStr, (ptr) => {
        const outPtr = this.wasm._mikiri_session_feed_json(slot.wasmSessionPtr, ptr, 0);
        if (!outPtr) throw new Error(this.wasmLastError());
      });
      const lastStr = JSON.stringify(delta[delta.length - 1]);
      return this.withCString(lastStr, (ptr) => {
        const outPtr = this.wasm._mikiri_session_feed_json(slot.wasmSessionPtr, ptr, 1);
        if (!outPtr) throw new Error(this.wasmLastError());
        return this.wasm.UTF8ToString(outPtr);
      });
    }
    return this.withCString(deltaEventsJson, (ptr) => {
      const outPtr = this.wasm._mikiri_session_feed_json(slot.wasmSessionPtr, ptr, withOutcome ? 1 : 0);
      if (!outPtr) throw new Error(this.wasmLastError());
      return this.wasm.UTF8ToString(outPtr);
    });
  }

  /**
   * 対局用ステートフル座席推論（非同期 WebGPU 優先・WASM自動フォールバック）
   */
  async evalSeatDeltaAsync(seatKey, viewerSeat, botId, eastOnly, deltaEventsJson, isFullRebuild, withOutcome) {
    if (!this.available || !this.wasm || !this.wasmModelPtr) return "";
    if (this.backendKind !== "webgpu" || !this.webgpu) {
      return this.evalSeatDeltaSync(seatKey, viewerSeat, botId, eastOnly, deltaEventsJson, isFullRebuild, withOutcome);
    }
    const delta = JSON.parse(deltaEventsJson);
    if (!Array.isArray(delta) || delta.length === 0) return "";
    const slot = this._getOrCreateSeatSlot(seatKey, viewerSeat, botId, eastOnly, Boolean(isFullRebuild));
    if (!slot.gpuRing) {
      slot.gpuRing = this.webgpu.createRing();
    }
    try {
      const { frames, sawReset } = this._projectEventsWasm(slot.wasmSessionPtr, delta, 0);
      if (sawReset) {
        slot.gpuRing.reset();
      }
      if (!frames.length) {
        return JSON.stringify({ acted: false, frames_consumed: 0, chosen_action: -1, reply: null, top_k: [] });
      }
      if (frames.length > 1) {
        const pre = frames.slice(0, -1);
        const cPre = concatTypedArrays(Int16Array, pre.map((f) => f.cells));
        const mPre = concatTypedArrays(Uint8Array, pre.map((f) => f.mask));
        await this.webgpu.advance(slot.gpuRing, cPre, mPre, pre.length, false);
      }
      const lastFrame = frames[frames.length - 1];
      const out = await this.webgpu.advance(slot.gpuRing, lastFrame.cells, lastFrame.mask, 1, Boolean(withOutcome));
      return this._formatResultWasm(slot.wasmSessionPtr, out, lastFrame.mask, frames.length, true);
    } catch (gpuErr) {
      console.warn("[MIAI] WebGPU seat inference failed, switching to WASM:", gpuErr);
      this._fallbackToWasm();
      return "";
    }
  }

  resetRound() {
    for (const slot of this.seats.values()) {
      if (slot.gpuRing) {
        try {
          slot.gpuRing.destroy();
        } catch {
          // ignore
        }
      }
      if (slot.wasmSessionPtr && this.wasm) {
        this.wasm._mikiri_session_destroy(slot.wasmSessionPtr);
      }
    }
    this.seats.clear();
  }

  dispose() {
    this.resetRound();
    if (this.webgpu) {
      try {
        this.webgpu.destroy();
      } catch {
        // ignore
      }
      this.webgpu = null;
    }
    if (this.wasm) {
      if (this.wasmWorkspacePtr) this.wasm._mikiri_workspace_destroy(this.wasmWorkspacePtr);
      if (this.wasmModelPtr) this.wasm._mikiri_model_destroy(this.wasmModelPtr);
    }
    this.wasmWorkspacePtr = 0;
    this.wasmModelPtr = 0;
    this.wasm = null;
    this.manifest = null;
    this.backendKind = null;
    this.available = false;
  }
}
