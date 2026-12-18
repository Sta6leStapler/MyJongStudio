// ==================== 配牌・序盤の進行判断トレーニング（メンゼン vs ホンイツ/チートイツ）UI ====================
(function () {
  const osState = {
    initialized: false,
    archetype: "mixed",
    problem: null,
    answered: false,
    submitting: false,
    selectedRoute: null,
    selectedTileId: null,
    startTimeMs: 0,
    stats: {
      total: 0,
      perfect: 0,
      routeOk: 0,
      streak: 0,
    },
  };

  function safePlaySFX(name) {
    if (typeof window.playSFX === "function") {
      window.playSFX(name);
    }
  }

  function setStatusMessage(msg, isWarn = false) {
    const el = document.getElementById("os-submit-warn");
    if (!el) return;
    if (!msg) {
      el.classList.add("hidden");
      el.textContent = "";
      return;
    }
    el.textContent = msg;
    el.classList.toggle("os-warn-error", Boolean(isWarn));
    el.classList.remove("hidden");
  }

  function updateSessionStatsUI() {
    const el = document.getElementById("os-session-stats");
    if (!el) return;
    const { total, perfect, streak } = osState.stats;
    if (total === 0) {
      el.textContent = "全4パターン（A〜D）で序盤構想を特訓";
      return;
    }
    const rate = Math.round((perfect / total) * 100);
    el.textContent = `解答 ${total}問 ｜ 完全正解 ${perfect}問 (${rate}%) ｜ 連続 ${streak}`;
  }

  function syncArchetypeButtons() {
    document.querySelectorAll(".os-arch-btn").forEach((btn) => {
      const active = btn.dataset.arch === osState.archetype;
      btn.classList.toggle("active", active);
      btn.classList.toggle("btn-primary", active);
      btn.classList.toggle("btn-outline", !active);
    });
  }

  function updateSelectionSummary() {
    const routeEl = document.getElementById("os-sel-route-label");
    const tileEl = document.getElementById("os-sel-tile-label");
    const submitBtn = document.getElementById("btn-os-submit");

    const p = osState.problem;
    let routeText = "未選択";
    if (p && osState.selectedRoute) {
      const opt = (p.route_options || []).find((o) => o.id === osState.selectedRoute);
      routeText = opt ? `${opt.icon} ${opt.label}` : osState.selectedRoute;
    }
    let tileText = "未選択";
    if (p && osState.selectedTileId !== null) {
      const t = (p.hand || []).find((x) => x.id === osState.selectedTileId);
      tileText = t ? `${t.name} (${t.code})` : "選択済";
    }

    if (routeEl) routeEl.textContent = routeText;
    if (tileEl) tileEl.textContent = tileText;
    if (submitBtn) {
      const ready = Boolean(p && !osState.answered && !osState.submitting && osState.selectedRoute && osState.selectedTileId !== null);
      submitBtn.disabled = !ready;
    }
  }

  function renderSituation(problem) {
    const roundEl = document.getElementById("os-round-label");
    const windEl = document.getElementById("os-seat-wind");
    const turnEl = document.getElementById("os-turn-label");
    const doraWrap = document.getElementById("os-dora-indicator");
    const doraNameEl = document.getElementById("os-dora-name");

    if (roundEl) roundEl.textContent = problem.round_label;
    if (windEl) windEl.textContent = `自風: ${problem.seat_wind_name}家（場風: ${problem.round_wind_name}）`;
    if (turnEl) turnEl.textContent = problem.turn === 0 ? "配牌（0巡目）" : `${problem.turn}巡目`;

    if (doraWrap) {
      doraWrap.innerHTML = "";
      if (problem.dora_indicator && typeof window.createTileElement === "function") {
        doraWrap.appendChild(window.createTileElement(problem.dora_indicator, { small: true }));
      }
    }
    if (doraNameEl && problem.dora_tile) {
      doraNameEl.textContent = `ドラ: ${problem.dora_tile.name}`;
    }

    // 他家の河（1〜2巡目の場況）
    const riversBox = document.getElementById("os-rivers-section");
    const riversGrid = document.getElementById("os-rivers-grid");
    if (riversBox && riversGrid) {
      const rivers = problem.opponent_rivers || [];
      const hasAnyDiscard = rivers.some((r) => (r.discards || []).length > 0);
      if (!hasAnyDiscard) {
        riversBox.classList.add("hidden");
        riversGrid.innerHTML = "";
      } else {
        riversBox.classList.remove("hidden");
        riversGrid.innerHTML = "";
        rivers.forEach((rv) => {
          const card = document.createElement("div");
          card.className = "os-river-card";
          const head = document.createElement("div");
          head.className = "os-river-head";
          head.innerHTML = `<span class="wind-badge">${rv.wind_name}</span><strong>${rv.name}</strong>`;
          card.appendChild(head);

          const tilesRow = document.createElement("div");
          tilesRow.className = "os-river-tiles";
          if ((rv.discards || []).length === 0) {
            tilesRow.innerHTML = `<span class="os-river-empty">まだ切り出しなし</span>`;
          } else {
            rv.discards.forEach((dt) => {
              if (typeof window.createTileElement === "function") {
                tilesRow.appendChild(window.createTileElement(dt, { small: true, isRiverTile: true }));
              }
            });
          }
          card.appendChild(tilesRow);
          riversGrid.appendChild(card);
        });
      }
    }
  }

  function renderRouteOptions(problem, solution = null) {
    const grid = document.getElementById("os-route-grid");
    if (!grid) return;
    grid.innerHTML = "";

    const opts = problem.route_options || [];
    opts.forEach((opt) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "os-route-card";
      btn.dataset.routeId = opt.id;

      const isSelected = osState.selectedRoute === opt.id;
      if (isSelected) btn.classList.add("selected");

      let resultTagHtml = "";
      if (osState.answered && solution) {
        btn.disabled = true;
        if (opt.id === solution.correct_route) {
          btn.classList.add("is-correct");
          resultTagHtml = `<span class="os-route-badge ok">正解ルート</span>`;
        } else if (isSelected) {
          btn.classList.add("is-wrong");
          resultTagHtml = `<span class="os-route-badge ng">あなたの選択</span>`;
        }
      }

      btn.innerHTML = `
        <div class="os-route-card-top">
          <span class="os-route-icon">${opt.icon || "🧭"}</span>
          <span class="os-route-title">${opt.label}</span>
          ${resultTagHtml}
        </div>
        <div class="os-route-desc">${opt.description || ""}</div>
      `;

      if (!osState.answered) {
        btn.addEventListener("click", () => {
          if (osState.answered || osState.submitting) return;
          safePlaySFX("uiClick");
          osState.selectedRoute = opt.id;
          setStatusMessage("");
          renderRouteOptions(osState.problem);
          updateSelectionSummary();
        });
      }
      grid.appendChild(btn);
    });
  }

  function renderHandTiles(problem, solution = null) {
    const container = document.getElementById("os-hand-tiles");
    if (!container) return;
    container.innerHTML = "";

    const correctSet = new Set(solution ? solution.correct_discards34 || [] : []);
    const acceptSet = new Set(solution ? solution.acceptable_discards34 || [] : []);

    (problem.hand || []).forEach((tile) => {
      const el =
        typeof window.createTileElement === "function"
          ? window.createTileElement(tile, { clickable: !osState.answered })
          : document.createElement("div");

      el.classList.add("os-hand-tile-wrap");
      el.dataset.tileId = String(tile.id);

      const isSelected = osState.selectedTileId === tile.id;
      if (isSelected) {
        el.classList.add("os-tile-selected");
      }

      if (osState.answered && solution) {
        if (correctSet.has(tile.tile34)) {
          el.classList.add("os-tile-correct");
        } else if (acceptSet.has(tile.tile34)) {
          el.classList.add("os-tile-acceptable");
        }
        if (isSelected && !correctSet.has(tile.tile34) && !acceptSet.has(tile.tile34)) {
          el.classList.add("os-tile-wrong");
        }
      } else {
        el.addEventListener("click", () => {
          if (osState.answered || osState.submitting) return;
          safePlaySFX("tileTap");
          osState.selectedTileId = tile.id;
          setStatusMessage("");
          renderHandTiles(osState.problem);
          updateSelectionSummary();
        });
      }

      container.appendChild(el);
    });
  }

  function renderResultPanel(evaluation, solution) {
    const panel = document.getElementById("os-result-panel");
    if (!panel) return;
    panel.classList.remove("hidden");

    const rankEl = document.getElementById("os-res-rank");
    const scoreEl = document.getElementById("os-res-score");
    const headlineEl = document.getElementById("os-res-headline");
    const archEl = document.getElementById("os-res-archetype");
    const judgeGrid = document.getElementById("os-res-judgement");

    if (rankEl) {
      rankEl.textContent = evaluation.rank;
      rankEl.className = `os-rank-badge rank-${evaluation.rank.toLowerCase()}`;
    }
    if (scoreEl) scoreEl.textContent = `${evaluation.score}点`;
    if (headlineEl) headlineEl.textContent = evaluation.feedback_headline;
    if (archEl) archEl.textContent = solution.archetype_label;

    if (judgeGrid) {
      const routeOk = evaluation.route_correct;
      const discOk = evaluation.discard_correct;
      const discAcc = evaluation.discard_acceptable;
      const selTileName = evaluation.selected_tile ? evaluation.selected_tile.name : "-";
      const ansTilesNames = (solution.correct_discards || []).map((t) => t.name).join(" / ");
      judgeGrid.innerHTML = `
        <div class="os-judge-item ${routeOk ? "ok" : "ng"}">
          <div class="os-judge-k">STEP 1：進行ルート判定</div>
          <div class="os-judge-v">
            <span>${routeOk ? "⭕ 正解" : "❌ 不正解"}</span>
            <small>あなた: <strong>${evaluation.selected_route_label}</strong> ／ 正解: <strong>${solution.correct_route_label}</strong></small>
          </div>
        </div>
        <div class="os-judge-item ${discOk ? "ok" : discAcc ? "warn" : "ng"}">
          <div class="os-judge-k">STEP 2：第一打判定</div>
          <div class="os-judge-v">
            <span>${discOk ? "⭕ 最善打牌" : discAcc ? "🔺 次善打牌" : "❌ 不正解"}</span>
            <small>あなた: <strong>打${selTileName}</strong> ／ 正解: <strong>打${ansTilesNames}</strong></small>
          </div>
        </div>
      `;
    }

    // ターツ＆打点評価の根拠
    const a = solution.analysis;
    const statsGrid = document.getElementById("os-analysis-metrics");
    if (statsGrid && a) {
      const suitDist = `萬${a.suit_counts.m} / 筒${a.suit_counts.p} / 索${a.suit_counts.s} / 字${a.suit_counts.z}`;
      statsGrid.innerHTML = `
        <div class="os-metric-box good">
          <div class="os-metric-label">完成面子・良形（両面）</div>
          <div class="os-metric-val">面子 ${a.completed_mentsu} ／ 両面 ${a.ryanmen_count}</div>
        </div>
        <div class="os-metric-box bad">
          <div class="os-metric-label">愚形ターツ内訳</div>
          <div class="os-metric-val">愚形計 ${a.gukei_total} <small>(嵌${a.kanchan_count}・辺${a.penchan_count}・対子${a.pair_count})</small></div>
        </div>
        <div class="os-metric-box neutral">
          <div class="os-metric-label">色バランス・染め素材</div>
          <div class="os-metric-val">${a.dominant_suit_ja}+字 = ${a.dominant_with_honors}枚 <small>(${suitDist})</small></div>
        </div>
        <div class="os-metric-box accent">
          <div class="os-metric-label">シャンテン比較・ドラ</div>
          <div class="os-metric-val">通常 ${a.shanten_standard} ／ 七対 ${a.shanten_chiitoitsu} ／ 混一 ${a.shanten_honitsu} <small>(ドラ${a.dora_count})</small></div>
        </div>
      `;
    }

    const scoreEstEl = document.getElementById("os-menzen-score-est");
    if (scoreEstEl && a) {
      scoreEstEl.innerHTML = `
        <strong>メンゼン進行時の想定打点：</strong>
        <span class="os-score-pill">${a.menzen_score_label}</span>
      `;
    }

    // 構造化解説テキスト
    const exp = solution.explanation;
    const basisEl = document.getElementById("os-exp-basis");
    const routeExpEl = document.getElementById("os-exp-route");
    const discExpEl = document.getElementById("os-exp-discard");
    const riverNoteEl = document.getElementById("os-exp-river");
    const rejListEl = document.getElementById("os-exp-rejected");
    const ansTilesWrap = document.getElementById("os-exp-correct-tiles");

    if (basisEl) basisEl.textContent = exp.shape_and_value_basis;
    if (routeExpEl) {
      routeExpEl.innerHTML = `<strong>${exp.headline}</strong><br>${exp.why_this_route}`;
    }
    if (discExpEl) discExpEl.textContent = exp.why_this_discard;

    if (ansTilesWrap) {
      ansTilesWrap.innerHTML = "";
      (solution.correct_discards || []).forEach((dt) => {
        if (typeof window.createTileElement === "function") {
          ansTilesWrap.appendChild(window.createTileElement(dt, { small: true }));
        }
      });
    }

    if (riverNoteEl) {
      if (exp.river_context_note) {
        riverNoteEl.classList.remove("hidden");
        riverNoteEl.innerHTML = `<strong>🏞️ 場況（他家の河）のポイント：</strong>${exp.river_context_note}`;
      } else {
        riverNoteEl.classList.add("hidden");
      }
    }

    if (rejListEl && exp.rejected_routes) {
      const routeLabels = {
        menzen: "⚡ メンゼン（リーチ）",
        honitsu: "🎨 ホンイツ（染め手）",
        chiitoitsu: "🃏 チートイツ",
        tanyao_balance: "⚖️ タンヤオ・バランス",
      };
      rejListEl.innerHTML = Object.entries(exp.rejected_routes)
        .map(
          ([rid, reason]) => `
          <div class="os-rejected-row">
            <span class="os-rejected-tag">${routeLabels[rid] || rid}</span>
            <span>${reason}</span>
          </div>`
        )
        .join("");
    }

    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function loadNewProblem() {
    if (osState.submitting) return;
    osState.answered = false;
    osState.selectedRoute = null;
    osState.selectedTileId = null;
    setStatusMessage("");

    const resultPanel = document.getElementById("os-result-panel");
    if (resultPanel) resultPanel.classList.add("hidden");

    const handEl = document.getElementById("os-hand-tiles");
    if (handEl) {
      handEl.innerHTML = `<div class="os-loading-note">配牌を生成しています...</div>`;
    }

    try {
      const res = await fetch(`/api/opening-strategy/new?archetype=${encodeURIComponent(osState.archetype)}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const problem = await res.json();
      osState.problem = problem;
      osState.startTimeMs = Date.now();
      renderSituation(problem);
      renderRouteOptions(problem);
      renderHandTiles(problem);
      updateSelectionSummary();
    } catch (err) {
      console.error("Opening strategy load error:", err);
      setStatusMessage("問題の読み込みに失敗しました。もう一度お試しください。", true);
    }
  }

  async function submitAnswer() {
    if (!osState.problem || osState.answered || osState.submitting) return;
    if (!osState.selectedRoute) {
      setStatusMessage("STEP 1：目指すべき進行ルートを1つ選択してください。", true);
      return;
    }
    if (osState.selectedTileId === null) {
      setStatusMessage("STEP 2：手牌から第一打として切る牌を1枚クリックしてください。", true);
      return;
    }

    osState.submitting = true;
    updateSelectionSummary();
    setStatusMessage("判定中...", false);
    const elapsedSec = (Date.now() - osState.startTimeMs) / 1000;

    try {
      const res = await fetch("/api/opening-strategy/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          problem_id: osState.problem.problem_id,
          selected_route: osState.selectedRoute,
          selected_tile_id: osState.selectedTileId,
          elapsed_seconds: elapsedSec,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const payload = await res.json();
      osState.answered = true;
      setStatusMessage("");

      const ev = payload.evaluation;
      const sol = payload.solution;

      osState.stats.total += 1;
      if (ev.route_correct) osState.stats.routeOk += 1;
      if (ev.route_correct && ev.discard_correct) {
        osState.stats.perfect += 1;
        osState.stats.streak += 1;
        safePlaySFX("correct");
      } else {
        osState.stats.streak = 0;
        safePlaySFX(ev.route_correct ? "uiClick" : "wrong");
      }
      updateSessionStatsUI();

      renderRouteOptions(osState.problem, sol);
      renderHandTiles(osState.problem, sol);
      renderResultPanel(ev, sol);
    } catch (err) {
      console.error("Opening strategy submit error:", err);
      setStatusMessage("解答の送信に失敗しました。新しい問題をお試しください。", true);
    } finally {
      osState.submitting = false;
      updateSelectionSummary();
    }
  }

  function bindEvents() {
    document.querySelectorAll(".os-arch-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const arch = btn.dataset.arch || "mixed";
        safePlaySFX("uiClick");
        osState.archetype = arch;
        syncArchetypeButtons();
        loadNewProblem();
      });
    });

    const btnNew = document.getElementById("btn-os-new");
    if (btnNew) {
      btnNew.addEventListener("click", () => {
        safePlaySFX("uiClick");
        loadNewProblem();
      });
    }

    const btnNext = document.getElementById("btn-os-next");
    if (btnNext) {
      btnNext.addEventListener("click", () => {
        safePlaySFX("uiClick");
        loadNewProblem();
      });
    }

    const btnSubmit = document.getElementById("btn-os-submit");
    if (btnSubmit) {
      btnSubmit.addEventListener("click", () => submitAnswer());
    }
  }

  window.initOpeningStrategyTab = function () {
    if (!osState.initialized) {
      osState.initialized = true;
      bindEvents();
      syncArchetypeButtons();
      updateSessionStatsUI();
    }
    if (!osState.problem) {
      loadNewProblem();
    }
  };
})();
