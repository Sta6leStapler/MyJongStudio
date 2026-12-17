// ==================== 雀神スタジオ (Janshin Studio) Frontend App ====================

const state = {
  activeTab: "diagnostic",
  coachEnabled: true,
  blindMode: false,
  riichiArmed: false,
  matchData: null,
  isAnimating: false,
  isActionPending: false,
  pendingActionMeta: null,
  skipNextOwnDiscardSfx: false,
  animationTimers: [],
  activeStepEvent: null,
  lastSeatToasts: {},
  hoveredCallIds: null,
  nanikiruProblem: null,
  nanikiruAnswered: false,
  efficiencyProblem: null,
  efficiencyAnswered: false,
  dashboard: null,
  // 弱点診断スイート状態
  diagSession: null,
  diagIndex: 0,
  diagAnswers: [],
  diagPendingRiichiTile: null,
  diagBetaoriStep: 0,
  diagBetaoriHand: [],
  diagBetaoriOpponents: [],
  diagBetaoriChoices: [],
  diagStartTime: 0,
  diagTimerInterval: null,
  diagLastReport: null,
  diagFilterMissOnly: false,
  diagInstantFeedback: false,
  // 牌譜検討モーダル状態
  paifuReviewData: null,
  paifuSelectedRound: 0,
  paifuSelectedTurn: 0,
  paifuCurrentMatchId: "current",
  // グローバル評価ルールプロファイル ("last_avoid" = ラス回避 | "top_prize" = トップ取り Mリーグ)
  ruleProfile: localStorage.getItem("janshin_rule_profile") || "last_avoid",
  // 表示UIモード ("auto" = 画面幅で自動判定 | "mobile" = スマホUI固定 | "desktop" = PC UI固定)
  uiMode: localStorage.getItem("janshin_ui_mode") || "auto",
  armedTileEl: null,
  // 雀魂風ワンタップ自動化オプション
  autoWin: localStorage.getItem("janshin_auto_win") === "true",
  noCall: localStorage.getItem("janshin_no_call") === "true",
  autoSort: localStorage.getItem("janshin_auto_sort") !== "false",
  autoActionTimer: null,
  manualHandOrder: [],
  manualHandRoundKey: "",
  lastAutoPlacedDrawKey: "",
  suppressTileClickUntil: 0,
  lastRoundMistakes: [],
  // ドパガキ向け役満配牌モード＆詳細ルール
  yakumanMode: false,
  ruleOptions: {
    hakoshita: localStorage.getItem("janshin_rule_hakoshita") === "true",
    double_yakuman_suuankou_daisuushii: localStorage.getItem("janshin_rule_dy_suuankou") !== "false",
    double_yakuman_furiten_13_chuuren: localStorage.getItem("janshin_rule_dy_furiten") !== "false",
  },
};

function clearAutoActionTimer() {
  if (state.autoActionTimer) {
    clearTimeout(state.autoActionTimer);
    state.autoActionTimer = null;
  }
}

function syncAutoAssistUI() {
  const btnWin = document.getElementById("btn-toggle-auto-win");
  const btnNoCall = document.getElementById("btn-toggle-no-call");
  const btnSort = document.getElementById("btn-toggle-auto-sort");
  if (btnWin) {
    btnWin.classList.toggle("active", state.autoWin);
    btnWin.setAttribute("aria-pressed", state.autoWin ? "true" : "false");
  }
  if (btnNoCall) {
    btnNoCall.classList.toggle("active", state.noCall);
    btnNoCall.setAttribute("aria-pressed", state.noCall ? "true" : "false");
  }
  if (btnSort) {
    btnSort.classList.toggle("active", state.autoSort);
    btnSort.setAttribute("aria-pressed", state.autoSort ? "true" : "false");
  }
}

function scheduleAutoMatchAction(data) {
  clearAutoActionTimer();
  if (!data || state.isAnimating || state.isActionPending) return;

  // 1. 鳴き・ロン待ちフェーズ
  if (data.phase === "wait_user_call" && data.pending_call) {
    const call = data.pending_call;
    if (call.can_ron && state.autoWin) {
      state.autoActionTimer = setTimeout(() => {
        state.autoActionTimer = null;
        sendUserCall("ron");
      }, 260);
      return;
    }
    if (!call.can_ron && state.noCall) {
      state.autoActionTimer = setTimeout(() => {
        state.autoActionTimer = null;
        sendUserCall("skip");
      }, 170);
      return;
    }
    return;
  }

  // 2. 自分の打牌フェーズ
  if (data.phase === "wait_user_discard") {
    const userPlayer = data.players && data.players[0];
    // 自動和了 ON ならツモ和了を即実行
    if (data.can_tsumo && state.autoWin) {
      state.autoActionTimer = setTimeout(() => {
        state.autoActionTimer = null;
        sendUserTsumo();
      }, 260);
      return;
    }
    // リーチ中：ツモ和了または暗槓可能なら止める。それ以外は自動でツモ切り！
    if (userPlayer && userPlayer.is_riichi) {
      if (data.can_tsumo) return;
      if (data.self_kan_options && data.self_kan_options.length > 0) return;
      const drawn = data.last_drawn_tile;
      if (drawn && typeof drawn.id === "number") {
        state.autoActionTimer = setTimeout(() => {
          state.autoActionTimer = null;
          sendUserDiscard(drawn.id);
        }, 340);
      }
    }
  }
}

function playSFX(name) {
  if (window.SoundEngine && typeof window.SoundEngine.play === "function") {
    window.SoundEngine.play(name);
  }
}

function playRoundEndSFX(data) {
  if (!data || data.phase !== "round_end" || !data.round_result) return;
  const rr = data.round_result;
  if (rr.type === "draw") {
    playSFX("draw");
  } else if (rr.winner_seat === 0 || (rr.winner_name && rr.winner_name.includes("あなた"))) {
    playSFX("win");
  } else {
    playSFX("dealIn");
  }
}

function isMobileUIActive() {
  if (state.uiMode === "mobile") return true;
  if (state.uiMode === "desktop") return false;
  const w = window.innerWidth;
  const h = window.innerHeight;
  // 縦長スマホ (<= 860px) だけでなく、横向きスマホ (高さ <= 540px かつ 幅 <= 1050px) も自動でスマホUIにする
  return w <= 860 || (h <= 540 && w <= 1050);
}

function getMobileLayoutProfile() {
  // ズーム中の visualViewport 値に引っ張られないよう、レイアウトビューポート寸法を使用する
  const vw = document.documentElement.clientWidth || window.innerWidth;
  const vh = window.innerHeight;
  const ar = vw / Math.max(1, vh);
  if (ar >= 1.28) return { mode: "landscape", vw, vh, ar };
  if (ar >= 0.82) return { mode: "square", vw, vh, ar };
  return { mode: "portrait", vw, vh, ar };
}

function isMobileLandscapeActive() {
  return isMobileUIActive() && getMobileLayoutProfile().mode === "landscape";
}

function clearArmedTile() {
  if (state.armedTileEl) {
    state.armedTileEl.classList.remove("tile-tap-armed");
    state.armedTileEl = null;
  }
}

function syncUISwitcherUI() {
  document.querySelectorAll(".ui-seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.ui === state.uiMode);
  });
}

let _mobileFitRaf = null;
function scheduleMobileLayoutFit() {
  if (_mobileFitRaf) cancelAnimationFrame(_mobileFitRaf);
  _mobileFitRaf = requestAnimationFrame(() => {
    _mobileFitRaf = null;
    fitMobileMatchBoard();
    fitMobileRiichiTable();
  });
}
window.scheduleMobileLayoutFit = scheduleMobileLayoutFit;

function fitMobileMatchBoard() {
  const scaler = document.getElementById("center-arena-scaler");
  const arena = document.getElementById("center-arena");
  const board = document.getElementById("mahjong-board-root");
  if (!scaler || !arena || !board) return;

  if (!isMobileUIActive()) {
    scaler.style.width = "";
    scaler.style.height = "";
    arena.style.transform = "";
    return;
  }

  const tabMatch = document.getElementById("tab-match");
  if (!tabMatch || !tabMatch.classList.contains("active")) return;

  const { mode, vw, vh } = getMobileLayoutProfile();

  // 通知・鳴きボタン・トースト等の増減で絶対に拡大縮小が起きないよう、
  // 画面解像度・縦横比と手牌コンテナ実幅のみから最適寸法を一意に算出する
  const handRow = document.querySelector("#seat-0 .user-hand-row");
  const measuredHandW = handRow ? Math.floor(handRow.clientWidth) : 0;

  // 14枚（13枚+ツモ牌1枚）＋隙間13箇所＋ツモ間隔が左揃え＆一定サイズのまま右側にはみ出さない幅を厳密算出
  const computeFixedHandMetrics = (fallbackW, maxTileW, ratioH, tsumoGapPx) => {
    const containerW = measuredHandW >= 200 ? measuredHandW : fallbackW;
    const handGap = containerW < 368 ? 1 : 2;
    const totalGaps = 13 * handGap + tsumoGapPx + 2; // +2px安全余白でサブピクセルはみ出しを完全防止
    const tileW = Math.max(15, Math.min(maxTileW, Math.floor((containerW - totalGaps) / 14)));
    const tileH = Math.round(tileW * ratioH);
    document.documentElement.style.setProperty("--m-tile-w", `${tileW}px`);
    document.documentElement.style.setProperty("--m-tile-h", `${tileH}px`);
    document.documentElement.style.setProperty("--m-hand-tile-max", `${tileW}px`);
    document.documentElement.style.setProperty("--m-hand-gap", `${handGap}px`);
    document.documentElement.style.setProperty("--m-tsumo-gap", `${tsumoGapPx}px`);
    document.documentElement.style.setProperty("--m-hand-fixed-h", `${tileH + (mode === "landscape" ? 16 : 20)}px`);
    return { tileW, tileH };
  };

  let NAT_W;
  let NAT_H;
  let availW;
  let availH;

  if (mode === "landscape") {
    NAT_W = 488;
    NAT_H = 290;
    const navW = 50;
    const sideW = Math.round(Math.max(82, Math.min(118, vw * 0.125)));
    document.documentElement.style.setProperty("--m-side-seat-w", `${sideW}px`);
    const { tileH } = computeFixedHandMetrics(Math.max(240, vw - navW - 44), 30, 1.36, 6);
    const estHandH = tileH + 38;
    const fixedChromeH = 28 + 24 + 20 + estHandH + 14;
    availW = Math.max(200, vw - navW - sideW * 2 - 22);
    availH = Math.max(145, vh - fixedChromeH);
  } else if (mode === "square") {
    // 折りたたみ端末・タブレット等の正方形に近い画面比
    NAT_W = 522;
    NAT_H = 522;
    const sideW = Math.round(Math.max(88, Math.min(130, vw * 0.145)));
    document.documentElement.style.setProperty("--m-side-seat-w", `${sideW}px`);
    const { tileH } = computeFixedHandMetrics(Math.max(260, vw - 40), 36, 1.4, 6);
    const estHandH = tileH + 44;
    const fixedChromeH = 34 + 30 + 24 + estHandH + 54 + 16;
    availW = Math.max(220, vw - sideW * 2 - 26);
    availH = Math.max(190, vh - fixedChromeH);
  } else {
    // 縦長スマホ (9:16 〜 9:21): 副露を盤面右下に移したため手牌は画面全幅を使用可能
    NAT_W = 522;
    NAT_H = 522;
    const { tileH } = computeFixedHandMetrics(Math.max(240, vw - 40), 30, 1.4, 5);
    const estHandH = tileH + 44;
    const fixedChromeH = 34 + 30 + 24 + 24 + estHandH + 54 + 16;
    availW = Math.max(220, vw - 20);
    availH = Math.max(185, vh - fixedChromeH);
  }

  const scale = Math.max(0.32, Math.min(1.05, availW / NAT_W, availH / NAT_H));
  scaler.style.width = `${Math.floor(NAT_W * scale)}px`;
  scaler.style.height = `${Math.floor(NAT_H * scale)}px`;
  arena.style.transform = `scale(${scale.toFixed(4)})`;
}

function fitMobileRiichiTable() {
  const scaler = document.getElementById("rr-table-scaler");
  const table = document.getElementById("rr-mahjong-table");
  const felt = document.getElementById("rr-table-felt");
  if (!scaler || !table || !felt) return;

  if (!isMobileUIActive()) {
    scaler.style.width = "";
    scaler.style.height = "";
    table.style.transform = "";
    return;
  }

  const tabRr = document.getElementById("tab-riichi-reading");
  if (!tabRr || !tabRr.classList.contains("active")) return;

  // 一旦スケール解除して自然幅・自然高さを取得
  table.style.transform = "none";
  const natW = Math.max(table.scrollWidth, table.offsetWidth, 640);
  const natH = Math.max(table.scrollHeight, table.offsetHeight, 560);

  const availW = Math.max(240, felt.clientWidth - 12);
  const vh = window.visualViewport ? window.visualViewport.height : window.innerHeight;
  const maxH = isMobileLandscapeActive() ? vh * 0.72 : vh * 0.52;
  const scale = Math.max(0.32, Math.min(1, availW / natW, maxH / natH));

  scaler.style.width = `${Math.floor(natW * scale)}px`;
  scaler.style.height = `${Math.floor(natH * scale)}px`;
  table.style.transform = `scale(${scale.toFixed(4)})`;
}

function setMobileCoachOpen(open) {
  const sidebar = document.getElementById("match-coach-sidebar");
  const btn = document.getElementById("btn-mob-toggle-coach");
  if (!sidebar) return;
  sidebar.classList.toggle("mobile-drawer-open", Boolean(open));
  if (btn) btn.classList.toggle("active-mob-btn", Boolean(open));
}

function setMobileSettingsOpen(open) {
  const toolbar = document.getElementById("match-table-toolbar");
  const backdrop = document.getElementById("mobile-settings-backdrop");
  const btn = document.getElementById("btn-mob-toggle-settings");
  const isOpen = Boolean(open);
  if (toolbar) toolbar.classList.toggle("mobile-toolbar-open", isOpen);
  if (backdrop) backdrop.classList.toggle("hidden", !isOpen);
  if (btn) btn.classList.toggle("active-mob-btn", isOpen);
}

function applyUIMode(newMode = null, save = false) {
  if (newMode && ["auto", "mobile", "desktop"].includes(newMode)) {
    state.uiMode = newMode;
    if (save) {
      localStorage.setItem("janshin_ui_mode", newMode);
    }
  }
  clearArmedTile();

  const viewportMeta = document.getElementById("app-viewport");
  if (viewportMeta) {
    if (state.uiMode === "desktop" && window.screen && window.screen.width <= 1024) {
      viewportMeta.setAttribute("content", "width=1180, viewport-fit=cover");
    } else {
      viewportMeta.setAttribute("content", "width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover");
    }
  }

  const { mode, vw, vh } = getMobileLayoutProfile();
  document.documentElement.style.setProperty("--app-vh", `${Math.round(vh)}px`);
  document.documentElement.style.setProperty("--app-vw", `${Math.round(vw)}px`);

  const mobile = isMobileUIActive();
  document.body.classList.toggle("ui-mobile", mobile);
  document.body.classList.toggle("ui-desktop", !mobile);
  document.body.classList.toggle("ui-mobile-landscape", mobile && mode === "landscape");
  document.body.classList.toggle("ui-mobile-square", mobile && mode === "square");
  document.body.classList.toggle("ui-mobile-portrait", mobile && mode === "portrait");
  if (!mobile) {
    setMobileCoachOpen(false);
    setMobileSettingsOpen(false);
  }
  syncUISwitcherUI();
  scheduleMobileLayoutFit();
}

function syncRuleSwitcherUI() {
  document.querySelectorAll(".rule-seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.rule === state.ruleProfile);
  });
}

async function setRuleProfile(newRule) {
  const normalized = newRule === "top_prize" ? "top_prize" : "last_avoid";
  state.ruleProfile = normalized;
  localStorage.setItem("janshin_rule_profile", normalized);
  syncRuleSwitcherUI();

  // 1. バックエンドのAI対局セッションのルールを即時反映
  try {
    const res = await fetch("/api/game/rule_profile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rule_profile: normalized }),
    });
    if (res.ok && state.matchData && !state.isAnimating) {
      const updated = await res.json();
      updated.step_events = [];
      state.matchData = updated;
      renderMatchView(null);
    }
  } catch (e) {
    // ignore
  }

  // 2. 牌譜検討モーダルが開いている場合は現在の局・巡を維持したまま指定ルールでリアルタイム再解析
  const paifuModal = document.getElementById("paifu-review-modal");
  if (paifuModal && !paifuModal.classList.contains("hidden")) {
    await loadPaifuReview(state.paifuCurrentMatchId, normalized, true);
  }

  // 3. 何切る問題が表示中の場合は同じ局面を新ルールで再評価
  if (state.nanikiruProblem) {
    try {
      const p = state.nanikiruProblem;
      const doraCode = p.dora_indicators?.[0]?.code || "1m";
      const res = await fetch("/api/efficiency/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          hand_str: p.hand_str,
          dora_str: doraCode,
          round_wind: p.round_wind || 0,
          seat_wind: p.seat_wind || 0,
          turn: p.turn || 6,
          opponents: p.opponents || [],
          title: p.title,
          category: p.category,
          hint: p.hint || "",
          rule_profile: normalized,
        }),
      });
      if (res.ok) {
        state.nanikiruProblem = await res.json();
        renderNanikiruProblem(state.nanikiruAnswered ? state.nanikiruProblem.analysis?.best_choice?.tile : null);
      }
    } catch (e) {
      // ignore
    }
  }

  // 4. 牌効率トレーナー／計算機が表示中の場合は同じ手牌を新ルールで再評価
  if (state.efficiencyProblem) {
    try {
      const ep = state.efficiencyProblem;
      const doraCode = ep.dora_indicators?.[0]?.code || "1m";
      const res = await fetch("/api/efficiency/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          hand_str: ep.hand_str,
          dora_str: doraCode,
          round_wind: ep.round_wind || 0,
          seat_wind: ep.seat_wind || 0,
          turn: ep.turn || 6,
          title: ep.title,
          category: ep.category,
          rule_profile: normalized,
        }),
      });
      if (res.ok) {
        state.efficiencyProblem = await res.json();
        renderEfficiencyView(state.efficiencyAnswered ? state.efficiencyProblem.analysis?.best_choice?.tile : null);
      }
    } catch (e) {
      // ignore
    }
  }
}

window.setRuleProfile = setRuleProfile;


const MAN_KANJI = ["一", "二", "三", "四", "五", "六", "七", "八", "九"];
const HONOR_KANJI = ["東", "南", "西", "北", "白", "發", "中"];

// ==================== 1. 本物準拠・高視認性SVG麻雀牌レンダラー ====================
function createTileSVG(tile) {
  const suit = tile.suit;
  const num = tile.num;
  const aka = tile.aka;

  const FONT_SERIF = "'Yu Mincho', 'BIZ UDPMincho', 'Hiragino Mincho ProN', 'MS PMincho', Georgia, serif";

  // 萬子 (Manzu: 1m..9m + 赤5m)
  // 2mと3mは小サイズで潰れない専用の極太筆致SVGパスで描画し、瞬時に識別可能にする
  if (suit === "m") {
    const numColor = aka ? "#d1122e" : "#111b2c";
    const manColor = "#c8142b";
    let numGraphic = "";

    if (num === 1) {
      // 一: 力強い一文字筆致
      numGraphic = `
        <path d="M10 21 C18 19.2 42 18.8 50 18.5 C52 18.5 53 20.5 52 22.8 C51 25 49 26.2 45 26 C35 25.5 22 26 12 26.5 C9.2 26.6 8 23.2 10 21 Z" fill="${numColor}"/>`;
    } else if (num === 2) {
      // 二: 上短・下長の太い2画＋広い画間で三と明確に区別
      numGraphic = `
        <path d="M16 11.5 C24 10.2 37 9.8 44 10 C46 10.2 46.5 12.6 45.2 14.8 C44 16.5 41.5 16.8 38 16.6 C30 16.2 22 16.6 17 17 C14.5 17 14 12.6 16 11.5 Z" fill="${numColor}"/>
        <path d="M8.5 29.5 C19 28 40 27.2 51 27.4 C53.2 27.6 53.8 30.2 52.5 32.8 C51.2 35 48.5 35.4 44.5 35 C32 34.4 19 35 10.5 35.6 C7.6 35.8 6.8 31.2 8.5 29.5 Z" fill="${numColor}"/>`;
    } else if (num === 3) {
      // 三: 明確に分離した3画（上・中・下）
      numGraphic = `
        <path d="M12.5 7.2 C22 6 39 5.8 47.5 6.2 C49.4 6.4 49.8 8.4 48.6 10.2 C47.5 11.4 45 11.6 41.5 11.5 C31 11.2 21 11.5 13.5 11.9 C11.2 12 10.8 8.2 12.5 7.2 Z" fill="${numColor}"/>
        <path d="M16.5 18.8 C24 17.8 36.5 17.6 43.5 18 C45.2 18.2 45.6 20 44.5 21.8 C43.5 23 41 23.2 38 23 C30 22.7 22.5 23 17.5 23.3 C15.4 23.4 15 19.8 16.5 18.8 Z" fill="${numColor}"/>
        <path d="M8.5 30.8 C19.5 29.5 40.5 29 51.5 29.4 C53.5 29.6 54 31.8 52.8 34 C51.5 35.8 48.8 36 44.5 35.8 C32 35.2 19 35.6 10.2 36.2 C7.5 36.3 7 32 8.5 30.8 Z" fill="${numColor}"/>`;
    } else {
      const kanji = MAN_KANJI[num - 1] || "一";
      const fSize = num === 4 ? 30 : 32;
      numGraphic = `
        <text x="30" y="34" text-anchor="middle" font-size="${fSize}" font-weight="900" font-family="${FONT_SERIF}" fill="${numColor}" stroke="${numColor}" stroke-width="0.95" paint-order="stroke fill">${kanji}</text>`;
    }

    return `
      <svg viewBox="0 0 60 84" xmlns="http://www.w3.org/2000/svg">
        ${numGraphic}
        <text x="30" y="73" text-anchor="middle" font-size="30" font-weight="900" font-family="${FONT_SERIF}" fill="${manColor}" stroke="${manColor}" stroke-width="0.7" paint-order="stroke fill">萬</text>
      </svg>`;
  }

  // 字牌 (Honors: 東南西北白發中)
  if (suit === "z") {
    if (num === 5) {
      // 白 (Haku): 本物の無地牌に上品な内側エンボス枠で視認性を確保
      return `
        <svg viewBox="0 0 60 84" xmlns="http://www.w3.org/2000/svg">
          <rect x="9.5" y="11" width="41" height="62" rx="6" fill="none" stroke="#b9c6d6" stroke-width="2.4"/>
          <rect x="13.5" y="15" width="33" height="54" rx="4" fill="none" stroke="#dce4ee" stroke-width="1.2"/>
        </svg>`;
    }
    const char = HONOR_KANJI[num - 1] || "東";
    let color = "#131c2b";
    if (num === 6) color = "#07753e"; // 發
    if (num === 7) color = "#cc142b"; // 中
    return `
      <svg viewBox="0 0 60 84" xmlns="http://www.w3.org/2000/svg">
        <text x="30" y="59" text-anchor="middle" font-size="43" font-weight="900" font-family="${FONT_SERIF}" fill="${color}" stroke="${color}" stroke-width="1.05" paint-order="stroke fill">${char}</text>
      </svg>`;
  }

  // 筒子 (Pinzu: 1p..9p + 赤5p)
  // 本物の日本麻雀牌の配色・花紋ピン・配置（6p上2下4分離 / 7p斜め3+下4 / 8p全青2x4 / 9p横3段配色）
  if (suit === "p") {
    const cBlue = aka ? "#cc142b" : "#123f77";
    const cGreen = aka ? "#cc142b" : "#097440";
    const cRed = "#cc142b";
    const ivory = "#fcfaf2";

    const pinCircle = (cx, cy, r, color) => {
      const rWhite = (r * 0.72).toFixed(2);
      const rInner = (r * 0.56).toFixed(2);
      const rCore = (r * 0.25).toFixed(2);
      const sw = Math.max(1.0, r * 0.14).toFixed(2);
      const d = (r * 0.44).toFixed(2);
      return `
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}" stroke="#0b1a2a" stroke-opacity="0.25" stroke-width="0.6"/>
        <circle cx="${cx}" cy="${cy}" r="${rWhite}" fill="none" stroke="${ivory}" stroke-width="${sw}"/>
        <circle cx="${cx}" cy="${cy}" r="${rInner}" fill="${color}"/>
        <line x1="${(cx - Number(d)).toFixed(2)}" y1="${cy}" x2="${(cx + Number(d)).toFixed(2)}" y2="${cy}" stroke="${ivory}" stroke-width="${(r * 0.13).toFixed(2)}" stroke-linecap="round"/>
        <line x1="${cx}" y1="${(cy - Number(d)).toFixed(2)}" x2="${cx}" y2="${(cy + Number(d)).toFixed(2)}" stroke="${ivory}" stroke-width="${(r * 0.13).toFixed(2)}" stroke-linecap="round"/>
        <circle cx="${cx}" cy="${cy}" r="${rCore}" fill="${color}"/>
        <circle cx="${cx}" cy="${cy}" r="${(r * 0.12).toFixed(2)}" fill="${ivory}"/>`;
    };

    let shapes = "";
    if (num === 1) {
      // 1p: 大輪の花紋（紺外輪＋8弁花＋朱赤芯）
      let petals = "";
      for (let i = 0; i < 8; i++) {
        const ang = (i * 45 * Math.PI) / 180;
        const px = (30 + Math.cos(ang) * 14.5).toFixed(2);
        const py = (42 + Math.sin(ang) * 14.5).toFixed(2);
        petals += `<circle cx="${px}" cy="${py}" r="3.4" fill="${ivory}"/><circle cx="${px}" cy="${py}" r="1.7" fill="${cGreen}"/>`;
      }
      shapes = `
        <circle cx="30" cy="42" r="23.5" fill="${cBlue}" stroke="#091f3b" stroke-width="1"/>
        <circle cx="30" cy="42" r="20" fill="none" stroke="${ivory}" stroke-width="1.8" stroke-dasharray="3.2 2.4"/>
        ${petals}
        <circle cx="30" cy="42" r="11.2" fill="${ivory}"/>
        <circle cx="30" cy="42" r="9.4" fill="${cRed}"/>
        <circle cx="30" cy="42" r="5.2" fill="none" stroke="${ivory}" stroke-width="1.4" stroke-dasharray="2.2 1.8"/>
        <circle cx="30" cy="42" r="2.4" fill="${ivory}"/>`;
    } else if (num === 2) {
      // 2p: 上下2個（本物準拠の深い紺青）
      shapes = pinCircle(30, 22, 13.5, cBlue) + pinCircle(30, 62, 13.5, cBlue);
    } else if (num === 3) {
      // 3p: 対角線3連（左上青・中央赤・右下緑）
      shapes =
        pinCircle(16, 18, 10.6, cBlue) +
        pinCircle(30, 42, 10.6, cRed) +
        pinCircle(44, 66, 10.6, cGreen);
    } else if (num === 4) {
      // 4p: 四隅2x2
      shapes =
        pinCircle(18, 22, 11.4, cBlue) +
        pinCircle(42, 22, 11.4, cGreen) +
        pinCircle(18, 62, 11.4, cGreen) +
        pinCircle(42, 62, 11.4, cBlue);
    } else if (num === 5) {
      // 5p: 五点配置（中央赤）
      shapes =
        pinCircle(16.5, 19, 9.7, cBlue) +
        pinCircle(43.5, 19, 9.7, cGreen) +
        pinCircle(30, 42, 9.7, cRed) +
        pinCircle(16.5, 65, 9.7, cGreen) +
        pinCircle(43.5, 65, 9.7, cBlue);
    } else if (num === 6) {
      // 6p: 上段2個(緑)と下段4個(赤)を明確に離した本物配置
      shapes =
        pinCircle(18.5, 16.5, 9.4, cGreen) +
        pinCircle(41.5, 16.5, 9.4, cGreen) +
        pinCircle(18.5, 47.5, 9.4, cRed) +
        pinCircle(41.5, 47.5, 9.4, cRed) +
        pinCircle(18.5, 68.5, 9.4, cRed) +
        pinCircle(41.5, 68.5, 9.4, cRed);
    } else if (num === 7) {
      // 7p: 上段斜め3連(緑)＋下段4個(赤)
      shapes =
        pinCircle(14.5, 13.5, 8.2, cGreen) +
        pinCircle(30, 21.5, 8.2, cGreen) +
        pinCircle(45.5, 29.5, 8.2, cGreen) +
        pinCircle(18.5, 49.5, 9.0, cRed) +
        pinCircle(41.5, 49.5, 9.0, cRed) +
        pinCircle(18.5, 69.5, 9.0, cRed) +
        pinCircle(41.5, 69.5, 9.0, cRed);
    } else if (num === 8) {
      // 8p: 全青の縦4段×2列
      for (const y of [13.5, 32.5, 51.5, 70.5]) {
        shapes += pinCircle(18.5, y, 8.1, cBlue) + pinCircle(41.5, y, 8.1, cBlue);
      }
    } else if (num === 9) {
      // 9p: 3x3 横3段配色（上段青・中段赤・下段緑）
      const rows = [
        { y: 15.5, col: cBlue },
        { y: 42, col: cRed },
        { y: 68.5, col: cGreen },
      ];
      for (const r of rows) {
        for (const x of [13.5, 30, 46.5]) {
          shapes += pinCircle(x, r.y, 7.8, r.col);
        }
      }
    }
    return `<svg viewBox="0 0 60 84" xmlns="http://www.w3.org/2000/svg">${shapes}</svg>`;
  }

  // 索子 (Souzu: 1s..9s + 赤5s)
  // 本物の竹節シェイプ＋8sのM/W対称デザインで6sと0.1秒で区別可能
  if (suit === "s") {
    const cGreen = aka ? "#cc142b" : "#0a743f";
    const cRed = "#cc142b";
    const ivory = "#fcfaf2";

    // 本物の竹の節（上下ふくらみ＋中央くびれ＋白い節帯＋縦ハイライト）
    const bamboo = (cx, y, h, color, w = 8.4) => {
      const hw = w / 2;
      const midY = y + h / 2;
      const topR = Math.min(3.8, hw * 0.92);
      const pinch = hw * 0.72;
      const d = `
        M ${cx - hw} ${y + topR}
        Q ${cx - hw} ${y} ${cx} ${y}
        Q ${cx + hw} ${y} ${cx + hw} ${y + topR}
        L ${cx + hw} ${midY - 2.6}
        L ${cx + pinch} ${midY}
        L ${cx + hw} ${midY + 2.6}
        L ${cx + hw} ${y + h - topR}
        Q ${cx + hw} ${y + h} ${cx} ${y + h}
        Q ${cx - hw} ${y + h} ${cx - hw} ${y + h - topR}
        L ${cx - hw} ${midY + 2.6}
        L ${cx - pinch} ${midY}
        L ${cx - hw} ${midY - 2.6}
        Z`;
      return `
        <path d="${d}" fill="${color}" stroke="#062917" stroke-opacity="0.28" stroke-width="0.6"/>
        <line x1="${cx}" y1="${y + 3.2}" x2="${cx}" y2="${midY - 2.4}" stroke="${ivory}" stroke-width="1.35" stroke-linecap="round"/>
        <line x1="${cx}" y1="${midY + 2.4}" x2="${cx}" y2="${y + h - 3.2}" stroke="${ivory}" stroke-width="1.35" stroke-linecap="round"/>
        <line x1="${cx - hw + 0.8}" y1="${midY}" x2="${cx + hw - 0.8}" y2="${midY}" stroke="${ivory}" stroke-width="1.8"/>`;
    };

    // 斜め竹（8sのM字・W字用）
    const angledBamboo = (x1, y1, x2, y2, color, w = 7.4) => {
      const cx = (x1 + x2) / 2;
      const cy = (y1 + y2) / 2;
      const dx = x2 - x1;
      const dy = y2 - y1;
      const len = Math.hypot(dx, dy);
      const deg = (Math.atan2(dy, dx) * 180) / Math.PI - 90;
      return `<g transform="translate(${cx.toFixed(2)},${cy.toFixed(2)}) rotate(${deg.toFixed(2)})">${bamboo(0, -len / 2, len, color, w)}</g>`;
    };

    let shapes = "";
    if (num === 1) {
      // 1s: 孔雀モチーフ（華やかな扇尾羽＋赤い羽紋＋緑の翼＋赤いトサカ）
      shapes = `
        <ellipse cx="30" cy="49" rx="20" ry="24" fill="${cGreen}" opacity="0.14"/>
        <!-- 扇状の尾羽 -->
        <path d="M30 50 L10 34 C7 45 10 62 22 73 Z" fill="${cGreen}"/>
        <path d="M30 50 L50 34 C53 45 50 62 38 73 Z" fill="${cGreen}"/>
        <path d="M21 54 L15 74 Q30 79 45 74 L39 54 Z" fill="${cGreen}"/>
        <!-- 尾羽の白い模様＆赤目玉 -->
        <circle cx="15.5" cy="52" r="3.4" fill="${ivory}"/><circle cx="15.5" cy="52" r="1.9" fill="${cRed}"/>
        <circle cx="44.5" cy="52" r="3.4" fill="${ivory}"/><circle cx="44.5" cy="52" r="1.9" fill="${cRed}"/>
        <circle cx="22.5" cy="67" r="3.4" fill="${ivory}"/><circle cx="22.5" cy="67" r="1.9" fill="${cRed}"/>
        <circle cx="37.5" cy="67" r="3.4" fill="${ivory}"/><circle cx="37.5" cy="67" r="1.9" fill="${cRed}"/>
        <circle cx="30" cy="71" r="3.6" fill="${ivory}"/><circle cx="30" cy="71" r="2.1" fill="${cRed}"/>
        <!-- 胴体・首・頭 -->
        <path d="M30 14 C23 19 22 31 24 44 C25 53 35 53 36 44 C38 31 37 19 30 14 Z" fill="${cGreen}" stroke="${ivory}" stroke-width="1.3"/>
        <path d="M25 36 Q30 43 35 36 Q30 49 25 36 Z" fill="${cRed}"/>
        <circle cx="30" cy="21" r="5.5" fill="${cGreen}" stroke="${ivory}" stroke-width="1"/>
        <circle cx="28.3" cy="20" r="1.4" fill="${ivory}"/>
        <polygon points="34,19 41,21.5 34,23.5" fill="${cRed}"/>
        <!-- トサカ -->
        <path d="M26 16 L23 10 M30 15 L30 9 M34 16 L37 10" stroke="${cRed}" stroke-width="2" stroke-linecap="round"/>`;
    } else if (num === 2) {
      shapes = bamboo(30, 8, 30, cGreen, 10.4) + bamboo(30, 46, 30, cGreen, 10.4);
    } else if (num === 3) {
      shapes =
        bamboo(30, 8, 30, cGreen, 9.6) +
        bamboo(17.5, 46, 30, cGreen, 9.6) +
        bamboo(42.5, 46, 30, cGreen, 9.6);
    } else if (num === 4) {
      shapes =
        bamboo(18, 9, 29, cGreen, 9.4) +
        bamboo(42, 9, 29, cGreen, 9.4) +
        bamboo(18, 46, 29, cGreen, 9.4) +
        bamboo(42, 46, 29, cGreen, 9.4);
    } else if (num === 5) {
      shapes =
        bamboo(15, 9, 28, cGreen, 8.6) +
        bamboo(45, 9, 28, cGreen, 8.6) +
        bamboo(30, 28, 28, cRed, 8.8) +
        bamboo(15, 47, 28, cGreen, 8.6) +
        bamboo(45, 47, 28, cGreen, 8.6);
    } else if (num === 6) {
      // 6s: 上3本・下3本の整然とした真っ直ぐ並列（8sのM/W形と一目瞭然）
      for (const x of [14.5, 30, 45.5]) {
        shapes += bamboo(x, 9, 28.5, cGreen, 8.4) + bamboo(x, 46.5, 28.5, cGreen, 8.4);
      }
    } else if (num === 7) {
      // 7s: 最上段中央に赤い1本＋下に緑の3x2
      shapes = bamboo(30, 5.5, 22, cRed, 8.4);
      for (const x of [14.5, 30, 45.5]) {
        shapes += bamboo(x, 31, 22, cGreen, 8.0) + bamboo(x, 56.5, 22, cGreen, 8.0);
      }
    } else if (num === 8) {
      // 8s: 本物の麻雀牌の「M字(上段)＋W字(下段)」対称デザイン！
      // 上段: 左右の縦2本 ＋ 上外から中央下へ斜め2本 (M字)
      shapes += bamboo(12, 9, 29, cGreen, 7.6);
      shapes += bamboo(48, 9, 29, cGreen, 7.6);
      shapes += angledBamboo(15.5, 11.5, 28.5, 36.5, cGreen, 7.2);
      shapes += angledBamboo(44.5, 11.5, 31.5, 36.5, cGreen, 7.2);
      // 下段: 左右の縦2本 ＋ 下外から中央上へ斜め2本 (W字)
      shapes += bamboo(12, 46, 29, cGreen, 7.6);
      shapes += bamboo(48, 46, 29, cGreen, 7.6);
      shapes += angledBamboo(15.5, 72.5, 28.5, 47.5, cGreen, 7.2);
      shapes += angledBamboo(44.5, 72.5, 31.5, 47.5, cGreen, 7.2);
    } else if (num === 9) {
      // 9s: 3x3（中央列3本が赤・左右列6本が緑）
      for (const x of [14.5, 30, 45.5]) {
        const col = x === 30 ? cRed : cGreen;
        shapes +=
          bamboo(x, 6.5, 21.5, col, 8.0) +
          bamboo(x, 31.2, 21.5, col, 8.0) +
          bamboo(x, 56, 21.5, col, 8.0);
      }
    }
    return `<svg viewBox="0 0 60 84" xmlns="http://www.w3.org/2000/svg">${shapes}</svg>`;
  }

  return "";
}

function createTileElement(tile, options = {}) {
  const {
    small = false,
    clickable = false,
    onClick = null,
    aiCandidate = null,
    showAiBar = false,
    isTsumoGap = false,
    isRiichiSideways = false,
    isTsumogiri = false,
    isRiverTile = false,
    riverTurn = null,
    isLatestDiscard = false,
    animateDiscard = false,
    isCallableDiscard = false,
    isCallableHand = false,
    callableLabel = "",
    highlightBest = false,
    highlightChosen = false,
  } = options;

  const wrapper = document.createElement("div");
  wrapper.className = "tile-wrapper" + (isTsumoGap ? " tsumo-gap" : "");

  if (showAiBar) {
    const barWrap = document.createElement("div");
    barWrap.className = "ai-eval-bar-wrap";
    if (aiCandidate) {
      const prob = aiCandidate.ai_prob || 0;
      const rank = aiCandidate.rank || 99;
      const barHeight = Math.max(3, Math.round((prob / 100) * 26));
      const rankClass = rank === 1 ? "rank-1" : rank === 2 ? "rank-2" : "rank-other";
      barWrap.innerHTML = `
        <span class="ai-eval-prob">${prob >= 1 ? Math.round(prob) + "%" : ""}</span>
        <div class="ai-eval-bar ${rankClass}" style="height:${barHeight}px"></div>`;
    }
    wrapper.appendChild(barWrap);
  }

  const tileDiv = document.createElement("div");
  const classes = ["mj-tile"];
  if (small) classes.push("small-tile");
  if (clickable && small) classes.push("clickable-mini");
  if (tile.aka) classes.push("aka-tile");
  if (isRiichiSideways) classes.push("riichi-sideways");
  if (isTsumogiri) classes.push("tsumogiri-dim");
  if (isLatestDiscard) classes.push("latest-discard-glow");
  if (animateDiscard) classes.push("discard-anim-enter");
  if (isCallableDiscard) classes.push("callable-discard-tile");
  if (isCallableHand) classes.push("callable-hand-tile");
  if (highlightBest) classes.push("best-recommend");
  if (highlightChosen) classes.push("chosen-tile");

  tileDiv.className = classes.join(" ");
  tileDiv.dataset.tileId = tile.id;
  if (isRiverTile) {
    const modeStr = isTsumogiri ? "ツモ切り" : "手出し";
    tileDiv.title = `${riverTurn ? riverTurn + "巡目: " : ""}${tile.name} (${modeStr})`;
  } else {
    tileDiv.title = tile.name;
  }

  let extraBadges = "";
  if (tile.aka) {
    extraBadges += `<span class="aka-dot"></span>`;
  }
  if (isRiverTile) {
    extraBadges += isTsumogiri
      ? `<span class="river-mode-marker tsumogiri-dot"></span>`
      : `<span class="river-mode-marker tedashi-dot"></span>`;
  }
  if (isCallableHand && callableLabel) {
    extraBadges += `<span class="callable-badge">${callableLabel}</span>`;
  }

  tileDiv.innerHTML = extraBadges + createTileSVG(tile);

  if (onClick) {
    tileDiv.addEventListener("click", (ev) => {
      if (state.isActionPending || Date.now() < state.suppressTileClickUntil) {
        ev.preventDefault();
        ev.stopPropagation();
        return;
      }
      // スマホUIでは手牌（通常サイズ牌）の誤タップ打牌を防ぐため2タップ確定にする
      if (isMobileUIActive() && !small) {
        ev.stopPropagation();
        if (state.armedTileEl === tileDiv) {
          clearArmedTile();
          onClick(tile);
        } else {
          clearArmedTile();
          tileDiv.classList.add("tile-tap-armed");
          state.armedTileEl = tileDiv;
          playSFX("tileTap");
        }
        return;
      }
      onClick(tile);
    });
  }

  wrapper.appendChild(tileDiv);
  return wrapper;
}

function formatShantenLabel(shanten) {
  if (shanten === -1) return "🎉 和了形";
  if (shanten === 0) return "🔥 聴牌（テンパイ）";
  return `${shanten}シャンテン`;
}

function formatMarkdownBold(text) {
  if (!text) return "";
  return text.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
}

function renderFocusAdvices(advices, containerId) {
  const el = document.getElementById(containerId);
  if (!el) return;
  el.innerHTML = "";
  if (!advices || advices.length === 0) return;

  advices.forEach((adv) => {
    const card = document.createElement("div");
    card.className = "focus-advice-card";
    card.innerHTML = `
      <div class="focus-advice-title">${adv.icon || "💡"} ${adv.title}</div>
      <div class="focus-advice-body">${formatMarkdownBold(adv.body)}</div>`;
    el.appendChild(card);
  });
}

function setHoverCallFocus(idArray) {
  const focusSet = idArray ? new Set(idArray.map(Number)) : null;
  document.querySelectorAll("#match-user-hand .mj-tile").forEach((el) => {
    const tid = Number(el.dataset.tileId);
    if (focusSet && focusSet.has(tid)) {
      el.classList.add("hover-call-focus");
    } else {
      el.classList.remove("hover-call-focus");
    }
  });
}

// ==================== 2. タブ切り替え制御 ====================
document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const tab = btn.dataset.tab;
    switchTab(tab);
  });
});

function switchTab(tab, opts = {}) {
  const silent = Boolean(opts && opts.silent);
  if (!silent && state.activeTab !== tab) {
    playSFX("uiClick");
  }
  state.activeTab = tab;
  try {
    localStorage.setItem("janshin_active_tab_v1", tab);
  } catch (_) {}
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tab}`);
  });

  if (tab === "diagnostic") {
    loadDiagnosticLauncherSummary();
  } else if (tab === "match" && !state.matchData) {
    fetchMatchState();
  } else if (tab === "nanikiru" && !state.nanikiruProblem) {
    loadNewNanikiru("mixed");
  } else if (tab === "riichi-reading") {
    if (typeof window.initRiichiReadingTab === "function") {
      window.initRiichiReadingTab();
    }
  } else if (tab === "efficiency" && !state.efficiencyProblem) {
    loadNewEfficiency("1shanten");
  } else if (tab === "dashboard") {
    loadDashboard();
  }
  setMobileCoachOpen(false);
  setMobileSettingsOpen(false);
  scheduleMobileLayoutFit();
}

// ==================== 3. AI対局＆リアルタイム検討モード（段階的打牌アニメーション付） ====================
function hideBoardEventCallout() {
  const el = document.getElementById("board-event-callout");
  if (!el) return;
  el.classList.add("hidden");
  el.className = "board-event-callout hidden";
  el.innerHTML = "";
}

function showBoardEventCallout(ev) {
  const el = document.getElementById("board-event-callout");
  if (!el || !ev) return;

  const shortName = (ev.player_name || "").split(" ")[0];

  if (ev.type === "discard" && ev.is_riichi) {
    el.className = "board-event-callout callout-riichi";
    el.innerHTML = `
      <div class="callout-main-title">⚡ リーチ</div>
      <div class="callout-sub-line">${shortName}・打${ev.tile.name}</div>`;
    return;
  }

  if (ev.type === "meld") {
    const labelMap = {
      pon: "ポン",
      chi: "チー",
      daiminkan: "カン",
      ankan: "暗槓",
      kakan: "加槓",
    };
    const mLabel = labelMap[ev.meld_type] || "鳴き";
    el.className = "board-event-callout callout-meld";
    el.innerHTML = `
      <div class="callout-main-title">${mLabel}</div>
      <div class="callout-sub-line">${shortName}（${ev.tile.name}）</div>`;
    return;
  }

  hideBoardEventCallout();
}

function clearAnimationTimers() {
  clearAutoActionTimer();
  state.animationTimers.forEach((t) => clearTimeout(t));
  state.animationTimers = [];
  state.isAnimating = false;
  state.activeStepEvent = null;
  hideBoardEventCallout();
}

function getAiSpeedMs() {
  const el = document.getElementById("select-ai-speed");
  return el ? parseInt(el.value, 10) || 480 : 480;
}

function applyMatchResponseWithAnimation(newData) {
  state.isActionPending = false;
  state.pendingActionMeta = null;
  const userHandEl = document.getElementById("match-user-hand");
  if (userHandEl) userHandEl.classList.remove("hand-action-locked");
  const skipOwnDiscardSfx = state.skipNextOwnDiscardSfx;
  state.skipNextOwnDiscardSfx = false;

  clearAnimationTimers();
  state.hoveredCallIds = null;
  state.matchData = newData;

  const events = newData.step_events || [];
  if (events.length === 0) {
    renderMatchView(null);
    if (newData.phase === "wait_user_call") {
      if (!(newData.pending_call && !newData.pending_call.can_ron && state.noCall)) {
        playSFX("callPrompt");
      }
    } else if (newData.phase === "round_end") {
      playRoundEndSFX(newData);
    }
    scheduleAutoMatchAction(newData);
    return;
  }

  const stepDelay = getAiSpeedMs();
  state.isAnimating = true;

  const firstIsAlreadyPlayedOwnDiscard =
    skipOwnDiscardSfx && events[0] && events[0].seat === 0 && events[0].type === "discard";

  let elapsed = 0;
  let totalWait = 240;

  if (firstIsAlreadyPlayedOwnDiscard) {
    const ev0 = events[0];
    state.activeStepEvent = { ...ev0, stepIdx: 0 };
    state.lastSeatToasts[0] = {
      tileName: ev0.tile.name,
      isTsumogiri: ev0.is_tsumogiri,
      isRiichi: ev0.is_riichi,
    };
    if (ev0.is_riichi) {
      showBoardEventCallout(ev0);
    } else {
      hideBoardEventCallout();
    }
    // 自分の打牌は既に楽観的UIで河に表示済みなのでチラつきなしで step 0 状態から開始
    renderMatchView(0);
    elapsed = ev0.is_riichi ? stepDelay + 650 : Math.max(120, Math.round(stepDelay * 0.45));
    if (events.length === 1) {
      totalWait = ev0.is_riichi ? 850 : 180;
    }
  } else {
    // 最初は最新イベントがまだ再生される前の状態（鳴き通知を出さない状態）で描画
    renderMatchView(-1);
  }

  events.forEach((ev, stepIdx) => {
    if (firstIsAlreadyPlayedOwnDiscard && stepIdx === 0) {
      return;
    }
    const waitMs =
      stepIdx === 0
        ? ev.seat === 0 && ev.type === "discard"
          ? 0
          : 180
        : elapsed;

    const timerId = setTimeout(() => {
      state.activeStepEvent = { ...ev, stepIdx };
      if (ev.type === "meld") {
        state.lastSeatToasts[ev.seat] = {
          tileName: ev.tile.name,
          isMeld: true,
          meldType: ev.meld_type,
        };
        showBoardEventCallout(ev);
        playSFX("call");
      } else {
        state.lastSeatToasts[ev.seat] = {
          tileName: ev.tile.name,
          isTsumogiri: ev.is_tsumogiri,
          isRiichi: ev.is_riichi,
        };
        if (ev.is_riichi) {
          showBoardEventCallout(ev);
          playSFX("riichi");
        } else {
          hideBoardEventCallout();
          playSFX(ev.is_tsumogiri ? "tsumogiri" : "tileDiscard");
        }
      }
      // 各ステップ再生中は常にアニメーション中として描画（該当牌が切られる前の誤ったポン/チー通知を完全に防止）
      renderMatchView(stepIdx);
    }, waitMs);
    state.animationTimers.push(timerId);

    let stepDuration = stepDelay;
    if (ev.type === "discard" && ev.is_riichi) {
      stepDuration = stepDelay + 850;
    } else if (ev.type === "meld") {
      stepDuration = stepDelay + 450;
    } else if (stepIdx === 0 && ev.seat === 0) {
      stepDuration = Math.max(220, Math.round(stepDelay * 0.72));
    }

    if (stepIdx === events.length - 1) {
      let finalSettleMs = 240;
      if (newData.phase === "wait_user_call") {
        // 鳴ける牌が実際に河に切られた直後にポン・チー・カン・ロン通知を出す
        finalSettleMs = ev.is_riichi ? 920 : 200;
      } else if (ev.is_riichi) {
        finalSettleMs = 950;
      } else if (ev.type === "meld") {
        finalSettleMs = 480;
      }
      totalWait = waitMs + finalSettleMs;
    }

    elapsed = waitMs + stepDuration;
  });

  const finalTimer = setTimeout(() => {
    state.isAnimating = false;
    state.activeStepEvent = null;
    hideBoardEventCallout();
    renderMatchView(null);
    if (newData.phase === "wait_user_call") {
      if (!(newData.pending_call && !newData.pending_call.can_ron && state.noCall)) {
        playSFX("callPrompt");
      }
    } else if (newData.phase === "round_end") {
      playRoundEndSFX(newData);
    }
    scheduleAutoMatchAction(newData);
  }, totalWait);
  state.animationTimers.push(finalTimer);
}

async function fetchMatchState() {
  const res = await fetch("/api/game/state");
  const data = await res.json();
  applyMatchResponseWithAnimation(data);
}

function applyPendingActionVisuals(meta) {
  if (!meta) return;

  // 1. 手牌を即時ロック（二重送信・別牌誤タップを完全に防止）
  const userHandEl = document.getElementById("match-user-hand");
  if (userHandEl) {
    userHandEl.classList.add("hand-action-locked");
    if (meta.type === "discard" && meta.tileId != null) {
      const targetWrap = userHandEl.querySelector(`[data-hand-tile-id="${meta.tileId}"]`);
      if (targetWrap) {
        targetWrap.classList.add("tile-pending-discard");
      }
    }
  }

  // 2. 打牌時は自分の河へ仮の捨て牌を 0ms で即時配置し、打牌トーストも更新
  if (meta.type === "discard" && meta.tileObj) {
    const riverEl = document.getElementById("p0-river");
    if (riverEl) {
      riverEl.querySelectorAll(".latest-discard").forEach((el) => el.classList.remove("latest-discard"));
      const existingDiscards = (state.matchData && state.matchData.players && state.matchData.players[0] && state.matchData.players[0].discards) || [];
      const optTile = createTileElement(meta.tileObj, {
        small: true,
        isRiverTile: true,
        riverTurn: existingDiscards.length + 1,
        isRiichiSideways: Boolean(meta.declareRiichi),
        isTsumogiri: Boolean(meta.isTsumogiri),
        isLatestDiscard: true,
        animateDiscard: true,
      });
      optTile.classList.add("optimistic-discard-tile");
      riverEl.appendChild(optTile);
    }
    const toastEl = document.getElementById("p0-toast");
    if (toastEl) {
      toastEl.classList.remove("hidden");
      toastEl.className = "action-toast " + (meta.isTsumogiri ? "toast-tsumogiri" : "toast-tedashi");
      const prefix = meta.declareRiichi ? "⚡リーチ！・" : meta.isTsumogiri ? "⏩ ツモ切り: " : "🔥 手出し: ";
      toastEl.textContent = `${prefix}${meta.tileName || meta.tileObj.name}`;
    }
  }

  // 3. アクションボタンを即座にスピナー付き「受付済」表示へ切り替え（連打・誤タップ防止）
  const actContainer = document.getElementById("match-action-buttons");
  if (actContainer) {
    actContainer.innerHTML = `<span class="action-pending-pill" role="status" aria-live="polite"><span class="action-pending-spinner" aria-hidden="true"></span>${meta.label}</span>`;
  }

  // 4. 鳴き通知バナー・卓中央ターン表示・モバイル上部チップも即時更新
  const callBanner = document.getElementById("call-highlight-banner");
  if (callBanner && meta.type === "call") {
    callBanner.classList.remove("hidden");
    callBanner.innerHTML = `<span class="action-pending-spinner" aria-hidden="true"></span> <strong>${meta.label}</strong>`;
  }

  const turnIndEl = document.getElementById("match-turn-indicator");
  if (turnIndEl) {
    turnIndEl.className = "turn-status-line ai-thinking";
    turnIndEl.textContent = `⏳ ${meta.label}`;
  }

  const mobileTip = document.getElementById("mobile-coach-mini-tip");
  if (mobileTip) {
    mobileTip.textContent = `⏳ ${meta.label}`;
    mobileTip.classList.remove("hidden");
    mobileTip.classList.add("pending-action");
  }
}

function clearPendingActionFallbackUI() {
  state.isActionPending = false;
  state.pendingActionMeta = null;
  state.skipNextOwnDiscardSfx = false;
  const userHandEl = document.getElementById("match-user-hand");
  if (userHandEl) userHandEl.classList.remove("hand-action-locked");
  const mobileTip = document.getElementById("mobile-coach-mini-tip");
  if (mobileTip) mobileTip.classList.remove("pending-action");
  if (state.matchData) {
    renderMatchView(null);
  }
}

async function startNewRound(resetMatch = false) {
  if (state.isActionPending) return;
  clearArmedTile();
  clearAutoActionTimer();
  setMobileSettingsOpen(false);
  playSFX("roundStart");
  state.riichiArmed = false;
  state.lastSeatToasts = {};
  state.manualHandOrder = [];
  state.manualHandRoundKey = "";
  state.lastAutoPlacedDrawKey = "";
  state.isActionPending = true;
  state.pendingActionMeta = { type: "new_round", label: "新しい局を準備中（AI思考中）..." };
  applyPendingActionVisuals(state.pendingActionMeta);

  const params = new URLSearchParams();
  params.set("reset_match", resetMatch ? "true" : "false");
  params.set("rule_profile", state.ruleProfile);
  params.set("yakuman_mode", state.yakumanMode ? "true" : "false");
  if (resetMatch) {
    const modeEl = document.getElementById("select-match-mode");
    const windEl = document.getElementById("select-starting-wind");
    if (modeEl) params.set("match_mode", modeEl.value);
    if (windEl) params.set("starting_wind", windEl.value);
  }
  try {
    const res = await fetch(`/api/game/new_round?${params.toString()}`, { method: "POST" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    applyMatchResponseWithAnimation(data);
  } catch (err) {
    console.error("startNewRound failed:", err);
    clearPendingActionFallbackUI();
  }
}

async function sendUserDiscard(tileId) {
  if (state.isAnimating || state.isActionPending) return;
  clearArmedTile();
  clearAutoActionTimer();
  const declareRiichi = state.riichiArmed;
  state.riichiArmed = false;

  const userHand = (state.matchData && state.matchData.players && state.matchData.players[0] && state.matchData.players[0].hand) || [];
  const tileObj = userHand.find((t) => t.id === tileId) || null;
  const lastDrawnId = state.matchData && state.matchData.last_drawn_tile ? state.matchData.last_drawn_tile.id : null;
  const isTsumogiri = lastDrawnId !== null && tileId === lastDrawnId;
  const tileName = tileObj ? tileObj.name : "選択牌";

  // 0ms 即時フィードバック（効果音＋手牌切り出し演出＋河へ仮配置＋操作ロック）
  if (declareRiichi) {
    playSFX("riichi");
  } else {
    playSFX(isTsumogiri ? "tsumogiri" : "tileDiscard");
  }
  state.skipNextOwnDiscardSfx = true;
  state.isActionPending = true;
  state.pendingActionMeta = {
    type: "discard",
    tileId,
    tileObj,
    tileName,
    declareRiichi,
    isTsumogiri,
    label: declareRiichi
      ? `リーチ（打 ${tileName}）受付済・AI思考中...`
      : `打 ${tileName} 受付済・AI思考中...`,
  };
  applyPendingActionVisuals(state.pendingActionMeta);

  try {
    const res = await fetch("/api/game/discard", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tile_id: tileId, declare_riichi: declareRiichi }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    applyMatchResponseWithAnimation(data);
  } catch (err) {
    console.error("sendUserDiscard failed:", err);
    clearPendingActionFallbackUI();
  }
}

async function sendUserTsumo() {
  if (state.isAnimating || state.isActionPending) return;
  clearArmedTile();
  clearAutoActionTimer();
  playSFX("uiClick");
  state.isActionPending = true;
  state.pendingActionMeta = { type: "tsumo", label: "ツモ和了 受付済・集計中..." };
  applyPendingActionVisuals(state.pendingActionMeta);
  try {
    const res = await fetch("/api/game/tsumo", { method: "POST" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    applyMatchResponseWithAnimation(data);
  } catch (err) {
    console.error("sendUserTsumo failed:", err);
    clearPendingActionFallbackUI();
  }
}

async function sendUserCall(action, meldTileIds = null) {
  if (state.isActionPending) return;
  // 鳴きボタンが押されたらアニメーション中であっても即時キャンセルして実行する
  clearArmedTile();
  clearAnimationTimers();
  state.hoveredCallIds = null;
  if (action === "skip") {
    playSFX("uiClick");
  } else if (action === "pon" || action === "chi" || action === "kan") {
    playSFX("call");
  } else if (action === "ron") {
    playSFX("uiClick");
  }
  const actionLabelMap = {
    pon: "ポン 受付済・処理中...",
    chi: "チー 受付済・処理中...",
    kan: "カン 受付済・処理中...",
    ron: "ロン和了 受付済・集計中...",
    skip: "スルー 受付済・AI思考中...",
  };
  state.isActionPending = true;
  state.pendingActionMeta = {
    type: "call",
    action,
    label: actionLabelMap[action] || "操作 受付済・処理中...",
  };
  applyPendingActionVisuals(state.pendingActionMeta);
  try {
    const res = await fetch("/api/game/call", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, meld_tile_ids: meldTileIds }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    applyMatchResponseWithAnimation(data);
  } catch (err) {
    console.error("sendUserCall failed:", err);
    clearPendingActionFallbackUI();
  }
}

async function sendUserSelfKan(tile34) {
  if (state.isActionPending) return;
  clearArmedTile();
  clearAnimationTimers();
  state.hoveredCallIds = null;
  playSFX("call");
  state.isActionPending = true;
  state.pendingActionMeta = { type: "self_kan", label: "カン 受付済・嶺上ツモ中..." };
  applyPendingActionVisuals(state.pendingActionMeta);
  try {
    const res = await fetch("/api/game/self_kan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tile34 }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    applyMatchResponseWithAnimation(data);
  } catch (err) {
    console.error("sendUserSelfKan failed:", err);
    clearPendingActionFallbackUI();
  }
}

// 本格日本麻雀ルール準拠の副露面子描画（誰から鳴いたかで横向き牌の位置を変える：上家=左 / 対面=中 / 下家=右）
function createMeldGroupElement(meld, ownerSeat = 0, options = {}) {
  const { className = "meld-group" } = options;
  const grp = document.createElement("div");
  grp.className = className;

  const tiles = [...(meld.tiles || [])];
  if (tiles.length === 0) return grp;

  const mType = meld.type || "pon";
  const isClosed = mType === "ankan" || meld.opened === false;

  if (isClosed) {
    // 暗槓: [裏][表][表][裏]
    tiles.forEach((t, idx) => {
      if (idx === 0 || idx === tiles.length - 1) {
        const backWrap = document.createElement("div");
        backWrap.className = "tile-wrapper meld-back-wrapper";
        const backDiv = document.createElement("div");
        backDiv.className = "meld-back-tile";
        backDiv.title = "暗槓（裏牌）";
        backWrap.appendChild(backDiv);
        grp.appendChild(backWrap);
      } else {
        grp.appendChild(createTileElement(t, { small: true }));
      }
    });
    return grp;
  }

  // 鳴き元の相対席 (3=上家:左, 2=対面:中央, 1=下家:右)
  let rel = typeof meld.from_rel === "number" ? meld.from_rel : 0;
  if (rel === 0 && typeof meld.from_seat === "number") {
    rel = (meld.from_seat - ownerSeat + 4) % 4;
  }

  const calledTileObj = meld.called_tile || null;
  let calledIdx = -1;
  if (calledTileObj && typeof calledTileObj.id === "number") {
    calledIdx = tiles.findIndex((t) => t.id === calledTileObj.id);
  }
  if (calledIdx < 0 && calledTileObj && typeof calledTileObj.tile34 === "number") {
    calledIdx = tiles.findIndex((t) => t.tile34 === calledTileObj.tile34);
  }
  if (calledIdx < 0 && rel >= 1 && rel <= 3) {
    calledIdx = 0;
  }

  let orderedItems = [];
  if (calledIdx >= 0 && rel >= 1 && rel <= 3) {
    const calledItem = tiles[calledIdx];
    const others = tiles.filter((_, i) => i !== calledIdx);
    if (rel === 3) {
      // 上家から鳴いた -> 左端に横向き
      orderedItems = [{ tile: calledItem, sideways: true }, ...others.map((t) => ({ tile: t, sideways: false }))];
    } else if (rel === 2) {
      // 対面から鳴いた -> 中央に横向き
      orderedItems = [
        { tile: others[0], sideways: false },
        { tile: calledItem, sideways: true },
        ...others.slice(1).map((t) => ({ tile: t, sideways: false })),
      ].filter((x) => x.tile);
    } else {
      // 下家から鳴いた -> 右端に横向き
      orderedItems = [...others.map((t) => ({ tile: t, sideways: false })), { tile: calledItem, sideways: true }];
    }
  } else {
    orderedItems = tiles.map((t) => ({ tile: t, sideways: false }));
  }

  const fromLabel = rel === 3 ? "上家から" : rel === 2 ? "対面から" : rel === 1 ? "下家から" : "";
  orderedItems.forEach(({ tile, sideways }) => {
    const el = createTileElement(tile, { small: true });
    if (sideways) {
      el.classList.add("meld-called-sideways");
      const inner = el.querySelector(".mj-tile");
      if (inner) {
        inner.classList.add("meld-sideways-tile");
        inner.title = `${tile.name}（${fromLabel}鳴き）`;
      }
    }
    grp.appendChild(el);
  });

  return grp;
}

function renderAiHandAndMelds(seatIdx, playerObj, activeEv, isRoundEnd, maxMeldIdx = 999) {
  const handContainer = document.getElementById(`p${seatIdx}-hand`);
  const meldsContainer = document.getElementById(`p${seatIdx}-melds`);
  if (!handContainer) return;
  handContainer.innerHTML = "";
  if (meldsContainer) meldsContainer.innerHTML = "";

  const visibleMelds = (playerObj.melds || []).filter((_, mIdx) => mIdx <= maxMeldIdx);

  // 局終了時はAIの手牌もその席の向きのままオープン表示する
  if (isRoundEnd && !state.isAnimating && playerObj.hand && playerObj.hand.length > 0) {
    playerObj.hand.forEach((t) => {
      const m = createTileElement(t, { small: true });
      m.style.transform = "scale(0.75)";
      m.style.margin = "-3px";
      handContainer.appendChild(m);
    });
  } else {
    const isActingNow = activeEv && activeEv.seat === seatIdx && activeEv.type === "discard";
    const expectedCount = Math.max(1, Math.min(13, 13 - visibleMelds.length * 3));
    const baseCount = state.isAnimating ? expectedCount : Math.max(1, Math.min(13, playerObj.hand_count || expectedCount));

    for (let i = 0; i < baseCount; i++) {
      const back = document.createElement("div");
      back.className = "ai-back-tile";
      if (isActingNow && !activeEv.is_tsumogiri && i === (activeEv.from_hand_index % baseCount)) {
        back.classList.add("tedashi-active");
        back.title = "手出し中！";
      }
      handContainer.appendChild(back);
    }

    if (isActingNow) {
      const tsumoBack = document.createElement("div");
      tsumoBack.className = "ai-back-tile tsumo-slot" + (activeEv.is_tsumogiri ? " tsumogiri-active" : "");
      tsumoBack.title = activeEv.is_tsumogiri ? "ツモ切り中！" : "ツモ牌";
      handContainer.appendChild(tsumoBack);
    }
  }

  // AIの副露（ポン・チー・カン）を鳴いた本人から見て右下位置へ（横向き鳴き牌付き）描画
  if (meldsContainer && visibleMelds.length > 0) {
    visibleMelds.forEach((m) => {
      meldsContainer.appendChild(createMeldGroupElement(m, seatIdx, { className: "ai-meld-box" }));
    });
  }
}

function buildCallActionButtons(data, containerEl, isCallReady = false) {
  const showCoachEval = state.coachEnabled && !state.blindMode && Boolean(data.call_coach_analysis);
  const callEval = showCoachEval ? data.call_coach_analysis : null;

  const findEvalFor = (action, consumeIds = null, tile34 = null) => {
    if (!callEval || !callEval.options) return null;
    if (action === "self_kan") {
      return callEval.options.find((o) => o.action === "self_kan" && o.tile34 === tile34) || null;
    }
    if (action === "chi" && consumeIds) {
      const targetKey = [...consumeIds].sort((a, b) => a - b).join(",");
      return (
        callEval.options.find(
          (o) =>
            o.action === "chi" &&
            [...(o.consume_ids || [])].sort((a, b) => a - b).join(",") === targetKey
        ) || null
      );
    }
    return callEval.options.find((o) => o.action === action) || null;
  };

  const fmtEvalTag = (evObj) => {
    if (!evObj || typeof evObj.ai_prob !== "number") return "";
    return ` [${Math.round(evObj.ai_prob)}%]`;
  };

  if (data.phase === "wait_user_discard" && !state.isAnimating) {
    if (data.can_tsumo) {
      const btnTsumo = document.createElement("button");
      btnTsumo.className = "btn btn-call-ron";
      btnTsumo.textContent = "🀄 ツモ和了！";
      btnTsumo.onclick = () => sendUserTsumo();
      containerEl.appendChild(btnTsumo);
    }
    if (data.can_riichi) {
      const ra = state.coachEnabled && !state.blindMode && data.coach_analysis ? data.coach_analysis.riichi_advice : null;
      const riichiTag = ra && typeof ra.riichi_prob === "number" ? ` [${Math.round(ra.riichi_prob)}%]` : "";
      const btnRiichi = document.createElement("button");
      btnRiichi.className = state.riichiArmed ? "btn btn-danger" : "btn btn-warning";
      btnRiichi.textContent = state.riichiArmed
        ? "⚡ リーチ宣言中（切る牌を選択）"
        : `⚡ リーチ${riichiTag}`;
      btnRiichi.onclick = () => {
        playSFX("uiClick");
        state.riichiArmed = !state.riichiArmed;
        renderMatchView();
      };
      containerEl.appendChild(btnRiichi);
    }
    if (data.self_kan_options && data.self_kan_options.length > 0) {
      data.self_kan_options.forEach((kOpt) => {
        const btnKan = document.createElement("button");
        btnKan.className = "btn btn-call-kan";
        const kLabel = kOpt.kan_type === "ankan" ? "暗槓" : "加槓";
        const kEval = findEvalFor("self_kan", null, kOpt.tile34);
        btnKan.textContent = `🔥 カン [${kLabel}: ${kOpt.tile.name}]${fmtEvalTag(kEval)}`;
        btnKan.onmouseenter = () => setHoverCallFocus(kOpt.highlight_ids || []);
        btnKan.onmouseleave = () => setHoverCallFocus(null);
        btnKan.onclick = () => sendUserSelfKan(kOpt.tile34);
        containerEl.appendChild(btnKan);
      });
    }
  } else if (isCallReady && data.pending_call) {
    const call = data.pending_call;
    if (call.can_ron) {
      const btnRon = document.createElement("button");
      btnRon.className = "btn btn-call-ron";
      btnRon.textContent = `🀄 ロン和了！（${call.discard_tile.name}）`;
      btnRon.onclick = () => sendUserCall("ron");
      containerEl.appendChild(btnRon);
    }
    if (call.can_pon) {
      const ponIds = call.pon_tiles.map((t) => t.id);
      const ponEval = findEvalFor("pon");
      const btnPon = document.createElement("button");
      btnPon.className = "btn btn-call-pon";
      btnPon.textContent = `📣 ポン（${call.discard_tile.name}）${fmtEvalTag(ponEval)}`;
      btnPon.onmouseenter = () => setHoverCallFocus(ponIds);
      btnPon.onmouseleave = () => setHoverCallFocus(null);
      btnPon.onclick = () => sendUserCall("pon", ponIds);
      containerEl.appendChild(btnPon);
    }
    if (call.can_kan) {
      const kanIds = call.kan_tiles.map((t) => t.id);
      const kanEval = findEvalFor("kan");
      const btnKan = document.createElement("button");
      btnKan.className = "btn btn-call-kan";
      btnKan.textContent = `🔥 カン（${call.discard_tile.name}）${fmtEvalTag(kanEval)}`;
      btnKan.onmouseenter = () => setHoverCallFocus(kanIds);
      btnKan.onmouseleave = () => setHoverCallFocus(null);
      btnKan.onclick = () => sendUserCall("kan", kanIds);
      containerEl.appendChild(btnKan);
    }
    if (call.can_chi && call.chi_options) {
      call.chi_options.forEach((opt) => {
        const chiIds = opt.map((t) => t.id);
        const chiEval = findEvalFor("chi", chiIds);
        const label = opt.map((t) => t.name).join("・");
        const btnChi = document.createElement("button");
        btnChi.className = "btn btn-call-chi";
        btnChi.textContent = `📣 チー（${label}）${fmtEvalTag(chiEval)}`;
        btnChi.onmouseenter = () => setHoverCallFocus(chiIds);
        btnChi.onmouseleave = () => setHoverCallFocus(null);
        btnChi.onclick = () => sendUserCall("chi", chiIds);
        containerEl.appendChild(btnChi);
      });
    }
    const skipEval = findEvalFor("skip");
    const btnSkip = document.createElement("button");
    btnSkip.className = "btn btn-outline";
    btnSkip.textContent = `⏩ スルー${fmtEvalTag(skipEval)}`;
    btnSkip.onclick = () => sendUserCall("skip");
    containerEl.appendChild(btnSkip);
  }
}

function syncMatchRulesUI() {
  const btnDesk = document.getElementById("btn-toggle-yakuman-mode");
  if (btnDesk) {
    btnDesk.classList.toggle("active-yakuman", state.yakumanMode);
    btnDesk.textContent = state.yakumanMode ? "🎰 役満配牌モード: ON (戦績外)" : "🎰 役満配牌モード: OFF";
  }
  const btnMob = document.getElementById("btn-mob-yakuman");
  if (btnMob) {
    btnMob.classList.toggle("active-yakuman", state.yakumanMode);
    btnMob.textContent = state.yakumanMode ? "🎰 役満ON" : "🎰 役満";
  }
  const chkHako = document.getElementById("toggle-rule-hakoshita");
  if (chkHako) chkHako.checked = Boolean(state.ruleOptions.hakoshita);
  const chkDySuu = document.getElementById("toggle-rule-dy-suuankou");
  if (chkDySuu) chkDySuu.checked = Boolean(state.ruleOptions.double_yakuman_suuankou_daisuushii);
  const chkDyFur = document.getElementById("toggle-rule-dy-furiten");
  if (chkDyFur) chkDyFur.checked = Boolean(state.ruleOptions.double_yakuman_furiten_13_chuuren);
}

async function syncMatchRulesToBackend(partial = null) {
  if (partial) {
    if (typeof partial.yakuman_mode === "boolean") state.yakumanMode = partial.yakuman_mode;
    if (typeof partial.hakoshita === "boolean") {
      state.ruleOptions.hakoshita = partial.hakoshita;
      localStorage.setItem("janshin_rule_hakoshita", partial.hakoshita ? "true" : "false");
    }
    if (typeof partial.double_yakuman_suuankou_daisuushii === "boolean") {
      state.ruleOptions.double_yakuman_suuankou_daisuushii = partial.double_yakuman_suuankou_daisuushii;
      localStorage.setItem("janshin_rule_dy_suuankou", partial.double_yakuman_suuankou_daisuushii ? "true" : "false");
    }
    if (typeof partial.double_yakuman_furiten_13_chuuren === "boolean") {
      state.ruleOptions.double_yakuman_furiten_13_chuuren = partial.double_yakuman_furiten_13_chuuren;
      localStorage.setItem("janshin_rule_dy_furiten", partial.double_yakuman_furiten_13_chuuren ? "true" : "false");
    }
  }
  syncMatchRulesUI();
  try {
    const payload = {
      hakoshita: state.ruleOptions.hakoshita,
      double_yakuman_suuankou_daisuushii: state.ruleOptions.double_yakuman_suuankou_daisuushii,
      double_yakuman_furiten_13_chuuren: state.ruleOptions.double_yakuman_furiten_13_chuuren,
    };
    if (partial && typeof partial.yakuman_mode === "boolean") {
      payload.yakuman_mode = state.yakumanMode;
    }
    const res = await fetch("/api/game/rules", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (res.ok && state.matchData && !state.isAnimating) {
      const updated = await res.json();
      updated.step_events = [];
      state.matchData = updated;
      renderMatchView(null);
    }
  } catch (_) {}
}

async function toggleYakumanHaipaiMode() {
  state.yakumanMode = !state.yakumanMode;
  playSFX(state.yakumanMode ? "riichi" : "uiClick");
  syncMatchRulesUI();
  await syncMatchRulesToBackend({ yakuman_mode: state.yakumanMode });
  // モード切替と同時に新規対局（役満配牌リセマラ or 通常配牌）を開始
  await startNewRound(true);
}

async function updateAiOpponents(mode = null, styles = null) {
  try {
    const res = await fetch("/api/game/opponents", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode, styles }),
    });
    if (!res.ok) return;
    const updated = await res.json();
    updated.step_events = [];
    state.matchData = updated;
    playSFX("uiClick");
    renderMatchView(null);
  } catch (_) {}
}

function closePlayerInfoPopup() {
  const pop = document.getElementById("player-info-popup");
  const bg = document.getElementById("player-info-backdrop");
  if (pop) pop.classList.add("hidden");
  if (bg) bg.classList.add("hidden");
}

function openPlayerInfoPopup(seatIdx) {
  const data = state.matchData;
  if (!data || !data.players || !data.players[seatIdx]) return;
  const p = data.players[seatIdx];
  const pop = document.getElementById("player-info-popup");
  const bg = document.getElementById("player-info-backdrop");
  const windEl = document.getElementById("pip-wind");
  const nameEl = document.getElementById("pip-name");
  const bodyEl = document.getElementById("pip-body");
  if (!pop || !bg || !bodyEl) return;

  playSFX("uiClick");
  windEl.textContent = p.seat_wind_name;
  windEl.className = "wind-badge" + (p.is_dealer ? " dealer" : "");
  nameEl.textContent = p.name;

  // 順位と自家との点差を算出
  const ranked = [...data.players].sort((a, b) => b.score - a.score);
  const rank = ranked.findIndex((x) => x.seat === p.seat) + 1;
  const userScore = data.players[0] ? data.players[0].score : 25000;
  const diff = p.score - userScore;
  const diffStr = p.seat === 0 ? "（自家）" : diff >= 0 ? `（あなたと +${diff.toLocaleString()}点）` : `（あなたと ${diff.toLocaleString()}点）`;

  const toastData = state.lastSeatToasts[seatIdx];
  let latestStr = "なし";
  if (toastData) {
    if (toastData.isMeld) {
      const mJa = { pon: "ポン", chi: "チー", daiminkan: "大明槓", ankan: "暗槓", kakan: "加槓" }[toastData.meldType] || "鳴き";
      latestStr = `📣 ${mJa}（${toastData.tileName}）`;
    } else if (toastData.isRiichi) {
      latestStr = `⚡ リーチ宣言（打 ${toastData.tileName}）`;
    } else {
      latestStr = `${toastData.isTsumogiri ? "⏩ ツモ切り" : "🔥 手出し"}（${toastData.tileName}）`;
    }
  }

  const riichiText = p.is_riichi
    ? `⚡ 立直宣言中${p.riichi_turn >= 0 ? `（${p.riichi_turn + 1}巡目）` : ""}`
    : "未立直";

  bodyEl.innerHTML = `
    <div class="pip-row">
      <span class="pip-label">点数 / 順位</span>
      <span class="pip-val"><strong>${p.score.toLocaleString()}点</strong>（現在 ${rank}位） <small style="color:#94a3b8;">${diffStr}</small></span>
    </div>
    <div class="pip-row">
      <span class="pip-label">自風 / 親番</span>
      <span class="pip-val">${p.seat_wind_name}家${p.is_dealer ? "（親）" : "（子）"}</span>
    </div>
    <div class="pip-row">
      <span class="pip-label">雀風タイプ</span>
      <span class="pip-val"><span class="tag-badge" style="color:#fde68a;">${p.ai_style_label || "プレイヤー"}</span></span>
    </div>
    ${p.ai_style_desc ? `<div class="pip-desc">${p.ai_style_desc}</div>` : ""}
    <div class="pip-row">
      <span class="pip-label">立直状態</span>
      <span class="pip-val">${riichiText}</span>
    </div>
    <div class="pip-row">
      <span class="pip-label">直近アクション</span>
      <span class="pip-val">${latestStr}（捨て牌 ${(p.discards || []).length}枚）</span>
    </div>
    <div class="pip-melds-section">
      <div class="pip-label" style="margin-bottom:4px;">副露（鳴き牌）: ${(p.melds || []).length}組</div>
      <div id="pip-melds-container" class="pip-melds-list"></div>
    </div>`;

  const meldsWrap = bodyEl.querySelector("#pip-melds-container");
  if (!p.melds || p.melds.length === 0) {
    meldsWrap.innerHTML = `<span style="color:#94a3b8; font-size:0.78rem;">門前（鳴きなし）</span>`;
  } else {
    p.melds.forEach((m) => {
      meldsWrap.appendChild(createMeldGroupElement(m, seatIdx, { className: "meld-group" }));
    });
  }

  bg.classList.remove("hidden");
  pop.classList.remove("hidden");
}

function renderMatchView(animStepIdx = null) {
  const data = state.matchData;
  if (!data) return;

  const events = data.step_events || [];
  const activeEv = animStepIdx !== null && animStepIdx >= 0 && events[animStepIdx] ? events[animStepIdx] : null;
  const isCallReady = !state.isAnimating && data.phase === "wait_user_call" && Boolean(data.pending_call);

  const maxDiscardIdxBySeat = { 0: 999, 1: 999, 2: 999, 3: 999 };
  const maxMeldIdxBySeat = { 0: 999, 1: 999, 2: 999, 3: 999 };
  const futureRiichiSeats = new Set();
  const futureCalledBySeat = { 0: new Set(), 1: new Set(), 2: new Set(), 3: new Set() };

  if (animStepIdx !== null) {
    for (let j = animStepIdx + 1; j < events.length; j++) {
      const futureEv = events[j];
      if (futureEv.type === "discard") {
        maxDiscardIdxBySeat[futureEv.seat] = Math.min(
          maxDiscardIdxBySeat[futureEv.seat],
          futureEv.discard_index - 1
        );
        if (futureEv.is_riichi) {
          futureRiichiSeats.add(futureEv.seat);
        }
      } else if (futureEv.type === "meld" && typeof futureEv.meld_index === "number") {
        maxMeldIdxBySeat[futureEv.seat] = Math.min(
          maxMeldIdxBySeat[futureEv.seat],
          futureEv.meld_index - 1
        );
        if (typeof futureEv.from_seat === "number" && typeof futureEv.called_discard_index === "number" && futureEv.called_discard_index >= 0) {
          futureCalledBySeat[futureEv.from_seat].add(futureEv.called_discard_index);
        }
      }
    }
  }

  const modePillEl = document.getElementById("match-mode-pill");
  if (modePillEl) modePillEl.textContent = data.match_mode_label || "東風戦";
  const yakumanPillEl = document.getElementById("match-yakuman-pill");
  if (yakumanPillEl) {
    const isYm = Boolean(data.yakuman_mode);
    yakumanPillEl.classList.toggle("hidden", !isYm);
    yakumanPillEl.textContent = isYm ? "🎰 役満配牌" : "";
    yakumanPillEl.title = isYm
      ? `ドパガキ向け役満配牌モード（戦績対象外）${data.yakuman_target_label ? " / 狙い目: " + data.yakuman_target_label : ""}`
      : "";
  }
  if (typeof data.yakuman_mode === "boolean") {
    state.yakumanMode = data.yakuman_mode;
  }
  if (data.rule_options) {
    state.ruleOptions = { ...state.ruleOptions, ...data.rule_options };
  }
  syncMatchRulesUI();
  const modeSelEl = document.getElementById("select-match-mode");
  if (modeSelEl && document.activeElement !== modeSelEl && data.match_mode) {
    modeSelEl.value = data.match_mode;
  }
  const windSelEl = document.getElementById("select-starting-wind");
  if (windSelEl && document.activeElement !== windSelEl && data.starting_wind) {
    windSelEl.value = data.starting_wind;
  }
  if (data.seat_ai_styles) {
    [1, 2, 3].forEach((seat) => {
      const sel = document.getElementById(`select-ai-seat-${seat}`);
      const val = data.seat_ai_styles[String(seat)];
      if (sel && document.activeElement !== sel && val) {
        sel.value = val;
      }
    });
  }

  document.getElementById("match-round-label").textContent = data.round_label;
  document.getElementById("match-honba").textContent = data.honba;
  document.getElementById("match-riichi-sticks").textContent =
    activeEv && typeof activeEv.riichi_sticks_after === "number"
      ? activeEv.riichi_sticks_after
      : data.riichi_sticks;
  document.getElementById("match-rem-tiles").textContent =
    activeEv && typeof activeEv.remaining_tiles_after === "number"
      ? activeEv.remaining_tiles_after
      : data.remaining_tiles;
  const isBlindPlaying = state.blindMode && data.phase !== "round_end";
  document.getElementById("match-ai-rate-val").textContent = isBlindPlaying ? "🎯 計測中" : `${data.ai_match_rate}%`;
  document.getElementById("coach-turn-pill").textContent = `${data.turn_count}巡目`;

  const turnIndEl = document.getElementById("match-turn-indicator");
  if (activeEv) {
    if (activeEv.type === "meld") {
      const mMap = { pon: "📣 ポン！", chi: "📣 チー！", daiminkan: "🔥 大明槓！", ankan: "🔥 暗槓！", kakan: "🔥 加槓！" };
      const mLabel = mMap[activeEv.meld_type] || "📣 鳴き！";
      turnIndEl.className = "turn-status-line ai-thinking";
      turnIndEl.textContent = `${activeEv.player_name.split(" ")[0]}: ${mLabel} (${activeEv.tile.name})`;
    } else if (activeEv.is_riichi) {
      turnIndEl.className = "turn-status-line ai-thinking";
      turnIndEl.textContent = `⚡ ${activeEv.player_name.split(" ")[0]}: リーチ宣言！(打${activeEv.tile.name})`;
    } else {
      const modeLabel = activeEv.is_tsumogiri ? "⏩ ツモ切り" : "🔥 手出し";
      turnIndEl.className = "turn-status-line ai-thinking";
      turnIndEl.textContent = `${activeEv.player_name.split(" ")[0]}: 打${activeEv.tile.name} (${modeLabel})`;
    }
  } else if (state.isAnimating) {
    turnIndEl.className = "turn-status-line ai-thinking";
    turnIndEl.textContent = "⏳ 進行中...";
  } else if (isCallReady) {
    turnIndEl.className = "turn-status-line ai-thinking";
    turnIndEl.textContent = "📣 ポン・チー・カン・ロンの選択中！";
  } else if (data.phase === "wait_user_discard") {
    turnIndEl.className = "turn-status-line";
    turnIndEl.textContent = "👉 あなたの打牌番です";
  } else if (data.match_ended) {
    turnIndEl.className = "turn-status-line";
    turnIndEl.textContent = "🏆 対局終了";
  } else {
    turnIndEl.className = "turn-status-line";
    turnIndEl.textContent = "局終了";
  }

  // ドラ表示
  const doraWrap = document.getElementById("match-dora-indicators");
  doraWrap.innerHTML = "";
  (data.dora_indicators || []).forEach((d) => {
    doraWrap.appendChild(createTileElement(d, { small: true }));
  });
  document.getElementById("match-dora-names").textContent = (data.dora_tiles || [])
    .map((t) => t.name)
    .join("・");

  let latestSeat = activeEv ? activeEv.seat : (state.isAnimating ? -1 : data.last_discard_seat);
  const isRoundEnd = !state.isAnimating && data.phase === "round_end";

  // 4人のプレイヤー情報・向き別AI手牌＆副露・トースト・4方向河を描画
  data.players.forEach((p, idx) => {
    const visibleRiichi = p.is_riichi && !futureRiichiSeats.has(idx);
    const seatBox = document.getElementById(`seat-${idx}`);
    if (seatBox && idx > 0) {
      seatBox.classList.toggle("active-turn-seat", Boolean(activeEv && activeEv.seat === idx));
      seatBox.classList.toggle("riichi-declared-seat", visibleRiichi);
    }

    const windEl = document.getElementById(`p${idx}-wind`);
    windEl.textContent = p.seat_wind_name;
    windEl.classList.toggle("dealer", p.is_dealer);
    const nameEl = document.getElementById(`p${idx}-name`);
    nameEl.textContent = p.name;
    if (p.ai_style_label) {
      nameEl.title = `雀風: ${p.ai_style_label}`;
    }
    const dispScore =
      activeEv && Array.isArray(activeEv.scores_after) && typeof activeEv.scores_after[idx] === "number"
        ? activeEv.scores_after[idx]
        : p.score;
    document.getElementById(`p${idx}-score`).textContent = dispScore.toLocaleString();
    const riichiPill = document.getElementById(`p${idx}-riichi`);
    riichiPill.classList.toggle("hidden", !visibleRiichi);
    riichiPill.classList.toggle("riichi-pulse", visibleRiichi);

    const toastEl = document.getElementById(`p${idx}-toast`);
    const toastData = state.lastSeatToasts[idx];
    if (toastEl) {
      if (toastData) {
        toastEl.classList.remove("hidden");
        if (toastData.isMeld) {
          const mJa = { pon: "ポン", chi: "チー", daiminkan: "大明槓", ankan: "暗槓", kakan: "加槓" }[toastData.meldType] || "鳴き";
          toastEl.className = "action-toast toast-tedashi";
          toastEl.textContent = `📣 ${mJa}: ${toastData.tileName}`;
        } else {
          toastEl.className =
            "action-toast " + (toastData.isTsumogiri ? "toast-tsumogiri" : "toast-tedashi");
          const prefix = toastData.isRiichi
            ? "⚡リーチ！・"
            : toastData.isTsumogiri
            ? "⏩ ツモ切り: "
            : "🔥 手出し: ";
          toastEl.textContent = `${prefix}${toastData.tileName}`;
        }
      } else {
        toastEl.classList.add("hidden");
      }
    }

    if (idx > 0) {
      renderAiHandAndMelds(idx, p, activeEv, isRoundEnd, maxMeldIdxBySeat[idx]);
    }

    const riverEl = document.getElementById(`p${idx}-river`);
    riverEl.innerHTML = "";
    // 鳴かれた牌は河から除外する（アニメーション中で「鳴かれる前のステップ」だけ一時表示）
    const visibleDiscards = [];
    (p.discards || []).forEach((d, origIdx) => {
      if (origIdx > maxDiscardIdxBySeat[idx]) return;
      if (d.called && !futureCalledBySeat[idx].has(origIdx)) return;
      visibleDiscards.push({ d, origIdx });
    });

    visibleDiscards.forEach(({ d, origIdx }, vIdx) => {
      const isLastInThisRiver = vIdx === visibleDiscards.length - 1;
      const isGlobalLatest = isLastInThisRiver && latestSeat === idx;
      const isAnimatingNow =
        activeEv && activeEv.type === "discard" && activeEv.seat === idx && activeEv.discard_index === origIdx;
      const isCallableRiverTile =
        isCallReady &&
        data.pending_call.from_seat === idx &&
        isLastInThisRiver;

      riverEl.appendChild(
        createTileElement(d.tile, {
          small: true,
          isRiverTile: true,
          riverTurn: d.turn || origIdx + 1,
          isRiichiSideways: d.is_riichi,
          isTsumogiri: d.is_tsumogiri,
          isLatestDiscard: isGlobalLatest,
          animateDiscard: Boolean(isAnimatingNow),
          isCallableDiscard: Boolean(isCallableRiverTile),
        })
      );
    });
  });

  // ユーザーの手牌とAI推奨度マップ
  const coach = data.coach_analysis;
  const candByTile34 = {};
  if (coach && coach.candidates) {
    coach.candidates.forEach((c) => {
      const key = `${c.tile.tile34}_${c.tile.aka ? 1 : 0}`;
      candByTile34[key] = c;
      if (!candByTile34[c.tile.tile34]) candByTile34[c.tile.tile34] = c;
    });
  }

  const shantenBadge = document.getElementById("match-shanten-badge");
  if (coach) {
    shantenBadge.textContent = formatShantenLabel(coach.current_shanten);
  }

  // ポン・チー・カン・ロン可能な手牌ハイライトID集合と通知バナー（該当牌が実際に切られた後のみ表示！）
  const callBanner = document.getElementById("call-highlight-banner");
  const callableHandMap = new Map();
  const handClickCallAction = new Map();

  if (isCallReady) {
    const call = data.pending_call;
    const availLabels = [];
    if (call.can_ron) availLabels.push("【ロン和了】");
    if (call.can_pon) {
      availLabels.push("【ポン】");
      const ponIds = (call.pon_tiles || []).map((t) => t.id);
      (call.pon_tiles || []).forEach((t) => {
        callableHandMap.set(t.id, "ポン材");
        handClickCallAction.set(t.id, () => sendUserCall("pon", ponIds));
      });
    }
    if (call.can_kan) {
      availLabels.push("【大明槓(カン)】");
      (call.kan_tiles || []).forEach((t) => callableHandMap.set(t.id, "カン材"));
    }
    if (call.can_chi) {
      availLabels.push("【チー】");
      (call.chi_options || []).forEach((opt) => {
        const chiIds = opt.map((t) => t.id);
        opt.forEach((t) => {
          if (!callableHandMap.has(t.id)) callableHandMap.set(t.id, "チー材");
          if (!handClickCallAction.has(t.id) && call.chi_options.length === 1) {
            handClickCallAction.set(t.id, () => sendUserCall("chi", chiIds));
          }
        });
      });
    }

    // シンプルな1行通知のみ表示（ボタンは #match-action-buttons 側の1箇所だけに統一して二重表示を防止）
    callBanner.classList.remove("hidden");
    callBanner.innerHTML = `📣 <strong>${call.discard_tile.name}</strong>：${availLabels.join("・")}`;
  } else if (
    !state.isAnimating &&
    data.phase === "wait_user_discard" &&
    data.self_kan_options &&
    data.self_kan_options.length > 0
  ) {
    const kanNames = data.self_kan_options.map((k) => `${k.tile.name}(${k.kan_type === "ankan" ? "暗槓" : "加槓"})`);
    data.self_kan_options.forEach((k) => {
      (k.highlight_ids || []).forEach((id) => callableHandMap.set(id, "カン可"));
    });
    callBanner.classList.remove("hidden");
    callBanner.innerHTML = `🔥 カン可能：<strong>${kanNames.join("・")}</strong>`;
  } else {
    callBanner.classList.add("hidden");
  }

  // ステータスバーのアクションボタン（鳴き・立直・カン・和了の唯一のボタン表示箇所）
  const actContainer = document.getElementById("match-action-buttons");
  actContainer.innerHTML = "";
  buildCallActionButtons(data, actContainer, isCallReady);

  // 手牌描画（自動理牌 ON/OFF ＋ OFF時のドラッグ＆ドロップ任意挿入対応）
  const userHandEl = document.getElementById("match-user-hand");
  userHandEl.innerHTML = "";
  userHandEl.classList.toggle("manual-sort-active", !state.autoSort && !state.isAnimating);
  const userHand = [...(data.players[0].hand || [])];
  const lastDrawnId = data.last_drawn_tile ? data.last_drawn_tile.id : null;
  const roundKey = `${data.match_id || ""}_${data.round_label || ""}_${data.honba || 0}`;
  if (state.manualHandRoundKey !== roundKey) {
    state.manualHandRoundKey = roundKey;
    state.manualHandOrder = userHand.map((t) => t.id);
    state.lastAutoPlacedDrawKey = "";
  }

  let orderedHand;
  if (state.autoSort) {
    if (lastDrawnId !== null) {
      const withoutDrawn = userHand.filter((t) => t.id !== lastDrawnId);
      const drawnObj = userHand.find((t) => t.id === lastDrawnId);
      orderedHand = state.isAnimating ? withoutDrawn : drawnObj ? [...withoutDrawn, drawnObj] : userHand;
    } else {
      orderedHand = userHand;
    }
    state.manualHandOrder = orderedHand.map((t) => t.id);
  } else {
    // 自動理牌OFF: 現在の並び順を維持し、新規ツモ牌だけ初回に右端へ追加・ドラッグで動かした位置は保持する
    const byId = new Map(userHand.map((t) => [t.id, t]));
    const kept = [];
    for (const tid of state.manualHandOrder) {
      if (byId.has(tid) && !(state.isAnimating && tid === lastDrawnId)) {
        kept.push(byId.get(tid));
        byId.delete(tid);
      }
    }
    const remaining = Array.from(byId.values()).filter((t) => !(state.isAnimating && t.id === lastDrawnId));
    const nonDrawnNew = remaining.filter((t) => t.id !== lastDrawnId);
    const drawnNew = remaining.find((t) => t.id === lastDrawnId);
    orderedHand = [...kept, ...nonDrawnNew];
    if (drawnNew) orderedHand.push(drawnNew);

    const drawPlacementKey = !state.isAnimating && lastDrawnId !== null ? `${roundKey}_${data.turn_count}_${lastDrawnId}` : "";
    if (drawPlacementKey && state.lastAutoPlacedDrawKey !== drawPlacementKey) {
      state.lastAutoPlacedDrawKey = drawPlacementKey;
      const idxD = orderedHand.findIndex((t) => t.id === lastDrawnId);
      if (idxD >= 0 && idxD !== orderedHand.length - 1) {
        const [dObj] = orderedHand.splice(idxD, 1);
        orderedHand.push(dObj);
      }
    }
    state.manualHandOrder = orderedHand.map((t) => t.id);
  }
  const sortedHand = orderedHand;

  const allowedRiichiSet = new Set(data.riichi_discard_ids || []);
  const userIsRiichi = Boolean(data.players[0].is_riichi);

  const effectiveCoach = state.coachEnabled && !state.blindMode;

  sortedHand.forEach((tile, idx) => {
    const key = `${tile.tile34}_${tile.aka ? 1 : 0}`;
    const cand = candByTile34[key] || candByTile34[tile.tile34];
    const isTsumoTile =
      !state.isAnimating &&
      lastDrawnId !== null &&
      idx === sortedHand.length - 1 &&
      (state.autoSort || tile.id === lastDrawnId);
    const isBest =
      !state.isAnimating &&
      effectiveCoach &&
      data.phase === "wait_user_discard" &&
      cand &&
      cand.rank === 1;

    const canDiscardClick =
      !state.isAnimating &&
      data.phase === "wait_user_discard" &&
      (!userIsRiichi || tile.id === lastDrawnId) &&
      (!state.riichiArmed || allowedRiichiSet.has(tile.id));

    const isCallableHand = callableHandMap.has(tile.id);
    const directCallFn = handClickCallAction.get(tile.id) || null;

    let tileClickHandler = null;
    if (canDiscardClick) {
      tileClickHandler = (t) => sendUserDiscard(t.id);
    } else if (isCallReady && directCallFn) {
      tileClickHandler = () => directCallFn();
    }

    const el = createTileElement(tile, {
      clickable: Boolean(tileClickHandler),
      showAiBar: !state.isAnimating && effectiveCoach && data.phase === "wait_user_discard" && !userIsRiichi,
      aiCandidate: cand,
      isTsumoGap: isTsumoTile,
      isCallableHand,
      callableLabel: callableHandMap.get(tile.id) || "",
      highlightBest: isBest && !userIsRiichi,
      onClick: tileClickHandler,
    });
    el.dataset.handTileId = String(tile.id);
    // リーチ中はアニメーション中およびロン待ち中も手牌13枚を暗く維持し、AIがアガリ牌を切る前に暗転解除されてネタバレするのを防止
    const isRiichiLockedTile =
      userIsRiichi &&
      (state.isAnimating || data.phase !== "round_end") &&
      (state.isAnimating || data.phase !== "wait_user_discard" || tile.id !== lastDrawnId);
    if ((state.riichiArmed && !allowedRiichiSet.has(tile.id)) || isRiichiLockedTile) {
      el.style.opacity = "0.45";
    }
    if (!state.autoSort && !state.isAnimating) {
      attachManualHandDrag(el, tile.id, userHandEl);
    }
    userHandEl.appendChild(el);
  });

  // 副露（ポン・チー・カン）を自家から見て右下へ横向き鳴き牌付きで描画
  const meldsEl = document.getElementById("match-user-melds");
  meldsEl.innerHTML = "";
  (data.players[0].melds || []).forEach((m) => {
    meldsEl.appendChild(createMeldGroupElement(m, 0, { className: "meld-group" }));
  });

  // リアルタイムAIコーチサイドバー＆6大悩みポイント別アドバイス描画
  const commBox = document.getElementById("coach-commentary");
  const callCoachBox = document.getElementById("coach-call-box");
  const riichiBox = document.getElementById("coach-riichi-box");
  const focusContainer = document.getElementById("coach-focus-advices");
  const tbody = document.querySelector("#match-candidates-table tbody");
  tbody.innerHTML = "";

  if (state.blindMode && data.phase !== "round_end") {
    commBox.innerHTML = "🎯 <strong>ブラインド実力計測モード稼働中！</strong><br>対局中はAIのヒント・一致率を完全に非表示にしています。局終了後にNAGA風の悪手トップ3分析と原因診断が表示され、統合カルテに自動保存されます。";
    if (callCoachBox) callCoachBox.classList.add("hidden");
    riichiBox.classList.add("hidden");
    if (focusContainer) focusContainer.innerHTML = "";
  } else if (!state.coachEnabled) {
    commBox.innerHTML = "🔒 <strong>AIリアルタイムコーチは現在OFFです。</strong><br>自力で打牌を選択して対局を進めましょう（局終了後にAI一致率と振り返りが表示されます）。";
    if (callCoachBox) callCoachBox.classList.add("hidden");
    riichiBox.classList.add("hidden");
    if (focusContainer) focusContainer.innerHTML = "";
  } else {
    // チー・ポン・カン・暗槓/加槓のリアルタイムAI評価値パネル
    const callEval = !state.isAnimating ? data.call_coach_analysis : null;
    if (callCoachBox) {
      if (callEval && callEval.options && callEval.options.length > 0) {
        const rowsHtml = callEval.options
          .map((opt, idx) => {
            const evSign = opt.ev_diff > 0 ? `+${opt.ev_diff}` : `${opt.ev_diff}`;
            const isTop = idx === 0;
            return `
              <div class="coach-call-row ${isTop ? "top-choice" : ""}">
                <span class="coach-call-label">${isTop ? "★ " : ""}${opt.label}</span>
                <div class="prob-bar-inline" style="flex:1; max-width:140px;">
                  <div class="prob-bar-track"><div class="prob-bar-fill" style="width:${Math.min(100, opt.ai_prob)}%"></div></div>
                  <span><strong>${opt.ai_prob}%</strong></span>
                </div>
                <span class="coach-call-ev">EV ${evSign}</span>
              </div>`;
          })
          .join("");
        callCoachBox.innerHTML = `
          <div class="coach-call-title">📣 ${callEval.kind === "self_kan" ? "カン判断 AI評価値" : "鳴き（チー・ポン・カン）AI評価値"}</div>
          <div class="coach-call-summary">${formatMarkdownBold(callEval.summary)}</div>
          <div class="coach-call-list">${rowsHtml}</div>`;
        callCoachBox.classList.remove("hidden");
      } else {
        callCoachBox.classList.add("hidden");
      }
    }

    if (coach) {
      commBox.innerHTML = formatMarkdownBold(coach.commentary);
      renderFocusAdvices(coach.focus_advices || [], "coach-focus-advices");

      if (coach.riichi_advice) {
        const ra = coach.riichi_advice;
        const rEv = typeof ra.riichi_ev_diff === "number" ? ra.riichi_ev_diff : Math.round((ra.riichi_prob - ra.dama_prob) * 2.5);
        const dEv = typeof ra.dama_ev_diff === "number" ? ra.dama_ev_diff : -rEv;
        const fmtEv = (v) => (v > 0 ? `+${v}` : `${v}`);
        riichiBox.classList.remove("hidden");
        riichiBox.innerHTML = `
          <div class="coach-call-title" style="color:#fde047;">⚡ リーチする・しない AI評価値</div>
          <div class="coach-call-list" style="margin-bottom:6px;">
            <div class="coach-call-row ${ra.recommend_riichi ? "top-choice" : ""}">
              <span class="coach-call-label">${ra.recommend_riichi ? "★ " : ""}⚡ リーチする</span>
              <div class="prob-bar-inline" style="flex:1; max-width:130px;">
                <div class="prob-bar-track"><div class="prob-bar-fill" style="width:${Math.min(100, ra.riichi_prob)}%"></div></div>
                <span><strong>${ra.riichi_prob}%</strong></span>
              </div>
              <span class="coach-call-ev">EV ${fmtEv(rEv)}</span>
            </div>
            <div class="coach-call-row ${!ra.recommend_riichi ? "top-choice" : ""}">
              <span class="coach-call-label">${!ra.recommend_riichi ? "★ " : ""}🤫 リーチしない（ダマ）</span>
              <div class="prob-bar-inline" style="flex:1; max-width:130px;">
                <div class="prob-bar-track"><div class="prob-bar-fill" style="width:${Math.min(100, ra.dama_prob)}%"></div></div>
                <span><strong>${ra.dama_prob}%</strong></span>
              </div>
              <span class="coach-call-ev">EV ${fmtEv(dEv)}</span>
            </div>
          </div>
          <div style="font-size:0.78rem; color:#fef3c7;">${ra.reason}</div>`;
      } else {
        riichiBox.classList.add("hidden");
      }

      (coach.candidates || []).slice(0, 8).forEach((c) => {
        const tr = document.createElement("tr");
        if (c.rank === 1) tr.className = "row-best";
        const tagsHtml = (c.tags || []).map((tg) => `<span class="tag-badge">${tg}</span>`).join("");
        tr.innerHTML = `
          <td><strong>${c.tile.name}</strong></td>
          <td>
            <div class="prob-bar-inline">
              <div class="prob-bar-track"><div class="prob-bar-fill" style="width:${Math.min(100, c.ai_prob)}%"></div></div>
              <span>${c.ai_prob}%</span>
            </div>
            <div>${tagsHtml}</div>
          </td>
          <td>${c.shanten_after === 0 ? "聴牌" : c.shanten_after + "向聴"}</td>
          <td>${c.ukeire_types}種${c.ukeire_count}枚</td>
          <td>${c.shanten_after <= 1 ? c.good_shape_rate + "%" : "-"}</td>
          <td title="${c.safety.detail_reason || ""}">${c.safety.danger_pct}% <span class="tag-badge">${c.safety.safety_tag}</span></td>`;
        tbody.appendChild(tr);
      });
    }
  }

  const mobileTip = document.getElementById("mobile-coach-mini-tip");
  if (mobileTip) {
    mobileTip.classList.remove("pending-action");
    const callEval = !state.isAnimating ? data.call_coach_analysis : null;
    if (state.blindMode && data.phase !== "round_end") {
      mobileTip.textContent = "🎯 ブラインド計測中";
      mobileTip.classList.remove("hidden");
    } else if (state.coachEnabled && callEval) {
      mobileTip.textContent = `🤖 ${callEval.kind === "self_kan" ? "カン" : "鳴き"}AI推奨: ${callEval.recommended_label} (${Math.round(callEval.recommended_prob)}%)`;
      mobileTip.classList.remove("hidden");
    } else if (state.coachEnabled && coach && coach.best_choice && coach.best_choice.tile) {
      const bc = coach.best_choice;
      const ra = coach.riichi_advice;
      const riichiTag = ra
        ? ` ｜ ⚡立直${Math.round(ra.riichi_prob)}%/ダマ${Math.round(ra.dama_prob)}%`
        : "";
      mobileTip.textContent = `🤖 打${bc.tile.name}(${bc.ai_prob}%)${riichiTag}`;
      mobileTip.classList.remove("hidden");
    } else {
      mobileTip.classList.add("hidden");
    }
  }

  // ログ描画
  const logsList = document.getElementById("match-logs-list");
  logsList.innerHTML = "";
  (data.action_logs || []).slice().reverse().forEach((log) => {
    const li = document.createElement("li");
    li.textContent = log;
    logsList.appendChild(li);
  });

  // 局終了結果＆対局終了・牌譜検討/AI出力パネル描画
  const resCard = document.getElementById("match-round-result");
  if (!state.isAnimating && data.phase === "round_end" && data.round_result) {
    resCard.classList.remove("hidden");
    const rr = data.round_result;
    let headerHtml = "";
    if (rr.type === "draw") {
      headerHtml = `<h3>🌊 ${rr.round_label || data.round_label} 流局（荒牌平局） - 今局のあなたのAI一致率: ${data.ai_match_rate}%</h3>`;
    } else {
      const winTypeText = rr.type === "tsumo" ? "ツモ和了" : `ロン和了${rr.loser_name ? `（放銃: ${rr.loser_name}）` : ""}`;
      const rankBadgeHtml = rr.score_rank_label
        ? `<span class="win-rank-badge ${rr.score_rank_label.includes("役満") ? "is-yakuman" : ""}">${rr.score_rank_label}</span>`
        : "";
      const yakuListHtml = (rr.yaku || [])
        .map((y) => {
          const isYm = Number(y.han) >= 13;
          const isUra = y.name_en === "Ura Dora" || y.name === "裏ドラ";
          const isDora = y.name_en === "Dora" || y.name_en === "Aka Dora" || y.name === "ドラ" || y.name === "赤ドラ";
          const hanText = isYm ? (Number(y.han) >= 26 ? "W役満" : "役満") : `${y.han}翻`;
          const cls = isYm ? "yaku-ym" : isUra ? "yaku-ura" : isDora ? "yaku-dora" : "";
          return `<div class="win-yaku-item ${cls}"><span class="win-yaku-name">${y.name}</span><span class="win-yaku-han">${hanText}</span></div>`;
        })
        .join("");

      const doraNames = (rr.dora_tiles || data.dora_tiles || []).map((t) => t.name).join("・");
      const uraNames = (rr.ura_dora_tiles || []).map((t) => t.name).join("・");
      const uraHit = (rr.yaku || []).some((y) => y.name_en === "Ura Dora" || y.name === "裏ドラ");

      const pNames = rr.player_names || (data.players || []).map((p) => p.name);
      const deltasHtml = (rr.score_deltas || [])
        .map((delta, sIdx) => {
          if (delta === 0) return "";
          const sign = delta > 0 ? "+" : "";
          const nm = (pNames[sIdx] || `席${sIdx}`).split(" ")[0];
          return `<span class="win-delta-chip ${delta > 0 ? "delta-plus" : "delta-minus"}">${nm} ${sign}${delta.toLocaleString()}</span>`;
        })
        .filter(Boolean)
        .join("");

      headerHtml = `
        <div class="win-result-hero">
          <div class="win-result-header-row">
            <h3 class="win-result-title">🎊 ${rr.round_label || data.round_label}：${rr.winner_name} の ${winTypeText}</h3>
            <div class="win-result-score-pill">
              ${rankBadgeHtml}
              <span class="win-han-fu">${rr.han}翻${rr.fu}符</span>
              <strong class="win-total-pts">${rr.total_points.toLocaleString()}点</strong>
            </div>
          </div>

          <div class="win-hand-showcase">
            <div class="win-showcase-label">和了手牌 ＆ アガリ牌（${rr.type === "tsumo" ? "ツモ" : "ロン"}）</div>
            <div class="win-hand-tiles-row" id="rr-win-hand-tiles"></div>
          </div>

          <div class="win-dora-row">
            <div class="win-dora-group">
              <span class="win-dora-label">ドラ表示</span>
              <div class="win-dora-tiles" id="rr-win-dora-tiles"></div>
              ${doraNames ? `<span class="win-dora-meta">→ ${doraNames}</span>` : ""}
            </div>
            <div class="win-dora-group ${uraHit ? "ura-hit-glow" : ""}">
              <span class="win-dora-label">裏ドラ表示</span>
              <div class="win-dora-tiles" id="rr-win-ura-tiles"></div>
              ${
                rr.winner_is_riichi
                  ? `<span class="win-dora-meta">→ ${uraNames || "-"}${uraHit ? " ✨乗った!" : ""}</span>`
                  : `<span class="win-dora-meta muted">（リーチなし）</span>`
              }
            </div>
          </div>

          <div class="win-yaku-section">
            <div class="win-showcase-label">成立役一覧</div>
            <div class="win-yaku-grid">${yakuListHtml}</div>
          </div>

          ${deltasHtml ? `<div class="win-deltas-row">${deltasHtml}</div>` : ""}
        </div>`;
    }

    const allRevs = rr.reviews || [];
    const rg = rr.round_grade || {
      overall_score: data.ai_match_rate,
      grade: data.ai_match_rate >= 85 ? "S" : data.ai_match_rate >= 70 ? "A" : "B",
      grade_color: "#38bdf8",
      comment: "",
      discard_score: data.ai_match_rate,
      meld_score: null,
      exact_match_rate: data.ai_match_rate,
      good_rate: data.ai_match_rate,
      meld_match_rate: null,
      total_decisions: allRevs.length,
      discard_count: allRevs.length,
      meld_count: (rr.meld_reviews || []).length,
      blunders: allRevs.filter((r) => r.severity === "blunder").length,
      avg_ev_loss: allRevs.length > 0 ? Number((allRevs.reduce((acc, r) => acc + (r.ev_loss || 0), 0) / allRevs.length).toFixed(1)) : 0.0,
    };

    const notableList =
      rr.notable_mistakes && rr.notable_mistakes.length > 0
        ? rr.notable_mistakes
        : (rr.worst_plays || allRevs.filter((r) => !r.is_match && r.ev_loss >= 15).slice(0, 4)).map((x) => ({
            ...x,
            kind: x.kind || "discard",
          }));
    state.lastRoundMistakes = notableList;

    const meldScoreChip =
      rg.meld_count > 0 && rg.meld_score !== null
        ? `<span class="rg-chip">鳴き評価 <strong>${rg.meld_score}点</strong> (一致 ${rg.meld_match_rate}% / ${rg.meld_count}回)</span>`
        : `<span class="rg-chip">鳴き機会 <strong>なし</strong></span>`;

    let reviewHtml = `
      <div class="round-grade-card">
        <div class="round-grade-top">
          <div class="round-grade-badge" style="border-color:${rg.grade_color}; color:${rg.grade_color};">
            <span class="rg-rank">${rg.grade}</span>
            <span class="rg-score">${rg.overall_score}点</span>
          </div>
          <div class="round-grade-meta">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
              <strong>📝 局後AI総合評価レポート（打牌${rg.discard_count}巡＋鳴き${rg.meld_count}回）</strong>
              ${data.yakuman_mode
                ? '<span class="yakuman-mode-pill">🎰 役満配牌モード（戦績対象外）</span>'
                : '<span class="sev-badge optimal">✓ 統合カルテ保存済</span>'}
            </div>
            <div class="round-grade-chips">
              <span class="rg-chip">打牌評価 <strong>${rg.discard_score}点</strong></span>
              ${meldScoreChip}
              <span class="rg-chip">最善一致 <strong>${rg.exact_match_rate}%</strong></span>
              <span class="rg-chip">良手率 <strong>${rg.good_rate}%</strong></span>
              <span class="rg-chip">平均EVロス <strong>-${rg.avg_ev_loss}</strong></span>
              <span class="rg-chip">大悪手 <strong style="color:${rg.blunders > 0 ? "#fda4af" : "#6ee7b7"};">${rg.blunders}回</strong></span>
            </div>
            ${rg.comment ? `<div class="rg-comment">${rg.comment}</div>` : ""}
          </div>
        </div>`;

    if (notableList.length === 0) {
      reviewHtml += `<p style="color:#6ee7b7; margin-top:8px; font-size:0.86rem;">✨ 素晴らしい内容です！大きな期待値ロスのある打牌・鳴きミスはありませんでした。</p>`;
    } else {
      reviewHtml += `
        <div style="margin-top:8px; font-size:0.78rem; color:#fde68a;">👇 悪手・疑問手をタップすると、その瞬間の局面・手牌・全候補の評価値を再現表示します</div>
        <div style="margin-top:6px; display:flex; flex-direction:column; gap:6px;">`;
      notableList.forEach((d, idx) => {
        const sevLabel = d.severity === "blunder" ? "大悪手" : d.severity === "mistake" ? "疑問手" : "次点";
        const isMeld = d.kind === "meld";
        const summaryLine = isMeld
          ? `<strong>${d.turn}巡目 [鳴き判断]:</strong> あなた <strong>[${d.user_action_label}]</strong> ➔ AI推奨 <strong>[${d.best_action_label}]</strong> (EVロス -${d.ev_loss})`
          : `<strong>${d.turn}巡目 [打牌]:</strong> あなた <strong>[打${d.chosen_tile.name}]</strong> ➔ AI最善 <strong>[打${d.best_tile.name}]</strong> (EVロス -${d.ev_loss})`;
        const reasonTxt = isMeld ? (d.reason || d.summary || "") : (d.diagnosis_reason || "");
        reviewHtml += `
          <button type="button" class="mistake-review-card sev-border-${d.severity || "mistake"}" onclick="openMistakeReplayModal(${idx})">
            <div class="mrc-top">
              <div>
                <span class="sev-badge ${d.severity || "mistake"}">#${idx + 1} ${sevLabel}</span>
                <span class="tag-badge">${isMeld ? "鳴き判断" : d.mistake_label || "牌効率"}</span>
                ${summaryLine}
              </div>
              <span class="mrc-open-pill">🔍 局面再現 ➔</span>
            </div>
            ${reasonTxt ? `<div class="mrc-reason">${formatMarkdownBold(reasonTxt)}</div>` : ""}
          </button>`;
      });
      reviewHtml += `</div>`;
    }
    reviewHtml += `</div>`;

    // 対局終了（東風戦/半荘戦 完走 or トビ終了）の最終成績＆牌譜出力ボックス
    let matchEndHtml = "";
    if (data.match_ended && data.match_summary) {
      const ms = data.match_summary;
      const rowsHtml = (ms.rankings || [])
        .map((rk) => {
          const medal = rk.rank === 1 ? "🥇" : rk.rank === 2 ? "🥈" : rk.rank === 3 ? "🥉" : "4位";
          const ptSign = rk.pt >= 0 ? "+" : "";
          return `
            <tr class="${rk.is_user ? "user-row" : ""}">
              <td>${medal} ${rk.rank}位</td>
              <td>${rk.name}</td>
              <td>${rk.score.toLocaleString()}点</td>
              <td style="color:${rk.pt >= 0 ? "#6ee7b7" : "#fda4af"};">${ptSign}${rk.pt} pt</td>
            </tr>`;
        })
        .join("");
      matchEndHtml = `
        <div class="match-end-box">
          <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
            <h3 style="margin:0; color:#fde047;">🏆 対局終了（${ms.match_mode_label}・全${ms.total_rounds}局 ｜ ${ms.starting_wind_label}）</h3>
            <span class="tag-badge">通算AI一致率 ${ms.ai_match_rate}% ｜ 平均EVロス ${ms.avg_ev_loss} ｜ 大悪手 ${ms.blunders}回</span>
          </div>
          <table class="match-standings-table">
            <thead><tr><th>順位</th><th>プレイヤー</th><th>最終点棒</th><th>ウマ込ポイント</th></tr></thead>
            <tbody>${rowsHtml}</tbody>
          </table>
          <div style="margin-top:12px; display:flex; gap:8px; flex-wrap:wrap;">
            <button class="btn btn-primary" onclick="openPaifuModal('current')">🔍 この対局を牌譜検討する（全巡AI解析）</button>
            <button class="btn btn-secondary" onclick="exportPaifu('tenhou', 'current')">📥 天鳳6 JSON出力 (NAGA / Mortal対応)</button>
            <button class="btn btn-secondary" onclick="exportPaifu('mjai', 'current')">📥 MJAI JSONL出力 (Mortal / Akochan対応)</button>
            <button class="btn btn-outline" onclick="exportPaifu('janshin', 'current')">💾 検討用JSON保存</button>
          </div>
        </div>`;
    }

    const actionBtnsHtml = data.match_ended
      ? `
        <button class="btn btn-primary" onclick="startNewRound(true)">🆕 新しい対局を始める</button>
        <button class="btn btn-secondary" onclick="switchTab('dashboard')">📊 統合カルテで弱点推移を見る</button>`
      : `
        <button class="btn btn-primary" onclick="startNewRound(false)">▶️ 次の局へ進む</button>
        <button class="btn btn-outline" onclick="openPaifuModal('current')">📼 ここまでの牌譜を検討・出力</button>
        <button class="btn btn-secondary" onclick="switchTab('dashboard')">📊 統合カルテで弱点推移を見る</button>`;

    resCard.innerHTML = `
      ${headerHtml}
      ${reviewHtml}
      ${matchEndHtml}
      <div style="margin-top:12px; display:flex; gap:10px; flex-wrap:wrap;">
        ${actionBtnsHtml}
      </div>`;

    // 和了結果の手牌・アガリ牌・副露・ドラ表示牌・裏ドラ表示牌をSVG牌で描画
    if (rr.type !== "draw") {
      const winHandRow = document.getElementById("rr-win-hand-tiles");
      if (winHandRow) {
        (rr.winner_hand || []).forEach((t) => {
          winHandRow.appendChild(createTileElement(t, { small: true }));
        });
        if (rr.win_tile) {
          const winSlot = document.createElement("div");
          winSlot.className = "win-tile-highlight-slot";
          const winBadge = document.createElement("span");
          winBadge.className = "win-tile-tag";
          winBadge.textContent = rr.type === "tsumo" ? "ツモ" : "ロン";
          winSlot.appendChild(winBadge);
          winSlot.appendChild(createTileElement(rr.win_tile, { small: true }));
          winHandRow.appendChild(winSlot);
        }
        const wMelds = rr.winner_melds || [];
        if (wMelds.length > 0) {
          const meldsWrap = document.createElement("div");
          meldsWrap.className = "win-res-melds-wrap";
          wMelds.forEach((m) => {
            meldsWrap.appendChild(createMeldGroupElement(m, rr.winner_seat || 0, { className: "win-res-meld-group" }));
          });
          winHandRow.appendChild(meldsWrap);
        }
      }

      const doraRowEl = document.getElementById("rr-win-dora-tiles");
      if (doraRowEl) {
        const dInds = rr.dora_indicators || data.dora_indicators || [];
        dInds.forEach((d) => {
          doraRowEl.appendChild(createTileElement(d, { small: true }));
        });
      }

      const uraRowEl = document.getElementById("rr-win-ura-tiles");
      if (uraRowEl && rr.winner_is_riichi) {
        (rr.ura_dora_indicators || []).forEach((u) => {
          uraRowEl.appendChild(createTileElement(u, { small: true }));
        });
      }
    }
    refreshMistakeBadge();
  } else {
    resCard.classList.add("hidden");
  }
}

// ==================== 手動理牌ドラッグ＆ドロップ並び替え（マウス＆タッチ両対応） ====================
function attachManualHandDrag(wrapperEl, tileId, containerEl) {
  wrapperEl.addEventListener("pointerdown", (downEv) => {
    if (state.autoSort || state.isAnimating) return;
    if (downEv.button !== undefined && downEv.button !== 0) return;

    const startX = downEv.clientX;
    const startY = downEv.clientY;
    const pointerId = downEv.pointerId;
    let isDragging = false;
    let ghostEl = null;
    let currentInsertIdx = -1;

    const clearIndicators = () => {
      containerEl.querySelectorAll(".tile-wrapper").forEach((w) => {
        w.classList.remove("drop-insert-left", "drop-insert-right");
      });
    };

    const computeInsertIndex = (clientX) => {
      const items = Array.from(containerEl.querySelectorAll(".tile-wrapper"));
      if (items.length === 0) return 0;
      let idx = items.length;
      for (let i = 0; i < items.length; i++) {
        const rect = items[i].getBoundingClientRect();
        const midX = rect.left + rect.width / 2;
        if (clientX < midX) {
          idx = i;
          break;
        }
      }
      clearIndicators();
      if (idx < items.length) {
        items[idx].classList.add("drop-insert-left");
      } else {
        items[items.length - 1].classList.add("drop-insert-right");
      }
      return idx;
    };

    const onMove = (moveEv) => {
      if (moveEv.pointerId !== pointerId) return;
      const dx = moveEv.clientX - startX;
      const dy = moveEv.clientY - startY;
      if (!isDragging) {
        const threshold = moveEv.pointerType === "touch" ? 10 : 7;
        if (Math.hypot(dx, dy) < threshold) return;
        isDragging = true;
        clearArmedTile();
        state.suppressTileClickUntil = Date.now() + 450;
        wrapperEl.classList.add("dragging-source");
        try {
          wrapperEl.setPointerCapture(pointerId);
        } catch (_) {}

        const tileNode = wrapperEl.querySelector(".mj-tile");
        if (tileNode) {
          const rect = tileNode.getBoundingClientRect();
          ghostEl = tileNode.cloneNode(true);
          ghostEl.className = "mj-tile drag-tile-ghost";
          ghostEl.style.width = `${rect.width}px`;
          ghostEl.style.height = `${rect.height}px`;
          document.body.appendChild(ghostEl);
        }
      }

      if (ghostEl) {
        ghostEl.style.left = `${moveEv.clientX}px`;
        ghostEl.style.top = `${moveEv.clientY - 12}px`;
      }
      currentInsertIdx = computeInsertIndex(moveEv.clientX);
    };

    const cleanup = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onEnd);
      window.removeEventListener("pointercancel", onCancel);
      wrapperEl.classList.remove("dragging-source");
      clearIndicators();
      if (ghostEl) {
        ghostEl.remove();
        ghostEl = null;
      }
    };

    const onCancel = (ev) => {
      if (ev.pointerId !== pointerId) return;
      cleanup();
    };

    const onEnd = (upEv) => {
      if (upEv.pointerId !== pointerId) return;
      const wasDragging = isDragging;
      const dropIdx = currentInsertIdx;
      cleanup();

      if (wasDragging && dropIdx >= 0) {
        state.suppressTileClickUntil = Date.now() + 320;
        const order = [...state.manualHandOrder];
        const fromIdx = order.indexOf(tileId);
        if (fromIdx >= 0) {
          order.splice(fromIdx, 1);
          let targetIdx = dropIdx;
          if (fromIdx < targetIdx) targetIdx -= 1;
          targetIdx = Math.max(0, Math.min(order.length, targetIdx));
          if (targetIdx !== fromIdx) {
            order.splice(targetIdx, 0, tileId);
            state.manualHandOrder = order;
            playSFX("tileTap");
            renderMatchView(null);
          }
        }
      }
    };

    window.addEventListener("pointermove", onMove, { passive: true });
    window.addEventListener("pointerup", onEnd);
    window.addEventListener("pointercancel", onCancel);
  });
}

// ==================== 局後悪手・疑問手 局面再現モーダル ====================
function closeMistakeReplayModal() {
  const modal = document.getElementById("mistake-replay-modal");
  const bg = document.getElementById("mistake-replay-backdrop");
  if (modal) modal.classList.add("hidden");
  if (bg) bg.classList.add("hidden");
}

window.openMistakeReplayModal = function (mistakeIdx) {
  const item = (state.lastRoundMistakes || [])[mistakeIdx];
  if (!item) return;

  const modal = document.getElementById("mistake-replay-modal");
  const bg = document.getElementById("mistake-replay-backdrop");
  const titleEl = document.getElementById("mr-title");
  const subEl = document.getElementById("mr-subtitle");
  const bodyEl = document.getElementById("mr-body");
  if (!modal || !bg || !bodyEl) return;

  playSFX("uiClick");
  const isMeld = item.kind === "meld";
  const sevLabel = item.severity === "blunder" ? "大悪手" : item.severity === "mistake" ? "疑問手" : "次点";
  titleEl.textContent = `🔍 ${item.round_label || ""} ${item.turn}巡目：${isMeld ? "鳴き判断" : "打牌"}の局面再現`;
  subEl.textContent = `${sevLabel} ｜ ${isMeld ? "鳴き判断" : item.mistake_label || "牌効率"} ｜ EVロス -${item.ev_loss} ｜ 評価スコア ${item.score != null ? item.score + "点" : "-"}`;

  const doraNames = (item.dora_tiles || []).map((t) => t.name).join("・") || "-";
  const opps = item.opponents_snapshot || [];
  const seatObj = (s) => opps.find((o) => o.seat === s) || { seat: s, name: "", wind: "", score: 25000, is_riichi: false, discards: [], melds: [] };
  const p0 = seatObj(0);
  const p1 = seatObj(1);
  const p2 = seatObj(2);
  const p3 = seatObj(3);

  const seatMiniHeader = (op) => `
    <div class="mr-seat-head">
      <span class="wind-badge">${op.wind || ""}</span>
      <span class="mr-seat-name">${op.name || ""}</span>
      <span class="mr-seat-score">${(op.score || 0).toLocaleString()}</span>
      ${op.is_riichi ? '<span class="riichi-pill">立直</span>' : ""}
    </div>`;

  // 1. 対局画面と同じ実戦4方向ミニ麻雀卓レイアウト（4家の河・盤面四隅の副露・中央ドラ表示牌・自家の手牌）
  let html = `
    <div class="mr-mini-board">
      <!-- 上段：左上(対家副露) ｜ 上(対家ヘッダ＆河) ｜ 右上(下家副露) -->
      <div class="mr-board-row-3col">
        <div class="mr-corner-meld" title="対家の副露">
          <div class="mr-corner-label">対家副露</div>
          <div class="mr-seat-melds" id="mr-melds-2"></div>
        </div>
        <div class="mr-board-seat mr-board-top">
          ${seatMiniHeader(p2)}
          <div class="mr-river-box" id="mr-river-2"></div>
        </div>
        <div class="mr-corner-meld" title="下家の副露">
          <div class="mr-corner-label">下家副露</div>
          <div class="mr-seat-melds" id="mr-melds-1"></div>
        </div>
      </div>

      <!-- 中段：上家 (左) ｜ 中央卓盤（局・巡目・ドラ表示牌） ｜ 下家 (右) -->
      <div class="mr-board-middle">
        <div class="mr-board-seat mr-board-side">
          ${seatMiniHeader(p3)}
          <div class="mr-river-box" id="mr-river-3"></div>
        </div>

        <div class="mr-board-center">
          <div class="mr-center-round">${item.round_label || ""}</div>
          <div class="mr-center-turn">${item.turn}巡目（${item.seat_wind_name || ""}家）</div>
          <div class="mr-center-dora-label">ドラ表示</div>
          <div id="mr-dora-inds" class="mini-tiles-row" style="justify-content:center;"></div>
          <div class="mr-center-dora-name">ドラ: <strong>${doraNames}</strong></div>
          ${isMeld && item.discard_tile ? `<div class="mr-target-call-pill">対象牌: <strong>${item.discard_tile.name}</strong></div>` : ""}
        </div>

        <div class="mr-board-seat mr-board-side">
          ${seatMiniHeader(p1)}
          <div class="mr-river-box" id="mr-river-1"></div>
        </div>
      </div>

      <!-- 下段：左下(上家副露) ｜ 下(自家河) ｜ 右下(自家副露) -->
      <div class="mr-board-row-3col">
        <div class="mr-corner-meld" title="上家の副露">
          <div class="mr-corner-label">上家副露</div>
          <div class="mr-seat-melds" id="mr-melds-3"></div>
        </div>
        <div class="mr-board-seat mr-board-bottom">
          <div class="mr-river-box" id="mr-river-0"></div>
        </div>
        <div class="mr-corner-meld" title="あなたの副露">
          <div class="mr-corner-label">自家副露</div>
          <div class="mr-seat-melds" id="mr-user-melds"></div>
        </div>
      </div>

      <!-- 自家手牌（左揃え1列） -->
      <div class="mr-user-area">
        ${seatMiniHeader(p0)}
        <div class="mr-hand-row">
          <div id="mr-hand-tiles" class="mr-hand-tiles"></div>
        </div>
      </div>
    </div>`;

  // 2. あなたの行動 vs AI最善の比較バナー
  if (isMeld) {
    html += `
      <div class="mr-compare-grid">
        <div class="mr-compare-card chosen">
          <div class="mr-comp-tag">あなたの判断</div>
          <div class="mr-comp-main">${item.user_action_label}</div>
          <div class="mr-comp-sub">AI評価確率: ${item.chosen_prob ?? "-"}% ｜ EVロス -${item.ev_loss}</div>
        </div>
        <div class="mr-compare-card best">
          <div class="mr-comp-tag">AI最推奨</div>
          <div class="mr-comp-main">${item.best_action_label}</div>
          <div class="mr-comp-sub">AI推奨度: ${item.best_prob ?? "-"}%（対象牌: ${item.discard_tile ? item.discard_tile.name : "-"} / ${item.from_name || ""}）</div>
        </div>
      </div>`;
  } else {
    html += `
      <div class="mr-compare-grid">
        <div class="mr-compare-card chosen">
          <div class="mr-comp-tag">あなたの打牌${item.chosen_riichi ? "（⚡立直）" : ""}</div>
          <div class="mr-comp-main">打 ${item.chosen_tile.name}</div>
          <div class="mr-comp-sub">AI推奨度: ${item.chosen_prob}% ｜ 受け入れ: ${item.chosen_ukeire}枚 ｜ EVロス -${item.ev_loss}</div>
        </div>
        <div class="mr-compare-card best">
          <div class="mr-comp-tag">AI最善手</div>
          <div class="mr-comp-main">打 ${item.best_tile.name}</div>
          <div class="mr-comp-sub">AI推奨度: ${item.best_prob}% ｜ 受け入れ: ${item.best_ukeire}枚</div>
        </div>
      </div>`;
  }

  // 2.5. リーチする・しないの評価値（聴牌時のみ）
  if (!isMeld && item.riichi_advice) {
    const ra = item.riichi_advice;
    const rEv = typeof ra.riichi_ev_diff === "number" ? ra.riichi_ev_diff : Math.round((ra.riichi_prob - ra.dama_prob) * 2.5);
    const dEv = typeof ra.dama_ev_diff === "number" ? ra.dama_ev_diff : -rEv;
    const fmtEv = (v) => (v > 0 ? `+${v}` : `${v}`);
    html += `
      <div class="mr-section">
        <div class="mr-section-title">⚡ リーチする・しない AI評価値</div>
        <div class="coach-call-list">
          <div class="coach-call-row ${ra.recommend_riichi ? "top-choice" : ""}">
            <span class="coach-call-label">${ra.recommend_riichi ? "★ " : ""}⚡ リーチする</span>
            <div class="prob-bar-inline" style="flex:1; max-width:140px;">
              <div class="prob-bar-track"><div class="prob-bar-fill" style="width:${Math.min(100, ra.riichi_prob)}%"></div></div>
              <span><strong>${ra.riichi_prob}%</strong></span>
            </div>
            <span class="coach-call-ev">EV ${fmtEv(rEv)}</span>
          </div>
          <div class="coach-call-row ${!ra.recommend_riichi ? "top-choice" : ""}">
            <span class="coach-call-label">${!ra.recommend_riichi ? "★ " : ""}🤫 リーチしない（ダマ）</span>
            <div class="prob-bar-inline" style="flex:1; max-width:140px;">
              <div class="prob-bar-track"><div class="prob-bar-fill" style="width:${Math.min(100, ra.dama_prob)}%"></div></div>
              <span><strong>${ra.dama_prob}%</strong></span>
            </div>
            <span class="coach-call-ev">EV ${fmtEv(dEv)}</span>
          </div>
        </div>
        <div style="margin-top:4px; font-size:0.76rem; color:#fef3c7;">${ra.reason || ""}</div>
      </div>`;
  }

  // 3. 候補評価値テーブル
  if (isMeld && item.meld_options && item.meld_options.length > 0) {
    const rows = item.meld_options
      .map((opt, idx) => {
        const isBest = idx === 0;
        const isUser = opt.label === item.user_action_label;
        const evSign = opt.ev_diff > 0 ? `+${opt.ev_diff}` : `${opt.ev_diff}`;
        return `
          <tr class="${isBest ? "row-best" : isUser ? "row-user-choice" : ""}">
            <td><strong>${isBest ? "★ " : ""}${opt.label}</strong>${isUser ? ' <span class="tag-badge" style="color:#fda4af;">選択</span>' : ""}</td>
            <td>
              <div class="prob-bar-inline">
                <div class="prob-bar-track"><div class="prob-bar-fill" style="width:${Math.min(100, opt.ai_prob)}%"></div></div>
                <span><strong>${opt.ai_prob}%</strong></span>
              </div>
            </td>
            <td>EV ${evSign}</td>
            <td>${opt.shanten_after === 0 ? "聴牌" : opt.shanten_after + "向聴"}</td>
          </tr>`;
      })
      .join("");
    html += `
      <div class="mr-section">
        <div class="mr-section-title">📊 鳴き候補 AI評価値一覧</div>
        <div class="candidates-table-wrap">
          <table class="candidates-table">
            <thead><tr><th>選択肢</th><th>AI推奨度</th><th>EV差(スルー比)</th><th>鳴き後向聴</th></tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </div>`;
  } else if (!isMeld && item.top_candidates && item.top_candidates.length > 0) {
    const rows = item.top_candidates
      .map((c) => {
        const isBest = c.tile.tile34 === item.best_tile.tile34 && Boolean(c.tile.aka) === Boolean(item.best_tile.aka);
        const isUser = c.tile.tile34 === item.chosen_tile.tile34 && Boolean(c.tile.aka) === Boolean(item.chosen_tile.aka);
        return `
          <tr class="${isBest ? "row-best" : isUser ? "row-user-choice" : ""}">
            <td><strong>${c.tile.name}</strong>${isBest ? ' <span class="tag-badge" style="color:#6ee7b7;">最善</span>' : ""}${isUser ? ' <span class="tag-badge" style="color:#fda4af;">選択</span>' : ""}</td>
            <td>
              <div class="prob-bar-inline">
                <div class="prob-bar-track"><div class="prob-bar-fill" style="width:${Math.min(100, c.ai_prob)}%"></div></div>
                <span><strong>${c.ai_prob}%</strong></span>
              </div>
            </td>
            <td>${c.shanten_after === 0 ? "聴牌" : c.shanten_after + "向聴"}</td>
            <td>${c.ukeire_types}種${c.ukeire_count}枚</td>
            <td>${c.shanten_after <= 1 ? c.good_shape_rate + "%" : "-"}</td>
            <td>${c.safety ? `${c.safety.danger_pct}% (${c.safety.safety_tag})` : "-"}</td>
          </tr>`;
      })
      .join("");
    html += `
      <div class="mr-section">
        <div class="mr-section-title">📊 打牌候補 AI評価値一覧（上位候補）</div>
        <div class="candidates-table-wrap">
          <table class="candidates-table">
            <thead><tr><th>打牌</th><th>AI推奨度</th><th>向聴</th><th>受け入れ</th><th>良形率</th><th>危険度</th></tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </div>`;
  }

  // 4. AI解説＆計算機展開ボタン
  const commText = isMeld ? (item.summary || item.reason || "") : (item.diagnosis_reason || item.commentary || "");
  html += `
    <div class="mr-section">
      <div class="ai-commentary-box" style="margin:0;">${formatMarkdownBold(commText)}${!isMeld && item.commentary && item.commentary !== commText ? `<div style="margin-top:6px; color:#cbd5e1; font-size:0.8rem;">${formatMarkdownBold(item.commentary)}</div>` : ""}</div>
    </div>`;

  if (!isMeld && item.hand_str) {
    html += `
      <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:4px;">
        <button type="button" class="btn btn-secondary btn-xs" id="btn-mr-open-calc">📐 牌効率計算機でこの手牌を詳しく検証</button>
      </div>`;
  }

  bodyEl.innerHTML = html;

  // ドラ表示牌描画
  const doraWrap = bodyEl.querySelector("#mr-dora-inds");
  if (doraWrap) {
    (item.dora_indicators || []).forEach((d) => {
      doraWrap.appendChild(createTileElement(d, { small: true }));
    });
  }

  // 4家の河・副露描画（鳴かれた牌は非表示、リーチ宣言牌は横向き、副露は鳴き元に応じた横向き表示）
  [p0, p1, p2, p3].forEach((op) => {
    const rEl = bodyEl.querySelector(`#mr-river-${op.seat}`);
    if (rEl) {
      const fullList = op.discards_full && op.discards_full.length > 0
        ? op.discards_full
        : (op.discards || []).map((t) => ({ tile: t, is_riichi: false, is_tsumogiri: false }));
      if (fullList.length === 0) {
        rEl.innerHTML = `<span class="mr-empty-river">河なし</span>`;
      } else {
        fullList.forEach((d) => {
          rEl.appendChild(
            createTileElement(d.tile, {
              small: true,
              isRiverTile: true,
              isRiichiSideways: Boolean(d.is_riichi),
              isTsumogiri: Boolean(d.is_tsumogiri),
            })
          );
        });
      }
    }
    if (op.seat > 0) {
      const mEl = bodyEl.querySelector(`#mr-melds-${op.seat}`);
      if (mEl && op.melds && op.melds.length > 0) {
        op.melds.forEach((m) => {
          mEl.appendChild(createMeldGroupElement(m, op.seat, { className: "ai-meld-box" }));
        });
      }
    }
  });

  // 自分の手牌描画（左揃え・あなたの選択＆AI最善をハイライト）
  const handWrap = bodyEl.querySelector("#mr-hand-tiles");
  if (handWrap) {
    let highlightedChosenOnce = false;
    let highlightedBestOnce = false;
    (item.hand || []).forEach((t) => {
      let isBestT = false;
      let isChosenT = false;
      if (!isMeld && item.best_tile && !highlightedBestOnce && t.tile34 === item.best_tile.tile34 && Boolean(t.aka) === Boolean(item.best_tile.aka)) {
        isBestT = true;
        highlightedBestOnce = true;
      }
      if (!isMeld && item.chosen_tile && !highlightedChosenOnce && t.tile34 === item.chosen_tile.tile34 && Boolean(t.aka) === Boolean(item.chosen_tile.aka)) {
        isChosenT = true;
        highlightedChosenOnce = true;
      }
      const el = createTileElement(t, {
        highlightBest: isBestT,
        highlightChosen: isChosenT,
      });
      if (isBestT || isChosenT) {
        const badge = document.createElement("span");
        badge.className = "mr-tile-tag " + (isBestT ? "best" : "chosen");
        badge.textContent = isBestT ? "最善" : "選択";
        el.appendChild(badge);
      }
      handWrap.appendChild(el);
    });
  }

  // 自分の副露（右下・横向き鳴き牌付き）
  const uMeldsWrap = bodyEl.querySelector("#mr-user-melds");
  if (uMeldsWrap) {
    (item.user_melds || []).forEach((m) => {
      uMeldsWrap.appendChild(createMeldGroupElement(m, 0, { className: "meld-group" }));
    });
  }

  const calcBtn = bodyEl.querySelector("#btn-mr-open-calc");
  if (calcBtn) {
    calcBtn.onclick = () => {
      closeMistakeReplayModal();
      switchTab("efficiency");
      document.getElementById("input-custom-hand").value = item.hand_str;
      const dCode = item.dora_indicators?.[0]?.code || "1m";
      document.getElementById("input-custom-dora").value = dCode;
      analyzeCustomHandString(item.hand_str, dCode);
    };
  }

  bg.classList.remove("hidden");
  modal.classList.remove("hidden");
};

// ==================== 牌譜検討＆外部AI牌譜エクスポートモーダル ====================
async function openPaifuModal(matchId = "current") {
  const modal = document.getElementById("paifu-review-modal");
  if (!modal) return;
  modal.classList.remove("hidden");
  state.paifuCurrentMatchId = matchId;

  const listRes = await fetch("/api/game/paifu/list");
  const listData = await listRes.json();
  const sel = document.getElementById("select-paifu-history");
  sel.innerHTML = "";

  const currOpt = document.createElement("option");
  currOpt.value = "current";
  currOpt.textContent = `現在の対局（完了 ${listData.current_recorded_rounds || 0}局）`;
  sel.appendChild(currOpt);

  (listData.saved_paifus || []).forEach((item) => {
    const opt = document.createElement("option");
    opt.value = item.match_id;
    const rankStr = item.user_rank ? `${item.user_rank}位 (${item.user_score.toLocaleString()}点)` : `${item.user_score.toLocaleString()}点`;
    const finStr = item.finished ? "完走" : "途中";
    opt.textContent = `[${item.created_at}] ${item.match_mode_label}(${finStr}) ${rankStr} / AI一致${item.ai_match_rate}%`;
    sel.appendChild(opt);
  });

  if (matchId === "current" && (listData.current_recorded_rounds || 0) === 0 && (listData.saved_paifus || []).length > 0) {
    state.paifuCurrentMatchId = listData.saved_paifus[0].match_id;
  }
  sel.value = state.paifuCurrentMatchId;
  await loadPaifuReview(state.paifuCurrentMatchId);
}

function closePaifuModal() {
  const modal = document.getElementById("paifu-review-modal");
  if (modal) modal.classList.add("hidden");
}

async function loadPaifuReview(matchId, ruleProfile = null, preserveCursor = false) {
  state.paifuCurrentMatchId = matchId;
  const activeRp = ruleProfile || state.ruleProfile || "last_avoid";
  const body = document.getElementById("paifu-review-body");
  body.innerHTML = `<p style="color:#94a3b8; text-align:center; padding:30px;">牌譜データを ${activeRp === "top_prize" ? "🏆 トップ取り(Mリーグ)" : "🛡️ ラス回避"} ルールで解析中...</p>`;
  try {
    const res = await fetch(
      `/api/game/paifu/review?match_id=${encodeURIComponent(matchId)}&rule_profile=${encodeURIComponent(activeRp)}`
    );
    if (!res.ok) {
      throw new Error("牌譜データを読み込めませんでした。");
    }
    const review = await res.json();
    state.paifuReviewData = review;
    if (!preserveCursor) {
      state.paifuSelectedRound = Math.max(0, (review.rounds || []).length - 1);
      state.paifuSelectedTurn = 0;
    }
    syncRuleSwitcherUI();
    renderPaifuReview();
  } catch (err) {
    body.innerHTML = `<p style="color:#fda4af; text-align:center; padding:24px;">${err.message}</p>`;
  }
}

function renderPaifuReview() {
  const body = document.getElementById("paifu-review-body");
  const rev = state.paifuReviewData;
  if (!rev || !rev.rounds || rev.rounds.length === 0) {
    body.innerHTML = `
      <div style="text-align:center; padding:34px; color:#cbd5e1;">
        <p style="font-size:1rem; font-weight:700; color:#fde047;">まだ記録済みの完了局がありません</p>
        <p style="font-size:0.85rem; color:#94a3b8;">AI対局で1局以上終了すると自動で牌譜が保存され、全巡のAI検討や天鳳6/MJAI形式への出力が行えるようになります。<br>（右上の「📂 検討JSON読込」から過去に保存した牌譜を読み込むこともできます）</p>
      </div>`;
    return;
  }

  const rIdx = Math.min(state.paifuSelectedRound, rev.rounds.length - 1);
  const rnd = rev.rounds[rIdx];
  const turns = rnd.user_reviews || [];
  const tIdx = turns.length > 0 ? Math.min(state.paifuSelectedTurn, turns.length - 1) : -1;
  const curTurn = tIdx >= 0 ? turns[tIdx] : null;

  const userRankObj = (rev.rankings || []).find((r) => r.is_user);
  const ptStr = userRankObj ? ` (${userRankObj.pt >= 0 ? "+" : ""}${userRankObj.pt}pt)` : "";
  const rankDisplay = userRankObj ? `${userRankObj.rank}位 ${userRankObj.score.toLocaleString()}点${ptStr}` : "-";
  const rpKey = rev.rule_profile || state.ruleProfile || "last_avoid";
  const rMeta = rev.rule_meta || {};

  const ruleBannerHtml = `
    <div class="paifu-rule-banner rule-${rpKey}">
      <div>
        <strong>${rMeta.short_label || (rpKey === "top_prize" ? "🏆 トップ取り (Mリーグ)" : "🛡️ ラス回避")} 評価モード稼働中</strong>
        <span style="margin-left:8px; opacity:0.9;">${rMeta.uma_desc || ""}</span>
      </div>
      <div style="font-size:0.78rem; opacity:0.92;">${rMeta.summary || ""}</div>
    </div>`;

  const ruleDiffHtml =
    rev.rule_diff_turns && rev.rule_diff_turns.length > 0
      ? `
        <div class="paifu-rule-diff-bar">
          <strong style="color:#7dd3fc; font-size:0.82rem;">⚖️ トップ取り vs ラス回避でAI結論が変わる分岐局面 (${rev.rule_diff_turns.length}件):</strong>
          ${rev.rule_diff_turns
            .slice(0, 8)
            .map(
              (dt) => `<button class="btn btn-outline btn-topic" onclick="jumpPaifuTurn(${dt.round_index}, ${dt.turn_index})">
                ${dt.round_label} ${dt.turn}巡 (${dt.tile_differs ? `打${dt.best_tile_name} vs ${dt.other_best_tile_name}` : "立直/ダマ分岐"})
              </button>`
            )
            .join("")}
        </div>`
      : "";

  const worstJumpHtml =
    rev.worst_plays && rev.worst_plays.length > 0
      ? `
        <div class="paifu-worst-bar">
          <strong style="color:#fda4af; font-size:0.82rem;">🔥 悪手ジャンプ（EVロス上位）:</strong>
          ${rev.worst_plays
            .map((wp) => {
              const targetTurns = (rev.rounds[wp.round_index]?.user_reviews || []);
              const targetTIdx = targetTurns.findIndex((x) => x.turn === wp.turn);
              return `<button class="btn btn-outline btn-topic" onclick="jumpPaifuTurn(${wp.round_index}, ${Math.max(0, targetTIdx)})">
                ${wp.round_label} ${wp.turn}巡目 打${wp.chosen_tile.name}➔${wp.best_tile.name} (-${wp.ev_loss})
              </button>`;
            })
            .join("")}
        </div>`
      : `<div style="padding:8px 12px; background:rgba(16,185,129,0.12); border:1px solid rgba(16,185,129,0.35); border-radius:8px; font-size:0.84rem; color:#6ee7b7;">✨ この評価ルールでは大きな損失のある悪手はありませんでした！</div>`;

  const roundTabsHtml = rev.rounds
    .map(
      (r, idx) =>
        `<button class="paifu-round-tab ${idx === rIdx ? "active" : ""}" onclick="selectPaifuRound(${idx})">
          ${r.round_label}${r.honba > 0 ? r.honba + "本" : ""} (一致${r.ai_match_rate}%)
        </button>`
    )
    .join("");

  const turnPillsHtml =
    turns.length > 0
      ? turns
          .map((t, idx) => {
            const sevCls = t.is_match ? "sev-optimal" : `sev-${t.severity || "mistake"}`;
            const diffDot = t.other_rule_comparison && t.other_rule_comparison.differs ? " ⚖️" : "";
            return `<button class="paifu-turn-pill ${sevCls} ${idx === tIdx ? "active" : ""}" onclick="selectPaifuTurn(${idx})" title="${diffDot ? "トップ取りとラス回避で結論が異なる局面" : ""}">
              ${t.turn}巡 打${t.chosen_tile.name}${t.is_match ? " ✓" : ` (-${t.ev_loss})`}${diffDot}
            </button>`;
          })
          .join("")
      : `<span style="color:#94a3b8; font-size:0.84rem;">この局はあなたの打牌記録（リーチ前・判断巡）がありません。</span>`;

  let rndResSummary = "";
  if (rnd.result) {
    if (rnd.result.type === "draw") {
      rndResSummary = `結果: 流局（聴牌 ${(rnd.result.tenpai_seats || []).length}名）`;
    } else {
      rndResSummary = `結果: ${rnd.result.winner_name} ${rnd.result.type === "tsumo" ? "ツモ" : "ロン"} (${rnd.result.han}翻${rnd.result.fu}符 ${(rnd.result.total_points || 0).toLocaleString()}点)`;
    }
  }

  body.innerHTML = `
    ${ruleBannerHtml}
    <div class="paifu-summary-grid">
      <div class="paifu-stat-tile"><div class="paifu-stat-label">対局形式 / 開始席</div><div class="paifu-stat-value" style="font-size:0.96rem;">${rev.match_mode_label} ・ ${rev.starting_wind_label}</div></div>
      <div class="paifu-stat-tile"><div class="paifu-stat-label">順位 / ルール換算pt</div><div class="paifu-stat-value" style="font-size:0.96rem;">${rankDisplay}</div></div>
      <div class="paifu-stat-tile"><div class="paifu-stat-label">通算 AI一致率</div><div class="paifu-stat-value">${rev.ai_match_rate}%</div></div>
      <div class="paifu-stat-tile"><div class="paifu-stat-label">平均EVロス / 大悪手</div><div class="paifu-stat-value">${rev.avg_ev_loss} / ${rev.blunders}回</div></div>
    </div>
    ${ruleDiffHtml}
    ${worstJumpHtml}
    <div>
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:6px;">
        <strong style="font-size:0.86rem; color:#fde68a;">局を選択:</strong>
        <span style="font-size:0.82rem; color:#cbd5e1;">${rndResSummary}</span>
      </div>
      <div class="paifu-round-tabs">${roundTabsHtml}</div>
    </div>
    <div>
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:6px;">
        <strong style="font-size:0.86rem; color:#5eead4;">巡目タイムライン（⚖️＝ルールで結論が変わる巡）:</strong>
        <div style="display:flex; gap:6px;">
          <button class="btn btn-outline btn-topic" onclick="stepPaifuTurn(-1)" ${tIdx <= 0 ? "disabled" : ""}>◀ 前の巡</button>
          <button class="btn btn-outline btn-topic" onclick="stepPaifuTurn(1)" ${tIdx < 0 || tIdx >= turns.length - 1 ? "disabled" : ""}>次の巡 ▶</button>
        </div>
      </div>
      <div class="paifu-turn-pills">${turnPillsHtml}</div>
    </div>
    <div id="paifu-turn-detail-container"></div>`;

  const detailEl = document.getElementById("paifu-turn-detail-container");
  if (!curTurn) return;

  const sevMap = { optimal: "最善一致", minor: "次点", mistake: "疑問手", blunder: "大悪手" };
  const sevKey = curTurn.is_match ? "optimal" : (curTurn.severity || "mistake");
  const candRows = (curTurn.top_candidates || [])
    .map(
      (c) => `
      <tr class="${c.rank === 1 ? "row-best" : ""}">
        <td><strong>${c.tile.name}</strong></td>
        <td>${c.ai_prob}%</td>
        <td>${c.shanten_after === 0 ? "聴牌" : c.shanten_after + "向聴"}</td>
        <td>${c.ukeire_types}種${c.ukeire_count}枚</td>
        <td>${c.est_points}点</td>
        <td>${c.safety ? `${c.safety.danger_pct}% (${c.safety.safety_tag})` : "-"}</td>
      </tr>`
    )
    .join("");

  const focusHtml = (curTurn.focus_advices || [])
    .map(
      (adv) => `
      <div class="focus-advice-card" style="margin-top:6px;">
        <div class="focus-advice-title">${adv.icon || "💡"} ${adv.title}</div>
        <div class="focus-advice-body">${formatMarkdownBold(adv.body)}</div>
      </div>`
    )
    .join("");

  let otherRuleBoxHtml = "";
  const orc = curTurn.other_rule_comparison;
  if (orc) {
    if (orc.differs) {
      const diffDetail = [];
      if (orc.tile_differs) {
        diffDetail.push(`最推奨打牌が <strong>打${curTurn.best_tile.name}</strong> ➔ <strong>打${orc.other_best_tile.name}</strong>（推奨度 ${orc.other_best_prob}%）に変化`);
      }
      if (orc.riichi_differs && orc.other_riichi_advice) {
        diffDetail.push(`立直判断が <strong>${orc.other_riichi_advice.recommend_riichi ? "リーチ推奨" : "ダマ推奨"}</strong> に変化`);
      }
      otherRuleBoxHtml = `
        <div class="paifu-rule-compare-box has-diff">
          <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
            <span>⚖️ <strong>${orc.other_rule_label} では結論が変わります！</strong> ${diffDetail.join(" ／ ")}</span>
            <button class="btn btn-outline btn-topic" onclick="setRuleProfile('${orc.other_rule_profile}')">⇄ ${orc.other_rule_label} で見る</button>
          </div>
        </div>`;
    } else {
      otherRuleBoxHtml = `
        <div class="paifu-rule-compare-box same-choice">
          ✅ 逆ルール（${orc.other_rule_label}）でも最推奨は同じく <strong>打${orc.other_best_tile.name}</strong>（推奨度 ${orc.other_best_prob}%）です。
        </div>`;
    }
  }

  detailEl.innerHTML = `
    <div class="paifu-turn-detail-grid">
      <div class="paifu-snapshot-card">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
          <div>
            <strong>${curTurn.round_label || rnd.round_label} ${curTurn.turn}巡目（${curTurn.seat_wind_name || ""}家）</strong>
            <span class="sev-badge ${sevKey}" style="margin-left:6px;">${sevMap[sevKey] || sevKey}</span>
            ${curTurn.mistake_label ? `<span class="tag-badge">${curTurn.mistake_label}</span>` : ""}
          </div>
          <div style="display:flex; align-items:center; gap:6px; font-size:0.8rem;">
            <span>ドラ表示:</span>
            <span id="paifu-turn-dora" class="mini-tiles-row"></span>
          </div>
        </div>

        <div style="margin-top:10px; padding:10px; background:rgba(0,0,0,0.3); border-radius:8px;">
          <div style="font-size:0.84rem; margin-bottom:6px;">
            あなたの打牌: <strong style="color:#fda4af;">打 ${curTurn.chosen_tile.name}${curTurn.chosen_riichi ? "（立直）" : ""}</strong>（推奨度 ${curTurn.chosen_prob}%）
            ／ AI最推奨: <strong style="color:#6ee7b7;">打 ${curTurn.best_tile.name}</strong>（推奨度 ${curTurn.best_prob}%）
            ／ EVロス: <strong>-${curTurn.ev_loss}</strong>
          </div>
          <div id="paifu-turn-hand" class="hand-tiles-container" style="justify-content:flex-start; gap:3px; padding:4px 0;"></div>
          <div style="margin-top:6px; font-size:0.82rem; color:#e2e8f0;">${curTurn.diagnosis_reason || formatMarkdownBold(curTurn.commentary || "")}</div>
          ${curTurn.riichi_advice ? `<div style="margin-top:6px; font-size:0.8rem; color:#fde047;">⚡ リーチ判断AI: リーチ ${curTurn.riichi_advice.riichi_prob}% / ダマ ${curTurn.riichi_advice.dama_prob}%（${curTurn.riichi_advice.reason}）</div>` : ""}
          ${otherRuleBoxHtml}
        </div>

        <div style="margin-top:10px;">
          <strong style="font-size:0.82rem; color:#94a3b8;">当時の4人の河・点棒・リーチ状況:</strong>
          <div id="paifu-turn-rivers" class="paifu-rivers-grid"></div>
        </div>
      </div>

      <div class="paifu-snapshot-card">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
          <strong style="font-size:0.88rem; color:#fde68a;">🤖 AI打牌候補ランキング（${rMeta.short_label || ""}）</strong>
          <button class="btn btn-outline btn-topic" id="btn-paifu-open-calc">📐 牌効率計算機で開く</button>
        </div>
        <div class="candidates-table-wrap">
          <table class="candidates-table">
            <thead><tr><th>打牌</th><th>推奨度</th><th>向聴</th><th>受け入れ</th><th>推定打点</th><th>危険度</th></tr></thead>
            <tbody>${candRows}</tbody>
          </table>
        </div>
        ${focusHtml ? `<div style="margin-top:10px;"><strong style="font-size:0.82rem; color:#5eead4;">🎯 重点アドバイス（当時）</strong>${focusHtml}</div>` : ""}
      </div>
    </div>`;

  // ドラ表示牌の描画
  const doraBox = document.getElementById("paifu-turn-dora");
  (curTurn.dora_indicators || []).forEach((d) => doraBox.appendChild(createTileElement(d, { small: true })));

  // 手牌描画（自分の打牌＝オレンジ枠、AI最推奨＝グリーン枠）
  const handBox = document.getElementById("paifu-turn-hand");
  let highlightedChosen = false;
  let highlightedBest = false;
  (curTurn.hand || []).forEach((t) => {
    const isChosen = !highlightedChosen && (t.id === curTurn.chosen_tile.id || t.tile34 === curTurn.chosen_tile.tile34);
    const isBest = !highlightedBest && (t.id === curTurn.best_tile.id || t.tile34 === curTurn.best_tile.tile34);
    if (isChosen) highlightedChosen = true;
    if (isBest) highlightedBest = true;
    handBox.appendChild(
      createTileElement(t, {
        small: true,
        highlightBest: isBest,
        highlightChosen: isChosen && !isBest,
      })
    );
  });

  // 4人の河スナップショット描画
  const riversBox = document.getElementById("paifu-turn-rivers");
  (curTurn.opponents_snapshot || []).forEach((op) => {
    const card = document.createElement("div");
    card.className = "paifu-river-mini";
    card.innerHTML = `
      <div style="display:flex; justify-content:space-between; font-size:0.75rem;">
        <span><strong>${op.wind}</strong> ${op.name.split(" ")[0]} ${op.is_riichi ? '<span class="riichi-pill" style="font-size:0.65rem; padding:1px 5px;">立直</span>' : ""}</span>
        <span style="color:#fde68a;">${(op.score || 25000).toLocaleString()}</span>
      </div>
      <div class="paifu-river-mini-tiles"></div>`;
    const tWrap = card.querySelector(".paifu-river-mini-tiles");
    (op.discards || []).forEach((dt) => {
      tWrap.appendChild(createTileElement(dt, { small: true }));
    });
    if (!op.discards || op.discards.length === 0) {
      tWrap.innerHTML = `<span style="font-size:0.72rem; color:#64748b;">捨て牌なし</span>`;
    }
    riversBox.appendChild(card);
  });

  const btnCalc = document.getElementById("btn-paifu-open-calc");
  if (btnCalc) {
    btnCalc.onclick = () => {
      closePaifuModal();
      switchTab("efficiency");
      const doraCode = curTurn.dora_indicators?.[0]?.code || "1m";
      document.getElementById("input-custom-hand").value = curTurn.hand_str;
      document.getElementById("input-custom-dora").value = doraCode;
      analyzeCustomHandString(curTurn.hand_str, doraCode);
    };
  }
}

window.selectPaifuRound = function (roundIdx) {
  state.paifuSelectedRound = roundIdx;
  state.paifuSelectedTurn = 0;
  renderPaifuReview();
};

window.selectPaifuTurn = function (turnIdx) {
  state.paifuSelectedTurn = turnIdx;
  renderPaifuReview();
};

window.stepPaifuTurn = function (delta) {
  const rev = state.paifuReviewData;
  if (!rev || !rev.rounds) return;
  const turns = rev.rounds[state.paifuSelectedRound]?.user_reviews || [];
  state.paifuSelectedTurn = Math.max(0, Math.min(turns.length - 1, state.paifuSelectedTurn + delta));
  renderPaifuReview();
};

window.jumpPaifuTurn = function (roundIdx, turnIdx) {
  state.paifuSelectedRound = roundIdx;
  state.paifuSelectedTurn = turnIdx;
  renderPaifuReview();
};

window.exportPaifu = async function (format, matchId = null) {
  const mid = matchId || state.paifuCurrentMatchId || "current";
  const url = `/api/game/paifu/export?format=${encodeURIComponent(format)}&match_id=${encodeURIComponent(mid)}&download=true`;
  const res = await fetch(url);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "牌譜出力に失敗しました。" }));
    alert(err.detail || "牌譜出力に失敗しました。");
    return;
  }
  const blob = await res.blob();
  const ext = format === "mjai" ? "mjai.json" : format === "tenhou" ? "tenhou6.json" : "janshin_review.json";
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${mid}_${ext}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(a.href);
};

async function copyTenhouPaifu() {
  const mid = state.paifuCurrentMatchId || "current";
  const res = await fetch(`/api/game/paifu/export?format=tenhou&match_id=${encodeURIComponent(mid)}&download=false`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "コピー対象の完了局がありません。" }));
    alert(err.detail || "コピーに失敗しました。");
    return;
  }
  const text = await res.text();
  await navigator.clipboard.writeText(text);
  alert("天鳳6形式JSON（NAGA / Mortal対応）をクリップボードにコピーしました！");
}

async function importPaifuFile(file) {
  if (!file) return;
  try {
    const text = await file.text();
    const res = await fetch("/api/game/paifu/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: text,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "読み込みに失敗しました。" }));
      alert(err.detail || "読み込みに失敗しました。");
      return;
    }
    const data = await res.json();
    await openPaifuModal(data.match_id);
  } catch (e) {
    alert("牌譜JSONの読み込みに失敗しました。");
  }
}

document.getElementById("btn-new-round").addEventListener("click", () => startNewRound(false));
document.getElementById("btn-reset-match").addEventListener("click", () => startNewRound(true));
document.getElementById("btn-open-paifu-modal").addEventListener("click", () => openPaifuModal("current"));
document.getElementById("btn-close-paifu-modal").addEventListener("click", closePaifuModal);
document.getElementById("select-paifu-history").addEventListener("change", (e) => loadPaifuReview(e.target.value));
document.getElementById("btn-export-tenhou").addEventListener("click", () => exportPaifu("tenhou"));
document.getElementById("btn-copy-tenhou").addEventListener("click", copyTenhouPaifu);
document.getElementById("btn-export-mjai").addEventListener("click", () => exportPaifu("mjai"));
document.getElementById("btn-export-janshin").addEventListener("click", () => exportPaifu("janshin"));
document.getElementById("input-paifu-import").addEventListener("change", (e) => {
  if (e.target.files && e.target.files[0]) {
    importPaifuFile(e.target.files[0]);
    e.target.value = "";
  }
});
document.getElementById("toggle-ai-coach").addEventListener("change", (e) => {
  state.coachEnabled = e.target.checked;
  if (state.coachEnabled && state.blindMode) {
    state.blindMode = false;
    document.getElementById("toggle-blind-mode").checked = false;
    fetch("/api/game/blind_mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: false }),
    });
  }
  renderMatchView();
});
document.getElementById("toggle-blind-mode").addEventListener("change", async (e) => {
  state.blindMode = e.target.checked;
  if (state.blindMode) {
    state.coachEnabled = false;
    document.getElementById("toggle-ai-coach").checked = false;
  }
  await fetch("/api/game/blind_mode", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled: state.blindMode }),
  });
  renderMatchView();
});
document.getElementById("btn-bookmark-match").addEventListener("click", async () => {
  if (!state.matchData) return;
  const doraCode = state.matchData.dora_indicators?.[0]?.code || "1m";
  await fetch("/api/bookmarks", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title: `${state.matchData.round_label} ${state.matchData.turn_count}巡目の局面`,
      hand_str: state.matchData.user_hand_str,
      dora_str: doraCode,
      turn: state.matchData.turn_count,
      note: `AI一致率 ${state.matchData.ai_match_rate}%`,
    }),
  });
  alert("現在の手牌・局面をブックマークに保存しました！（成績・復習タブからいつでも解析できます）");
});

// ==================== 4. 実戦「何切る」ドリルモード ====================
async function initCuratedSelector() {
  const res = await fetch("/api/nanikiru/list");
  const list = await res.json();
  const sel = document.getElementById("select-nk-curated");
  list.forEach((item) => {
    const opt = document.createElement("option");
    opt.value = item.index;
    opt.textContent = `#${item.index + 1} [${item.category}] ${item.title}`;
    sel.appendChild(opt);
  });
  sel.addEventListener("change", () => {
    if (sel.value !== "") {
      loadNewNanikiru("curated", parseInt(sel.value, 10));
    }
  });

  // 6大悩みテーマ別ボタンのイベント登録
  document.querySelectorAll(".btn-topic").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".btn-topic").forEach((b) => b.classList.remove("active-topic"));
      btn.classList.add("active-topic");
      loadNewNanikiru("mixed", null, btn.dataset.topic);
    });
  });
}

async function loadNewNanikiru(source = "mixed", index = null, topic = null) {
  let url = `/api/nanikiru/new?source=${source}&rule_profile=${encodeURIComponent(state.ruleProfile)}`;
  if (index !== null) url += `&index=${index}`;
  if (topic) url += `&topic=${topic}`;
  const res = await fetch(url);
  state.nanikiruProblem = await res.json();
  state.nanikiruAnswered = false;
  renderNanikiruProblem();
}

function renderNanikiruProblem(chosenTile = null) {
  const prob = state.nanikiruProblem;
  if (!prob) return;

  const winds = ["東", "南", "西", "北"];
  document.getElementById("nk-title").textContent = prob.title;
  document.getElementById("nk-category-tag").textContent = prob.category;
  document.getElementById("nk-winds").textContent = `${winds[prob.round_wind]}場 ${winds[prob.seat_wind]}家`;
  document.getElementById("nk-turn").textContent = `${prob.turn}巡目`;
  document.getElementById("nk-shanten-text").textContent = formatShantenLabel(prob.analysis.current_shanten);

  const doraWrap = document.getElementById("nk-dora-ind");
  doraWrap.innerHTML = "";
  (prob.dora_indicators || []).forEach((d) => {
    doraWrap.appendChild(createTileElement(d, { small: true }));
  });
  document.getElementById("nk-dora-name").textContent = (prob.dora_tiles || []).map((t) => t.name).join("・");

  // 他家リーチ情報と他家の河（捨て牌）の視覚表示
  const oppBox = document.getElementById("nk-opponents-box");
  if (prob.opponents && prob.opponents.length > 0) {
    oppBox.classList.remove("hidden");
    const opp = prob.opponents[0];
    oppBox.innerHTML = `
      <div style="margin-bottom:6px;">
        <strong>⚠️ 場況警戒: ${opp.name} がリーチ宣言中！</strong>
        <span style="font-size:0.82rem; color:#fecdd3;">（以下の河から現物・スジ・中スジ・危険牌を読み取って押し引きを判断しましょう）</span>
      </div>
      <div id="nk-opp-river-tiles" class="mini-tiles-row"></div>`;
    const oppRiverWrap = oppBox.querySelector("#nk-opp-river-tiles");
    const safe34List = opp.safe_tiles34 || [];
    safe34List.forEach((t34) => {
      const suit = t34 < 9 ? "m" : t34 < 18 ? "p" : t34 < 27 ? "s" : "z";
      const num = t34 < 27 ? (t34 % 9) + 1 : t34 - 27 + 1;
      const name =
        suit === "m"
          ? MAN_KANJI[num - 1] + "萬"
          : suit === "p"
          ? num + "筒"
          : suit === "s"
          ? num + "索"
          : HONOR_KANJI[num - 1];
      oppRiverWrap.appendChild(
        createTileElement(
          { id: t34 * 4 + 1, tile34: t34, suit, num, aka: false, name },
          { small: true }
        )
      );
    });
  } else {
    oppBox.classList.add("hidden");
  }

  const hintBox = document.getElementById("nk-hint-box");
  hintBox.textContent = prob.hint ? `💡 ヒント: ${prob.hint}` : "💡 場況・打点・受け入れ枚数・良形変化を総合的に比較して最善の一打を選びましょう。";

  const cands = prob.analysis.candidates || [];
  const candMap = {};
  cands.forEach((c) => {
    candMap[`${c.tile.tile34}_${c.tile.aka ? 1 : 0}`] = c;
    if (!candMap[c.tile.tile34]) candMap[c.tile.tile34] = c;
  });

  const handEl = document.getElementById("nk-hand-container");
  handEl.innerHTML = "";
  prob.hand.forEach((tile) => {
    const key = `${tile.tile34}_${tile.aka ? 1 : 0}`;
    const cand = candMap[key] || candMap[tile.tile34];
    const isBest = state.nanikiruAnswered && cand && cand.rank === 1;
    const isChosen = state.nanikiruAnswered && chosenTile && chosenTile.id === tile.id;

    handEl.appendChild(
      createTileElement(tile, {
        clickable: !state.nanikiruAnswered,
        showAiBar: state.nanikiruAnswered,
        aiCandidate: cand,
        highlightBest: isBest,
        highlightChosen: isChosen && !isBest,
        onClick: (t) => answerNanikiru(t),
      })
    );
  });

  const resCard = document.getElementById("nk-result-card");
  if (!state.nanikiruAnswered) {
    resCard.classList.add("hidden");
    return;
  }

  resCard.classList.remove("hidden");
  const bestCand = prob.analysis.best_choice;
  const userKey = `${chosenTile.tile34}_${chosenTile.aka ? 1 : 0}`;
  const userCand = candMap[userKey] || candMap[chosenTile.tile34];

  const banner = document.getElementById("nk-verdict-banner");
  const isOptimal = userCand && bestCand && userCand.tile.tile34 === bestCand.tile.tile34 && userCand.tile.aka === bestCand.tile.aka;

  playSFX("tileDiscard");
  setTimeout(() => playSFX(isOptimal ? "correct" : "wrong"), 90);

  if (isOptimal) {
    banner.className = "verdict-banner optimal";
    banner.innerHTML = `⭕ 大正解！ AI最推奨の <strong>【打 ${chosenTile.name}】</strong>（推奨度 ${bestCand.ai_prob}%）と完全一致しました！`;
  } else if (userCand && userCand.rank === 2 && userCand.ai_prob >= 20) {
    banner.className = "verdict-banner suboptimal";
    banner.innerHTML = `🔺 おしい！（次点候補） あなたの選択: <strong>【打 ${chosenTile.name}】</strong>（推奨度 ${userCand.ai_prob}%） ／ AI最推奨: <strong>【打 ${bestCand.tile.name}】</strong>（推奨度 ${bestCand.ai_prob}%）`;
  } else {
    banner.className = "verdict-banner mistake";
    banner.innerHTML = `❌ 疑問手（苦手リストに自動記録されました） あなたの選択: <strong>【打 ${chosenTile.name}】</strong>（推奨度 ${userCand ? userCand.ai_prob : 0}%） ／ AI最推奨: <strong>【打 ${bestCand.tile.name}】</strong>（推奨度 ${bestCand.ai_prob}%）`;
  }

  document.getElementById("nk-ai-commentary").innerHTML = formatMarkdownBold(prob.analysis.commentary);
  renderFocusAdvices(prob.analysis.focus_advices || [], "nk-focus-advices");

  const tbody = document.querySelector("#nk-candidates-table tbody");
  tbody.innerHTML = "";
  cands.forEach((c) => {
    const tr = document.createElement("tr");
    if (c.rank === 1) tr.className = "row-best";
    else if (userCand && c.tile.id === userCand.tile.id) tr.className = "row-user-choice";

    const ukeireContainer = document.createElement("div");
    ukeireContainer.className = "mini-tiles-row";
    (c.ukeire_tiles || []).slice(0, 12).forEach((u) => {
      ukeireContainer.appendChild(createTileElement(u.tile, { small: true }));
    });

    const tagsHtml = (c.tags || []).map((tg) => `<span class="tag-badge">${tg}</span>`).join("");

    tr.innerHTML = `
      <td><strong>#${c.rank}</strong></td>
      <td><strong>${c.tile.name}</strong></td>
      <td>
        <div class="prob-bar-inline">
          <div class="prob-bar-track"><div class="prob-bar-fill" style="width:${Math.min(100, c.ai_prob)}%"></div></div>
          <strong>${c.ai_prob}%</strong>
        </div>
        <div>${tagsHtml}</div>
      </td>
      <td>${c.shanten_after === 0 ? "聴牌" : c.shanten_after + "向聴"}</td>
      <td><strong>${c.ukeire_types}種 ${c.ukeire_count}枚</strong></td>
      <td>${c.shanten_after <= 1 ? c.good_shape_rate + "%" : "-"}</td>
      <td>${c.est_points.toLocaleString()}点</td>
      <td title="${c.safety.detail_reason || ""}">${c.safety.danger_pct}% (${c.safety.safety_tag})</td>
      <td class="uk-cell"></td>`;
    tr.querySelector(".uk-cell").appendChild(ukeireContainer);
    tbody.appendChild(tr);
  });
}

async function answerNanikiru(chosenTile) {
  if (state.nanikiruAnswered) return;
  state.nanikiruAnswered = true;
  renderNanikiruProblem(chosenTile);

  const prob = state.nanikiruProblem;
  const best = prob.analysis.best_choice;
  const isOptimal = best && chosenTile.tile34 === best.tile.tile34 && chosenTile.aka === best.tile.aka;

  await fetch("/api/drill/record", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode: "nanikiru",
      is_optimal: isOptimal,
      problem_data: {
        title: prob.title,
        category: prob.category,
        hand_str: prob.hand_str,
        dora_str: prob.dora_indicators?.[0]?.code || "1m",
        turn: prob.turn,
        opponents: prob.opponents || [],
      },
      chosen_code: chosenTile.code,
      best_code: best ? best.tile.code : "",
      rule_profile: state.ruleProfile,
    }),
  });
  refreshMistakeBadge();
}

document.getElementById("btn-nk-mixed").addEventListener("click", () => {
  document.querySelectorAll(".btn-topic").forEach((b) => b.classList.remove("active-topic"));
  loadNewNanikiru("mixed");
});
document.getElementById("btn-nk-curated").addEventListener("click", () => {
  document.querySelectorAll(".btn-topic").forEach((b) => b.classList.remove("active-topic"));
  loadNewNanikiru("curated");
});

// ==================== 5. 牌効率トレーナー＆計算機モード ====================
async function loadNewEfficiency(category = "1shanten") {
  const res = await fetch(`/api/efficiency/new?category=${category}&rule_profile=${encodeURIComponent(state.ruleProfile)}`);
  state.efficiencyProblem = await res.json();
  state.efficiencyAnswered = false;
  document.getElementById("input-custom-hand").value = state.efficiencyProblem.hand_str;
  renderEfficiencyView();
}

async function analyzeCustomHandString(handStr, doraStr = "4m") {
  const res = await fetch("/api/efficiency/analyze", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      hand_str: handStr,
      dora_str: doraStr,
      rule_profile: state.ruleProfile,
    }),
  });
  if (!res.ok) {
    const err = await res.json();
    alert(err.detail || "手牌の解析に失敗しました");
    return;
  }
  state.efficiencyProblem = await res.json();
  state.efficiencyAnswered = true;
  renderEfficiencyView(state.efficiencyProblem.analysis.best_choice?.tile);
}

function renderEfficiencyView(chosenTile = null) {
  const prob = state.efficiencyProblem;
  if (!prob) return;

  document.getElementById("eff-hand-code").textContent = prob.hand_str;
  const det = prob.analysis.current_detail;
  document.getElementById("eff-shanten-detail").textContent =
    `${formatShantenLabel(det.best)} (一般:${det.regular} / 七対:${det.chiitoitsu} / 国士:${det.kokushi})`;
  document.getElementById("eff-dora-name").textContent = (prob.dora_tiles || []).map((t) => t.name).join("・");

  const cands = prob.analysis.candidates || [];
  const minSh = Math.min(...cands.map((c) => c.shanten_after));
  const maxUk = Math.max(...cands.filter((c) => c.shanten_after === minSh).map((c) => c.ukeire_count));

  const candMap = {};
  cands.forEach((c) => {
    candMap[`${c.tile.tile34}_${c.tile.aka ? 1 : 0}`] = c;
    if (!candMap[c.tile.tile34]) candMap[c.tile.tile34] = c;
  });

  const handEl = document.getElementById("eff-hand-container");
  handEl.innerHTML = "";
  prob.hand.forEach((tile) => {
    const key = `${tile.tile34}_${tile.aka ? 1 : 0}`;
    const cand = candMap[key] || candMap[tile.tile34];
    const isMaxEff = state.efficiencyAnswered && cand && cand.shanten_after === minSh && cand.ukeire_count === maxUk;

    handEl.appendChild(
      createTileElement(tile, {
        clickable: true,
        showAiBar: state.efficiencyAnswered,
        aiCandidate: cand,
        highlightBest: isMaxEff,
        onClick: (t) => answerEfficiency(t),
      })
    );
  });

  const resCard = document.getElementById("eff-result-card");
  if (!state.efficiencyAnswered) {
    resCard.classList.add("hidden");
    return;
  }

  resCard.classList.remove("hidden");
  const userCand = chosenTile ? (candMap[`${chosenTile.tile34}_${chosenTile.aka ? 1 : 0}`] || candMap[chosenTile.tile34]) : cands[0];
  const isOptimal = userCand && userCand.shanten_after === minSh && userCand.ukeire_count === maxUk;

  const banner = document.getElementById("eff-verdict-banner");
  if (chosenTile) {
    playSFX("tileDiscard");
    setTimeout(() => playSFX(isOptimal ? "correct" : "wrong"), 90);
  }
  if (isOptimal) {
    banner.className = "verdict-banner optimal";
    banner.innerHTML = `⭕ 最大受け入れ達成！ <strong>【打 ${userCand.tile.name}】</strong> で受け入れ <strong>${userCand.ukeire_types}種 ${userCand.ukeire_count}枚</strong>（良形率 ${userCand.good_shape_rate}%）です！`;
  } else if (userCand) {
    banner.className = "verdict-banner mistake";
    banner.innerHTML = `❌ 受け入れロスあり！ あなたの選択 <strong>【打 ${userCand.tile.name}】</strong> は ${userCand.ukeire_count}枚（最大は <strong>${maxUk}枚</strong>）です。`;
  }

  document.getElementById("eff-ai-commentary").innerHTML = formatMarkdownBold(prob.analysis.commentary);
  renderFocusAdvices(prob.analysis.focus_advices || [], "eff-focus-advices");

  // 牌効率順（シャンテン昇順・受け入れ降順・良形率降順）にソートして表示
  const effSorted = [...cands].sort(
    (a, b) => a.shanten_after - b.shanten_after || b.ukeire_count - a.ukeire_count || b.good_shape_rate - a.good_shape_rate
  );

  const tbody = document.querySelector("#eff-candidates-table tbody");
  tbody.innerHTML = "";
  effSorted.forEach((c, idx) => {
    const tr = document.createElement("tr");
    if (c.shanten_after === minSh && c.ukeire_count === maxUk) tr.className = "row-best";

    const ukeireWrap = document.createElement("div");
    ukeireWrap.className = "mini-tiles-row";
    (c.ukeire_tiles || []).forEach((u) => {
      const mini = createTileElement(u.tile, {
        small: true,
        clickable: true,
        onClick: () => simulateDrawAfterDiscard(c.tile, u.tile),
      });
      ukeireWrap.appendChild(mini);
    });

    tr.innerHTML = `
      <td><strong>#${idx + 1}</strong></td>
      <td><strong>${c.tile.name}</strong></td>
      <td>${c.shanten_after === 0 ? "聴牌" : c.shanten_after + "向聴"}</td>
      <td><strong>${c.ukeire_types}種 ${c.ukeire_count}枚</strong></td>
      <td>${c.shanten_after <= 1 ? c.good_shape_rate + "% (平均" + c.avg_tenpai_waits + "枚)" : "-"}</td>
      <td>${c.ai_prob}%</td>
      <td class="uk-sim-cell"></td>`;
    tr.querySelector(".uk-sim-cell").appendChild(ukeireWrap);
    tbody.appendChild(tr);
  });
}

async function answerEfficiency(chosenTile) {
  const wasAnswered = state.efficiencyAnswered;
  state.efficiencyAnswered = true;
  renderEfficiencyView(chosenTile);

  if (!wasAnswered && state.efficiencyProblem) {
    const cands = state.efficiencyProblem.analysis.candidates || [];
    const minSh = Math.min(...cands.map((c) => c.shanten_after));
    const maxUk = Math.max(...cands.filter((c) => c.shanten_after === minSh).map((c) => c.ukeire_count));
    const userCand = cands.find((c) => c.tile.tile34 === chosenTile.tile34);
    const isOptimal = Boolean(userCand && userCand.shanten_after === minSh && userCand.ukeire_count === maxUk);
    const bestCand = cands.find((c) => c.shanten_after === minSh && c.ukeire_count === maxUk);

    await fetch("/api/drill/record", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode: "efficiency",
        is_optimal: isOptimal,
        problem_data: {
          title: state.efficiencyProblem.title,
          category: state.efficiencyProblem.category,
          hand_str: state.efficiencyProblem.hand_str,
          dora_str: state.efficiencyProblem.dora_indicators?.[0]?.code || "1m",
          turn: state.efficiencyProblem.turn,
        },
        chosen_code: chosenTile.code,
        best_code: bestCand ? bestCand.tile.code : "",
        rule_profile: state.ruleProfile,
      }),
    });
    refreshMistakeBadge();
  }
}

function simulateDrawAfterDiscard(discardTile, drawnTile) {
  // 現在の14枚からdiscardTileを1枚除き、drawnTileを1枚加えた新しい手牌文字列を作って解析
  const currentTiles = [...state.efficiencyProblem.hand];
  const idx = currentTiles.findIndex((t) => t.tile34 === discardTile.tile34);
  if (idx !== -1) currentTiles.splice(idx, 1);
  currentTiles.push(drawnTile);

  const codes = currentTiles.map((t) => t.code).join("");
  document.getElementById("input-custom-hand").value = codes;
  const doraStr = document.getElementById("input-custom-dora").value || "4m";
  analyzeCustomHandString(codes, doraStr);
}

document.querySelectorAll(".eff-gen-btn").forEach((btn) => {
  btn.addEventListener("click", () => loadNewEfficiency(btn.dataset.cat));
});

document.getElementById("btn-analyze-custom").addEventListener("click", () => {
  const handStr = document.getElementById("input-custom-hand").value.trim();
  const doraStr = document.getElementById("input-custom-dora").value.trim() || "4m";
  analyzeCustomHandString(handStr, doraStr);
});

// ==================== 6. SVG 5軸レーダーチャート & 成長推移グラフ ====================
const AXIS_ORDER = ["efficiency", "value", "push_fold", "defense", "decision"];

function tile34ToMiniObj(t34) {
  const suit = t34 < 9 ? "m" : t34 < 18 ? "p" : t34 < 27 ? "s" : "z";
  const num = t34 < 27 ? (t34 % 9) + 1 : t34 - 27 + 1;
  const name =
    suit === "m"
      ? MAN_KANJI[num - 1] + "萬"
      : suit === "p"
      ? num + "筒"
      : suit === "s"
      ? num + "索"
      : HONOR_KANJI[num - 1];
  return { id: t34 * 4 + 1, tile34: t34, suit, num, aka: false, name };
}

function getScoreColor(score) {
  if (score === null || score === undefined) return "#64748b";
  if (score >= 85) return "#10b981";
  if (score >= 70) return "#38bdf8";
  if (score >= 55) return "#f59e0b";
  return "#f43f5e";
}

function renderRadarChartSVG(axisMap, containerId) {
  const container = document.getElementById(containerId);
  if (!container) return;

  const cx = 165;
  const cy = 152;
  const R = 104;
  const n = AXIS_ORDER.length;

  const getPt = (idx, pct) => {
    const angle = -Math.PI / 2 + (idx * 2 * Math.PI) / n;
    const r = (R * Math.max(0, Math.min(100, pct))) / 100;
    return [cx + r * Math.cos(angle), cy + r * Math.sin(angle)];
  };

  let gridHtml = "";
  [20, 40, 60, 80, 100].forEach((level) => {
    const pts = AXIS_ORDER.map((_, i) => getPt(i, level).map((v) => v.toFixed(1)).join(",")).join(" ");
    gridHtml += `<polygon points="${pts}" fill="none" stroke="rgba(255,255,255,${level === 100 ? 0.25 : 0.11})" stroke-width="${level === 100 ? 1.4 : 1}" />`;
  });

  let spokesHtml = "";
  let labelsHtml = "";
  const dataPts = [];
  let hasAnyData = false;

  AXIS_ORDER.forEach((ax, i) => {
    const [ex, ey] = getPt(i, 100);
    spokesHtml += `<line x1="${cx}" y1="${cy}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke="rgba(255,255,255,0.14)" stroke-width="1" />`;

    const info = (axisMap && axisMap[ax]) || { short: ax, score: null };
    const val = info.score !== null && info.score !== undefined ? Number(info.score) : 0;
    if (info.score !== null && info.score !== undefined) hasAnyData = true;
    dataPts.push(getPt(i, val));

    const [lx, ly] = getPt(i, 126);
    const scoreTxt = info.score !== null && info.score !== undefined ? `${Math.round(val)}点` : "未計測";
    const scoreCol = getScoreColor(info.score);
    labelsHtml += `
      <text x="${lx.toFixed(1)}" y="${(ly - 5).toFixed(1)}" text-anchor="middle" font-size="11.5" font-weight="700" fill="#e2e8f0">${info.short || ax}</text>
      <text x="${lx.toFixed(1)}" y="${(ly + 10).toFixed(1)}" text-anchor="middle" font-size="11" font-weight="800" fill="${scoreCol}">${scoreTxt}</text>`;
  });

  const polyPts = dataPts.map((p) => p.map((v) => v.toFixed(1)).join(",")).join(" ");
  const dotsHtml = hasAnyData
    ? dataPts
        .map(
          ([px, py]) =>
            `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="4.5" fill="#fde047" stroke="#0b1512" stroke-width="1.5" />`
        )
        .join("")
    : "";

  container.innerHTML = `
    <svg viewBox="0 0 330 300" style="width:100%; max-width:330px; height:auto;">
      <defs>
        <linearGradient id="radarGrad_${containerId}" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stop-color="#2dd4bf" stop-opacity="0.52"/>
          <stop offset="100%" stop-color="#e6c15a" stop-opacity="0.32"/>
        </linearGradient>
      </defs>
      ${gridHtml}
      ${spokesHtml}
      ${
        hasAnyData
          ? `<polygon points="${polyPts}" fill="url(#radarGrad_${containerId})" stroke="#2dd4bf" stroke-width="2.4" stroke-linejoin="round" />`
          : ""
      }
      ${dotsHtml}
      ${labelsHtml}
    </svg>`;
}

function renderAxisBars(axisMap, containerId) {
  const el = document.getElementById(containerId);
  if (!el) return;
  el.innerHTML = "";

  AXIS_ORDER.forEach((ax) => {
    const info = (axisMap && axisMap[ax]) || { name: ax, icon: "📌", score: null, samples: 0 };
    const hasScore = info.score !== null && info.score !== undefined;
    const scoreVal = hasScore ? info.score : 0;
    const col = getScoreColor(info.score);
    const metaRight = hasScore
      ? `<strong style="color:${col};">${scoreVal}点</strong> <span style="color:#94a3b8; font-size:0.75rem;">(一致率 ${info.match_rate ?? "-"}% / ${info.samples ?? info.answered ?? 0}問)</span>`
      : `<span style="color:#64748b;">未計測</span>`;

    const row = document.createElement("div");
    row.className = "axis-bar-row";
    row.innerHTML = `
      <div class="axis-bar-head">
        <span>${info.icon || ""} <strong>${info.name}</strong></span>
        <span>${metaRight}</span>
      </div>
      <div class="axis-bar-track">
        <div class="axis-bar-fill" style="width:${Math.min(100, scoreVal)}%; background:${col};"></div>
      </div>`;
    el.appendChild(row);
  });
}

function renderPrescriptions(prescriptions, containerId) {
  const el = document.getElementById(containerId);
  if (!el) return;
  el.innerHTML = "";

  if (!prescriptions || prescriptions.length === 0) {
    el.innerHTML = `
      <div class="prescription-card prio-3">
        <div class="prescription-title">✨ まだ改善対象のミスデータがありません</div>
        <div class="prescription-body">まずは「⚡ クイック弱点診断（15問）」を受けると、あなたの最も失点につながる粗トップ3と具体的な改善メニューが自動生成されます。</div>
        <div><button class="btn btn-primary" onclick="switchTab('diagnostic'); startDiagnostic('quick');">⚡ クイック弱点診断を開始</button></div>
      </div>`;
    return;
  }

  prescriptions.forEach((p) => {
    const card = document.createElement("div");
    card.className = `prescription-card prio-${p.priority || 1}`;
    card.innerHTML = `
      <div class="prescription-title">${p.title}</div>
      <div class="prescription-body">${p.detail}</div>
      <div style="display:flex; gap:8px; flex-wrap:wrap; margin-top:4px;">
        <button class="btn btn-primary btn-topic" onclick="switchTab('diagnostic'); startDiagnostic('weakness', '${p.action_axis}')">${p.action_label}</button>
        ${
          p.action_axis === "defense"
            ? `<button class="btn btn-secondary btn-topic" onclick="switchTab('diagnostic'); startDiagnostic('betaori')">🛡️ 3巡連続ベタオリ特訓</button>`
            : ""
        }
      </div>`;
    el.appendChild(card);
  });
}

function renderTrendChartSVG(runs, containerId) {
  const el = document.getElementById(containerId);
  if (!el) return;

  if (!runs || runs.length === 0) {
    el.innerHTML = `<p style="color:#94a3b8; font-size:0.86rem; text-align:center;">弱点診断テストを完了すると、ここに総合スコアと悪手率の成長推移グラフが表示されます。</p>`;
    return;
  }

  const W = 440;
  const H = 200;
  const padL = 38;
  const padR = 20;
  const padT = 18;
  const padB = 34;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const n = runs.length;
  const xPos = (i) => (n === 1 ? padL + plotW / 2 : padL + (i / (n - 1)) * plotW);
  const yPos = (val) => padT + plotH - (Math.max(0, Math.min(100, val)) / 100) * plotH;

  let grid = "";
  [0, 25, 50, 75, 100].forEach((v) => {
    const y = yPos(v);
    grid += `
      <line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="rgba(255,255,255,0.1)" stroke-width="1"/>
      <text x="${padL - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="10" fill="#94a3b8">${v}</text>`;
  });

  const pts = runs.map((r, i) => [xPos(i), yPos(r.overall_score || 0), r]);
  const lineStr = pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const areaStr =
    pts.length > 1
      ? `${pts[0][0].toFixed(1)},${(padT + plotH).toFixed(1)} ${lineStr} ${pts[pts.length - 1][0].toFixed(1)},${(padT + plotH).toFixed(1)}`
      : "";

  const dots = pts
    .map(([x, y, r], i) => {
      const lbl = `#${i + 1}`;
      return `
        <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" fill="#fde047" stroke="#0b1512" stroke-width="1.5">
          <title>${r.timestamp} | 総合 ${r.overall_score}点 (${r.rank_name})</title>
        </circle>
        <text x="${x.toFixed(1)}" y="${(y - 9).toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#fef08a">${Math.round(r.overall_score)}</text>
        <text x="${x.toFixed(1)}" y="${H - 10}" text-anchor="middle" font-size="10" fill="#94a3b8">${lbl}</text>`;
    })
    .join("");

  el.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" style="width:100%; max-width:460px; height:auto;">
      <defs>
        <linearGradient id="trendFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#10b981" stop-opacity="0.38"/>
          <stop offset="100%" stop-color="#10b981" stop-opacity="0.02"/>
        </linearGradient>
      </defs>
      ${grid}
      ${areaStr ? `<polygon points="${areaStr}" fill="url(#trendFill)" />` : ""}
      ${pts.length > 1 ? `<polyline points="${lineStr}" fill="none" stroke="#2dd4bf" stroke-width="2.5" stroke-linejoin="round" />` : ""}
      ${dots}
    </svg>`;
}

// ==================== 7. 統合・弱点診断スイート ====================
function showDiagnosticLauncher() {
  stopDiagTimer();
  document.getElementById("diag-launcher-view").classList.remove("hidden");
  document.getElementById("diag-runner-view").classList.add("hidden");
  document.getElementById("diag-report-view").classList.add("hidden");
  loadDiagnosticLauncherSummary();
}

async function loadDiagnosticLauncherSummary() {
  const res = await fetch("/api/diagnostic/summary");
  const prof = await res.json();
  const wrap = document.getElementById("diag-launcher-summary-content");
  if (!wrap) return;

  if (!prof || prof.total_samples === 0) {
    wrap.innerHTML = `
      <div style="grid-column: 1 / -1; text-align:center; padding:18px; color:#94a3b8;">
        <p style="font-size:0.95rem; margin-bottom:8px;">まだ診断データがありません。上の<strong>「⚡ クイック弱点診断（15問）」</strong>を受けると、ここにあなたの5軸レーダーと最優先で直すべき課題が表示されます。</p>
      </div>`;
    return;
  }

  const ri = prof.rank_info || {};
  wrap.innerHTML = `
    <div>
      <div class="dash-rank-banner">
        <div class="rank-badge-lg">
          <div class="rank-tier-circle" style="background:${ri.color || "#e6c15a"};">${ri.tier || "-"}</div>
          <div>
            <div style="font-size:0.78rem; color:#94a3b8;">現在の推定レベル（累計 ${prof.total_samples}打牌評価）</div>
            <div style="font-size:1.15rem; font-weight:800; color:${ri.color || "#fde047"};">${ri.rank_name || "-"}</div>
            <div style="font-size:0.82rem; color:#cbd5e1;">総合スコア <strong>${prof.overall_score ?? "-"}点</strong> ／ 悪手率 <strong>${prof.blunder_rate ?? 0}%</strong></div>
          </div>
        </div>
      </div>
      <div id="launcher-radar-svg" class="radar-wrap"></div>
    </div>
    <div>
      <h4 style="margin-top:0; color:#fde047;">🎯 いま最優先で改善すべきポイント</h4>
      <div id="launcher-prescriptions" class="prescriptions-list"></div>
    </div>`;

  renderRadarChartSVG(prof.axes, "launcher-radar-svg");
  renderPrescriptions(prof.prescriptions, "launcher-prescriptions");
}

function stopDiagTimer() {
  if (state.diagTimerInterval) {
    clearInterval(state.diagTimerInterval);
    state.diagTimerInterval = null;
  }
}

function updateDiagTimerDisplay() {
  const elapsed = Math.floor((Date.now() - state.diagStartTime) / 1000);
  const mm = String(Math.floor(elapsed / 60)).padStart(2, "0");
  const ss = String(elapsed % 60).padStart(2, "0");
  const el = document.getElementById("diag-run-timer");
  if (el) el.textContent = `⏱️ ${mm}:${ss}`;
}

async function startDiagnostic(mode = "quick", focusAxis = null) {
  state.diagInstantFeedback = Boolean(document.getElementById("toggle-diag-instant-fb")?.checked);
  const res = await fetch("/api/diagnostic/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode, focus_axis: focusAxis, rule_profile: state.ruleProfile }),
  });
  const session = await res.json();

  state.diagSession = session;
  state.diagIndex = 0;
  state.diagAnswers = [];
  state.diagPendingRiichiTile = null;
  state.diagStartTime = Date.now();

  document.getElementById("diag-launcher-view").classList.add("hidden");
  document.getElementById("diag-report-view").classList.add("hidden");
  document.getElementById("diag-runner-view").classList.remove("hidden");
  document.getElementById("diag-run-mode-title").textContent = session.title;

  stopDiagTimer();
  updateDiagTimerDisplay();
  state.diagTimerInterval = setInterval(updateDiagTimerDisplay, 1000);

  initCurrentDiagQuestionState();
  renderDiagnosticQuestion();
}

function initCurrentDiagQuestionState() {
  const q = state.diagSession.questions[state.diagIndex];
  state.diagPendingRiichiTile = null;
  state.diagBetaoriStep = 0;
  state.diagBetaoriChoices = [];
  state.diagBetaoriHand = [...(q.hand || [])];
  state.diagBetaoriOpponents = JSON.parse(JSON.stringify(q.opponents || []));
  document.getElementById("diag-riichi-choice-box").classList.add("hidden");
  document.getElementById("diag-instant-fb-box").classList.add("hidden");
}

function renderDiagnosticQuestion() {
  const sess = state.diagSession;
  if (!sess) return;
  const q = sess.questions[state.diagIndex];
  if (!q) return;

  const winds = ["東", "南", "西", "北"];
  const pct = Math.round((state.diagIndex / sess.total_questions) * 100);
  document.getElementById("diag-progress-fill").style.width = `${pct}%`;
  document.getElementById("diag-run-counter").textContent = `問 ${state.diagIndex + 1} / ${sess.total_questions}`;
  document.getElementById("diag-run-axis-badge").textContent = `${q.axis_icon} ${q.axis_name}`;
  document.getElementById("diag-situation-banner").textContent = `📍 状況：${q.situation_label}`;
  document.getElementById("diag-q-title").textContent = q.title;
  document.getElementById("diag-winds").textContent = `${winds[q.round_wind]}場 ${winds[q.seat_wind]}家`;
  document.getElementById("diag-turn").textContent = `${q.turn + state.diagBetaoriStep}巡目`;
  document.getElementById("diag-shanten-text").textContent =
    q.question_type === "betaori_seq" ? "ベタオリ守備局面" : formatShantenLabel(q.analysis.current_shanten);

  const doraWrap = document.getElementById("diag-dora-ind");
  doraWrap.innerHTML = "";
  (q.dora_indicators || []).forEach((d) => doraWrap.appendChild(createTileElement(d, { small: true })));
  document.getElementById("diag-dora-name").textContent = (q.dora_tiles || []).map((t) => t.name).join("・");

  // ベタオリ連続手順バー
  const betaBar = document.getElementById("diag-betaori-bar");
  const totalSteps = q.question_type === "betaori_seq" ? 1 + (q.betaori_steps || []).length : 1;
  if (q.question_type === "betaori_seq") {
    betaBar.classList.remove("hidden");
    const prevLog = state.diagBetaoriChoices.length
      ? ` ｜ これまで切った牌: ${state.diagBetaoriChoices.map((c) => c.name).join(" ➔ ")}`
      : "";
    betaBar.innerHTML = `🛡️ <strong>3巡連続ベタオリチャレンジ（ステップ ${state.diagBetaoriStep + 1} / ${totalSteps}）</strong>：最も放銃リスクが低い安全牌を順に選び抜いてください。${prevLog}`;
  } else {
    betaBar.classList.add("hidden");
  }

  // 他家リーチ・副露表示
  const activeOpps = q.question_type === "betaori_seq" ? state.diagBetaoriOpponents : (q.opponents || []);
  const oppBox = document.getElementById("diag-opponents-box");
  if (activeOpps.length > 0) {
    oppBox.classList.remove("hidden");
    const opp = activeOpps[0];
    const threatText = opp.is_riichi ? "リーチ宣言中！" : `${(opp.melds || []).length}副露（テンパイ気配）！`;
    oppBox.innerHTML = `
      <div style="margin-bottom:6px;">
        <strong>⚠️ 場況警戒: ${opp.name} が${threatText}</strong>
        <span style="font-size:0.82rem; color:#fecdd3;">（河の捨て牌から現物・中スジ・カベ・端スジを読み取りましょう）</span>
      </div>
      <div id="diag-opp-river-tiles" class="mini-tiles-row"></div>`;
    const oppRiverWrap = oppBox.querySelector("#diag-opp-river-tiles");
    (opp.safe_tiles34 || []).forEach((t34, i, arr) => {
      oppRiverWrap.appendChild(
        createTileElement(tile34ToMiniObj(t34), {
          small: true,
          isLatestDiscard: q.question_type === "betaori_seq" && state.diagBetaoriStep > 0 && i === arr.length - 1,
        })
      );
    });
  } else {
    oppBox.classList.add("hidden");
  }

  // プロンプト文言
  const promptEl = document.getElementById("diag-question-prompt");
  if (q.question_type === "riichi_choice") {
    promptEl.textContent = "👇 聴牌チャンス！まず切る牌をクリックし、次に「リーチ／ダマ」を選択してください";
  } else if (q.question_type === "betaori_seq") {
    promptEl.textContent = `👇 【ステップ ${state.diagBetaoriStep + 1}/${totalSteps}】最も安全にオリられる牌をクリックしてください`;
  } else {
    promptEl.textContent = "👇 場況・点棒・受け入れ・打点・危険度を総合判断して、切る牌をクリックしてください";
  }

  // 手牌描画
  const handEl = document.getElementById("diag-hand-container");
  handEl.innerHTML = "";
  const activeHand = q.question_type === "betaori_seq" ? state.diagBetaoriHand : q.hand;

  activeHand.forEach((tile, idx) => {
    const isSelectedRiichi = state.diagPendingRiichiTile && state.diagPendingRiichiTile.id === tile.id;
    const isNewDraw = q.question_type === "betaori_seq" && state.diagBetaoriStep > 0 && idx === activeHand.length - 1;
    handEl.appendChild(
      createTileElement(tile, {
        clickable: true,
        isTsumoGap: isNewDraw,
        highlightChosen: Boolean(isSelectedRiichi),
        onClick: (t) => handleDiagnosticTileClick(t),
      })
    );
  });
}

function handleDiagnosticTileClick(tile) {
  const q = state.diagSession.questions[state.diagIndex];
  if (!q) return;
  if (!document.getElementById("diag-instant-fb-box").classList.contains("hidden")) return;
  playSFX("tileDiscard");

  // 1. 聴牌時のリーチ／ダマ2択問題
  if (q.question_type === "riichi_choice") {
    const cand = (q.analysis.candidates || []).find((c) => c.tile.tile34 === tile.tile34 && c.tile.aka === tile.aka)
      || (q.analysis.candidates || []).find((c) => c.tile.tile34 === tile.tile34);
    if (cand && cand.shanten_after === 0) {
      state.diagPendingRiichiTile = tile;
      renderDiagnosticQuestion();
      const box = document.getElementById("diag-riichi-choice-box");
      box.classList.remove("hidden");
      document.getElementById("diag-riichi-selected-msg").textContent =
        `【打 ${tile.name}】でテンパイ！ リーチ宣言しますか？それともダマテンにしますか？`;
      return;
    }
    // テンパイ崩しの牌を選んだ場合はそのままダマ扱いで記録
    finalizeDiagnosticAnswer({
      problem_id: q.problem_id,
      chosen_tile34: tile.tile34,
      chosen_aka: tile.aka,
      chosen_tile: tile,
      declare_riichi: false,
    });
    return;
  }

  // 2. 3巡連続ベタオリ問題
  if (q.question_type === "betaori_seq") {
    state.diagBetaoriChoices.push({
      tile34: tile.tile34,
      aka: tile.aka,
      name: tile.name,
    });
    const steps = q.betaori_steps || [];
    if (state.diagBetaoriStep < steps.length) {
      const nextStep = steps[state.diagBetaoriStep];
      // 選んだ牌を1枚抜いて、次巡ツモ牌を追加＆他家の河に1枚追加
      const rmIdx = state.diagBetaoriHand.findIndex((t) => t.id === tile.id);
      if (rmIdx !== -1) state.diagBetaoriHand.splice(rmIdx, 1);
      state.diagBetaoriHand.sort((a, b) => a.tile34 - b.tile34);
      state.diagBetaoriHand.push(nextStep.draw_tile);
      if (state.diagBetaoriOpponents[0]) {
        state.diagBetaoriOpponents[0].safe_tiles34.push(nextStep.opp_discard_tile.tile34);
      }
      state.diagBetaoriStep += 1;
      renderDiagnosticQuestion();
      return;
    }

    // 全3巡完了
    finalizeDiagnosticAnswer({
      problem_id: q.problem_id,
      chosen_tile34: state.diagBetaoriChoices[0].tile34,
      chosen_aka: state.diagBetaoriChoices[0].aka,
      chosen_tile: tile,
      step_choices: [...state.diagBetaoriChoices],
    });
    return;
  }

  // 3. 通常打牌問題
  finalizeDiagnosticAnswer({
    problem_id: q.problem_id,
    chosen_tile34: tile.tile34,
    chosen_aka: tile.aka,
    chosen_tile: tile,
  });
}

function finalizeDiagnosticAnswer(ansObj) {
  const q = state.diagSession.questions[state.diagIndex];
  document.getElementById("diag-riichi-choice-box").classList.add("hidden");
  state.diagAnswers.push(ansObj);

  if (state.diagInstantFeedback && q.question_type !== "betaori_seq") {
    const best = q.analysis.best_choice;
    const isMatch = best && ansObj.chosen_tile34 === best.tile.tile34 && ansObj.chosen_aka === best.tile.aka;
    setTimeout(() => playSFX(isMatch ? "correct" : "wrong"), 90);
    let riichiNote = "";
    if (q.question_type === "riichi_choice" && q.analysis.riichi_advice) {
      const recR = q.analysis.riichi_advice.recommend_riichi ? "リーチ" : "ダマ";
      riichiNote = `<br>⚡ 立直判断AI推奨: <strong>${recR}</strong>（${q.analysis.riichi_advice.reason}）`;
    }
    const fbBox = document.getElementById("diag-instant-fb-box");
    fbBox.classList.remove("hidden");
    fbBox.innerHTML = `
      <div class="verdict-banner ${isMatch ? "optimal" : "suboptimal"}" style="margin-bottom:8px;">
        ${isMatch ? `⭕ 最善打牌一致！【打 ${best.tile.name}】` : `💡 AI最推奨は【打 ${best.tile.name}】（推奨度 ${best.ai_prob}%）`}
      </div>
      <div style="font-size:0.86rem; color:#e2e8f0; margin-bottom:10px;">
        ${formatMarkdownBold(q.analysis.commentary)}${riichiNote}
      </div>
      <button class="btn btn-primary" id="btn-diag-next-q">
        ${state.diagIndex + 1 < state.diagSession.total_questions ? "▶️ 次の問題へ進む" : "🏁 採点して弱点診断レポートを見る"}
      </button>`;
    fbBox.querySelector("#btn-diag-next-q").onclick = () => advanceDiagnosticQuestion();
    return;
  }

  advanceDiagnosticQuestion();
}

function advanceDiagnosticQuestion() {
  if (state.diagIndex + 1 < state.diagSession.total_questions) {
    state.diagIndex += 1;
    initCurrentDiagQuestionState();
    renderDiagnosticQuestion();
  } else {
    finishDiagnosticSession();
  }
}

async function finishDiagnosticSession() {
  stopDiagTimer();
  const elapsedSec = Math.max(1, Math.floor((Date.now() - state.diagStartTime) / 1000));
  document.getElementById("diag-progress-fill").style.width = "100%";

  const res = await fetch("/api/diagnostic/submit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode: state.diagSession.mode,
      answers: state.diagAnswers,
      elapsed_seconds: elapsedSec,
      rule_profile: state.ruleProfile,
    }),
  });
  const payload = await res.json();
  state.diagLastReport = payload.report;
  state.diagFilterMissOnly = false;
  refreshMistakeBadge();
  renderDiagnosticReport(payload.report);
  playSFX("win");
}

function renderDiagnosticReport(report) {
  document.getElementById("diag-launcher-view").classList.add("hidden");
  document.getElementById("diag-runner-view").classList.add("hidden");
  document.getElementById("diag-report-view").classList.remove("hidden");

  const ri = report.rank_info || {};
  const mm = Math.floor((report.elapsed_seconds || 0) / 60);
  const ss = String((report.elapsed_seconds || 0) % 60).padStart(2, "0");

  document.getElementById("diag-report-hero").innerHTML = `
    <div class="diag-hero-summary-row">
      <div class="rank-badge-lg">
        <div class="rank-tier-circle" style="background:${ri.color || "#e6c15a"};">${ri.tier || "A"}</div>
        <div>
          <div style="font-size:0.8rem; color:#94a3b8;">高精度 弱点診断レポート（${report.total_questions}問 ｜ 所要 ${mm}分${ss}秒）</div>
          <h2 style="margin:2px 0; color:${ri.color || "#fde047"};">${ri.rank_name || "計測完了"}</h2>
          <p style="font-size:0.86rem; color:#e2e8f0; max-width:600px;">${ri.summary || ""}</p>
        </div>
      </div>

      <div class="diag-kpi-strip">
        <div class="diag-kpi-item">
          <div class="diag-kpi-val" style="color:${getScoreColor(report.overall_score)};">${report.overall_score}点</div>
          <div class="diag-kpi-lbl">総合精度スコア</div>
        </div>
        <div class="diag-kpi-item">
          <div class="diag-kpi-val">${report.match_rate}%</div>
          <div class="diag-kpi-lbl">AI最善一致率</div>
        </div>
        <div class="diag-kpi-item">
          <div class="diag-kpi-val" style="color:${report.blunder_rate > 15 ? "#f43f5e" : "#6ee7b7"};">${report.blunder_rate}%</div>
          <div class="diag-kpi-lbl">大悪手率</div>
        </div>
        <div class="diag-kpi-item">
          <div class="diag-kpi-val">-${report.avg_ev_loss}</div>
          <div class="diag-kpi-lbl">1打平均EVロス</div>
        </div>
      </div>
    </div>`;

  renderRadarChartSVG(report.axis_summary, "diag-report-radar");
  renderAxisBars(report.axis_summary, "diag-report-axis-bars");
  renderPrescriptions(report.prescriptions, "diag-report-prescriptions");

  // ワースト3悪手ハイライト
  const worstEl = document.getElementById("diag-report-worst");
  worstEl.innerHTML = "";
  if (!report.worst_plays || report.worst_plays.length === 0) {
    worstEl.innerHTML = `<p style="color:#6ee7b7;">🎉 素晴らしい！今回の診断では大きな粗（悪手）はありませんでした。</p>`;
  } else {
    report.worst_plays.forEach((w, idx) => {
      const card = document.createElement("div");
      card.className = "worst-play-card";
      card.innerHTML = `
        <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap;">
          <span class="sev-badge ${w.severity}">ワースト #${idx + 1} (${w.mistake_label})</span>
          <strong style="color:#fda4af;">EVロス -${w.ev_loss}</strong>
        </div>
        <div style="font-weight:700; font-size:0.9rem; color:#fef08a;">問${w.q_number}: ${w.title}</div>
        <div style="font-size:0.82rem; color:#94a3b8;">
          あなたの選択: <strong style="color:#fda4af;">打${w.chosen_tile.name}</strong>
          ➔ AI最善: <strong style="color:#6ee7b7;">打${w.best_tile.name}</strong>
        </div>
        <div style="font-size:0.82rem; color:#e2e8f0; line-height:1.45;">${w.diagnosis_reason}</div>
        <div>
          <button class="btn btn-outline btn-topic btn-open-calc">🔍 牌効率計算機で詳細解析</button>
        </div>`;
      card.querySelector(".btn-open-calc").onclick = () => {
        switchTab("efficiency");
        document.getElementById("input-custom-hand").value = w.hand_str;
        document.getElementById("input-custom-dora").value = w.dora_str || "1m";
        analyzeCustomHandString(w.hand_str, w.dora_str || "1m");
      };
      worstEl.appendChild(card);
    });
  }

  renderDiagnosticReviewsList();
}

function renderDiagnosticReviewsList() {
  const report = state.diagLastReport;
  if (!report) return;
  const listEl = document.getElementById("diag-report-reviews");
  listEl.innerHTML = "";

  const items = state.diagFilterMissOnly
    ? (report.reviews || []).filter((r) => !r.is_optimal)
    : report.reviews || [];

  if (items.length === 0) {
    listEl.innerHTML = `<p style="color:#6ee7b7;">表示対象のミス問題はありません！</p>`;
    return;
  }

  items.forEach((r) => {
    const sevText = r.severity === "optimal" ? "最善一致" : r.severity === "minor" ? "惜しい次点" : r.severity === "mistake" ? "疑問手" : "大悪手";
    let stepHtml = "";
    if (r.step_results && r.step_results.length > 0) {
      stepHtml = `<div style="margin-top:6px; font-size:0.8rem; color:#bae6fd;">` +
        r.step_results
          .map(
            (st) =>
              `<span>${st.step}巡目: 打${st.chosen_tile.name}(${st.chosen_danger}% ${st.chosen_tag}) ${st.is_optimal ? "⭕" : `➔ 最善:打${st.best_tile.name}(${st.best_danger}% ${st.best_tag})`}</span>`
          )
          .join(" ｜ ") +
        `</div>`;
    }
    let riichiHtml = "";
    if (r.question_type === "riichi_choice" && r.riichi_advice) {
      const uStr = r.user_riichi ? "リーチ" : "ダマ";
      const aiStr = r.riichi_advice.recommend_riichi ? "リーチ" : "ダマ";
      riichiHtml = `<span class="tag-badge">あなた:${uStr} / AI推奨:${aiStr}</span>`;
    }

    const div = document.createElement("div");
    div.className = "review-item";
    div.innerHTML = `
      <div style="flex:1; min-width:260px;">
        <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:4px;">
          <span class="sev-badge ${r.severity}">${sevText} (${r.score}点)</span>
          <span class="tag-badge">${r.axis_name}</span>
          ${r.mistake_tag ? `<span class="tag-badge" style="color:#fda4af;">${r.mistake_label}</span>` : ""}
          ${riichiHtml}
          <strong>問${r.q_number}: ${r.title}</strong>
        </div>
        <div style="font-size:0.82rem; color:#94a3b8; margin-bottom:3px;">
          状況: ${r.situation_label} ｜ 手牌: <code>${r.hand_str}</code> ｜ 選択: <strong>打${r.chosen_tile.name}</strong> / AI最善: <strong>打${r.best_tile.name}</strong> (EVロス -${r.ev_loss})
        </div>
        <div style="font-size:0.83rem; color:#e2e8f0;">${r.diagnosis_reason}</div>
        ${stepHtml}
      </div>
      <div>
        <button class="btn btn-outline btn-topic btn-calc-rev">🔍 解析</button>
      </div>`;
    div.querySelector(".btn-calc-rev").onclick = () => {
      switchTab("efficiency");
      document.getElementById("input-custom-hand").value = r.hand_str;
      document.getElementById("input-custom-dora").value = r.dora_str || "1m";
      analyzeCustomHandString(r.hand_str, r.dora_str || "1m");
    };
    listEl.appendChild(div);
  });
}

// 診断UIイベント紐付け
document.getElementById("btn-diag-abort").addEventListener("click", () => {
  if (confirm("診断テストを中断してメニューに戻りますか？")) {
    showDiagnosticLauncher();
  }
});
document.getElementById("btn-diag-choose-riichi").addEventListener("click", () => {
  if (!state.diagPendingRiichiTile) return;
  const q = state.diagSession.questions[state.diagIndex];
  const t = state.diagPendingRiichiTile;
  finalizeDiagnosticAnswer({
    problem_id: q.problem_id,
    chosen_tile34: t.tile34,
    chosen_aka: t.aka,
    chosen_tile: t,
    declare_riichi: true,
  });
});
document.getElementById("btn-diag-choose-dama").addEventListener("click", () => {
  if (!state.diagPendingRiichiTile) return;
  const q = state.diagSession.questions[state.diagIndex];
  const t = state.diagPendingRiichiTile;
  finalizeDiagnosticAnswer({
    problem_id: q.problem_id,
    chosen_tile34: t.tile34,
    chosen_aka: t.aka,
    chosen_tile: t,
    declare_riichi: false,
  });
});
document.getElementById("btn-diag-cancel-riichi").addEventListener("click", () => {
  state.diagPendingRiichiTile = null;
  document.getElementById("diag-riichi-choice-box").classList.add("hidden");
  renderDiagnosticQuestion();
});
document.getElementById("btn-diag-filter-all").addEventListener("click", (e) => {
  state.diagFilterMissOnly = false;
  e.target.classList.add("active-topic");
  document.getElementById("btn-diag-filter-miss").classList.remove("active-topic");
  renderDiagnosticReviewsList();
});
document.getElementById("btn-diag-filter-miss").addEventListener("click", (e) => {
  state.diagFilterMissOnly = true;
  e.target.classList.add("active-topic");
  document.getElementById("btn-diag-filter-all").classList.remove("active-topic");
  renderDiagnosticReviewsList();
});

// ==================== 8. 統合カルテ・成績・苦手復習＆ブックマーク ====================
async function refreshMistakeBadge() {
  const res = await fetch("/api/dashboard");
  const data = await res.json();
  state.dashboard = data;
  const mistakeLen = (data.mistakes || []).length;
  document.getElementById("nav-mistake-count").textContent = mistakeLen;
  const mobileBadge = document.getElementById("nav-mistake-count-mobile");
  if (mobileBadge) {
    mobileBadge.textContent = mistakeLen > 0 ? `(${mistakeLen})` : "";
  }
}

async function exportUserProgress() {
  try {
    const res = await fetch("/api/progress/export");
    if (!res.ok) {
      alert("学習データの書き出しに失敗しました。");
      return;
    }
    const blob = await res.blob();
    const stamp = new Date().toISOString().slice(0, 10).replace(/-/g, "");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `janshin_user_progress_${stamp}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(a.href);
  } catch (e) {
    alert("学習データの書き出し中にエラーが発生しました。");
  }
}

async function importUserProgressFile(file) {
  if (!file) return;
  try {
    const text = await file.text();
    const res = await fetch("/api/progress/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: text,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "学習データの読み込みに失敗しました。" }));
      alert(err.detail || "学習データの読み込みに失敗しました。");
      return;
    }
    await refreshMistakeBadge();
    await loadDashboard();
    await loadDiagnosticLauncherSummary();
    alert("学習データを復元しました！");
  } catch (e) {
    alert("学習データJSONの読み込みに失敗しました。");
  }
}

async function loadDashboard() {
  await refreshMistakeBadge();
  const data = state.dashboard;
  if (!data) return;

  const prof = data.integrated_profile || {};
  const ri = prof.rank_info || {};

  // 統合ランクバナー＆5軸レーダー
  document.getElementById("dash-rank-banner").innerHTML = `
    <div class="rank-badge-lg">
      <div class="rank-tier-circle" style="background:${ri.color || "#64748b"};">${ri.tier || "-"}</div>
      <div>
        <div style="font-size:0.78rem; color:#94a3b8;">総合推定レベル（累計 ${prof.total_samples || 0}打牌を統合分析）</div>
        <div style="font-size:1.15rem; font-weight:800; color:${ri.color || "#e2e8f0"};">${ri.rank_name || "未計測"}</div>
        <div style="font-size:0.82rem; color:#cbd5e1;">
          総合精度: <strong>${prof.overall_score !== null && prof.overall_score !== undefined ? prof.overall_score + "点" : "-"}</strong>
          ｜ 大悪手率: <strong>${prof.blunder_rate ?? 0}%</strong>
        </div>
      </div>
    </div>`;

  renderRadarChartSVG(prof.axes, "dash-radar-chart");
  renderAxisBars(prof.axes, "dash-axis-bars");
  renderPrescriptions(prof.prescriptions, "dash-prescriptions-box");
  renderTrendChartSVG(prof.recent_runs || [], "dash-trend-chart");

  // 実戦AI対局スタッツ
  const ms = prof.match_stats || {};
  const insightEl = document.getElementById("dash-match-insight");
  if (prof.match_insight) {
    insightEl.classList.remove("hidden");
    insightEl.textContent = `💡 実戦傾向分析: ${prof.match_insight}`;
  } else {
    insightEl.classList.add("hidden");
  }

  document.getElementById("dash-match-stats-cards").innerHTML = `
    <div class="stat-box">
      <div class="stat-val">${ms.rounds_played || 0}局</div>
      <div class="stat-label">累計対局数</div>
    </div>
    <div class="stat-box">
      <div class="stat-val" style="color:#6ee7b7;">${ms.win_rate || 0}%</div>
      <div class="stat-label">和了率（平均 ${ms.avg_win_points ? ms.avg_win_points.toLocaleString() + "点" : "-"}）</div>
    </div>
    <div class="stat-box">
      <div class="stat-val" style="color:${(ms.deal_in_rate || 0) >= 16 ? "#f43f5e" : "#38bdf8"};">${ms.deal_in_rate || 0}%</div>
      <div class="stat-label">放銃率</div>
    </div>
    <div class="stat-box">
      <div class="stat-val">${ms.riichi_rate || 0}% / ${ms.meld_rate || 0}%</div>
      <div class="stat-label">立直率 / 副露率</div>
    </div>
    <div class="stat-box">
      <div class="stat-val">${ms.ai_match_rate || 0}%</div>
      <div class="stat-label">実戦AI最善一致率</div>
    </div>
    <div class="stat-box">
      <div class="stat-val" style="color:${(ms.blunder_rate || 0) > 12 ? "#f43f5e" : "#fde047"};">${ms.blunder_rate || 0}%</div>
      <div class="stat-label">実戦大悪手率 (平均ロス -${ms.avg_ev_loss || 0})</div>
    </div>`;

  // ドリル累計サマリー
  const s = data.stats || {};
  const effRate = s.efficiency_total > 0 ? Math.round((s.efficiency_optimal / s.efficiency_total) * 100) : 0;
  const nkRate = s.nanikiru_total > 0 ? Math.round((s.nanikiru_ai_match / s.nanikiru_total) * 100) : 0;

  document.getElementById("stats-summary-cards").innerHTML = `
    <div class="stat-box">
      <div class="stat-val">${(data.diagnostic_runs || []).length}回</div>
      <div class="stat-label">完了した弱点診断テスト</div>
    </div>
    <div class="stat-box">
      <div class="stat-val">${effRate}%</div>
      <div class="stat-label">牌効率 最大受け入れ選択率 (${s.efficiency_optimal || 0} / ${s.efficiency_total || 0}問)</div>
    </div>
    <div class="stat-box">
      <div class="stat-val">${nkRate}%</div>
      <div class="stat-label">実戦何切る AI最推奨一致率 (${s.nanikiru_ai_match || 0} / ${s.nanikiru_total || 0}問)</div>
    </div>
    <div class="stat-box">
      <div class="stat-val">${(data.mistakes || []).length}問</div>
      <div class="stat-label">ストック中の苦手復習問題</div>
    </div>`;

  // 苦手リスト描画（原因タグ・EVロス付き）
  const mContainer = document.getElementById("mistakes-list-container");
  mContainer.innerHTML = "";
  if (!data.mistakes || data.mistakes.length === 0) {
    mContainer.innerHTML = `<p style="color:#94a3b8;">現在ストックされている苦手問題はありません。診断テストやドリルで間違えた問題が原因タグ付きで自動追加されます。</p>`;
  } else {
    data.mistakes.forEach((m) => {
      const p = m.problem || {};
      const tagBadge = m.mistake_label ? `<span class="tag-badge" style="color:#fda4af;">${m.mistake_label}</span>` : "";
      const lossBadge = m.ev_loss ? `<span class="tag-badge">EVロス -${m.ev_loss}</span>` : "";
      const div = document.createElement("div");
      div.className = "review-item";
      div.innerHTML = `
        <div>
          <div style="margin-bottom:2px;">
            ${tagBadge}${lossBadge}
            <strong>[${p.category || m.mode}] ${p.title || "トレーニング問題"}</strong>
          </div>
          <div style="font-size:0.82rem; color:#94a3b8;">
            手牌: <code>${p.hand_str}</code> ｜ 前回の解答: ${m.chosen_code} (最善: ${m.best_code})
            ${m.resolved ? '<span style="color:#10b981; margin-left:8px;">✓ 復習クリア済</span>' : ""}
          </div>
        </div>
        <div style="display:flex; gap:8px;">
          <button class="btn btn-primary btn-retry">🔁 復習する</button>
          <button class="btn btn-outline btn-del">削除</button>
        </div>`;

      div.querySelector(".btn-retry").onclick = () => {
        switchTab("efficiency");
        document.getElementById("input-custom-hand").value = p.hand_str;
        document.getElementById("input-custom-dora").value = p.dora_str || "1m";
        analyzeCustomHandString(p.hand_str, p.dora_str || "1m");
      };
      div.querySelector(".btn-del").onclick = async () => {
        await fetch(`/api/mistakes/${m.id}`, { method: "DELETE" });
        loadDashboard();
      };
      mContainer.appendChild(div);
    });
  }

  // ブックマーク描画
  const bContainer = document.getElementById("bookmarks-list-container");
  bContainer.innerHTML = "";
  if (!data.bookmarks || data.bookmarks.length === 0) {
    bContainer.innerHTML = `<p style="color:#94a3b8;">対局中の「⭐ 現局面をブックマーク」ボタンから保存した局面がここに表示されます。</p>`;
  } else {
    data.bookmarks.forEach((bm) => {
      const div = document.createElement("div");
      div.className = "review-item";
      div.innerHTML = `
        <div>
          <strong>⭐ ${bm.title}</strong>
          <div style="font-size:0.82rem; color:#94a3b8;">手牌: <code>${bm.hand_str}</code> ｜ ドラ表示: ${bm.dora_str} ｜ ${bm.note || ""}</div>
        </div>
        <button class="btn btn-secondary btn-open-bm">🔍 計算機で開く</button>`;
      div.querySelector(".btn-open-bm").onclick = () => {
        switchTab("efficiency");
        document.getElementById("input-custom-hand").value = bm.hand_str;
        document.getElementById("input-custom-dora").value = bm.dora_str || "1m";
        analyzeCustomHandString(bm.hand_str, bm.dora_str || "1m");
      };
      bContainer.appendChild(div);
    });
  }
}

// Android Chrome / PWA の最上部オーバースクロール（下スワイプ）による誤リロードを完全抑止
function initPullToRefreshGuard() {
  let touchStartY = 0;
  let tracking = false;

  const canScrollUpInsideAncestor = (startEl) => {
    let cur = startEl;
    while (cur && cur !== document.body && cur !== document.documentElement) {
      if (cur.nodeType === 1) {
        const st = window.getComputedStyle(cur);
        const oy = st.overflowY;
        if ((oy === "auto" || oy === "scroll") && cur.scrollHeight > cur.clientHeight + 1 && cur.scrollTop > 0) {
          return true;
        }
      }
      cur = cur.parentElement;
    }
    return false;
  };

  document.addEventListener(
    "touchstart",
    (e) => {
      if (e.touches && e.touches.length === 1) {
        touchStartY = e.touches[0].clientY;
        tracking = true;
      } else {
        tracking = false;
      }
    },
    { passive: true }
  );

  document.addEventListener(
    "touchmove",
    (e) => {
      if (!tracking || !e.touches || e.touches.length !== 1) return;
      const dy = e.touches[0].clientY - touchStartY;
      if (dy <= 0) return;
      const pageTop = (window.scrollY || window.pageYOffset || 0) <= 0 &&
        (document.documentElement ? document.documentElement.scrollTop <= 0 : true) &&
        (document.body ? document.body.scrollTop <= 0 : true);
      if (pageTop && !canScrollUpInsideAncestor(e.target)) {
        if (e.cancelable) {
          e.preventDefault();
        }
      }
    },
    { passive: false }
  );

  document.addEventListener(
    "touchend",
    () => {
      tracking = false;
    },
    { passive: true }
  );
}

// ==================== 初期起動処理 ====================
window.addEventListener("DOMContentLoaded", () => {
  initPullToRefreshGuard();
  applyUIMode(state.uiMode, false);
  document.querySelectorAll(".ui-seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.ui) {
        playSFX("uiClick");
        applyUIMode(btn.dataset.ui, true);
      }
    });
  });
  window.addEventListener("resize", () => {
    applyUIMode(state.uiMode, false);
  });
  window.addEventListener("orientationchange", () => {
    setTimeout(() => {
      applyUIMode(state.uiMode, false);
    }, 150);
  });
  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", () => {
      // ピンチ/ダブルタップによる一時ズーム中はレイアウトを再計算しない
      if (window.visualViewport.scale && window.visualViewport.scale > 1.02) return;
      applyUIMode(state.uiMode, false);
    });
  }

  // スマホ向けコンパクト対局バーのボタン連携
  const mobReset = document.getElementById("btn-mob-reset-match");
  if (mobReset) mobReset.addEventListener("click", () => startNewRound(true));
  const mobNewRound = document.getElementById("btn-mob-new-round");
  if (mobNewRound) mobNewRound.addEventListener("click", () => startNewRound(false));
  const mobYakuman = document.getElementById("btn-mob-yakuman");
  if (mobYakuman) mobYakuman.addEventListener("click", () => toggleYakumanHaipaiMode());
  const deskYakuman = document.getElementById("btn-toggle-yakuman-mode");
  if (deskYakuman) deskYakuman.addEventListener("click", () => toggleYakumanHaipaiMode());
  const mobPaifu = document.getElementById("btn-mob-paifu");
  if (mobPaifu) mobPaifu.addEventListener("click", () => openPaifuModal("current"));

  // 詳細ルール設定（箱下あり/なし・ダブル役満設定）の初期同期＆変更連携
  syncMatchRulesUI();
  const chkHako = document.getElementById("toggle-rule-hakoshita");
  if (chkHako) {
    chkHako.addEventListener("change", () => {
      playSFX("uiClick");
      syncMatchRulesToBackend({ hakoshita: chkHako.checked });
    });
  }
  const chkDySuu = document.getElementById("toggle-rule-dy-suuankou");
  if (chkDySuu) {
    chkDySuu.addEventListener("change", () => {
      playSFX("uiClick");
      syncMatchRulesToBackend({ double_yakuman_suuankou_daisuushii: chkDySuu.checked });
    });
  }
  const chkDyFur = document.getElementById("toggle-rule-dy-furiten");
  if (chkDyFur) {
    chkDyFur.addEventListener("change", () => {
      playSFX("uiClick");
      syncMatchRulesToBackend({ double_yakuman_furiten_13_chuuren: chkDyFur.checked });
    });
  }
  // 起動時に保存済みの詳細ルールをバックエンドへ同期
  syncMatchRulesToBackend(null);
  const mobCoachBtn = document.getElementById("btn-mob-toggle-coach");
  if (mobCoachBtn) {
    mobCoachBtn.addEventListener("click", () => {
      const sidebar = document.getElementById("match-coach-sidebar");
      const next = !(sidebar && sidebar.classList.contains("mobile-drawer-open"));
      if (next) setMobileSettingsOpen(false);
      setMobileCoachOpen(next);
    });
  }
  const closeMobCoach = document.getElementById("btn-close-mobile-coach");
  if (closeMobCoach) {
    closeMobCoach.addEventListener("click", () => setMobileCoachOpen(false));
  }
  const mobSettingsBtn = document.getElementById("btn-mob-toggle-settings");
  if (mobSettingsBtn) {
    mobSettingsBtn.addEventListener("click", () => {
      const tb = document.getElementById("match-table-toolbar");
      const next = !(tb && tb.classList.contains("mobile-toolbar-open"));
      if (next) setMobileCoachOpen(false);
      setMobileSettingsOpen(next);
    });
  }
  const closeMobSettingsBtn = document.getElementById("btn-close-mobile-settings");
  if (closeMobSettingsBtn) {
    closeMobSettingsBtn.addEventListener("click", () => setMobileSettingsOpen(false));
  }
  const mobSettingsBackdrop = document.getElementById("mobile-settings-backdrop");
  if (mobSettingsBackdrop) {
    mobSettingsBackdrop.addEventListener("click", () => setMobileSettingsOpen(false));
  }
  const checkUpdateBtn = document.getElementById("btn-check-app-update");
  if (checkUpdateBtn) {
    checkUpdateBtn.addEventListener("click", () => {
      playSFX("uiClick");
      if (typeof window.checkForAppUpdate === "function") {
        window.checkForAppUpdate(true);
      } else {
        window.location.reload();
      }
    });
  }

  // プレイヤー詳細ポップアップ（名前タップで見切れた情報すべてを表示）
  document.querySelectorAll(".player-header-clickable").forEach((el) => {
    el.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const s = parseInt(el.dataset.seat, 10);
      if (!Number.isNaN(s)) openPlayerInfoPopup(s);
    });
  });
  const btnClosePip = document.getElementById("btn-close-player-info");
  if (btnClosePip) btnClosePip.addEventListener("click", closePlayerInfoPopup);
  const pipBg = document.getElementById("player-info-backdrop");
  if (pipBg) pipBg.addEventListener("click", closePlayerInfoPopup);

  // 局後悪手・疑問手 局面再現モーダル閉じる操作
  const btnCloseMr = document.getElementById("btn-close-mistake-replay");
  if (btnCloseMr) btnCloseMr.addEventListener("click", closeMistakeReplayModal);
  const mrBg = document.getElementById("mistake-replay-backdrop");
  if (mrBg) mrBg.addEventListener("click", closeMistakeReplayModal);

  // 対戦AI選択＆ランダム配置
  [1, 2, 3].forEach((seat) => {
    const sel = document.getElementById(`select-ai-seat-${seat}`);
    if (sel) {
      sel.addEventListener("change", () => {
        const s1 = document.getElementById("select-ai-seat-1")?.value || "miai_b";
        const s2 = document.getElementById("select-ai-seat-2")?.value || "miai_b";
        const s3 = document.getElementById("select-ai-seat-3")?.value || "miai_b";
        updateAiOpponents("custom", [s1, s2, s3]);
      });
    }
  });
  const btnShuffleAi = document.getElementById("btn-shuffle-ai-opponents");
  if (btnShuffleAi) {
    btnShuffleAi.addEventListener("click", () => updateAiOpponents("shuffle", null));
  }

  // 雀魂風ワンタップ自動化トグル（自動和了・鳴きなし・自動理牌）
  syncAutoAssistUI();
  const btnAutoWin = document.getElementById("btn-toggle-auto-win");
  if (btnAutoWin) {
    btnAutoWin.addEventListener("click", () => {
      state.autoWin = !state.autoWin;
      localStorage.setItem("janshin_auto_win", state.autoWin ? "true" : "false");
      playSFX("uiClick");
      syncAutoAssistUI();
      if (state.autoWin && state.matchData && !state.isAnimating) {
        scheduleAutoMatchAction(state.matchData);
      }
    });
  }
  const btnNoCall = document.getElementById("btn-toggle-no-call");
  if (btnNoCall) {
    btnNoCall.addEventListener("click", () => {
      state.noCall = !state.noCall;
      localStorage.setItem("janshin_no_call", state.noCall ? "true" : "false");
      playSFX("uiClick");
      syncAutoAssistUI();
      if (state.noCall && state.matchData && !state.isAnimating) {
        scheduleAutoMatchAction(state.matchData);
      }
    });
  }
  const btnAutoSort = document.getElementById("btn-toggle-auto-sort");
  if (btnAutoSort) {
    btnAutoSort.addEventListener("click", () => {
      state.autoSort = !state.autoSort;
      localStorage.setItem("janshin_auto_sort", state.autoSort ? "true" : "false");
      playSFX("uiClick");
      syncAutoAssistUI();
      if (state.matchData && !state.isAnimating) {
        renderMatchView(null);
      }
    });
  }
  document.addEventListener("click", (ev) => {
    if (state.armedTileEl && !ev.target.closest(".mj-tile")) {
      clearArmedTile();
    }
  });

  const btnExportProgress = document.getElementById("btn-export-progress");
  if (btnExportProgress) {
    btnExportProgress.addEventListener("click", exportUserProgress);
  }
  const inputImportProgress = document.getElementById("input-import-progress");
  if (inputImportProgress) {
    inputImportProgress.addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) {
        importUserProgressFile(e.target.files[0]);
        e.target.value = "";
      }
    });
  }

  syncRuleSwitcherUI();
  document.querySelectorAll(".rule-seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.rule) {
        playSFX("uiClick");
        setRuleProfile(btn.dataset.rule);
      }
    });
  });
  fetch("/api/game/rule_profile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rule_profile: state.ruleProfile }),
  }).catch(() => {});

  // 稼働中のAIエンジン状態（MIAI WebGPU/WASM/Native / フォールバック）をバッジへ反映
  fetch("/api/ai/status")
    .then((r) => (r.ok ? r.json() : null))
    .then((info) => {
      if (!info) return;
      const badge = document.getElementById("ai-engine-badge");
      if (badge) {
        badge.textContent = info.available
          ? (info.engine || "MIAI Engine (Mikiri v2612)")
          : (info.engine || "Local AI Engine (Fallback)");
      }
      const coachTitle = document.getElementById("coach-engine-title");
      if (coachTitle) {
        if (info.available) {
          const tag = info.backend === "webgpu" ? "MIAI WebGPU" : (info.backend === "wasm" ? "MIAI WASM" : "MIAI");
          coachTitle.textContent = `🤖 リアルタイムAI検討 (${tag})`;
        } else {
          coachTitle.textContent = "🤖 リアルタイムAI検討 (Fallback)";
        }
      }
    })
    .catch(() => {});

  initCuratedSelector();
  refreshMistakeBadge();
  loadDiagnosticLauncherSummary();

  // 誤リロード・アプリ再起動時も直前に開いていたタブ（特に対局中）へ自動復帰する
  try {
    const savedTab = localStorage.getItem("janshin_active_tab_v1");
    const allowedTabs = new Set(["diagnostic", "match", "nanikiru", "riichi-reading", "efficiency", "dashboard"]);
    if (savedTab && allowedTabs.has(savedTab) && savedTab !== state.activeTab) {
      switchTab(savedTab, { silent: true });
    }
  } catch (_) {}
});

