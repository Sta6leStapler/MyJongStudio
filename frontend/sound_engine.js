/* ==================== 雀神スタジオ Web Audio 麻雀＆UI効果音エンジン ==================== */
/* 外部音声ファイル不要（遅延ゼロ・オフライン/GitHub Pages/iPhone/Android完全対応） */

(function () {
  const STORAGE_KEY = "janshin_sound_enabled";

  let ctx = null;
  let masterGain = null;
  let noiseBuffer = null;
  let enabled = localStorage.getItem(STORAGE_KEY) !== "false";

  function ensureContext() {
    if (!ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      ctx = new AudioCtx();

      const comp = ctx.createDynamicsCompressor();
      comp.threshold.value = -14;
      comp.knee.value = 18;
      comp.ratio.value = 6;
      comp.attack.value = 0.003;
      comp.release.value = 0.12;

      masterGain = ctx.createGain();
      masterGain.gain.value = enabled ? 0.65 : 0.0;

      comp.connect(masterGain);
      masterGain.connect(ctx.destination);
      ctx._janshinBus = comp;

      // 短いホワイトノイズバッファ（麻雀牌の「パチッ」という打撃音生成用）
      const sampleRate = ctx.sampleRate;
      const len = Math.floor(sampleRate * 0.25);
      noiseBuffer = ctx.createBuffer(1, len, sampleRate);
      const data = noiseBuffer.getChannelData(0);
      for (let i = 0; i < len; i++) {
        data[i] = Math.random() * 2 - 1;
      }
    }
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => {});
    }
    return ctx;
  }

  // iOS Safari / Android Chrome の自動再生制限を最初のユーザー操作で確実に解除
  function unlockAudio() {
    if (!enabled) return;
    ensureContext();
  }
  window.addEventListener("pointerdown", unlockAudio, { passive: true });
  window.addEventListener("touchstart", unlockAudio, { passive: true });
  window.addEventListener("keydown", unlockAudio, { passive: true });

  function playTone(c, { freq, endFreq = null, type = "sine", start = 0, dur = 0.12, gain = 0.2, attack = 0.004 }) {
    const t0 = c.currentTime + start;
    const osc = c.createOscillator();
    const g = c.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, t0);
    if (endFreq !== null) {
      osc.frequency.exponentialRampToValueAtTime(Math.max(20, endFreq), t0 + dur);
    }

    g.gain.setValueAtTime(0.0001, t0);
    g.gain.linearRampToValueAtTime(gain, t0 + attack);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);

    osc.connect(g);
    g.connect(c._janshinBus);
    osc.start(t0);
    osc.stop(t0 + dur + 0.015);
  }

  function playNoiseBurst(c, { filterFreq = 2200, q = 1.6, filterType = "bandpass", start = 0, dur = 0.035, gain = 0.35 }) {
    if (!noiseBuffer) return;
    const t0 = c.currentTime + start;
    const src = c.createBufferSource();
    src.buffer = noiseBuffer;

    const filter = c.createBiquadFilter();
    filter.type = filterType;
    filter.frequency.setValueAtTime(filterFreq, t0);
    filter.Q.setValueAtTime(q, t0);

    const g = c.createGain();
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.linearRampToValueAtTime(gain, t0 + 0.002);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);

    src.connect(filter);
    filter.connect(g);
    g.connect(c._janshinBus);
    src.start(t0);
    src.stop(t0 + dur + 0.015);
  }

  function synthTileSnap(c, { start = 0, strength = 1.0, bright = 1.0 } = {}) {
    // 1. 牌同士・樹脂の硬質なクリック音（「パチッ」）
    playNoiseBurst(c, {
      filterFreq: 2300 * bright,
      q: 1.9,
      start,
      dur: 0.028,
      gain: 0.44 * strength,
    });
    // 2. 高域の澄んだアクリル反響
    playTone(c, {
      freq: 1280 * bright,
      endFreq: 420 * bright,
      type: "triangle",
      start,
      dur: 0.024,
      gain: 0.24 * strength,
      attack: 0.001,
    });
    // 3. 麻雀マットに置く低い響き
    playTone(c, {
      freq: 185,
      endFreq: 78,
      type: "sine",
      start: start + 0.003,
      dur: 0.055,
      gain: 0.28 * strength,
      attack: 0.002,
    });
  }

  const SOUNDS = {
    // UIボタン・タブ切替の軽快なクリック音
    uiClick(c) {
      playTone(c, { freq: 720, endFreq: 520, type: "sine", dur: 0.032, gain: 0.11, attack: 0.002 });
    },

    // スマホ2タップ仮選択・牌選択時の軽い「カチッ」
    tileTap(c) {
      playNoiseBurst(c, { filterFreq: 3100, q: 2.4, dur: 0.018, gain: 0.24 });
      playTone(c, { freq: 1550, endFreq: 860, type: "triangle", dur: 0.02, gain: 0.14, attack: 0.001 });
    },

    // 手出し打牌（「パチッ！」）
    tileDiscard(c) {
      synthTileSnap(c, { strength: 1.0, bright: 1.0 });
    },

    // ツモ切り（少し軽め・柔らかめ）
    tsumogiri(c) {
      synthTileSnap(c, { strength: 0.72, bright: 1.15 });
    },

    // 開局・配牌シャッフル音
    roundStart(c) {
      synthTileSnap(c, { start: 0.0, strength: 0.55, bright: 1.15 });
      synthTileSnap(c, { start: 0.055, strength: 0.65, bright: 1.05 });
      synthTileSnap(c, { start: 0.11, strength: 0.75, bright: 0.98 });
      synthTileSnap(c, { start: 0.165, strength: 0.85, bright: 0.94 });
    },

    // リーチ宣言（強い打牌＋点棒のシャリーン＋鋭い和音）
    riichi(c) {
      synthTileSnap(c, { start: 0, strength: 1.15, bright: 0.95 });
      // 点棒の澄んだ金属・硬質音
      playTone(c, { freq: 2637, type: "sine", start: 0.04, dur: 0.28, gain: 0.16, attack: 0.004 });
      playTone(c, { freq: 3951, type: "sine", start: 0.055, dur: 0.24, gain: 0.11, attack: 0.004 });
      // ドラマチックな上昇コード (E5 -> B5 -> E6)
      playTone(c, { freq: 659.25, type: "triangle", start: 0.03, dur: 0.32, gain: 0.22 });
      playTone(c, { freq: 987.77, type: "triangle", start: 0.09, dur: 0.34, gain: 0.22 });
      playTone(c, { freq: 1318.5, type: "sine", start: 0.15, dur: 0.42, gain: 0.24 });
    },

    // ポン・チー・カン鳴き宣言
    call(c) {
      synthTileSnap(c, { start: 0.0, strength: 0.95, bright: 1.1 });
      synthTileSnap(c, { start: 0.06, strength: 1.05, bright: 0.95 });
      playTone(c, { freq: 523.25, type: "triangle", start: 0.02, dur: 0.14, gain: 0.2 });
      playTone(c, { freq: 783.99, type: "triangle", start: 0.08, dur: 0.22, gain: 0.22 });
    },

    // ポン・チー・カン・ロン選択チャンス通知
    callPrompt(c) {
      playTone(c, { freq: 880, type: "sine", start: 0, dur: 0.11, gain: 0.16 });
      playTone(c, { freq: 1174.66, type: "sine", start: 0.075, dur: 0.18, gain: 0.18 });
    },

    // 和了（ツモ・ロン）ファンファーレ
    win(c) {
      const notes = [523.25, 659.25, 783.99, 1046.5, 1318.5];
      notes.forEach((f, idx) => {
        playTone(c, {
          freq: f,
          type: idx < 3 ? "triangle" : "sine",
          start: idx * 0.065,
          dur: idx === notes.length - 1 ? 0.55 : 0.24,
          gain: 0.2,
          attack: 0.005,
        });
      });
    },

    // 放銃・失点
    dealIn(c) {
      playTone(c, { freq: 311.13, endFreq: 293.66, type: "sawtooth", start: 0, dur: 0.2, gain: 0.14 });
      playTone(c, { freq: 233.08, endFreq: 196.0, type: "triangle", start: 0.13, dur: 0.36, gain: 0.22 });
      playTone(c, { freq: 130.81, type: "sine", start: 0.13, dur: 0.42, gain: 0.24 });
    },

    // 流局
    draw(c) {
      playTone(c, { freq: 587.33, type: "sine", start: 0, dur: 0.22, gain: 0.16 });
      playTone(c, { freq: 440.0, type: "sine", start: 0.16, dur: 0.36, gain: 0.18 });
    },

    // 何切る・牌効率・診断・待ち読み 正解／最善手
    correct(c) {
      playTone(c, { freq: 880, type: "sine", start: 0, dur: 0.13, gain: 0.18 });
      playTone(c, { freq: 1318.51, type: "sine", start: 0.08, dur: 0.28, gain: 0.2 });
    },

    // 不正解・次善手／悪手
    wrong(c) {
      playTone(c, { freq: 329.63, type: "triangle", start: 0, dur: 0.14, gain: 0.18 });
      playTone(c, { freq: 261.63, type: "triangle", start: 0.11, dur: 0.24, gain: 0.18 });
    },
  };

  function syncToggleUI() {
    document.querySelectorAll(".sound-toggle-btn").forEach((btn) => {
      btn.textContent = enabled ? "🔊" : "🔇";
      btn.classList.toggle("muted", !enabled);
      btn.title = enabled ? "効果音 ON（タップでミュート）" : "効果音 OFF（タップでON）";
      btn.setAttribute("aria-pressed", enabled ? "true" : "false");
    });
  }

  window.SoundEngine = {
    isEnabled() {
      return enabled;
    },
    setEnabled(val) {
      enabled = Boolean(val);
      localStorage.setItem(STORAGE_KEY, enabled ? "true" : "false");
      if (masterGain && ctx) {
        masterGain.gain.setValueAtTime(enabled ? 0.65 : 0.0, ctx.currentTime);
      }
      syncToggleUI();
      if (enabled) {
        this.play("uiClick");
      }
    },
    toggle() {
      this.setEnabled(!enabled);
    },
    play(name) {
      if (!enabled) return;
      const fn = SOUNDS[name];
      if (!fn) return;
      const c = ensureContext();
      if (!c) return;
      try {
        fn(c);
      } catch (_) {
        // ignore audio errors
      }
    },
  };

  window.addEventListener("DOMContentLoaded", () => {
    syncToggleUI();
    document.querySelectorAll(".sound-toggle-btn").forEach((btn) => {
      btn.addEventListener("click", () => window.SoundEngine.toggle());
    });
  });
})();
