// ==================== 実戦「何切る」スタジオ v2（フル場況卓・ブラインド連続評価・苦手集中特訓） ====================
(function () {
  const nkState = {
    initialized: false,
    subMode: "single", // "single" | "blind" | "weakness"
    // 単問演習状態
    problem: null,
    answered: false,
    chosenTile: null,
    lastScoring: null,
    activeTag: "",
    activeDifficulty: "",
    activeSource: "bank",
    loading: false,
    // ブラインド連続演習状態
    session: null,
    sessionIndex: 0,
    sessionAnswers: [],
    sessionResult: null,
    sessionRunning: false,
    // プロファイル
    profileData: null,
    categoriesMeta: null,
  };

  function getRuleProfile() {
    if (typeof window.state === "object" && window.state && window.state.ruleProfile) {
      return window.state.ruleProfile;
    }
    return localStorage.getItem("janshin_rule_profile") || "last_avoid";
  }

  function safeSFX(name) {
    if (typeof window.playSFX === "function") {
      window.playSFX(name);
    }
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatMd(text) {
    if (typeof window.formatMarkdownBold === "function") {
      return window.formatMarkdownBold(text);
    }
    return escapeHtml(text).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  }

  function diffBadgeMeta(diff) {
    if (diff === "expert") return { cls: "diff-expert", text: "🔥 上級 (Expert)" };
    if (diff === "hard") return { cls: "diff-hard", text: "⚡ 中上級 (Hard)" };
    return { cls: "diff-standard", text: "📘 標準 (Standard)" };
  }

  function rankSuffix(r) {
    return `${r}着`;
  }

  /**
   * 4家全員の点数・順位・風・リーチ・河＋中央場況（局・本場・供託・ドラ表示・巡目）を
   * 1つの実戦ミニ麻雀卓として描画する共通コンポーネント（通常演習・ブラインド・振り返り共通）
   */
  function renderFullTableBoard(containerEl, prob, options = {}) {
    if (!containerEl || !prob) return;
    const { compact = false, showTags = true } = options;
    const players = prob.players || [];
    const bySeat = {};
    players.forEach((p) => {
      bySeat[p.seat] = p;
    });

    const winds = ["東", "南", "西", "北"];
    const roundLabel = prob.round_label || `${winds[prob.round_wind || 0]}1局`;
    const honba = Number(prob.honba || 0);
    const kyotaku = Number(prob.riichi_sticks || 0);
    const turn = Number(prob.turn || 6);
    const myRank = Number(prob.my_rank || (bySeat[0] && bySeat[0].rank) || 1);
    const diff = diffBadgeMeta(prob.difficulty || "hard");

    const tagBadgesHtml = showTags
      ? (prob.tags || [])
          .map((tg) => {
            const meta = nkState.categoriesMeta && nkState.categoriesMeta[tg];
            return `<span class="nk-tag-chip">${meta ? `${meta.icon} ${meta.short}` : escapeHtml(tg)}</span>`;
          })
          .join("")
      : "";

    const shapeNoteHtml =
      showTags && prob.shape_notes && prob.shape_notes.length > 0
        ? `<div class="nk-shape-note-row">📐 注目形: ${escapeHtml(prob.shape_notes.join(" ／ "))}</div>`
        : "";

    const seatOrder = [
      { seat: 2, posClass: "nk-seat-top", label: "対家" },
      { seat: 3, posClass: "nk-seat-left", label: "上家" },
      { seat: 1, posClass: "nk-seat-right", label: "下家" },
      { seat: 0, posClass: "nk-seat-self", label: "自家（あなた）" },
    ];

    containerEl.innerHTML = `
      <div class="nk-table-wrap ${compact ? "nk-table-compact" : ""}">
        <div class="nk-table-topbar">
          <div class="nk-table-round-group">
            <span class="nk-pill-round">${escapeHtml(roundLabel)}</span>
            ${honba > 0 ? `<span class="nk-pill-sub">${honba}本場</span>` : ""}
            ${kyotaku > 0 ? `<span class="nk-pill-kyotaku">供託 ${kyotaku}本</span>` : ""}
            <span class="nk-pill-turn">${turn}巡目</span>
            <span class="nk-pill-rank rank-pos-${myRank}">現在 ${rankSuffix(myRank)}</span>
            <span class="nk-pill-diff ${diff.cls}">${diff.text}</span>
          </div>
          <div class="nk-table-dora-group">
            <span class="nk-dora-label">ドラ表示</span>
            <span class="nk-dora-slot"></span>
            <span class="nk-dora-actual">ドラ: <strong>${escapeHtml((prob.dora_tiles || []).map((t) => t.name).join("・") || "-")}</strong></span>
          </div>
        </div>
        ${tagBadgesHtml ? `<div class="nk-tags-row">${tagBadgesHtml}</div>` : ""}
        ${shapeNoteHtml}
        <div class="nk-seats-grid"></div>
      </div>
    `;

    // ドラ表示牌の描画
    const doraSlot = containerEl.querySelector(".nk-dora-slot");
    if (doraSlot && typeof window.createTileElement === "function") {
      (prob.dora_indicators || []).forEach((d) => {
        doraSlot.appendChild(window.createTileElement(d, { small: true }));
      });
    }

    // 4家の点数＋河の描画
    const seatsGrid = containerEl.querySelector(".nk-seats-grid");
    seatOrder.forEach(({ seat, posClass, label }) => {
      const p = bySeat[seat] || {
        seat,
        name: label,
        wind_name: winds[((prob.seat_wind || 0) + seat) % 4],
        score: (prob.scores && prob.scores[seat]) || 25000,
        rank: 1,
        is_dealer: false,
        is_riichi: false,
        river: [],
      };

      const card = document.createElement("div");
      card.className = `nk-seat-card ${posClass} ${p.is_riichi ? "nk-seat-riichi" : ""} ${seat === 0 ? "nk-seat-me" : ""}`;
      card.innerHTML = `
        <div class="nk-seat-head">
          <div class="nk-seat-id">
            <span class="wind-badge ${p.is_dealer ? "dealer" : ""}">${escapeHtml(p.wind_name || "")}</span>
            <strong>${escapeHtml(seat === 0 ? "自家（あなた）" : (p.short_name || label))}</strong>
            ${p.is_riichi ? `<span class="nk-riichi-flag">⚡リーチ</span>` : ""}
          </div>
          <div class="nk-seat-score-wrap">
            <span class="nk-seat-score">${Number(p.score || 25000).toLocaleString()}</span>
            <span class="nk-seat-rank-mini">${rankSuffix(p.rank || 1)}</span>
          </div>
        </div>
        <div class="nk-seat-river"></div>
      `;

      const riverEl = card.querySelector(".nk-seat-river");
      const river = p.river || [];
      if (river.length === 0) {
        riverEl.innerHTML = `<span class="nk-river-none">捨て牌なし</span>`;
      } else if (typeof window.createTileElement === "function") {
        river.forEach((rv) => {
          const tileObj = rv.tile || rv;
          riverEl.appendChild(
            window.createTileElement(tileObj, {
              small: true,
              isRiverTile: true,
              riverTurn: rv.turn,
              isRiichiSideways: Boolean(rv.is_riichi),
              isTsumogiri: Boolean(rv.is_tsumogiri),
            })
          );
        });
      }
      seatsGrid.appendChild(card);
    });
  }

  function switchSubMode(mode) {
    nkState.subMode = mode;
    document.querySelectorAll(".nk-submode-btn").forEach((btn) => {
      const act = btn.dataset.nkMode === mode;
      btn.classList.toggle("active", act);
      btn.classList.toggle("btn-primary", act);
      btn.classList.toggle("btn-outline", !act);
    });
    const pSingle = document.getElementById("nk-panel-single");
    const pBlind = document.getElementById("nk-panel-blind");
    const pWeak = document.getElementById("nk-panel-weakness");
    if (pSingle) pSingle.classList.toggle("hidden", mode !== "single");
    if (pBlind) pBlind.classList.toggle("hidden", mode !== "blind");
    if (pWeak) pWeak.classList.toggle("hidden", mode !== "weakness");

    if (mode === "weakness") {
      refreshProfilePanel();
    } else if (mode === "single" && !nkState.problem) {
      loadSingleProblem();
    }
  }

  // ==================== 1. 通常演習モード（フル場況＆連続評価値フィードバック） ====================
  function syncSingleTagButtons() {
    document.querySelectorAll(".nk-cat-btn").forEach((btn) => {
      btn.classList.toggle("active-topic", (btn.dataset.tag || "") === nkState.activeTag);
    });
  }

  async function loadSingleProblem(opts = {}) {
    if (nkState.loading) return;
    const source = opts.source !== undefined ? opts.source : nkState.activeSource;
    const index = opts.index !== undefined ? opts.index : null;
    const tag = opts.tag !== undefined ? opts.tag : nkState.activeTag;
    const difficulty = opts.difficulty !== undefined ? opts.difficulty : nkState.activeDifficulty;

    nkState.activeSource = source;
    nkState.activeTag = tag || "";
    nkState.activeDifficulty = difficulty || "";
    syncSingleTagButtons();

    nkState.loading = true;
    nkState.answered = false;
    nkState.chosenTile = null;
    nkState.lastScoring = null;

    const handEl = document.getElementById("nk-hand-container");
    if (handEl) {
      handEl.innerHTML = `<div class="nk-loading-box">${source === "live" ? "🎲 ランダム配牌から実戦進行シミュレーション＆AI解析中..." : "問題を読み込み中..."}</div>`;
    }
    const resCard = document.getElementById("nk-result-card");
    if (resCard) resCard.classList.add("hidden");

    try {
      const qs = new URLSearchParams();
      qs.set("source", source);
      qs.set("rule_profile", getRuleProfile());
      if (index !== null && index !== "") qs.set("index", String(index));
      if (tag) qs.set("tag", tag);
      if (difficulty) qs.set("difficulty", difficulty);

      const res = await fetch(`/api/nanikiru/new?${qs.toString()}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      nkState.problem = await res.json();
      if (typeof window.state === "object" && window.state) {
        window.state.nanikiruProblem = nkState.problem;
        window.state.nanikiruAnswered = false;
      }
      renderSingleProblem();
    } catch (err) {
      console.error("Failed to load nanikiru problem:", err);
      if (handEl) {
        handEl.innerHTML = `<div class="nk-loading-box">問題の取得に失敗しました。もう一度お試しください。</div>`;
      }
    } finally {
      nkState.loading = false;
    }
  }

  function renderSingleProblem() {
    const prob = nkState.problem;
    if (!prob) return;

    const titleEl = document.getElementById("nk-title");
    const catEl = document.getElementById("nk-category-tag");
    const shantenEl = document.getElementById("nk-shanten-text");
    if (titleEl) titleEl.textContent = prob.title || "実戦何切る";
    if (catEl) catEl.textContent = prob.category || "実戦総合";
    if (shantenEl && typeof window.formatShantenLabel === "function") {
      shantenEl.textContent = window.formatShantenLabel(prob.analysis?.current_shanten ?? 1);
    }

    const tableMount = document.getElementById("nk-full-table-mount");
    renderFullTableBoard(tableMount, prob, { compact: false, showTags: true });

    const hintBox = document.getElementById("nk-hint-box");
    if (hintBox) {
      hintBox.textContent = prob.hint
        ? `💡 ヒント: ${prob.hint}`
        : "💡 4家の点数・順位・河・ドラ表示牌・手牌の形（4枚形/7枚形/10枚形等）を総合して最善の一打を選びましょう。";
    }

    const cands = (prob.analysis && prob.analysis.candidates) || [];
    const candMap = {};
    cands.forEach((c) => {
      candMap[`${c.tile.tile34}_${c.tile.aka ? 1 : 0}`] = c;
      if (!candMap[c.tile.tile34]) candMap[c.tile.tile34] = c;
    });

    const handEl = document.getElementById("nk-hand-container");
    if (handEl) {
      handEl.innerHTML = "";
      const drawnId = prob.drawn_tile ? prob.drawn_tile.id : null;
      (prob.hand || []).forEach((tile) => {
        const key = `${tile.tile34}_${tile.aka ? 1 : 0}`;
        const cand = candMap[key] || candMap[tile.tile34];
        const isBest = nkState.answered && cand && cand.rank === 1;
        const isChosen = nkState.answered && nkState.chosenTile && nkState.chosenTile.id === tile.id;

        const el = window.createTileElement(tile, {
          clickable: !nkState.answered,
          showAiBar: nkState.answered,
          aiCandidate: cand,
          highlightBest: isBest,
          highlightChosen: isChosen && !isBest,
          onClick: (t) => answerSingleProblem(t),
        });
        if (drawnId !== null && tile.id === drawnId) {
          el.classList.add("nk-drawn-marker");
        }
        handEl.appendChild(el);
      });
    }

    const resCard = document.getElementById("nk-result-card");
    if (!nkState.answered || !resCard) {
      if (resCard) resCard.classList.add("hidden");
      return;
    }

    resCard.classList.remove("hidden");
    const scoring = nkState.lastScoring;
    const bestCand = prob.analysis.best_choice;
    const chosenTile = nkState.chosenTile;
    const userKey = `${chosenTile.tile34}_${chosenTile.aka ? 1 : 0}`;
    const userCand = candMap[userKey] || candMap[chosenTile.tile34];

    const banner = document.getElementById("nk-verdict-banner");
    if (banner && scoring) {
      const cls =
        scoring.continuous_score >= 95
          ? "optimal"
          : scoring.continuous_score >= 82
          ? "suboptimal"
          : scoring.continuous_score >= 65
          ? "suboptimal"
          : "mistake";
      banner.className = `verdict-banner ${cls}`;
      const ptLossTxt =
        typeof scoring.miai_pt_loss === "number" && scoring.miai_pt_loss > 0
          ? ` / MIAI pt差 -${scoring.miai_pt_loss}`
          : "";
      banner.innerHTML = `
        <div class="nk-verdict-top">
          <span class="nk-grade-pill grade-${scoring.grade.toLowerCase()}">${scoring.grade} (${scoring.continuous_score}点)</span>
          <strong>${escapeHtml(scoring.grade_label)}</strong>
          <span class="nk-verdict-meta">あなたの選択: 打${escapeHtml(chosenTile.name)} (#${scoring.chosen_rank}・推奨度 ${scoring.chosen_prob}%) ／ AI最善: 打${escapeHtml(bestCand.tile.name)} (${scoring.best_prob}%) ／ EVロス -${scoring.ev_loss}${ptLossTxt}</span>
        </div>
        <div class="nk-verdict-sub">${escapeHtml(scoring.feedback_short)}</div>
      `;
    }

    const commEl = document.getElementById("nk-ai-commentary");
    if (commEl) commEl.innerHTML = formatMd(prob.analysis.commentary || "");
    if (typeof window.renderFocusAdvices === "function") {
      window.renderFocusAdvices(prob.analysis.focus_advices || [], "nk-focus-advices");
    }

    const tbody = document.querySelector("#nk-candidates-table tbody");
    if (tbody) {
      tbody.innerHTML = "";
      cands.forEach((c) => {
        const tr = document.createElement("tr");
        if (c.rank === 1) tr.className = "row-best";
        else if (userCand && c.tile.tile34 === userCand.tile.tile34 && Boolean(c.tile.aka) === Boolean(userCand.tile.aka)) {
          tr.className = "row-user-choice";
        }
        const ukeireContainer = document.createElement("div");
        ukeireContainer.className = "mini-tiles-row";
        (c.ukeire_tiles || []).slice(0, 10).forEach((u) => {
          ukeireContainer.appendChild(window.createTileElement(u.tile, { small: true }));
        });
        const tagsHtml = (c.tags || []).map((tg) => `<span class="tag-badge">${escapeHtml(tg)}</span>`).join("");
        const ptTag = typeof c.miai_pt === "number" ? `<small class="nk-pt-mini">pt ${c.miai_pt >= 0 ? "+" : ""}${c.miai_pt}</small>` : "";
        tr.innerHTML = `
          <td><strong>#${c.rank}</strong></td>
          <td><strong>${escapeHtml(c.tile.name)}</strong> ${ptTag}</td>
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
          <td>${Number(c.est_points || 0).toLocaleString()}点</td>
          <td title="${escapeHtml((c.safety && c.safety.detail_reason) || "")}">${c.safety ? `${c.safety.danger_pct}% (${c.safety.safety_tag})` : "-"}</td>
          <td class="uk-cell"></td>`;
        tr.querySelector(".uk-cell").appendChild(ukeireContainer);
        tbody.appendChild(tr);
      });
    }
  }

  async function answerSingleProblem(chosenTile) {
    if (nkState.answered || !nkState.problem) return;
    nkState.answered = true;
    nkState.chosenTile = chosenTile;
    if (typeof window.state === "object" && window.state) {
      window.state.nanikiruAnswered = true;
    }

    safeSFX("tileDiscard");
    const prob = nkState.problem;
    const hasRiichi = (prob.opponents || []).some((o) => o.is_riichi);

    try {
      const scoreRes = await fetch("/api/nanikiru/score_choice", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          analysis: prob.analysis,
          chosen_tile34: chosenTile.tile34,
          chosen_aka: Boolean(chosenTile.aka),
          tags: prob.tags || [],
          has_riichi_threat: hasRiichi,
          record_to_profile: true,
        }),
      });
      if (scoreRes.ok) {
        const sData = await scoreRes.json();
        nkState.lastScoring = sData.scoring;
        if (sData.profile) nkState.profileData = sData.profile;
      }
    } catch (err) {
      console.error("score_choice failed:", err);
    }

    if (nkState.lastScoring) {
      setTimeout(() => safeSFX(nkState.lastScoring.is_good ? "correct" : "wrong"), 90);
    }
    renderSingleProblem();

    // 既存ダッシュボード・苦手リストにも連続スコア付きで同期記録
    const best = prob.analysis && prob.analysis.best_choice;
    const sc = nkState.lastScoring;
    try {
      await fetch("/api/drill/record", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: "nanikiru",
          is_optimal: Boolean(sc ? sc.is_optimal : false),
          problem_data: {
            title: prob.title,
            category: prob.category,
            hand_str: prob.hand_str,
            dora_str: (prob.dora_indicators && prob.dora_indicators[0] && prob.dora_indicators[0].code) || "1m",
            turn: prob.turn,
            opponents: prob.opponents || [],
          },
          chosen_code: chosenTile.code,
          best_code: best ? best.tile.code : "",
          ev_loss: sc ? sc.ev_loss : 0,
          score: sc ? sc.continuous_score : null,
          severity: sc ? (sc.is_optimal ? "optimal" : sc.is_good ? "good" : sc.continuous_score < 42 ? "blunder" : "mistake") : "mistake",
          rule_profile: getRuleProfile(),
        }),
      });
      if (typeof window.refreshMistakeBadge === "function") {
        window.refreshMistakeBadge();
      }
    } catch (_) {}
  }

  // ==================== 2. ブラインド連続演習（解答非表示 → 長所・弱点一括分析） ====================
  async function startBlindSession({ count = 5, mode = "blind_eval", targetTags = null, generateFresh = false } = {}) {
    if (nkState.sessionRunning) return;
    switchSubMode("blind");

    const launchEl = document.getElementById("nk-blind-launcher");
    const runnerEl = document.getElementById("nk-blind-runner");
    const reportEl = document.getElementById("nk-blind-report");
    if (launchEl) launchEl.classList.add("hidden");
    if (reportEl) reportEl.classList.add("hidden");
    if (runnerEl) {
      runnerEl.classList.remove("hidden");
      const handBox = document.getElementById("nk-blind-hand");
      if (handBox) {
        handBox.innerHTML = `<div class="nk-loading-box">${generateFresh ? "🎲 苦手カテゴリの実戦局面を新規配牌シミュレーションから生成中..." : "🎯 実戦問題セットを準備中..."}</div>`;
      }
    }

    nkState.sessionRunning = true;
    nkState.session = null;
    nkState.sessionIndex = 0;
    nkState.sessionAnswers = [];
    nkState.sessionResult = null;

    try {
      const res = await fetch("/api/nanikiru/session/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          count,
          mode,
          target_tags: targetTags,
          rule_profile: getRuleProfile(),
          generate_fresh: generateFresh,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      nkState.session = await res.json();
      renderBlindCurrentQuestion();
    } catch (err) {
      console.error("Failed to start blind session:", err);
      nkState.sessionRunning = false;
      if (launchEl) launchEl.classList.remove("hidden");
      if (runnerEl) runnerEl.classList.add("hidden");
    }
  }

  function renderBlindCurrentQuestion() {
    const sess = nkState.session;
    if (!sess) return;
    const idx = nkState.sessionIndex;
    const total = sess.problems.length;
    const prob = sess.problems[idx];
    if (!prob) return;

    const progText = document.getElementById("nk-blind-progress-text");
    const progBar = document.getElementById("nk-blind-progress-bar");
    const modePill = document.getElementById("nk-blind-mode-pill");
    const shText = document.getElementById("nk-blind-shanten");

    if (progText) progText.textContent = `第 ${idx + 1} / ${total} 問（解答非表示）`;
    if (progBar) progBar.style.width = `${Math.round(((idx + 1) / total) * 100)}%`;
    if (modePill) {
      const labels = {
        blind_eval: "🎯 総合ブラインド実力分析",
        weakness_drill: "🔥 弱点集中特訓",
        category_drill: "📐 指定カテゴリ集中特訓",
      };
      modePill.textContent = labels[sess.mode] || "🎯 ブラインド連続演習";
    }
    if (shText && typeof window.formatShantenLabel === "function") {
      shText.textContent = window.formatShantenLabel(prob.current_shanten ?? 1);
    }

    const tableMount = document.getElementById("nk-blind-table-mount");
    // ブラインド中はヒントになるカテゴリタグを伏せて純粋に局面から判断させる
    renderFullTableBoard(tableMount, prob, { compact: false, showTags: false });

    const handEl = document.getElementById("nk-blind-hand");
    if (handEl) {
      handEl.innerHTML = "";
      const drawnId = prob.drawn_tile ? prob.drawn_tile.id : null;
      (prob.hand || []).forEach((tile) => {
        const el = window.createTileElement(tile, {
          clickable: true,
          showAiBar: false,
          onClick: (t) => recordBlindAnswer(t),
        });
        if (drawnId !== null && tile.id === drawnId) {
          el.classList.add("nk-drawn-marker");
        }
        handEl.appendChild(el);
      });
    }
  }

  async function recordBlindAnswer(tile) {
    if (!nkState.session || !nkState.sessionRunning) return;
    const prob = nkState.session.problems[nkState.sessionIndex];
    if (!prob) return;

    safeSFX("tileDiscard");
    nkState.sessionAnswers.push({
      problem_id: prob.problem_id,
      tile_id: tile.id,
      tile_code: tile.code,
    });

    if (nkState.sessionIndex + 1 < nkState.session.problems.length) {
      nkState.sessionIndex += 1;
      renderBlindCurrentQuestion();
      return;
    }

    // 全問解答完了 → 一括連続評価値採点＆長所・弱点分析
    const handEl = document.getElementById("nk-blind-hand");
    if (handEl) {
      handEl.innerHTML = `<div class="nk-loading-box">📊 全問の評価値ロス・形別スコア・長所と弱点を分析中...</div>`;
    }

    try {
      const res = await fetch("/api/nanikiru/session/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: nkState.session.session_id,
          answers: nkState.sessionAnswers,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const result = await res.json();
      nkState.sessionResult = result;
      nkState.profileData = result.overall_profile || nkState.profileData;
      nkState.sessionRunning = false;
      safeSFX("correct");
      renderBlindReport(result);
      if (typeof window.refreshMistakeBadge === "function") {
        window.refreshMistakeBadge();
      }
    } catch (err) {
      console.error("Failed to submit blind session:", err);
      nkState.sessionRunning = false;
    }
  }

  function renderCategoryBarsHtml(categories) {
    return (categories || [])
      .map((cat) => {
        const tested = cat.count > 0 && cat.avg_score !== null;
        const pct = tested ? Math.max(4, Math.min(100, cat.avg_score)) : 0;
        const statusCls = tested ? `st-${cat.status}` : "st-untested";
        const badgeTxt =
          cat.status === "strength"
            ? "💪 長所"
            : cat.status === "weakness"
            ? "⚠️ 弱点"
            : cat.status === "average"
            ? "📘 標準"
            : "未受験";
        return `
          <div class="nk-cat-bar-row ${statusCls}">
            <div class="nk-cat-bar-head">
              <span>${cat.icon} <strong>${escapeHtml(cat.label)}</strong> <small>(${cat.count}問)</small></span>
              <span class="nk-cat-bar-score">${tested ? `${cat.avg_score}点` : "-"} <em class="nk-status-pill ${statusCls}">${badgeTxt}</em></span>
            </div>
            <div class="nk-cat-bar-track">
              <div class="nk-cat-bar-fill ${statusCls}" style="width:${pct}%"></div>
            </div>
            ${tested ? `<div class="nk-cat-bar-sub">有力選択率(82点↑): ${cat.good_rate}% ／ 最善一致率: ${cat.optimal_rate}% ／ 平均EVロス: -${cat.avg_ev_loss}</div>` : ""}
          </div>
        `;
      })
      .join("");
  }

  function renderBlindReport(result) {
    const runnerEl = document.getElementById("nk-blind-runner");
    const reportEl = document.getElementById("nk-blind-report");
    if (runnerEl) runnerEl.classList.add("hidden");
    if (!reportEl) return;
    reportEl.classList.remove("hidden");

    const rep = result.report || {};
    const sum = rep.session_summary || {};

    const strengthsHtml = (rep.strengths || []).length
      ? rep.strengths
          .map(
            (s) =>
              `<li><strong>${s.icon} ${escapeHtml(s.label)}</strong>：平均 <strong>${s.avg_score}点</strong>（有力選択率 ${s.good_rate}%）</li>`
          )
          .join("")
      : `<li>今回は特に突出した長所カテゴリがありませんでした（問題数を増やすと精度が上がります）。</li>`;

    const weaknessesHtml = (rep.weaknesses || []).length
      ? rep.weaknesses
          .map(
            (w) =>
              `<li><strong>${w.icon} ${escapeHtml(w.label)}</strong>：平均 <strong>${w.avg_score}点</strong>（平均EVロス -${w.avg_ev_loss}）</li>`
          )
          .join("")
      : `<li>全カテゴリで82点以上の高評価を達成！大きな弱点は見つかりませんでした。</li>`;

    const tendenciesHtml = (rep.tendency_insights || []).length
      ? rep.tendency_insights
          .map(
            (t) => `
            <div class="nk-tendency-card">
              <div class="nk-tendency-title">🔍 ${escapeHtml(t.label)} <span class="nk-tendency-cnt">${t.count}回検出</span></div>
              <div class="nk-tendency-advice">${escapeHtml(t.advice)}</div>
            </div>`
          )
          .join("")
      : `<div class="nk-tendency-card">✨ 大きな判断の偏りは見られませんでした。各局面の連続評価が安定しています！</div>`;

    const recTags = rep.recommended_training_tags || ["shape_4", "shape_7"];

    reportEl.innerHTML = `
      <div class="panel-card nk-report-hero">
        <div class="nk-report-hero-top">
          <div class="nk-report-rank rank-${(sum.rank || "B").toLowerCase()}">${escapeHtml(sum.rank || "B")}</div>
          <div>
            <h3 style="margin:0;">📊 ブラインド実戦何切る 分析レポート（連続評価値採点）</h3>
            <div class="nk-report-kpis">
              <span>総合評価スコア: <strong>${sum.avg_score ?? 0}点</strong> / 100</span>
              <span>有力選択率(82点↑): <strong>${sum.good_rate ?? 0}%</strong> (${sum.good_count}/${sum.total})</span>
              <span>最善一致率: <strong>${sum.optimal_rate ?? 0}%</strong></span>
              <span>平均EVロス: <strong>-${sum.avg_ev_loss ?? 0}</strong></span>
            </div>
            <p class="subtitle" style="margin-top:4px;">※ 最善手以外でも評価値が僅差の有力打牌は 82〜97点 として高く評価しています（0/100採点ではありません）。</p>
          </div>
        </div>

        <div class="nk-sw-grid">
          <div class="nk-sw-box strength">
            <h4>💪 あなたの長所（得意な状況）</h4>
            <ul>${strengthsHtml}</ul>
          </div>
          <div class="nk-sw-box weakness">
            <h4>⚠️ 改善すると伸びる弱点</h4>
            <ul>${weaknessesHtml}</ul>
          </div>
        </div>

        <div class="nk-tendency-section">
          <h4>🧭 ミスが起きやすい傾向と処方箋</h4>
          <div class="nk-tendency-list">${tendenciesHtml}</div>
        </div>

        <div class="nk-report-actions">
          <button type="button" class="btn btn-primary" id="btn-nk-train-weak-now">🔥 弱点カテゴリを集中特訓（5問・新規生成あり）</button>
          <button type="button" class="btn btn-secondary" id="btn-nk-retry-blind">🎯 もう一度ブラインドテスト</button>
          <button type="button" class="btn btn-outline" id="btn-nk-open-profile">📈 蓄積マイ分析カルテを見る</button>
        </div>
      </div>

      <div class="panel-card">
        <h3>📐 カテゴリ別 連続評価スコア内訳</h3>
        <div class="nk-cat-bars-list">${renderCategoryBarsHtml(rep.categories)}</div>
      </div>

      <div class="panel-card">
        <h3>🔎 全問振り返り（自分の打牌 vs AI最善手）</h3>
        <div id="nk-blind-review-list" class="nk-review-list"></div>
      </div>
    `;

    // 全問振り返りカード描画
    const revList = reportEl.querySelector("#nk-blind-review-list");
    (result.items || []).forEach((item) => {
      const prob = item.problem;
      const sc = item.scoring;
      const card = document.createElement("div");
      card.className = `nk-review-card grade-${sc.grade.toLowerCase()}`;
      const tagsHtml = (prob.tags || [])
        .map((tg) => {
          const m = nkState.categoriesMeta && nkState.categoriesMeta[tg];
          return `<span class="nk-tag-chip">${m ? `${m.icon} ${m.short}` : escapeHtml(tg)}</span>`;
        })
        .join("");

      card.innerHTML = `
        <div class="nk-review-head">
          <div class="nk-review-title-row">
            <span class="nk-grade-pill grade-${sc.grade.toLowerCase()}">Q${item.index}: ${sc.grade} (${sc.continuous_score}点)</span>
            <strong>${escapeHtml(prob.round_label)} ${prob.turn}巡目</strong>
            <span class="nk-review-choice">あなた: <strong>打${escapeHtml(sc.chosen_name)}</strong> (#${sc.chosen_rank}・${sc.chosen_prob}%) ／ 最善: <strong>打${escapeHtml(sc.best_name)}</strong> (${sc.best_prob}%) ／ EVロス -${sc.ev_loss}</span>
          </div>
          <div class="nk-tags-row">${tagsHtml}</div>
        </div>
        <div class="nk-review-hand"></div>
        <div class="nk-review-comment">${formatMd((prob.analysis && prob.analysis.commentary) || sc.feedback_short)}</div>
        <details class="nk-review-details">
          <summary>📋 この局の4家河・点数・全候補比較を開く</summary>
          <div class="nk-review-table-slot" style="margin-top:8px;"></div>
        </details>
      `;

      const handWrap = card.querySelector(".nk-review-hand");
      if (handWrap && typeof window.createTileElement === "function") {
        (prob.hand || []).forEach((t) => {
          const isBest = t.code === sc.best_code;
          const isChosen = t.id === item.chosen_tile_id;
          handWrap.appendChild(
            window.createTileElement(t, {
              small: true,
              highlightBest: isBest,
              highlightChosen: isChosen && !isBest,
            })
          );
        });
      }

      const detailsEl = card.querySelector(".nk-review-details");
      const tableSlot = card.querySelector(".nk-review-table-slot");
      let renderedDetail = false;
      detailsEl.addEventListener("toggle", () => {
        if (detailsEl.open && !renderedDetail) {
          renderedDetail = true;
          renderFullTableBoard(tableSlot, prob, { compact: true, showTags: false });
        }
      });

      revList.appendChild(card);
    });

    const btnWeak = reportEl.querySelector("#btn-nk-train-weak-now");
    if (btnWeak) {
      btnWeak.addEventListener("click", () => {
        safeSFX("uiClick");
        startBlindSession({
          count: 5,
          mode: "weakness_drill",
          targetTags: recTags,
          generateFresh: true,
        });
      });
    }
    const btnRetry = reportEl.querySelector("#btn-nk-retry-blind");
    if (btnRetry) {
      btnRetry.addEventListener("click", () => {
        safeSFX("uiClick");
        const launchEl = document.getElementById("nk-blind-launcher");
        if (launchEl) launchEl.classList.remove("hidden");
        reportEl.classList.add("hidden");
      });
    }
    const btnProf = reportEl.querySelector("#btn-nk-open-profile");
    if (btnProf) {
      btnProf.addEventListener("click", () => {
        safeSFX("uiClick");
        switchSubMode("weakness");
      });
    }
  }

  // ==================== 3. 苦手集中特訓＆蓄積マイ分析カルテ ====================
  async function refreshProfilePanel() {
    try {
      const res = await fetch("/api/nanikiru/profile");
      if (!res.ok) return;
      const data = await res.json();
      nkState.categoriesMeta = data.categories_meta || nkState.categoriesMeta;
      nkState.profileData = data.profile;
      renderProfilePanel();
    } catch (err) {
      console.error("Failed to fetch nanikiru profile:", err);
    }
  }

  function renderProfilePanel() {
    const mount = document.getElementById("nk-weakness-mount");
    const prof = nkState.profileData;
    if (!mount || !prof) return;

    const bankTotal = (prof.bank_info && prof.bank_info.total_problems) || 0;
    const bankCounts = (prof.bank_info && prof.bank_info.tag_counts) || {};
    const recTags = prof.recommended_training_tags || ["shape_4", "shape_7"];

    const strengthsHtml = (prof.strengths || []).length
      ? prof.strengths
          .map((s) => `<li><strong>${s.icon} ${escapeHtml(s.label)}</strong>：平均 <strong>${s.avg_score}点</strong> (${s.count}問)</li>`)
          .join("")
      : `<li>まだデータが少ないです。ブラインド連続テストを5問解くと長所が可視化されます！</li>`;

    const weaknessesHtml = (prof.weaknesses || []).length
      ? prof.weaknesses
          .map((w) => `<li><strong>${w.icon} ${escapeHtml(w.label)}</strong>：平均 <strong>${w.avg_score}点</strong>（平均EVロス -${w.avg_ev_loss} / ${w.count}問）</li>`)
          .join("")
      : `<li>まだ弱点データが蓄積されていません。まずブラインド連続テストで弱点を特定しましょう！</li>`;

    const tendHtml = (prof.tendency_insights || []).length
      ? prof.tendency_insights
          .map(
            (t) => `
          <div class="nk-tendency-card">
            <div class="nk-tendency-title">🔍 ${escapeHtml(t.label)} <span class="nk-tendency-cnt">累計 ${t.count}回</span></div>
            <div class="nk-tendency-advice">${escapeHtml(t.advice)}</div>
          </div>`
          )
          .join("")
      : `<div class="nk-tendency-card">解答データが貯まると「受け入れ重視で打点を落としがち」「7枚形で見落としが多い」などの癖がここに自動表示されます。</div>`;

    const catCardsHtml = (prof.categories || [])
      .map((c) => {
        const bCnt = bankCounts[c.id] || 0;
        const scoreLabel = c.avg_score !== null ? `${c.avg_score}点` : "未計測";
        const isWeak = c.status === "weakness";
        const isStr = c.status === "strength";
        return `
          <div class="nk-focus-cat-card ${isWeak ? "is-weak" : isStr ? "is-strong" : ""}">
            <div class="nk-focus-cat-head">
              <span>${c.icon} <strong>${escapeHtml(c.label)}</strong></span>
              <span class="nk-focus-score">${scoreLabel}</span>
            </div>
            <p class="nk-focus-cat-desc">${escapeHtml(c.description)}</p>
            <div class="nk-focus-cat-meta">収録問題: ${bCnt}問＋新規生成可 ／ 解答済: ${c.count}問</div>
            <div class="nk-focus-cat-btns">
              <button type="button" class="btn btn-primary btn-xs nk-btn-cat-drill" data-tag="${c.id}" data-fresh="0">🎯 5問連続特訓</button>
              <button type="button" class="btn btn-secondary btn-xs nk-btn-cat-drill" data-tag="${c.id}" data-fresh="1">⚡ 新規生成して特訓</button>
              <button type="button" class="btn btn-outline btn-xs nk-btn-cat-single" data-tag="${c.id}">📖 1問ずつ</button>
            </div>
          </div>
        `;
      })
      .join("");

    mount.innerHTML = `
      <div class="panel-card">
        <div class="nk-weak-hero-head">
          <div>
            <h3>🔥 実戦何切る 弱点・長所カルテ ＆ 苦手集中特訓</h3>
            <p class="subtitle">実戦進行バンク <strong>${bankTotal}問</strong>（MIAI事前解析済）＋ ランダム配牌リアルタイム新規生成に対応。連続評価値スコアから苦手を自動で抽出します。</p>
          </div>
          <div style="display:flex; gap:8px; flex-wrap:wrap;">
            <button type="button" class="btn btn-primary" id="btn-nk-auto-weak-drill">🔥 自動抽出の弱点を5問集中特訓</button>
            <button type="button" class="btn btn-secondary" id="btn-nk-auto-weak-fresh">⚡ 弱点形を新規配牌から生成して特訓</button>
          </div>
        </div>

        <div class="nk-sw-grid">
          <div class="nk-sw-box strength">
            <h4>💪 累計の長所（平均80点以上）</h4>
            <ul>${strengthsHtml}</ul>
          </div>
          <div class="nk-sw-box weakness">
            <h4>⚠️ 累計の弱点（優先特訓対象）</h4>
            <ul>${weaknessesHtml}</ul>
          </div>
        </div>

        <div class="nk-tendency-section">
          <h4>🧭 検出された判断傾向・ミスしやすいパターン</h4>
          <div class="nk-tendency-list">${tendHtml}</div>
        </div>
      </div>

      <div class="panel-card">
        <h3>📐 8カテゴリ別 連続評価スコア</h3>
        <div class="nk-cat-bars-list">${renderCategoryBarsHtml(prof.categories)}</div>
      </div>

      <div class="panel-card">
        <h3>🎯 苦手形・シチュエーション別 集中特訓メニュー</h3>
        <div class="nk-focus-cat-grid">${catCardsHtml}</div>
      </div>
    `;

    const btnAuto = mount.querySelector("#btn-nk-auto-weak-drill");
    if (btnAuto) {
      btnAuto.addEventListener("click", () => {
        safeSFX("uiClick");
        startBlindSession({ count: 5, mode: "weakness_drill", targetTags: recTags, generateFresh: false });
      });
    }
    const btnAutoFresh = mount.querySelector("#btn-nk-auto-weak-fresh");
    if (btnAutoFresh) {
      btnAutoFresh.addEventListener("click", () => {
        safeSFX("uiClick");
        startBlindSession({ count: 5, mode: "weakness_drill", targetTags: recTags, generateFresh: true });
      });
    }
    mount.querySelectorAll(".nk-btn-cat-drill").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        const tg = btn.dataset.tag;
        const fresh = btn.dataset.fresh === "1";
        startBlindSession({ count: 5, mode: "category_drill", targetTags: [tg], generateFresh: fresh });
      });
    });
    mount.querySelectorAll(".nk-btn-cat-single").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        const tg = btn.dataset.tag;
        switchSubMode("single");
        loadSingleProblem({ source: "bank", tag: tg });
      });
    });
  }

  async function initCuratedList() {
    const sel = document.getElementById("select-nk-curated");
    if (!sel || sel.dataset.loaded === "1") return;
    sel.dataset.loaded = "1";
    try {
      const res = await fetch("/api/nanikiru/list");
      const list = await res.json();
      list.forEach((item) => {
        const opt = document.createElement("option");
        opt.value = item.index;
        opt.textContent = `#${item.index + 1} [${item.category}] ${item.title}`;
        sel.appendChild(opt);
      });
      sel.addEventListener("change", () => {
        if (sel.value !== "") {
          loadSingleProblem({ source: "curated", index: parseInt(sel.value, 10), tag: "" });
        }
      });
    } catch (_) {}
  }

  function bindEvents() {
    document.querySelectorAll(".nk-submode-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        switchSubMode(btn.dataset.nkMode || "single");
      });
    });

    const btnBank = document.getElementById("btn-nk-mixed");
    if (btnBank) {
      btnBank.addEventListener("click", () => {
        safeSFX("uiClick");
        loadSingleProblem({ source: "bank", index: null });
      });
    }

    const btnLive = document.getElementById("btn-nk-live-sim");
    if (btnLive) {
      btnLive.addEventListener("click", () => {
        safeSFX("uiClick");
        loadSingleProblem({ source: "live", index: null });
      });
    }

    const btnCurated = document.getElementById("btn-nk-curated");
    if (btnCurated) {
      btnCurated.addEventListener("click", () => {
        safeSFX("uiClick");
        loadSingleProblem({ source: "curated", index: null, tag: "" });
      });
    }

    const btnNextSingle = document.getElementById("btn-nk-next-single");
    if (btnNextSingle) {
      btnNextSingle.addEventListener("click", () => {
        safeSFX("uiClick");
        loadSingleProblem({ source: nkState.activeSource === "curated" ? "bank" : nkState.activeSource, index: null });
      });
    }

    const diffSel = document.getElementById("select-nk-difficulty");
    if (diffSel) {
      diffSel.addEventListener("change", () => {
        loadSingleProblem({ difficulty: diffSel.value || "" });
      });
    }

    document.querySelectorAll(".nk-cat-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        const tg = btn.dataset.tag || "";
        loadSingleProblem({ source: "bank", tag: tg, index: null });
      });
    });

    // ブラインドテスト開始ボタン群
    document.querySelectorAll(".nk-start-blind-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        const cnt = parseInt(btn.dataset.count || "5", 10);
        const mode = btn.dataset.mode || "blind_eval";
        const fresh = btn.dataset.fresh === "1";
        startBlindSession({ count: cnt, mode, generateFresh: fresh });
      });
    });

    const btnBlindAbort = document.getElementById("btn-nk-blind-abort");
    if (btnBlindAbort) {
      btnBlindAbort.addEventListener("click", () => {
        safeSFX("uiClick");
        nkState.sessionRunning = false;
        const launchEl = document.getElementById("nk-blind-launcher");
        const runnerEl = document.getElementById("nk-blind-runner");
        if (launchEl) launchEl.classList.remove("hidden");
        if (runnerEl) runnerEl.classList.add("hidden");
      });
    }
  }

  window.initNanikiruTab = async function () {
    if (!nkState.initialized) {
      nkState.initialized = true;
      bindEvents();
      initCuratedList();
      await refreshProfilePanel();
    }
    if (nkState.subMode === "single" && !nkState.problem) {
      loadSingleProblem({ source: "bank", tag: "" });
    } else if (nkState.subMode === "weakness") {
      refreshProfilePanel();
    }
  };

  // app.js 側の既存呼び出し（ルール切替や初期読み込み）との互換ブリッジ
  window.loadNewNanikiru = function (source = "bank", index = null, topic = null) {
    switchSubMode("single");
    return loadSingleProblem({
      source: source === "mixed" ? "bank" : source,
      index,
      tag: topic || "",
    });
  };
  window.onNanikiruRuleProfileChanged = async function (newRuleProfile) {
    if (!nkState.problem || nkState.subMode !== "single") return;
    const p = nkState.problem;
    try {
      const doraCode = (p.dora_indicators && p.dora_indicators[0] && p.dora_indicators[0].code) || "1m";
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
          rule_profile: newRuleProfile || getRuleProfile(),
        }),
      });
      if (res.ok) {
        const reEval = await res.json();
        nkState.problem.analysis = reEval.analysis;
        renderSingleProblem();
      }
    } catch (_) {}
  };
  window.initCuratedSelector = initCuratedList;
})();
