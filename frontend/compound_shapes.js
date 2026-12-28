// ==================== 複数枚複合形・分解＆相性ラボ UI ====================
(function () {
  const STATS_KEY = "janshin_compound_shapes_stats_v1";

  function loadStats() {
    try {
      const raw = localStorage.getItem(STATS_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed.total === "number") {
          if (!parsed.byType) parsed.byType = {};
          return parsed;
        }
      }
    } catch (_) {}
    return { total: 0, correct: 0, streak: 0, bestStreak: 0, byType: {} };
  }

  function saveStats(st) {
    try {
      localStorage.setItem(STATS_KEY, JSON.stringify(st));
    } catch (_) {}
  }

  const csState = {
    initialized: false,
    view: "explore", // "explore" | "draw_drill" | "compat_drill"
    catalogCategories: [],
    catalogItems: [],
    activeCat: "all",
    activeShapeCode: "344566m",
    activeCatalogMeta: null,
    analysis: null,
    // Quiz state
    quizType: "all",
    lengthFilter: "all",
    quiz: null,
    selectedNums: new Set(),
    answered: false,
    submitting: false,
    lastResult: null,
    stats: loadStats(),
  };

  function safeSFX(name) {
    if (typeof window.playSFX === "function") window.playSFX(name);
  }

  function esc(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatMd(text) {
    if (typeof window.formatMarkdownBold === "function") {
      return window.formatMarkdownBold(text).replace(/\n/g, "<br>");
    }
    return esc(text)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\n/g, "<br>");
  }

  function renderTilesRow(container, tiles, opts = {}) {
    container.innerHTML = "";
    if (!Array.isArray(tiles) || typeof window.createTileElement !== "function") return;
    tiles.forEach((t) => {
      container.appendChild(window.createTileElement(t, { clickable: false, small: Boolean(opts.small) }));
    });
  }

  // ==================== ビュー切替 ====================
  function switchView(view) {
    csState.view = view;
    document.querySelectorAll(".cs-view-btn").forEach((btn) => {
      const act = btn.dataset.csView === view;
      btn.classList.toggle("active", act);
      btn.classList.toggle("btn-primary", act);
      btn.classList.toggle("btn-outline", !act);
    });

    const expPanel = document.getElementById("cs-panel-explore");
    const qPanel = document.getElementById("cs-panel-quiz");
    if (expPanel) expPanel.classList.toggle("hidden", view !== "explore");
    if (qPanel) qPanel.classList.toggle("hidden", view === "explore");

    if (view === "explore") {
      if (!csState.analysis) runAnalysis(csState.activeShapeCode);
    } else {
      csState.quizType = "all";
      renderQuizTypeButtons();
      syncLenButtons();
      renderStatsBar();
      loadNextQuiz();
    }
  }

  // ==================== 1. 図鑑 ＆ 自由入力アナライザー ====================
  async function loadCatalog() {
    if (csState.catalogItems.length > 0) return;
    try {
      const res = await fetch("/api/compound/catalog?category=all");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      csState.catalogCategories = data.categories || [];
      csState.catalogItems = data.items || [];
      renderCategoryFilters();
      renderCatalogStrip();
    } catch (err) {
      console.error("Failed to load compound catalog:", err);
    }
  }

  function renderCategoryFilters() {
    const bar = document.getElementById("cs-cat-filter-bar");
    if (!bar) return;
    bar.innerHTML = "";
    csState.catalogCategories.forEach((cat) => {
      const btn = document.createElement("button");
      const act = cat.id === csState.activeCat;
      btn.type = "button";
      btn.className = `btn ${act ? "btn-primary" : "btn-outline"} btn-xs cs-cat-pill`;
      btn.textContent = cat.label;
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        csState.activeCat = cat.id;
        renderCategoryFilters();
        renderCatalogStrip();
      });
      bar.appendChild(btn);
    });
  }

  function renderCatalogStrip() {
    const strip = document.getElementById("cs-catalog-strip");
    if (!strip) return;
    const filtered =
      csState.activeCat === "all"
        ? csState.catalogItems
        : csState.catalogItems.filter((it) => it.category === csState.activeCat);

    strip.innerHTML = "";
    filtered.forEach((it) => {
      const code = `${it.digits}m`;
      const isCur = csState.analysis && csState.analysis.digits === it.digits;
      const card = document.createElement("button");
      card.type = "button";
      card.className = `cs-cat-card${isCur ? " active" : ""}`;
      card.innerHTML = `
        <div class="cs-cat-card-top">
          <span class="cs-len-tag">${it.digits.length}枚</span>
          <strong class="cs-cat-digits">${esc(code)}</strong>
        </div>
        <div class="cs-cat-name">${esc(it.name)}</div>
        <div class="cs-cat-tags">${(it.tags || [])
          .slice(0, 2)
          .map((t) => `<span>${esc(t)}</span>`)
          .join("")}</div>
      `;
      card.addEventListener("click", () => {
        safeSFX("uiClick");
        csState.activeCatalogMeta = it;
        const inp = document.getElementById("cs-input-shape");
        if (inp) inp.value = code;
        runAnalysis(code, it);
      });
      strip.appendChild(card);
    });
  }

  async function runAnalysis(shapeStr, catalogMeta = null) {
    const errEl = document.getElementById("cs-analyze-error");
    const mount = document.getElementById("cs-analysis-mount");
    if (errEl) {
      errEl.classList.add("hidden");
      errEl.textContent = "";
    }
    if (mount) mount.innerHTML = `<div class="panel-card"><div class="nk-loading-box">複合形を厳密分解中...</div></div>`;

    try {
      const res = await fetch(`/api/compound/analyze?shape=${encodeURIComponent(shapeStr)}`);
      const data = await res.json();
      if (!res.ok) {
        if (errEl) {
          errEl.textContent = data.detail || "入力形式を確認してください（例: 344566m）";
          errEl.classList.remove("hidden");
        }
        if (mount) mount.innerHTML = "";
        return;
      }
      csState.analysis = data;
      csState.activeShapeCode = data.shape_code;
      csState.activeCatalogMeta =
        catalogMeta || csState.catalogItems.find((x) => x.digits === data.digits) || null;
      renderCatalogStrip();
      renderAnalysisResult(data, csState.activeCatalogMeta);
    } catch (err) {
      console.error("Failed to analyze compound shape:", err);
      if (mount) mount.innerHTML = `<div class="panel-card"><div class="nk-loading-box">解析エラーが発生しました。</div></div>`;
    }
  }

  function renderAnalysisResult(an, meta) {
    const mount = document.getElementById("cs-analysis-mount");
    if (!mount) return;

    const uk = an.ukeire_summary || {};
    const fmtDrawList = (arr) =>
      arr && arr.length > 0
        ? arr.map((x) => `${x.code}(${x.remaining})`).join("・")
        : "なし";

    // 直接待ちバナー（テンパイ形の場合）
    let directWaitHtml = "";
    if (an.current_waits_pair && an.current_waits_pair.waits && an.current_waits_pair.waits.length > 0) {
      const wp = an.current_waits_pair;
      const wStr = wp.waits.map((w) => `${w}${an.suit}`).join("・");
      directWaitHtml = `
        <div class="cs-direct-wait-banner">
          <strong>🎯 現在の直接待ち（雀頭込みテンパイ形）：${esc(wStr)}（${esc(wp.wait_class)}・計${wp.total_tiles}枚）</strong>
          <div class="cs-wait-breakdown">
            ${wp.details
              .map(
                (d) =>
                  `<span class="cs-wait-chip"><strong>${d.wait}${an.suit}</strong>(${d.remaining}枚): ${esc(d.decomp)}${
                    d.yaku && d.yaku.some((y) => ["一盃口", "二盃口", "一気通貫", "三暗刻"].includes(y))
                      ? ` <em>[${esc(d.yaku.filter((y) => ["一盃口", "二盃口", "一気通貫", "三暗刻"].includes(y)).join("・"))}]</em>`
                      : ""
                  }</span>`
              )
              .join("")}
          </div>
        </div>
      `;
    } else if (an.current_waits_mentsu && an.current_waits_mentsu.waits && an.current_waits_mentsu.waits.length > 0) {
      const wm = an.current_waits_mentsu;
      const wStr = wm.waits.map((w) => `${w}${an.suit}`).join("・");
      directWaitHtml = `
        <div class="cs-direct-wait-banner">
          <strong>✨ 現在の直接待ち（面子完成待ち・他色に雀頭あり）：${esc(wStr)}（${esc(wm.wait_class)}・計${wm.total_tiles}枚）</strong>
          <div class="cs-wait-breakdown">
            ${wm.details
              .map((d) => `<span class="cs-wait-chip"><strong>${d.wait}${an.suit}</strong>(${d.remaining}枚): ${esc(d.decomp)}</span>`)
              .join("")}
          </div>
        </div>
      `;
    }

    const metaBanner = meta
      ? `<div class="cs-meta-tip-box"><strong>💡 ${esc(meta.name)}のポイント：</strong>${esc(meta.headline)}<div class="gm-cell-sub" style="margin-top:3px;">実戦活用: ${esc(meta.tip)}</div></div>`
      : "";

    const decompsHtml = (an.decompositions || [])
      .map(
        (d) => `
        <div class="cs-decomp-card">
          <div class="cs-decomp-label">${esc(d.label)}</div>
          <div class="cs-decomp-expr"><code>${esc(d.expr)}</code></div>
          <div class="cs-decomp-note">${esc(d.note)}</div>
        </div>`
      )
      .join("");

    const drawRowsHtml = (an.draw_rows || [])
      .map((dr) => {
        const keepHtml = dr.keep
          ? `<div class="cs-route-badge">${esc(dr.keep.badge)}</div><div class="cs-route-txt">${esc(dr.keep.summary)}</div>`
          : `<span class="cs-muted">—</span>`;
        const discHtml =
          dr.discards && dr.discards.length > 0
            ? dr.discards
                .map((d) => {
                  const yk = d.yaku && d.yaku.length ? `<span class="cs-yaku-pill">${esc(d.yaku.join("・"))}</span>` : "";
                  return `<div class="cs-disc-line"><strong>打${esc(d.discard_name)}</strong> → ${esc(d.summary)} ${yk}</div>`;
                })
                .join("")
            : `<span class="cs-muted">—</span>`;
        const hhHtml = dr.best_has_head
          ? `<span class="cs-rec-pill hh">${esc(dr.best_has_head.action_label)}</span><div class="gm-cell-sub">${esc(dr.best_has_head.badge)}</div>`
          : "-";
        const hlHtml = dr.best_headless
          ? `<span class="cs-rec-pill hl">${esc(dr.best_headless.action_label)}</span><div class="gm-cell-sub">${esc(dr.best_headless.badge)}</div>`
          : "-";
        return `
          <tr>
            <td class="cs-draw-tile-cell" data-draw="${dr.draw}">
              <div class="cs-draw-tile-wrap"></div>
              <div class="cs-rem-label">残${dr.remaining}枚</div>
            </td>
            <td>${keepHtml}</td>
            <td>${discHtml}</td>
            <td>${hhHtml}</td>
            <td>${hlHtml}</td>
          </tr>
        `;
      })
      .join("");

    const slimHtml = (an.slim_discards || [])
      .map(
        (s) => `
        <div class="cs-slim-card">
          <div class="cs-slim-head">
            <strong>打 ${esc(s.discard_name)} → ${esc(s.after_code)}</strong>
            <span class="cs-route-badge">${esc(s.badge)}</span>
          </div>
          <div class="cs-slim-tiles" data-slim-discard="${s.discard}"></div>
          <div class="gm-cell-sub">${esc(s.summary)}</div>
        </div>`
      )
      .join("");

    const compatHtml = (an.compatibility || [])
      .map(
        (c) => `
        <div class="cs-compat-card">
          <div class="cs-compat-head">
            <strong>${esc(c.title)}</strong>
            <span class="cs-compat-grade ${c.grade_class}">${esc(c.grade)}</span>
          </div>
          <div class="cs-compat-detail">${esc(c.detail)}</div>
        </div>`
      )
      .join("");

    mount.innerHTML = `
      <div class="panel-card cs-hero-analysis">
        <div class="cs-hero-head">
          <div>
            <span class="gm-cat-badge">${an.tile_count}枚複合形</span>
            <strong class="cs-hero-code">${esc(an.shape_code)}</strong>
            <span class="cs-hero-state">${esc(an.current_state.badge)}</span>
          </div>
        </div>
        <div class="cs-hero-tiles" id="cs-hero-tiles-row"></div>
        ${metaBanner}
        ${directWaitHtml}

        <div class="cs-ukeire-grid">
          <div class="cs-ukeire-box">
            <div class="cs-uk-label">🏆 面子完成ツモ</div>
            <div class="cs-uk-val">${uk.mentsu_complete_tiles || 0}枚</div>
            <div class="cs-uk-sub">${esc(fmtDrawList(uk.mentsu_complete_draws))}</div>
          </div>
          <div class="cs-ukeire-box">
            <div class="cs-uk-label">👑 面子＋雀頭完成ツモ</div>
            <div class="cs-uk-val">${uk.pair_complete_tiles || 0}枚</div>
            <div class="cs-uk-sub">${esc(fmtDrawList(uk.pair_complete_draws))}</div>
          </div>
          <div class="cs-ukeire-box">
            <div class="cs-uk-label">🎯 良形テンパイ変化ツモ</div>
            <div class="cs-uk-val">${uk.good_tenpai_tiles || 0}枚</div>
            <div class="cs-uk-sub">${esc(fmtDrawList(uk.good_tenpai_draws))}</div>
          </div>
          <div class="cs-ukeire-box">
            <div class="cs-uk-label">💎 役絡み（一盃口・一通等）</div>
            <div class="cs-uk-val">${(uk.yaku_draws || []).length}種</div>
            <div class="cs-uk-sub">${
              (uk.yaku_draws || []).length > 0
                ? esc(uk.yaku_draws.map((y) => `${y.code}(${y.yaku.join("/")})`).join("・"))
                : "なし"
            }</div>
          </div>
        </div>
      </div>

      <div class="panel-card">
        <h3 style="margin-top:0;">🔍 複合形の分解の見方（面子抜き・4/7枚形への還元）</h3>
        <div class="cs-decomp-grid">${decompsHtml || '<div class="subtitle">そのまま基本形として扱います。</div>'}</div>
      </div>

      <div class="panel-card">
        <h3 style="margin-top:0;">🎴 ツモ牌（1〜9）ごとの全変化 ＆ 状況別ベスト対処</h3>
        <p class="subtitle">同じツモ牌でも「他色に確定雀頭があるか／ヘッドレスか」で『維持』と『1枚切り』の最適解が変わる点に注目してください。</p>
        <div class="gm-ref-table-wrap">
          <table class="gm-ref-table cs-draw-table">
            <thead>
              <tr>
                <th style="width:70px;">ツモ牌</th>
                <th style="min-width:190px;">そのまま維持（${an.tile_count + 1}枚）</th>
                <th style="min-width:210px;">1枚切りルート（${an.tile_count}枚整理）</th>
                <th style="min-width:140px;">確定雀頭あり推奨</th>
                <th style="min-width:140px;">ヘッドレス推奨</th>
              </tr>
            </thead>
            <tbody>${drawRowsHtml || '<tr><td colspan="5" style="text-align:center;">有効な直接変化はありません。</td></tr>'}</tbody>
          </table>
        </div>
      </div>

      <div class="cs-two-col-grid">
        <div class="panel-card">
          <h3 style="margin-top:0;">🤝 他の面子・ターツ構成との相性診断</h3>
          <div class="cs-compat-grid">${compatHtml}</div>
        </div>
        <div class="panel-card">
          <h3 style="margin-top:0;">✂️ 6ブロック過多時の「1枚外し」比較</h3>
          <p class="subtitle">この複合形から1枚削る場合の残り形と受け入れの比較です。</p>
          <div class="cs-slim-list">${slimHtml || '<div class="subtitle">4枚以上の形で表示されます。</div>'}</div>
        </div>
      </div>
    `;

    // 牌要素の差し込み
    const heroTilesEl = mount.querySelector("#cs-hero-tiles-row");
    if (heroTilesEl) renderTilesRow(heroTilesEl, an.tiles, { small: an.tile_count >= 9 });

    (an.draw_rows || []).forEach((dr) => {
      const cell = mount.querySelector(`.cs-draw-tile-cell[data-draw="${dr.draw}"] .cs-draw-tile-wrap`);
      if (cell && dr.tile && typeof window.createTileElement === "function") {
        cell.appendChild(window.createTileElement(dr.tile, { clickable: false, small: true }));
      }
    });

    (an.slim_discards || []).forEach((s) => {
      const row = mount.querySelector(`.cs-slim-tiles[data-slim-discard="${s.discard}"]`);
      if (row) renderTilesRow(row, s.after_tiles, { small: true });
    });
  }

  // ==================== 2 & 3. クイズ（ツモ変化・受け入れ / 他構成相性） ====================
  function renderQuizTypeButtons() {
    const wrap = document.getElementById("cs-qtype-group");
    if (!wrap) return;
    const defs =
      csState.view === "compat_drill"
        ? [
            { id: "all", label: "🎲 相性MIX" },
            { id: "compat_slim", label: "✂️ 状況別1枚外し" },
            { id: "compat_compare", label: "⚖️ 相性2択比較" },
          ]
        : [
            { id: "all", label: "🎲 全タイプMIX" },
            { id: "ukeire", label: "📋 受け入れ網羅" },
            { id: "draw_action", label: "🎯 ツモ時最適対処" },
            { id: "waits", label: "🔍 分解・待ち当て" },
          ];
    wrap.innerHTML = "";
    defs.forEach((d) => {
      const btn = document.createElement("button");
      const act = csState.quizType === d.id;
      btn.type = "button";
      btn.className = `btn ${act ? "btn-primary" : "btn-outline"} btn-sm`;
      btn.textContent = d.label;
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        csState.quizType = d.id;
        renderQuizTypeButtons();
        loadNextQuiz();
      });
      wrap.appendChild(btn);
    });
  }

  function syncLenButtons() {
    document.querySelectorAll(".cs-len-btn").forEach((btn) => {
      const act = (btn.dataset.len || "all") === csState.lengthFilter;
      btn.classList.toggle("active", act);
      btn.classList.toggle("btn-secondary", act);
      btn.classList.toggle("btn-outline", !act);
    });
  }

  function renderStatsBar() {
    const el = document.getElementById("cs-stats-bar");
    if (!el) return;
    const s = csState.stats;
    const acc = s.total > 0 ? Math.round((s.correct / s.total) * 100) : 0;
    const fmt = (k, label) => {
      const c = (s.byType && s.byType[k]) || { total: 0, correct: 0 };
      const r = c.total > 0 ? `${Math.round((c.correct / c.total) * 100)}%` : "-";
      return `<span class="gm-cat-stat">${label}: <strong>${r}</strong> <small>(${c.correct}/${c.total})</small></span>`;
    };
    el.innerHTML = `
      <div class="gm-stat-main">
        <span>解答: <strong>${s.total}問</strong></span>
        <span>正答率: <strong>${acc}%</strong></span>
        <span>連続正解: <strong class="gm-streak-val">🔥 ${s.streak}</strong> <small>(最高 ${s.bestStreak})</small></span>
      </div>
      <div class="gm-stat-cats">
        ${fmt("ukeire", "📋受け入れ")}
        ${fmt("draw_action", "🎯ツモ対処")}
        ${fmt("waits", "🔍待ち分解")}
        ${fmt("compat_slim", "✂️1枚外し")}
        ${fmt("compat_compare", "⚖️相性比較")}
      </div>
    `;
  }

  async function loadNextQuiz() {
    csState.answered = false;
    csState.submitting = false;
    csState.lastResult = null;
    csState.selectedNums = new Set();

    const fb = document.getElementById("cs-quiz-feedback");
    if (fb) fb.classList.add("hidden");

    const stage = document.getElementById("cs-quiz-stage");
    if (stage) stage.innerHTML = `<div class="nk-loading-box">問題を生成中...</div>`;

    try {
      const mode = csState.view === "compat_drill" ? "compat_drill" : "draw_drill";
      const res = await fetch(
        `/api/compound/quiz/new?mode=${encodeURIComponent(mode)}&quiz_type=${encodeURIComponent(csState.quizType)}&length=${encodeURIComponent(csState.lengthFilter)}`
      );
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      csState.quiz = await res.json();
      renderQuizStage();
    } catch (err) {
      console.error("Failed to load compound quiz:", err);
      if (stage) stage.innerHTML = `<div class="nk-loading-box">出題エラーが発生しました。</div>`;
    }
  }

  function renderQuizStage(result = null) {
    const q = csState.quiz;
    const stage = document.getElementById("cs-quiz-stage");
    if (!q || !stage) return;

    const badgesHtml = (q.situation_badges || [])
      .map((b) => `<span class="gm-sit-badge">${esc(b)}</span>`)
      .join("");

    let shapeAreaHtml = "";
    if (Array.isArray(q.tiles) && q.tiles.length > 0) {
      shapeAreaHtml = `
        <div class="cs-quiz-shape-box">
          <div class="cs-quiz-tiles-row" id="cs-quiz-main-tiles"></div>
          ${
            q.drawn_tile
              ? `<div class="cs-drawn-cluster"><span class="cs-drawn-plus">＋ ツモ</span><div id="cs-quiz-drawn-tile"></div></div>`
              : ""
          }
        </div>
      `;
    }

    stage.innerHTML = `
      <div class="gm-question-meta">
        <span class="gm-cat-badge">${esc(q.category_label)}</span>
        <div class="gm-sit-badges">${badgesHtml}</div>
      </div>
      <h3 class="gm-quiz-prompt">${esc(q.prompt)}</h3>
      ${shapeAreaHtml}
      <div id="cs-quiz-input-area"></div>
    `;

    const mainTilesEl = stage.querySelector("#cs-quiz-main-tiles");
    if (mainTilesEl && q.tiles) {
      renderTilesRow(mainTilesEl, q.tiles, { small: q.tiles.length >= 9 });
    }
    const drawnEl = stage.querySelector("#cs-quiz-drawn-tile");
    if (drawnEl && q.drawn_tile && typeof window.createTileElement === "function") {
      drawnEl.appendChild(window.createTileElement(q.drawn_tile, { clickable: false }));
    }

    const inputArea = stage.querySelector("#cs-quiz-input-area");
    if (!inputArea) return;

    if (q.input_kind === "multi_tile") {
      renderMultiTilePicker(inputArea, q, result);
    } else {
      renderSingleChoiceOptions(inputArea, q, result);
    }
  }

  function renderMultiTilePicker(mount, q, result) {
    const hitSet = new Set(result ? result.hits || [] : []);
    const missSet = new Set(result ? result.missed || [] : []);
    const extraSet = new Set(result ? result.extras || [] : []);

    mount.innerHTML = `
      <div class="cs-picker-grid" id="cs-picker-grid"></div>
      ${
        !csState.answered
          ? `<div class="cs-picker-actions">
               <span class="subtitle">選択中: <strong id="cs-sel-summary">${csState.selectedNums.size}種</strong></span>
               <button type="button" id="btn-cs-submit-multi" class="btn btn-primary btn-lg">✅ 解答する</button>
             </div>`
          : ""
      }
    `;

    const grid = mount.querySelector("#cs-picker-grid");
    (q.picker_tiles || []).forEach((tObj, idx) => {
      const num = idx + 1;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cs-pick-tile-btn";
      if (!csState.answered && csState.selectedNums.has(num)) btn.classList.add("selected");
      if (csState.answered) {
        btn.disabled = true;
        if (hitSet.has(num)) btn.classList.add("is-hit");
        else if (missSet.has(num)) btn.classList.add("is-missed");
        else if (extraSet.has(num)) btn.classList.add("is-extra");
      }

      if (typeof window.createTileElement === "function") {
        btn.appendChild(window.createTileElement(tObj, { clickable: false }));
      }
      const tag = document.createElement("span");
      tag.className = "cs-pick-tag";
      if (csState.answered) {
        tag.textContent = hitSet.has(num) ? "⭕的中" : missSet.has(num) ? "⚠️見落" : extraSet.has(num) ? "❌過剰" : `${num}${q.suit}`;
      } else {
        tag.textContent = `${num}${q.suit}`;
      }
      btn.appendChild(tag);

      if (!csState.answered) {
        btn.addEventListener("click", () => {
          safeSFX("tileTap");
          if (csState.selectedNums.has(num)) csState.selectedNums.delete(num);
          else csState.selectedNums.add(num);
          btn.classList.toggle("selected", csState.selectedNums.has(num));
          const sumEl = mount.querySelector("#cs-sel-summary");
          if (sumEl) sumEl.textContent = `${csState.selectedNums.size}種`;
        });
      }
      grid.appendChild(btn);
    });

    const submitBtn = mount.querySelector("#btn-cs-submit-multi");
    if (submitBtn) {
      submitBtn.addEventListener("click", () => {
        submitCompoundAnswer({ selected_nums: Array.from(csState.selectedNums) });
      });
    }
  }

  function renderSingleChoiceOptions(mount, q, result) {
    const detailMap = {};
    if (result && result.options_detail) {
      result.options_detail.forEach((d) => {
        detailMap[d.choice_id] = d;
      });
    }

    const opts = q.options || [];
    const grid = document.createElement("div");
    grid.className = `gm-options-grid cols-${Math.min(3, opts.length)}`;

    opts.forEach((opt, idx) => {
      const det = detailMap[opt.choice_id] || null;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "gm-option-card";
      if (csState.answered && det) {
        btn.disabled = true;
        if (det.is_correct) btn.classList.add("is-correct");
        else if (det.is_selected) btn.classList.add("is-wrong");
      }

      const tileSlot = document.createElement("div");
      tileSlot.className = "gm-option-tile-slot";
      if (Array.isArray(opt.tiles) && opt.tiles.length > 0 && typeof window.createTileElement === "function") {
        const g = document.createElement("div");
        const isSmall = opt.tiles.length >= 5;
        g.className = `gm-option-tiles-group${isSmall ? " compact-tiles" : ""}`;
        opt.tiles.forEach((t) => g.appendChild(window.createTileElement(t, { clickable: false, small: isSmall })));
        tileSlot.appendChild(g);
      } else if (opt.tile && typeof window.createTileElement === "function") {
        tileSlot.appendChild(window.createTileElement(opt.tile, { clickable: false }));
      } else {
        const sp = document.createElement("span");
        sp.className = "gm-option-emoji";
        sp.textContent = "👐";
        tileSlot.appendChild(sp);
      }

      const revHtml =
        csState.answered && det
          ? `<div class="gm-option-reveal ${det.is_correct ? "ok" : ""}">
               <strong>${det.is_correct ? "⭕ 正解" : det.is_selected ? "❌ 選択" : "比較"}：${esc(det.badge)}</strong>
               <span>${esc(det.summary)}</span>
             </div>`
          : "";

      btn.innerHTML = `
        <div class="gm-option-top"><span class="gm-key-hint">${idx + 1}</span><span class="gm-option-title">${esc(opt.label)}</span></div>
        <div class="gm-option-body"></div>
        <div class="gm-option-ctx">${esc(opt.context || "")}</div>
        ${revHtml}
      `;
      btn.querySelector(".gm-option-body").appendChild(tileSlot);

      if (!csState.answered) {
        btn.addEventListener("click", () => {
          safeSFX("tileTap");
          submitCompoundAnswer({ selected_choice_id: opt.choice_id });
        });
      }
      grid.appendChild(btn);
    });

    mount.innerHTML = "";
    mount.appendChild(grid);
  }

  async function submitCompoundAnswer(payload) {
    if (!csState.quiz || csState.answered || csState.submitting) return;
    csState.submitting = true;
    try {
      const res = await fetch("/api/compound/quiz/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ quiz_id: csState.quiz.quiz_id, ...payload }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const result = await res.json();
      csState.answered = true;
      csState.lastResult = result;

      // 成績更新
      const st = csState.stats;
      st.total += 1;
      if (!st.byType) st.byType = {};
      if (!st.byType[result.quiz_type]) st.byType[result.quiz_type] = { total: 0, correct: 0 };
      st.byType[result.quiz_type].total += 1;
      if (result.is_correct) {
        st.correct += 1;
        st.byType[result.quiz_type].correct += 1;
        st.streak += 1;
        if (st.streak > st.bestStreak) st.bestStreak = st.streak;
        safeSFX("correct");
      } else {
        st.streak = 0;
        safeSFX("wrong");
      }
      saveStats(st);
      renderStatsBar();

      renderQuizStage(result);
      renderQuizFeedback(result);
    } catch (err) {
      console.error("Failed to submit compound quiz:", err);
    } finally {
      csState.submitting = false;
    }
  }

  function renderQuizFeedback(result) {
    const fb = document.getElementById("cs-quiz-feedback");
    if (!fb) return;
    fb.classList.remove("hidden");
    fb.innerHTML = `
      <div class="verdict-banner ${result.is_correct ? "optimal" : "mistake"}">
        ${
          result.is_correct
            ? `⭕ 正解！【${esc(result.correct_label)}】`
            : `❌ 不正解… 正解は【${esc(result.correct_label)}】`
        }
      </div>
      <div class="ai-commentary-box" style="margin-top:8px;">${formatMd(result.explanation)}</div>
      <div class="gm-fb-actions">
        <button type="button" class="btn btn-primary btn-lg" id="btn-cs-next">➡️ 次の問題へ（Enter）</button>
        <button type="button" class="btn btn-outline" id="btn-cs-open-map">📖 この形を分解マップで詳しく見る</button>
      </div>
    `;
    const btnNext = fb.querySelector("#btn-cs-next");
    if (btnNext) btnNext.addEventListener("click", () => loadNextQuiz());

    const btnOpen = fb.querySelector("#btn-cs-open-map");
    if (btnOpen) {
      btnOpen.addEventListener("click", () => {
        safeSFX("uiClick");
        const code = result.analyze_shape_code || "344566m";
        const inp = document.getElementById("cs-input-shape");
        if (inp) inp.value = code;
        switchView("explore");
        runAnalysis(code);
      });
    }
  }

  function bindEvents() {
    document.querySelectorAll(".cs-view-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        switchView(btn.dataset.csView || "explore");
      });
    });

    const btnAnalyze = document.getElementById("btn-cs-analyze");
    const inp = document.getElementById("cs-input-shape");
    if (btnAnalyze && inp) {
      btnAnalyze.addEventListener("click", () => {
        safeSFX("uiClick");
        runAnalysis(inp.value);
      });
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          runAnalysis(inp.value);
        }
      });
    }

    document.querySelectorAll(".cs-quick-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        const sh = btn.dataset.shape || "344566m";
        if (inp) inp.value = sh;
        runAnalysis(sh);
      });
    });

    document.querySelectorAll(".cs-len-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        csState.lengthFilter = btn.dataset.len || "all";
        syncLenButtons();
        loadNextQuiz();
      });
    });

    const btnReset = document.getElementById("btn-cs-reset-stats");
    if (btnReset) {
      btnReset.addEventListener("click", () => {
        safeSFX("uiClick");
        csState.stats = { total: 0, correct: 0, streak: 0, bestStreak: 0, byType: {} };
        saveStats(csState.stats);
        renderStatsBar();
      });
    }

    document.addEventListener("keydown", (e) => {
      const panel = document.getElementById("tab-compound-shapes");
      if (!panel || !panel.classList.contains("active") || csState.view === "explore") return;
      if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA")) return;

      if (!csState.answered && csState.quiz && csState.quiz.input_kind === "single_choice") {
        if (["1", "2", "3", "4"].includes(e.key)) {
          const opt = csState.quiz.options && csState.quiz.options[parseInt(e.key, 10) - 1];
          if (opt) {
            e.preventDefault();
            submitCompoundAnswer({ selected_choice_id: opt.choice_id });
          }
        }
      } else if (csState.answered && (e.key === "Enter" || e.key === " ")) {
        e.preventDefault();
        loadNextQuiz();
      }
    });
  }

  window.initCompoundShapesTab = function () {
    if (!csState.initialized) {
      csState.initialized = true;
      bindEvents();
      loadCatalog().then(() => {
        if (csState.view === "explore" && !csState.analysis) {
          runAnalysis(csState.activeShapeCode);
        }
      });
    } else if (csState.view === "explore" && !csState.analysis) {
      runAnalysis(csState.activeShapeCode);
    }
  };
})();
