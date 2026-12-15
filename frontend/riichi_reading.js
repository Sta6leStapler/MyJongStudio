// ==================== リーチ待ち読み・当たり牌絞り込みトレーナー UI ====================
(function () {
  const rrState = {
    initialized: false,
    difficulty: "standard",
    waitType: "mixed",
    problem: null,
    answered: false,
    selectedTiles: new Set(),   // tile34 の集合
    tileMarks: {},              // tile34 -> "elim" | "wall"
    clickTool: "select",        // "select" | "elim" | "wall"
    only27: false,
    uprightRivers: false,
    timerMode: "countup",       // "countup" | "limit_60" | "limit_45" | "limit_30"
    startTimeMs: 0,
    elapsedSeconds: 0,
    timerInterval: null,
    timeUpNotified: false,
    lastResult: null,
  };

  const SUIT_ROWS = [
    { key: "m", label: "萬子", start: 0, count: 9 },
    { key: "p", label: "筒子", start: 9, count: 9 },
    { key: "s", label: "索子", start: 18, count: 9 },
    { key: "z", label: "字牌", start: 27, count: 7 },
  ];

  function tile34Meta(t34) {
    const suit = t34 < 9 ? "m" : t34 < 18 ? "p" : t34 < 27 ? "s" : "z";
    const num = t34 < 27 ? (t34 % 9) + 1 : t34 - 27 + 1;
    const namesZ = ["東", "南", "西", "北", "白", "發", "中"];
    const namesM = ["一", "二", "三", "四", "五", "六", "七", "八", "九"];
    let name = "";
    if (suit === "m") name = namesM[num - 1] + "萬";
    else if (suit === "p") name = num + "筒";
    else if (suit === "s") name = num + "索";
    else name = namesZ[num - 1];
    return {
      id: t34 * 4 + 1,
      tile34: t34,
      code: `${num}${suit}`,
      code34: `${num}${suit}`,
      name,
      suit,
      num,
      aka: false,
    };
  }

  function formatMMSS(sec) {
    const clamped = Math.max(0, Math.floor(sec));
    const mm = String(Math.floor(clamped / 60)).padStart(2, "0");
    const ss = String(clamped % 60).padStart(2, "0");
    return `${mm}:${ss}`;
  }

  function stopTimer() {
    if (rrState.timerInterval) {
      clearInterval(rrState.timerInterval);
      rrState.timerInterval = null;
    }
  }

  function getLimitSeconds() {
    if (rrState.timerMode === "limit_60") return 60;
    if (rrState.timerMode === "limit_45") return 45;
    if (rrState.timerMode === "limit_30") return 30;
    return 0;
  }

  function startTimer() {
    stopTimer();
    rrState.startTimeMs = Date.now();
    rrState.elapsedSeconds = 0;
    rrState.timeUpNotified = false;
    updateTimerDisplay();

    rrState.timerInterval = setInterval(() => {
      if (rrState.answered || !rrState.problem) {
        stopTimer();
        return;
      }
      rrState.elapsedSeconds = (Date.now() - rrState.startTimeMs) / 1000;
      updateTimerDisplay();
    }, 250);
  }

  function updateTimerDisplay() {
    const el = document.getElementById("rr-timer-display");
    if (!el) return;
    const limit = getLimitSeconds();
    el.classList.remove("timer-warn", "timer-over");

    if (limit > 0) {
      const rem = limit - rrState.elapsedSeconds;
      if (rem <= 0) {
        el.textContent = "00:00 (時間切れ)";
        el.classList.add("timer-over");
        if (!rrState.timeUpNotified) {
          rrState.timeUpNotified = true;
        }
      } else {
        el.textContent = `残 ${formatMMSS(Math.ceil(rem))}`;
        if (rem <= 10) el.classList.add("timer-warn");
      }
    } else {
      el.textContent = formatMMSS(rrState.elapsedSeconds);
    }
  }

  async function loadNewProblem() {
    stopTimer();
    rrState.answered = false;
    rrState.selectedTiles.clear();
    rrState.tileMarks = {};
    rrState.lastResult = null;

    const warnEl = document.getElementById("rr-submit-warn");
    if (warnEl) warnEl.classList.add("hidden");

    const resSec = document.getElementById("rr-result-section");
    if (resSec) resSec.classList.add("hidden");

    const errBanner = document.getElementById("rr-error-banner");
    if (errBanner) {
      errBanner.textContent = "";
      errBanner.classList.add("hidden");
    }

    const submitBtn = document.getElementById("btn-rr-submit");
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.textContent = "✅ 解答する";
    }

    // 選択パネルはAPI応答を待たず先に描画しておく
    renderTilePicker();
    updateSelectedSummary();

    const url = `/api/riichi-reading/new?difficulty=${encodeURIComponent(rrState.difficulty)}&wait_type=${encodeURIComponent(rrState.waitType)}&_t=${Date.now()}`;
    try {
      const resp = await fetch(url, { cache: "no-store" });
      if (!resp.ok) {
        const hint =
          resp.status === 404
            ? "（バックエンドサーバーが古い状態の可能性があります。start_studio.bat を再起動してください）"
            : "";
        throw new Error(`HTTP ${resp.status} ${hint}`);
      }
      const data = await resp.json();
      rrState.problem = data;
      renderBoard();
      renderTilePicker();
      updateSelectedSummary();
      startTimer();
      if (typeof window.scheduleMobileLayoutFit === "function") {
        window.scheduleMobileLayoutFit();
      }
    } catch (err) {
      console.error("Failed to load riichi reading problem:", err);
      const roundEl = document.getElementById("rr-cb-round-label");
      if (roundEl) {
        roundEl.textContent = "読込エラー";
      }
      if (errBanner) {
        errBanner.textContent = `⚠️ 問題の取得に失敗しました: ${err.message}`;
        errBanner.classList.remove("hidden");
      }
    }
  }

  function formatScore(val, fallback) {
    const num = typeof val === "number" && !Number.isNaN(val) ? val : fallback;
    return Number(num).toLocaleString("ja-JP");
  }

  function renderBoard() {
    const p = rrState.problem;
    if (!p) return;

    const seatLabels = { 0: "自家", 1: "下家", 2: "対面", 3: "上家" };

    const turnEl = document.getElementById("rr-turn");
    if (turnEl) turnEl.textContent = `${p.turn}巡目`;

    const riichiNameEl = document.getElementById("rr-riichi-name");
    if (riichiNameEl) riichiNameEl.textContent = p.riichi_player_name || "他家（リーチ）";

    const badge = document.getElementById("rr-diff-badge");
    if (badge) {
      badge.textContent = p.difficulty === "advanced" ? "🔥 上級（矛盾チェックあり）" : "📘 標準モード";
      badge.className = "category-tag" + (p.difficulty === "advanced" ? " rr-badge-adv" : "");
    }

    // 中央パネル：場風・局数・本場・供託・ドラ表示牌
    const roundLabel = p.round_label || `${p.round_wind_name || "東"}1局`;
    const roundEl = document.getElementById("rr-cb-round-label");
    if (roundEl) roundEl.textContent = roundLabel;

    const honbaEl = document.getElementById("rr-cb-honba");
    if (honbaEl) honbaEl.textContent = String(p.honba ?? 0);

    const sticksEl = document.getElementById("rr-cb-riichi-sticks");
    if (sticksEl) sticksEl.textContent = String(p.riichi_sticks ?? 1);

    const doraIndEl = document.getElementById("rr-dora-ind");
    if (doraIndEl) {
      doraIndEl.innerHTML = "";
      (p.dora_indicators || []).forEach((t) => {
        doraIndEl.appendChild(createTileElement(t, { small: true }));
      });
    }
    const doraNameEl = document.getElementById("rr-dora-name");
    if (doraNameEl) {
      const doraNames = (p.dora_tiles || []).map((t) => t.name).join("・");
      doraNameEl.textContent = doraNames || "-";
    }

    // 正向きトグルの反映
    const tableRoot = document.getElementById("rr-mahjong-table");
    if (tableRoot) {
      tableRoot.classList.toggle("upright-rivers", rrState.uprightRivers);
    }

    // 4家の点数（中央パネル4辺）・ネームプレート・周囲4方向の河を描画
    [0, 1, 2, 3].forEach((seatIdx) => {
      const pl = (p.players || []).find((x) => x.seat === seatIdx);
      if (!pl) return;

      const shortName = seatLabels[seatIdx] || pl.name;
      const isDealer = pl.wind === 0;
      const fallbackScore = pl.is_riichi ? 24000 : 25000;

      // 1. 中央パネル内の各席点数＆リーチ棒
      const cbScoreEl = document.getElementById(`rr-cb-score-${seatIdx}`);
      if (cbScoreEl) {
        cbScoreEl.classList.toggle("is-riichi-edge", !!pl.is_riichi);
        const isVertical = seatIdx === 1 || seatIdx === 3;
        const stickHtml = pl.is_riichi
          ? `<span class="rr-riichi-bar ${isVertical ? "vertical" : "horizontal"}" title="立直棒 (1,000点)"></span>`
          : "";
        const infoHtml = `
          <div class="rr-cb-player-chip ${pl.is_riichi ? "riichi" : ""}">
            <span class="wind-badge ${isDealer ? "dealer" : ""}">${pl.wind_name}</span>
            <span class="rr-cb-seat-name">${shortName}</span>
            <span class="rr-cb-points">${formatScore(pl.score, fallbackScore)}</span>
          </div>
        `;
        // リーチ棒は河側（外側）ではなく卓中央寄りに配置されるのが実戦の麻雀卓
        if (seatIdx === 2) {
          cbScoreEl.innerHTML = infoHtml + stickHtml;
        } else if (seatIdx === 0) {
          cbScoreEl.innerHTML = stickHtml + infoHtml;
        } else if (seatIdx === 3) {
          cbScoreEl.innerHTML = infoHtml + stickHtml;
        } else {
          cbScoreEl.innerHTML = stickHtml + infoHtml;
        }
      }

      // 2. 各河の外側プレート
      const plateEl = document.getElementById(`rr-plate-${seatIdx}`);
      if (plateEl) {
        plateEl.className = "rr-seat-plate" + (pl.is_riichi ? " is-riichi-plate" : "");
        plateEl.innerHTML = `
          <span class="wind-badge ${isDealer ? "dealer" : ""}">${pl.wind_name}</span>
          <strong>${shortName}</strong>
          ${pl.is_riichi ? `<span class="riichi-pill">立直 ${pl.riichi_turn}巡</span>` : ""}
        `;
      }

      // 3. 各家の河フレームと6枚×3段グリッド
      const frameEl = document.getElementById(`rr-river-frame-${seatIdx}`);
      if (frameEl) {
        frameEl.classList.toggle("is-riichi-river", !!pl.is_riichi);
      }

      const riverEl = document.getElementById(`rr-river-${seatIdx}`);
      if (riverEl) {
        riverEl.innerHTML = "";
        (pl.discards || []).forEach((d) => {
          const cell = document.createElement("div");
          cell.className =
            "rr-discard-cell" +
            (d.is_riichi_declaration ? " is-decl-cell" : "") +
            (pl.is_riichi && d.turn <= 4 ? " is-early-turn" : "");

          const tileEl = createTileElement(d.tile, {
            small: true,
            isRiichiSideways: d.is_riichi_declaration,
            isTsumogiri: d.is_tsumogiri,
            isRiverTile: true,
            riverTurn: d.turn,
            isLatestDiscard: d.is_riichi_declaration,
          });
          cell.appendChild(tileEl);

          if (pl.is_riichi && d.turn <= 4 && !d.is_riichi_declaration) {
            const earlyDot = document.createElement("span");
            earlyDot.className = "rr-early-badge";
            earlyDot.textContent = `${d.turn}`;
            earlyDot.title = `${d.turn}巡目（序盤早切り対象）`;
            cell.appendChild(earlyDot);
          }

          riverEl.appendChild(cell);
        });
      }
    });

    // 自分の手牌
    const handEl = document.getElementById("rr-user-hand");
    const handCountEl = document.getElementById("rr-hand-count");
    const handTiles = p.user_hand || [];
    if (handCountEl) handCountEl.textContent = String(handTiles.length);
    if (handEl) {
      handEl.innerHTML = "";
      handTiles.forEach((t, idx) => {
        handEl.appendChild(
          createTileElement(t, {
            isTsumoGap: handTiles.length === 14 && idx === 13,
          })
        );
      });
    }
  }

  function handleTileInteraction(t34, isRightClick) {
    if (rrState.answered) return;

    if (isRightClick) {
      // 右クリック: なし -> 消去(elim) -> 壁(wall) -> なし
      const cur = rrState.tileMarks[t34];
      if (!cur) {
        rrState.tileMarks[t34] = "elim";
        rrState.selectedTiles.delete(t34);
      } else if (cur === "elim") {
        rrState.tileMarks[t34] = "wall";
        rrState.selectedTiles.delete(t34);
      } else {
        delete rrState.tileMarks[t34];
      }
    } else if (rrState.clickTool === "select") {
      if (rrState.selectedTiles.has(t34)) {
        rrState.selectedTiles.delete(t34);
      } else {
        rrState.selectedTiles.add(t34);
        // 本命選択時は消去グレーアウトを外す
        if (rrState.tileMarks[t34] === "elim") {
          delete rrState.tileMarks[t34];
        }
      }
    } else if (rrState.clickTool === "elim") {
      if (rrState.tileMarks[t34] === "elim") {
        delete rrState.tileMarks[t34];
      } else {
        rrState.tileMarks[t34] = "elim";
        rrState.selectedTiles.delete(t34);
      }
    } else if (rrState.clickTool === "wall") {
      if (rrState.tileMarks[t34] === "wall") {
        delete rrState.tileMarks[t34];
      } else {
        rrState.tileMarks[t34] = "wall";
      }
    }

    if (window.SoundEngine) window.SoundEngine.play("tileTap");
    renderTilePicker();
    updateSelectedSummary();
  }

  function renderTilePicker() {
    const picker = document.getElementById("rr-tile-picker");
    if (!picker) return;
    picker.innerHTML = "";

    const resEval = rrState.lastResult ? rrState.lastResult.evaluation : null;
    const hitsSet = new Set(resEval ? resEval.correct_hits34 : []);
    const missedSet = new Set(resEval ? resEval.missed_tiles34 : []);
    const fpSet = new Set(resEval ? resEval.false_positives34 : []);
    const actualWaitSet = new Set(
      rrState.lastResult ? rrState.lastResult.solution.actual_waits34 : []
    );

    SUIT_ROWS.forEach((row) => {
      if (rrState.only27 && row.key === "z") return;

      const rowDiv = document.createElement("div");
      rowDiv.className = "rr-picker-row";

      const labelDiv = document.createElement("div");
      labelDiv.className = "rr-picker-row-label";
      labelDiv.textContent = row.label;
      rowDiv.appendChild(labelDiv);

      const tilesWrap = document.createElement("div");
      tilesWrap.className = "rr-picker-tiles";

      for (let i = 0; i < row.count; i++) {
        const t34 = row.start + i;
        const meta = tile34Meta(t34);

        const btn = document.createElement("div");
        const isSelected = rrState.selectedTiles.has(t34);
        const mark = rrState.tileMarks[t34];

        const classes = ["rr-pick-item"];
        if (isSelected) classes.push("is-selected");
        if (mark === "elim") classes.push("is-marked-elim");
        if (mark === "wall") classes.push("is-marked-wall");

        if (rrState.answered) {
          if (hitsSet.has(t34)) classes.push("res-hit");
          else if (missedSet.has(t34)) classes.push("res-missed");
          else if (fpSet.has(t34)) classes.push("res-fp");
          if (actualWaitSet.has(t34)) classes.push("res-actual-wait");
        }

        btn.className = classes.join(" ");
        btn.title = `${meta.name} (${meta.code34}) - 左クリック:${rrState.clickTool === "select" ? "選択" : rrState.clickTool === "elim" ? "消去マーク" : "壁マーク"} / 右クリック:マーク切替`;

        const tileEl = createTileElement(meta, { small: true });
        btn.appendChild(tileEl);

        const codeSpan = document.createElement("span");
        codeSpan.className = "rr-pick-code";
        codeSpan.textContent = meta.suit === "z" ? meta.name : meta.code34;
        btn.appendChild(codeSpan);

        if (mark === "wall") {
          const b = document.createElement("span");
          b.className = "rr-mark-pill wall";
          b.textContent = "壁";
          btn.appendChild(b);
        } else if (mark === "elim") {
          const b = document.createElement("span");
          b.className = "rr-mark-pill elim";
          b.textContent = "消";
          btn.appendChild(b);
        }

        if (rrState.answered && actualWaitSet.has(t34)) {
          const b = document.createElement("span");
          b.className = "rr-mark-pill actual";
          b.textContent = "当たり";
          btn.appendChild(b);
        }

        btn.addEventListener("click", () => handleTileInteraction(t34, false));
        btn.addEventListener("contextmenu", (e) => {
          e.preventDefault();
          handleTileInteraction(t34, true);
        });

        tilesWrap.appendChild(btn);
      }

      rowDiv.appendChild(tilesWrap);
      picker.appendChild(rowDiv);
    });
  }

  function updateSelectedSummary() {
    const countEl = document.getElementById("rr-selected-count");
    const badgesEl = document.getElementById("rr-selected-badges");
    const sorted = Array.from(rrState.selectedTiles).sort((a, b) => a - b);

    if (countEl) countEl.textContent = String(sorted.length);
    if (badgesEl) {
      if (sorted.length === 0) {
        badgesEl.innerHTML = `<span style="color:#64748b; font-size:0.84rem;">まだ選択されていません</span>`;
      } else {
        badgesEl.innerHTML = sorted
          .map((t34) => {
            const m = tile34Meta(t34);
            return `<span class="rr-sel-chip">${m.suit === "z" ? m.name : m.code34}</span>`;
          })
          .join("");
      }
    }
  }

  async function submitAnswer() {
    if (!rrState.problem || rrState.answered) return;

    const warnEl = document.getElementById("rr-submit-warn");
    if (rrState.selectedTiles.size === 0) {
      if (warnEl) {
        warnEl.textContent = "⚠️ 少なくとも1枚以上、危険牌を選択してから解答してください。";
        warnEl.classList.remove("hidden");
      }
      return;
    }
    if (warnEl) warnEl.classList.add("hidden");

    stopTimer();
    const elapsed = (Date.now() - rrState.startTimeMs) / 1000;
    rrState.elapsedSeconds = elapsed;

    const submitBtn = document.getElementById("btn-rr-submit");
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "採点中...";
    }

    try {
      const resp = await fetch("/api/riichi-reading/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          problem_id: rrState.problem.problem_id,
          selected_tiles34: Array.from(rrState.selectedTiles).sort((a, b) => a - b),
          elapsed_seconds: elapsed,
        }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      rrState.answered = true;
      rrState.lastResult = data;
      if (submitBtn) submitBtn.textContent = "✅ 解答済み";
      renderTilePicker();
      renderResultAndExplanation(data.evaluation, data.solution);
      if (window.SoundEngine) {
        const sc = data.evaluation && typeof data.evaluation.score === "number" ? data.evaluation.score : 0;
        window.SoundEngine.play(sc >= 80 ? "correct" : "wrong");
      }
    } catch (err) {
      console.error("Failed to submit answer:", err);
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "✅ 解答する";
      }
      if (warnEl) {
        warnEl.textContent = `採点エラー: ${err.message}`;
        warnEl.classList.remove("hidden");
      }
    }
  }

  function renderTileBadgesRow(tiles) {
    if (!tiles || tiles.length === 0) {
      return `<span style="color:#64748b; font-size:0.85rem;">なし</span>`;
    }
    const wrap = document.createElement("div");
    wrap.className = "mini-tiles-row";
    tiles.forEach((t) => wrap.appendChild(createTileElement(t, { small: true })));
    return wrap;
  }

  function renderResultAndExplanation(ev, sol) {
    const sec = document.getElementById("rr-result-section");
    if (!sec) return;
    sec.classList.remove("hidden");

    // 1. 採点バナー
    const banner = document.getElementById("rr-verdict-banner");
    const rankClass = ev.rank === "S" ? "rank-s" : ev.rank === "A" ? "rank-a" : ev.rank === "B" ? "rank-b" : "rank-c";
    banner.innerHTML = `
      <div class="rr-score-badge ${rankClass}">
        <span class="rr-rank-letter">${ev.rank}</span>
        <span class="rr-score-num">${ev.score}点</span>
      </div>
      <div class="rr-verdict-main">
        <div class="rr-verdict-headline">${ev.feedback_headline}</div>
        <div class="rr-verdict-metrics">
          <span>⏱️ 思考時間: <strong>${ev.elapsed_seconds.toFixed(1)}秒</strong></span>
          <span>🎯 適合率: <strong>${ev.precision}%</strong></span>
          <span>📡 再現率: <strong>${ev.recall}%</strong></span>
          <span>${ev.hit_actual_wait ? "🟢 正解待ち牌カバー済" : "🔴 正解待ち牌を見落とし"}</span>
        </div>
      </div>
    `;

    // 2. リーチ者手牌＋宣言牌＋正解待ち公開
    document.getElementById("rr-wait-cat-badge").textContent = sol.wait_category_ja;
    const revHand = document.getElementById("rr-reveal-hand");
    revHand.innerHTML = "";
    (sol.riichi_hand || []).forEach((t) => {
      revHand.appendChild(createTileElement(t, { small: false }));
    });
    if (sol.declaration_tile) {
      const declWrap = createTileElement(sol.declaration_tile, {
        small: false,
        isTsumoGap: true,
        isRiichiSideways: true,
        isLatestDiscard: true,
      });
      revHand.appendChild(declWrap);
    }

    const revWaits = document.getElementById("rr-reveal-waits");
    revWaits.innerHTML = "";
    (sol.actual_waits || []).forEach((t) => {
      revWaits.appendChild(createTileElement(t, { small: false, highlightBest: true }));
    });

    // 3. 解答照合 (的中 / 見落とし / 過剰選択)
    const diffGrid = document.getElementById("rr-diff-grid");
    diffGrid.innerHTML = "";
    const diffCards = [
      { title: "🎯 的中した本命・危険牌", tiles: ev.correct_hits, cls: "diff-hit" },
      { title: "⚠️ 見落とした本命・危険牌", tiles: ev.missed_tiles, cls: "diff-miss" },
      { title: "💡 消去できた過剰選択牌", tiles: ev.false_positives, cls: "diff-fp" },
    ];
    diffCards.forEach((dc) => {
      const box = document.createElement("div");
      box.className = `rr-diff-box ${dc.cls}`;
      const h = document.createElement("div");
      h.className = "rr-diff-title";
      h.textContent = `${dc.title} (${(dc.tiles || []).length})`;
      box.appendChild(h);
      const row = renderTileBadgesRow(dc.tiles);
      if (typeof row === "string") {
        const span = document.createElement("div");
        span.innerHTML = row;
        box.appendChild(span);
      } else {
        box.appendChild(row);
      }
      diffGrid.appendChild(box);
    });

    // 4. ステップ1: 両面筋の絞り込み結果
    const s1 = sol.analysis.step1;
    const s1Meta = document.getElementById("rr-step1-meta");
    const wallChips = (s1.wall_tiles || [])
      .map((w) => {
        const killed = (s1.eliminated_by_wall || {})[w.code34] || [];
        return `<span class="rr-info-chip wall">🧱 壁: ${w.code34}（${killed.join(", ")} 否定）</span>`;
      })
      .join("");
    const earlyChips = (s1.early_discards || [])
      .map(
        (ed) =>
          `<span class="rr-info-chip early">⚡ ${ed.turn}巡目 ${ed.tile.code34}早切り（外側: ${ed.outer_weak_suji.join(", ")} 薄）</span>`
      )
      .join("");
    const honmeiChips = (s1.honmei_suji || []).length
      ? s1.honmei_suji.map((lbl) => `<span class="rr-info-chip honmei">🔥 本命筋: ${lbl}</span>`).join("")
      : `<span class="rr-info-chip muted">本命両面筋なし（愚形濃厚）</span>`;

    s1Meta.innerHTML = `
      <div class="rr-chip-row">
        <span class="rr-info-chip">最多切り色: <strong>${s1.most_discarded_suit_ja}</strong> (萬${s1.riichi_suit_discard_counts.m} / 筒${s1.riichi_suit_discard_counts.p} / 索${s1.riichi_suit_discard_counts.s})</span>
        <span class="rr-info-chip">現物消去: <strong>${s1.eliminated_by_genbutsu.length}筋</strong></span>
      </div>
      <div class="rr-chip-row">${wallChips}${earlyChips}</div>
      <div class="rr-chip-row">${honmeiChips}</div>
    `;
    document.getElementById("rr-step1-text").innerHTML = formatMarkdownBold(s1.summary_text).replace(/\n/g, "<br/>");

    // 5. ステップ2: 愚形候補の絞り込み結果
    const s2 = sol.analysis.step2;
    const aroundEl = document.getElementById("rr-step2-around");
    aroundEl.innerHTML = "";
    (s2.around_tiles || []).forEach((item) => {
      const card = document.createElement("div");
      const statusCls = item.status === "dangerous" ? "around-danger" : "around-safe";
      const statusLabel =
        item.status === "dangerous"
          ? "⚠️ 要警戒"
          : item.status === "genbutsu"
          ? "✅ 現物除外"
          : item.status === "wall_4"
          ? "🧱 4枚見え除外"
          : "✂️ 2枚見え除外";
      const offStr = item.offset > 0 ? `+${item.offset}` : `${item.offset}`;
      card.className = `rr-around-item ${statusCls}`;
      card.innerHTML = `
        <div class="rr-around-top">
          <span class="rr-offset-tag">宣言牌 ${offStr}</span>
          <span class="rr-around-status">${statusLabel}</span>
        </div>
        <div class="rr-around-mid"></div>
        <div class="rr-around-vis">見え枚数: <strong>${item.visible_count}枚</strong></div>
      `;
      card.querySelector(".rr-around-mid").appendChild(createTileElement(item.tile, { small: true }));
      aroundEl.appendChild(card);
    });
    document.getElementById("rr-step2-text").innerHTML = formatMarkdownBold(s2.summary_text).replace(/\n/g, "<br/>");

    // 6. ステップ3: 応用・矛盾判定
    const s3 = sol.analysis.step3;
    const s3Card = document.getElementById("rr-step3-card");
    const s3Meta = document.getElementById("rr-step3-meta");
    const s3Text = document.getElementById("rr-step3-text");

    if (s3 && s3.has_contradiction) {
      s3Card.classList.add("has-contradiction");
      s3Meta.innerHTML = `
        <div class="rr-chip-row">
          <span class="rr-info-chip wall">🧱 宣言牌隣接の4枚見え: <strong>${s3.wall_adjacent_tile ? s3.wall_adjacent_tile.code34 : "-"}</strong></span>
          <span class="rr-info-chip early">📜 根拠の過去打牌: <strong>${s3.related_past_discard ? s3.related_past_discard.code34 : "-"}</strong></span>
          <span class="rr-info-chip negated">❌ 矛盾で否定された一見本命筋: <strong>${(s3.negated_suji || []).join(", ")}</strong></span>
        </div>
      `;
      s3Text.innerHTML = formatMarkdownBold(s3.summary_text).replace(/\n/g, "<br/>");
    } else {
      s3Card.classList.remove("has-contradiction");
      s3Meta.innerHTML = `<span class="rr-info-chip muted">この問題では宣言牌隣接壁による特殊矛盾パターンはありません</span>`;
      s3Text.innerHTML =
        "難易度「🔥 上級（宣言牌隣接壁・矛盾チェック）」を選択すると、宣言牌の隣が4枚見えかつ過去捨て牌との整合性から一見本命の両面筋が否定される高度な問題が毎回出題されます。";
    }

    sec.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function bindEvents() {
    document.querySelectorAll(".rr-diff-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        rrState.difficulty = btn.dataset.diff;
        document.querySelectorAll(".rr-diff-btn").forEach((b) => {
          b.classList.toggle("active-topic", b.dataset.diff === rrState.difficulty);
        });
        loadNewProblem();
      });
    });

    const waitSel = document.getElementById("rr-wait-type");
    if (waitSel) {
      waitSel.addEventListener("change", () => {
        rrState.waitType = waitSel.value;
        loadNewProblem();
      });
    }

    const timerSel = document.getElementById("rr-timer-mode");
    if (timerSel) {
      timerSel.addEventListener("change", () => {
        rrState.timerMode = timerSel.value;
        updateTimerDisplay();
      });
    }

    document.querySelectorAll(".rr-tool-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        rrState.clickTool = btn.dataset.tool;
        document.querySelectorAll(".rr-tool-btn").forEach((b) => {
          b.classList.toggle("active-topic", b.dataset.tool === rrState.clickTool);
        });
      });
    });

    const toggle27 = document.getElementById("rr-toggle-27");
    if (toggle27) {
      toggle27.addEventListener("change", () => {
        rrState.only27 = toggle27.checked;
        renderTilePicker();
      });
    }

    const toggleUpright = document.getElementById("rr-toggle-upright");
    if (toggleUpright) {
      toggleUpright.addEventListener("change", () => {
        rrState.uprightRivers = toggleUpright.checked;
        const tableRoot = document.getElementById("rr-mahjong-table");
        if (tableRoot) {
          tableRoot.classList.toggle("upright-rivers", rrState.uprightRivers);
        }
      });
    }

    const btnClearMarks = document.getElementById("btn-rr-clear-marks");
    if (btnClearMarks) {
      btnClearMarks.addEventListener("click", () => {
        if (rrState.answered) return;
        rrState.tileMarks = {};
        renderTilePicker();
      });
    }

    const btnClearSelect = document.getElementById("btn-rr-clear-select");
    if (btnClearSelect) {
      btnClearSelect.addEventListener("click", () => {
        if (rrState.answered) return;
        rrState.selectedTiles.clear();
        renderTilePicker();
        updateSelectedSummary();
      });
    }

    const btnNew = document.getElementById("btn-rr-new");
    if (btnNew) btnNew.addEventListener("click", () => loadNewProblem());

    const btnNext = document.getElementById("btn-rr-next");
    if (btnNext) btnNext.addEventListener("click", () => loadNewProblem());

    const btnSubmit = document.getElementById("btn-rr-submit");
    if (btnSubmit) btnSubmit.addEventListener("click", () => submitAnswer());
  }

  window.initRiichiReadingTab = function () {
    if (!rrState.initialized) {
      rrState.initialized = true;
      bindEvents();
    }
    if (!rrState.problem) {
      loadNewProblem();
    }
  };
})();
