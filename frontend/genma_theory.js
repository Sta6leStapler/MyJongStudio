// ==================== 現代麻雀技術論 比較クイズ＆優先度早見表 UI ====================
(function () {
  const STATS_STORAGE_KEY = "janshin_genma_quiz_stats_v1";

  function loadSavedStats() {
    try {
      const raw = localStorage.getItem(STATS_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed.total === "number") {
          if (!parsed.byCat) parsed.byCat = {};
          if (!parsed.byCat.isolated) parsed.byCat.isolated = { total: 0, correct: 0 };
          if (!parsed.byCat.isolated_detailed) parsed.byCat.isolated_detailed = { total: 0, correct: 0 };
          if (!parsed.byCat.betaori) parsed.byCat.betaori = { total: 0, correct: 0 };
          if (!parsed.byCat.push_fold) parsed.byCat.push_fold = { total: 0, correct: 0 };
          return parsed;
        }
      }
    } catch (_) {}
    return {
      total: 0,
      correct: 0,
      streak: 0,
      bestStreak: 0,
      byCat: {
        isolated: { total: 0, correct: 0 },
        isolated_detailed: { total: 0, correct: 0 },
        betaori: { total: 0, correct: 0 },
        push_fold: { total: 0, correct: 0 },
      },
    };
  }

  function saveStats(st) {
    try {
      localStorage.setItem(STATS_STORAGE_KEY, JSON.stringify(st));
    } catch (_) {}
  }

  const gmState = {
    initialized: false,
    view: "quiz", // "quiz" | "tables"
    category: "mixed",
    subgroup: "all", // "all" | "19" | "28" | "37" | "cross" (isolated_detailed 用)
    difficulty: "normal", // "normal" | "close" | "adjacent" (isolated_detailed 用)
    choices: 2,
    autoNext: false,
    autoNextTimer: null,
    quiz: null,
    answered: false,
    submitting: false,
    lastResult: null,
    tablesData: null,
    activeTableTab: "isolated", // "isolated" | "isolated_detailed" | "betaori" | "push_fold"
    activeDetailedGroup: "19", // "19" | "28" | "37" | "cross"
    activeMatrixKey: "child_vs_child",
    highlightRefIds: new Set(),
    stats: loadSavedStats(),
  };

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
      return window.formatMarkdownBold(text).replace(/\n/g, "<br>");
    }
    return escapeHtml(text)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\n/g, "<br>");
  }

  function makeTileFromCode(code) {
    if (!code || code.length !== 2) return null;
    const nChar = code[0];
    const suit = code[1].toLowerCase();
    const aka = nChar === "0";
    const num = aka ? 5 : parseInt(nChar, 10);
    const manNames = ["一", "二", "三", "四", "五", "六", "七", "八", "九"];
    const zNames = ["東", "南", "西", "北", "白", "發", "中"];
    let t34 = 0;
    let name = "";
    if (suit === "m") {
      t34 = num - 1;
      name = (aka ? "赤" : "") + manNames[num - 1] + "萬";
    } else if (suit === "p") {
      t34 = 9 + num - 1;
      name = (aka ? "赤" : "") + num + "筒";
    } else if (suit === "s") {
      t34 = 18 + num - 1;
      name = (aka ? "赤" : "") + num + "索";
    } else {
      t34 = 27 + num - 1;
      name = zNames[num - 1] || code;
    }
    return {
      id: t34 * 4 + (aka ? 0 : 1),
      tile34: t34,
      code,
      code34: `${num}${suit}`,
      name,
      suit,
      num,
      aka,
    };
  }

  function clearAutoNext() {
    if (gmState.autoNextTimer) {
      clearTimeout(gmState.autoNextTimer);
      gmState.autoNextTimer = null;
    }
  }

  function renderStatsBar() {
    const el = document.getElementById("gm-stats-bar");
    if (!el) return;
    const s = gmState.stats;
    const acc = s.total > 0 ? Math.round((s.correct / s.total) * 100) : 0;
    const fmtCat = (k, label) => {
      const c = (s.byCat && s.byCat[k]) || { total: 0, correct: 0 };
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
        ${fmtCat("isolated", "🀄孤立牌(基本)")}
        ${fmtCat("isolated_detailed", "🧩周辺牌孤立")}
        ${fmtCat("betaori", "🛡️ベタオリ")}
        ${fmtCat("push_fold", "⚖️押し引き")}
      </div>
    `;
  }

  function switchView(view) {
    clearAutoNext();
    gmState.view = view;
    document.querySelectorAll(".gm-view-btn").forEach((btn) => {
      const act = btn.dataset.gmView === view;
      btn.classList.toggle("active", act);
      btn.classList.toggle("btn-primary", act);
      btn.classList.toggle("btn-outline", !act);
    });
    const qPanel = document.getElementById("gm-panel-quiz");
    const tPanel = document.getElementById("gm-panel-tables");
    if (qPanel) qPanel.classList.toggle("hidden", view !== "quiz");
    if (tPanel) tPanel.classList.toggle("hidden", view !== "tables");

    if (view === "tables") {
      ensureTablesLoaded().then(() => renderActiveTable());
    } else if (view === "quiz" && !gmState.quiz) {
      loadNextQuiz();
    }
  }

  function syncQuizFiltersUI() {
    document.querySelectorAll(".gm-cat-btn").forEach((btn) => {
      const act = btn.dataset.cat === gmState.category;
      btn.classList.toggle("active", act);
      btn.classList.toggle("btn-primary", act);
      btn.classList.toggle("btn-outline", !act);
    });
    document.querySelectorAll(".gm-choice-cnt-btn").forEach((btn) => {
      const act = parseInt(btn.dataset.choices || "2", 10) === gmState.choices;
      btn.classList.toggle("active", act);
      btn.classList.toggle("btn-secondary", act);
      btn.classList.toggle("btn-outline", !act);
    });
    const sgBar = document.getElementById("gm-subgroup-bar");
    if (sgBar) {
      sgBar.classList.toggle("hidden", gmState.category !== "isolated_detailed");
    }
    document.querySelectorAll(".gm-subgroup-btn").forEach((btn) => {
      const act = (btn.dataset.subgroup || "all") === gmState.subgroup;
      btn.classList.toggle("active", act);
      btn.classList.toggle("btn-secondary", act);
      btn.classList.toggle("btn-outline", !act);
    });
    document.querySelectorAll(".gm-diff-btn").forEach((btn) => {
      const act = (btn.dataset.diff || "normal") === gmState.difficulty;
      btn.classList.toggle("active", act);
      btn.classList.toggle("btn-secondary", act);
      btn.classList.toggle("btn-outline", !act);
    });
  }

  // ==================== 1. エンドレス比較クイズ ====================
  async function loadNextQuiz() {
    clearAutoNext();
    gmState.answered = false;
    gmState.submitting = false;
    gmState.lastResult = null;

    const fbBox = document.getElementById("gm-quiz-feedback");
    if (fbBox) fbBox.classList.add("hidden");

    const optWrap = document.getElementById("gm-quiz-options");
    if (optWrap) optWrap.innerHTML = `<div class="nk-loading-box">問題を生成中...</div>`;

    try {
      const extraParams =
        gmState.category === "isolated_detailed"
          ? `&subgroup=${encodeURIComponent(gmState.subgroup)}&difficulty=${encodeURIComponent(gmState.difficulty)}`
          : "";
      const res = await fetch(
        `/api/genma/quiz/new?category=${encodeURIComponent(gmState.category)}&choices=${gmState.choices}${extraParams}`
      );
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      gmState.quiz = await res.json();
      renderQuizQuestion();
    } catch (err) {
      console.error("Failed to load genma quiz:", err);
      if (optWrap) optWrap.innerHTML = `<div class="nk-loading-box">出題エラーが発生しました。もう一度お試しください。</div>`;
    }
  }

  function renderQuizQuestion(result = null) {
    const q = gmState.quiz;
    if (!q) return;

    const catEl = document.getElementById("gm-quiz-cat-badge");
    const promptEl = document.getElementById("gm-quiz-prompt");
    const badgesEl = document.getElementById("gm-quiz-badges");
    const optWrap = document.getElementById("gm-quiz-options");

    if (catEl) catEl.textContent = q.category_label;
    if (promptEl) promptEl.textContent = q.prompt;
    if (badgesEl) {
      badgesEl.innerHTML = (q.situation_badges || [])
        .map((b) => `<span class="gm-sit-badge">${escapeHtml(b)}</span>`)
        .join("");
    }

    if (!optWrap) return;
    optWrap.innerHTML = "";
    optWrap.className = `gm-options-grid cols-${Math.min(3, (q.options || []).length)}`;

    const detailMap = {};
    if (result && result.options_detail) {
      result.options_detail.forEach((d) => {
        detailMap[d.choice_id] = d;
      });
    }

    (q.options || []).forEach((opt, idx) => {
      const det = detailMap[opt.choice_id] || null;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "gm-option-card";
      btn.dataset.choiceId = opt.choice_id;

      if (gmState.answered && det) {
        btn.disabled = true;
        if (det.is_correct) btn.classList.add("is-correct");
        else if (det.is_selected) btn.classList.add("is-wrong");
      }

      const keyHint = `<span class="gm-key-hint">${idx + 1}</span>`;
      const tileSlot = document.createElement("div");
      tileSlot.className = "gm-option-tile-slot";
      if (Array.isArray(opt.tiles) && opt.tiles.length > 0 && typeof window.createTileElement === "function") {
        const groupDiv = document.createElement("div");
        const isCompact = opt.tiles.length >= 5;
        groupDiv.className = `gm-option-tiles-group${isCompact ? " compact-tiles" : ""}`;
        const targetIdx = typeof opt.target_index === "number" ? opt.target_index : 0;
        opt.tiles.forEach((tObj, tIdx) => {
          const isTarget = tIdx === targetIdx;
          const wrap = document.createElement("div");
          wrap.className = isTarget ? "gm-target-tile-wrap" : "gm-ctx-tile-wrap";
          if (isTarget) {
            const pill = document.createElement("span");
            pill.className = "gm-target-pill";
            pill.textContent = "対象";
            wrap.appendChild(pill);
          }
          wrap.appendChild(window.createTileElement(tObj, { clickable: false, small: isCompact }));
          groupDiv.appendChild(wrap);
        });
        tileSlot.appendChild(groupDiv);
      } else if (opt.tile && typeof window.createTileElement === "function") {
        tileSlot.appendChild(window.createTileElement(opt.tile, { clickable: false }));
      } else {
        const iconSpan = document.createElement("span");
        iconSpan.className = "gm-option-emoji";
        iconSpan.textContent = opt.choice_id === "fold" ? "🛡️" : "🔥";
        tileSlot.appendChild(iconSpan);
      }

      let rankMetaHtml = "";
      if (gmState.answered && det) {
        const dangerStr = det.danger_range ? `（放銃率目安 ${escapeHtml(det.danger_range)}）` : "";
        let ordStr = det.rank;
        let subDesc = `${det.name}${dangerStr}`;
        if (q.category === "isolated") {
          ordStr = `優先度 #${det.order} / 12`;
        } else if (q.category === "isolated_detailed") {
          if (det.source_group_label) {
            ordStr = `横断 ${det.order}位（${det.rank}）`;
          } else {
            const totalN = det.table_size || 21;
            ordStr = `序列 #${det.order} / ${totalN} [${det.rank}]`;
          }
          const canonStr = det.canonical_shape ? `基本形「${det.canonical_shape}」` : det.name;
          subDesc = `${canonStr}`;
        } else if (q.category === "betaori") {
          ordStr = `安全度 #${det.order} / 17 [${det.rank}]`;
        }
        rankMetaHtml = `
          <div class="gm-option-reveal ${det.is_correct ? "ok" : ""}">
            <strong>${det.is_correct ? "⭕ 正解（最優先切り）" : det.is_selected ? "❌ 選択" : "比較"}：${escapeHtml(ordStr)}</strong>
            <span>${escapeHtml(subDesc)}</span>
          </div>
        `;
      }

      btn.innerHTML = `
        <div class="gm-option-top">${keyHint}<span class="gm-option-title">${escapeHtml(opt.label)}</span></div>
        <div class="gm-option-body"></div>
        <div class="gm-option-ctx">${escapeHtml(opt.context)}</div>
        ${rankMetaHtml}
      `;
      btn.querySelector(".gm-option-body").appendChild(tileSlot);

      if (!gmState.answered) {
        btn.addEventListener("click", () => submitQuizChoice(opt.choice_id));
      }
      optWrap.appendChild(btn);
    });
  }

  async function submitQuizChoice(choiceId) {
    if (!gmState.quiz || gmState.answered || gmState.submitting) return;
    gmState.submitting = true;
    safeSFX("tileTap");

    try {
      const res = await fetch("/api/genma/quiz/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          quiz_id: gmState.quiz.quiz_id,
          selected_choice_id: choiceId,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const result = await res.json();
      gmState.answered = true;
      gmState.lastResult = result;

      // 成績更新＆永続保存
      const st = gmState.stats;
      st.total += 1;
      if (!st.byCat) st.byCat = {};
      if (!st.byCat[result.category]) st.byCat[result.category] = { total: 0, correct: 0 };
      st.byCat[result.category].total += 1;
      if (result.is_correct) {
        st.correct += 1;
        st.byCat[result.category].correct += 1;
        st.streak += 1;
        if (st.streak > st.bestStreak) st.bestStreak = st.streak;
        safeSFX("correct");
      } else {
        st.streak = 0;
        safeSFX("wrong");
      }
      saveStats(st);
      renderStatsBar();

      renderQuizQuestion(result);
      renderQuizFeedback(result);

      if (gmState.autoNext && result.is_correct) {
        gmState.autoNextTimer = setTimeout(() => {
          loadNextQuiz();
        }, 1150);
      }
    } catch (err) {
      console.error("Failed to submit genma quiz:", err);
    } finally {
      gmState.submitting = false;
    }
  }

  function renderQuizFeedback(result) {
    const fbBox = document.getElementById("gm-quiz-feedback");
    if (!fbBox) return;
    fbBox.classList.remove("hidden");
    fbBox.innerHTML = `
      <div class="verdict-banner ${result.is_correct ? "optimal" : "mistake"}">
        ${
          result.is_correct
            ? `⭕ 正解！【${escapeHtml(result.correct_label)}】`
            : `❌ 不正解… 正解は【${escapeHtml(result.correct_label)}】`
        }
      </div>
      <div class="ai-commentary-box" style="margin-top:8px;">${formatMd(result.explanation)}</div>
      <div class="gm-fb-actions">
        <button type="button" class="btn btn-primary btn-lg" id="btn-gm-next-inline">➡️ 次の問題へ（Enter）</button>
        <button type="button" class="btn btn-outline" id="btn-gm-jump-table">📊 この基準の早見表で確認</button>
      </div>
    `;

    const btnNext = fbBox.querySelector("#btn-gm-next-inline");
    if (btnNext) btnNext.addEventListener("click", () => loadNextQuiz());

    const btnJump = fbBox.querySelector("#btn-gm-jump-table");
    if (btnJump) {
      btnJump.addEventListener("click", () => {
        safeSFX("uiClick");
        gmState.activeTableTab = result.ref_tab || "isolated";
        if (result.ref_matrix) gmState.activeMatrixKey = result.ref_matrix;
        if (result.ref_subgroup) gmState.activeDetailedGroup = result.ref_subgroup;
        gmState.highlightRefIds = new Set(result.highlight_ref_ids || []);
        switchView("tables");
      });
    }
  }

  // ==================== 2. 現代麻雀技術論・優先度早見表 ====================
  async function ensureTablesLoaded() {
    if (gmState.tablesData) return gmState.tablesData;
    const res = await fetch("/api/genma/tables");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    gmState.tablesData = await res.json();
    return gmState.tablesData;
  }

  function syncTableTabsUI() {
    document.querySelectorAll(".gm-table-tab-btn").forEach((btn) => {
      const act = btn.dataset.refTab === gmState.activeTableTab;
      btn.classList.toggle("active", act);
      btn.classList.toggle("btn-primary", act);
      btn.classList.toggle("btn-outline", !act);
    });
  }

  function renderActiveTable() {
    syncTableTabsUI();
    const mount = document.getElementById("gm-table-mount");
    const data = gmState.tablesData;
    if (!mount || !data) return;

    if (gmState.activeTableTab === "isolated") {
      renderIsolatedTable(mount, data.isolated_table || []);
    } else if (gmState.activeTableTab === "isolated_detailed") {
      renderIsolatedDetailedTable(
        mount,
        data.isolated_detailed_tables || {},
        data.isolated_cross_reference || null
      );
    } else if (gmState.activeTableTab === "betaori") {
      renderBetaoriTable(mount, data.betaori_table || []);
    } else {
      renderPushFoldMatrix(mount, data.push_fold_matrices || {});
    }

    // クイズからジャンプしてきた場合は該当行へスムーズスクロール
    const hi = mount.querySelector(".gm-ref-highlight");
    if (hi) {
      setTimeout(() => hi.scrollIntoView({ behavior: "smooth", block: "center" }), 60);
    }
  }

  function renderIsolatedDetailedTable(mount, tablesMap, crossRef = null) {
    const keys = ["19", "28", "37"];
    const switcherButtons = keys
      .map((k) => {
        const t = tablesMap[k];
        if (!t) return "";
        const act = k === gmState.activeDetailedGroup;
        return `<button type="button" class="btn ${act ? "btn-primary" : "btn-outline"} btn-sm gm-det-group-btn" data-dkey="${k}">${escapeHtml(t.section)}（${(t.rows || []).length}段階）</button>`;
      })
      .join("");
    const crossAct = gmState.activeDetailedGroup === "cross";
    const switcherHtml =
      switcherButtons +
      (crossRef
        ? `<button type="button" class="btn ${crossAct ? "btn-primary" : "btn-outline"} btn-sm gm-det-group-btn" data-dkey="cross">🌐 グループ横断マップ（基準＆逆転）</button>`
        : "");

    if (crossAct && crossRef) {
      const bridgesHtml = (crossRef.bridges || [])
        .map(
          (b) => `
          <div class="gm-bridge-card">
            <div class="gm-bridge-rule">${escapeHtml(b.rule)}</div>
            <div class="gm-bridge-note">${escapeHtml(b.note)}</div>
          </div>`
        )
        .join("");

      mount.innerHTML = `
        <div class="gm-table-intro">
          <strong>🌐 ${escapeHtml(crossRef.title)}</strong>
          <div class="gm-matrix-switcher">${switcherHtml}</div>
          <p class="subtitle" style="margin-top:6px;">${escapeHtml(crossRef.summary)}</p>
        </div>
        <div class="gm-bridge-list">${bridgesHtml}</div>
        <div id="gm-cross-bands-mount" class="gm-cross-bands"></div>
      `;

      const bandsMount = mount.querySelector("#gm-cross-bands-mount");
      const grpBadgeLabel = { "19": "1・9", "28": "2・8", "37": "3〜7" };
      (crossRef.bands || []).forEach((band) => {
        const sec = document.createElement("div");
        sec.className = "gm-cross-band";
        sec.innerHTML = `
          <div class="gm-cross-band-head">
            <span class="gm-tier-badge ${band.tier_class}">${escapeHtml(band.title)}</span>
          </div>
          <div class="gm-cross-chip-grid"></div>
        `;
        const grid = sec.querySelector(".gm-cross-chip-grid");
        (band.items || []).forEach((item) => {
          const chip = document.createElement("div");
          chip.className = `gm-cross-chip${gmState.highlightRefIds.has(item.id) ? " gm-ref-highlight" : ""}`;
          chip.title = item.reason || "";
          chip.innerHTML = `
            <div class="gm-cross-chip-top">
              <span class="gm-grp-tag grp-${item.group}">${grpBadgeLabel[item.group] || item.group} #${item.order}</span>
              <strong>${escapeHtml(item.shape_label)}</strong>
            </div>
            <div class="mini-tiles-row gm-mini-shape-row"></div>
          `;
          const rowDiv = chip.querySelector(".gm-mini-shape-row");
          const targetPos = typeof item.example_target_pos === "number" ? item.example_target_pos : 0;
          (item.example_codes || []).forEach((code, idx) => {
            const tObj = makeTileFromCode(code);
            if (tObj && typeof window.createTileElement === "function") {
              const el = window.createTileElement(tObj, { small: true });
              if (idx === targetPos) {
                const w = document.createElement("span");
                w.className = "gm-mini-target-wrap";
                w.appendChild(el);
                rowDiv.appendChild(w);
              } else {
                rowDiv.appendChild(el);
              }
            }
          });
          grid.appendChild(chip);
        });
        bandsMount.appendChild(sec);
      });

      mount.querySelectorAll(".gm-det-group-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          safeSFX("uiClick");
          gmState.activeDetailedGroup = btn.dataset.dkey || "19";
          gmState.highlightRefIds.clear();
          renderActiveTable();
        });
      });
      return;
    }

    const cur = tablesMap[gmState.activeDetailedGroup] || tablesMap["19"];
    if (!cur) return;

    mount.innerHTML = `
      <div class="gm-table-intro">
        <strong>🧩 ${escapeHtml(cur.section)}：${escapeHtml(cur.label)}</strong>
        <div class="gm-matrix-switcher">${switcherHtml}</div>
        <p class="subtitle" style="margin-top:6px;">${escapeHtml(cur.summary)}</p>
        <div class="gm-inequality-bar">
          <span class="gm-ineq-label">価値序列（左ほど先に切る）:</span>
          <code>${escapeHtml(cur.inequality_summary)}</code>
        </div>
      </div>
      <div class="gm-ref-table-wrap">
        <table class="gm-ref-table">
          <thead>
            <tr>
              <th style="width:52px;">順位</th>
              <th style="width:138px;">分類</th>
              <th style="min-width:165px;">牌姿（金枠＝対象牌）</th>
              <th style="width:130px;">形・条件</th>
              <th>『現代麻雀技術論』の根拠</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
    `;

    const tbody = mount.querySelector("tbody");
    (cur.rows || []).forEach((r) => {
      const tr = document.createElement("tr");
      if (gmState.highlightRefIds.has(r.id)) tr.classList.add("gm-ref-highlight");
      if (r.is_benchmark) tr.classList.add("gm-ref-benchmark-row");
      const condHtml = r.extra_condition
        ? `<div class="gm-cell-exc">※条件: ${escapeHtml(r.extra_condition)}</div>`
        : "";
      tr.innerHTML = `
        <td><strong>#${r.order}</strong></td>
        <td><span class="gm-tier-badge ${r.tier_class}">${escapeHtml(r.tier)}</span></td>
        <td class="gm-tile-cell"></td>
        <td>
          <strong>${escapeHtml(r.name)}</strong>
          ${condHtml}
        </td>
        <td>${escapeHtml(r.reason)}</td>
      `;
      const tileCell = tr.querySelector(".gm-tile-cell");
      const rowDiv = document.createElement("div");
      rowDiv.className = "mini-tiles-row gm-mini-shape-row";
      const targetPos = typeof r.example_target_pos === "number" ? r.example_target_pos : 0;
      (r.example_codes || []).forEach((code, idx) => {
        const tObj = makeTileFromCode(code);
        if (tObj && typeof window.createTileElement === "function") {
          const el = window.createTileElement(tObj, { small: true });
          if (idx === targetPos) {
            const w = document.createElement("span");
            w.className = "gm-mini-target-wrap";
            w.appendChild(el);
            rowDiv.appendChild(w);
          } else {
            rowDiv.appendChild(el);
          }
        }
      });
      tileCell.appendChild(rowDiv);
      tbody.appendChild(tr);
    });

    mount.querySelectorAll(".gm-det-group-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        gmState.activeDetailedGroup = btn.dataset.dkey || "19";
        gmState.highlightRefIds.clear();
        renderActiveTable();
      });
    });
  }

  function renderIsolatedTable(mount, rows) {
    mount.innerHTML = `
      <div class="gm-table-intro">
        <strong>🀄 孤立牌の切り順・価値優先度表（12段階）</strong>
        <p class="subtitle">上（#1）ほど価値が低く<strong>「先に切るべき牌」</strong>、下（#12）ほど価値が高く<strong>「最後まで残すべき牌」</strong>です。</p>
      </div>
      <div class="gm-ref-table-wrap">
        <table class="gm-ref-table">
          <thead>
            <tr>
              <th style="width:54px;">順位</th>
              <th style="width:110px;">判断目安</th>
              <th style="width:86px;">牌例</th>
              <th>孤立牌カテゴリ・状況</th>
              <th>根拠・例外ポイント</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
    `;
    const tbody = mount.querySelector("tbody");
    rows.forEach((r) => {
      const tr = document.createElement("tr");
      if (gmState.highlightRefIds.has(r.id)) tr.classList.add("gm-ref-highlight");
      tr.innerHTML = `
        <td><strong>#${r.order}</strong></td>
        <td><span class="gm-tier-badge ${r.tier_class}">${escapeHtml(r.tier)}</span></td>
        <td class="gm-tile-cell"></td>
        <td>
          <strong>${escapeHtml(r.name)}</strong>
          <div class="gm-cell-sub">${escapeHtml(r.example_context)}</div>
        </td>
        <td>
          <div>${escapeHtml(r.summary)}</div>
          <div class="gm-cell-sub">理由: ${escapeHtml(r.reason)}</div>
          <div class="gm-cell-exc">※例外: ${escapeHtml(r.exception)}</div>
        </td>
      `;
      const tileCell = tr.querySelector(".gm-tile-cell");
      const rowDiv = document.createElement("div");
      rowDiv.className = "mini-tiles-row";
      (r.example_codes || []).forEach((code) => {
        const tObj = makeTileFromCode(code);
        if (tObj && typeof window.createTileElement === "function") {
          rowDiv.appendChild(window.createTileElement(tObj, { small: true }));
        }
      });
      tileCell.appendChild(rowDiv);
      tbody.appendChild(tr);
    });
  }

  function renderBetaoriTable(mount, rows) {
    mount.innerHTML = `
      <div class="gm-table-intro">
        <strong>🛡️ ベタオリ時の牌の安全度ランク表（S〜F / 17段階）</strong>
        <p class="subtitle">上（#1 現物）ほど安全で<strong>「ベタオリ時に優先して切る牌」</strong>です。生牌の役牌がスジ2・8やスジ3・7より危険な点に注目！</p>
      </div>
      <div class="gm-ref-table-wrap">
        <table class="gm-ref-table">
          <thead>
            <tr>
              <th style="width:52px;">順位</th>
              <th style="width:66px;">ランク</th>
              <th style="width:128px;">放銃率目安</th>
              <th style="width:82px;">牌例</th>
              <th>牌の種類・条件</th>
              <th>理由・実戦の注意点</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
    `;
    const tbody = mount.querySelector("tbody");
    rows.forEach((r) => {
      const tr = document.createElement("tr");
      if (gmState.highlightRefIds.has(r.id)) tr.classList.add("gm-ref-highlight");
      const barPct = Math.min(100, Math.round((Number(r.danger_mid || 0) / 17.0) * 100));
      tr.innerHTML = `
        <td><strong>#${r.order}</strong></td>
        <td><span class="gm-safe-rank ${r.tier_class}">${escapeHtml(r.rank)}</span></td>
        <td>
          <strong>${escapeHtml(r.danger_range)}</strong>
          <div class="gm-danger-bar-track"><div class="gm-danger-bar-fill ${r.tier_class}" style="width:${Math.max(3, barPct)}%"></div></div>
        </td>
        <td class="gm-tile-cell"></td>
        <td>
          <strong>${escapeHtml(r.name)}</strong>
          <div class="gm-cell-sub">${escapeHtml(r.example_context)}</div>
        </td>
        <td>
          <div>${escapeHtml(r.reason)}</div>
          <div class="gm-cell-exc">⚠️ 注意: ${escapeHtml(r.caution)}</div>
        </td>
      `;
      const tileCell = tr.querySelector(".gm-tile-cell");
      const rowDiv = document.createElement("div");
      rowDiv.className = "mini-tiles-row";
      (r.example_codes || []).forEach((code) => {
        const tObj = makeTileFromCode(code);
        if (tObj && typeof window.createTileElement === "function") {
          rowDiv.appendChild(window.createTileElement(tObj, { small: true }));
        }
      });
      tileCell.appendChild(rowDiv);
      tbody.appendChild(tr);
    });
  }

  function renderPushFoldMatrix(mount, matrices) {
    const keys = ["child_vs_child", "child_vs_dealer", "dealer_vs_child"];
    const cur = matrices[gmState.activeMatrixKey] || matrices.child_vs_child;
    if (!cur) return;

    const switcherHtml = keys
      .map((k) => {
        const m = matrices[k];
        if (!m) return "";
        const act = k === gmState.activeMatrixKey;
        return `<button type="button" class="btn ${act ? "btn-primary" : "btn-outline"} btn-sm gm-matrix-btn" data-mkey="${k}">${escapeHtml(m.label)}</button>`;
      })
      .join("");

    const cols = [
      { key: "early_suji", label: "序盤・スジ" },
      { key: "early_musuji", label: "序盤・無スジ" },
      { key: "mid_suji", label: "中盤・スジ" },
      { key: "mid_musuji", label: "中盤・無スジ" },
      { key: "late_suji", label: "終盤・スジ" },
      { key: "late_musuji", label: "終盤・無スジ" },
    ];

    const rowsHtml = (cur.rows || [])
      .map((row) => {
        const tds = cols
          .map((c) => {
            const cell = row[c.key] || { verdict: "-", cls: "" };
            const cellRefId = `${cur.id}:${row.state_id}:${c.key}`;
            const isHi = gmState.highlightRefIds.has(cellRefId);
            return `<td class="gm-pf-cell ${cell.cls} ${isHi ? "gm-ref-highlight" : ""}">${escapeHtml(cell.verdict)}</td>`;
          })
          .join("");
        return `<tr><th class="gm-pf-row-head">${escapeHtml(row.hand_state)}</th>${tds}</tr>`;
      })
      .join("");

    mount.innerHTML = `
      <div class="gm-table-intro">
        <strong>⚖️ 先制リーチに対する押し引き判断基準マトリクス（要求打点目安）</strong>
        <div class="gm-matrix-switcher">${switcherHtml}</div>
        <p class="subtitle" style="margin-top:6px;">${escapeHtml(cur.summary)}</p>
      </div>
      <div class="gm-ref-table-wrap">
        <table class="gm-ref-table gm-pf-table">
          <thead>
            <tr>
              <th>自分の手牌の形</th>
              <th>序盤(〜6巡)<br><small>スジ(約5%)</small></th>
              <th>序盤(〜6巡)<br><small>無スジ(約12%+)</small></th>
              <th>中盤(7〜11巡)<br><small>スジ(約5%)</small></th>
              <th>中盤(7〜11巡)<br><small>無スジ(約12%+)</small></th>
              <th>終盤(12巡〜)<br><small>スジ(約5%)</small></th>
              <th>終盤(12巡〜)<br><small>無スジ(約12%+)</small></th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
      <div class="gm-pf-legend">
        <span class="gm-pf-chip pf-push">🟢 押し有利（低打点〜全押し）</span>
        <span class="gm-pf-chip pf-border">🟡 条件付き押し（打点次第）</span>
        <span class="gm-pf-chip pf-fold">🔴 原則ベタオリ（満貫級のみ）</span>
      </div>
    `;

    mount.querySelectorAll(".gm-matrix-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        gmState.activeMatrixKey = btn.dataset.mkey || "child_vs_child";
        renderActiveTable();
      });
    });
  }

  function bindEvents() {
    document.querySelectorAll(".gm-view-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        gmState.highlightRefIds.clear();
        switchView(btn.dataset.gmView || "quiz");
      });
    });

    document.querySelectorAll(".gm-cat-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        gmState.category = btn.dataset.cat || "mixed";
        syncQuizFiltersUI();
        loadNextQuiz();
      });
    });

    document.querySelectorAll(".gm-choice-cnt-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        gmState.choices = parseInt(btn.dataset.choices || "2", 10);
        syncQuizFiltersUI();
        loadNextQuiz();
      });
    });

    document.querySelectorAll(".gm-subgroup-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        gmState.subgroup = btn.dataset.subgroup || "all";
        syncQuizFiltersUI();
        loadNextQuiz();
      });
    });

    document.querySelectorAll(".gm-diff-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        gmState.difficulty = btn.dataset.diff || "normal";
        syncQuizFiltersUI();
        loadNextQuiz();
      });
    });

    const autoToggle = document.getElementById("gm-toggle-autonext");
    if (autoToggle) {
      autoToggle.addEventListener("change", () => {
        gmState.autoNext = autoToggle.checked;
      });
    }

    const btnResetStats = document.getElementById("btn-gm-reset-stats");
    if (btnResetStats) {
      btnResetStats.addEventListener("click", () => {
        safeSFX("uiClick");
        gmState.stats = {
          total: 0,
          correct: 0,
          streak: 0,
          bestStreak: 0,
          byCat: {
            isolated: { total: 0, correct: 0 },
            isolated_detailed: { total: 0, correct: 0 },
            betaori: { total: 0, correct: 0 },
            push_fold: { total: 0, correct: 0 },
          },
        };
        saveStats(gmState.stats);
        renderStatsBar();
      });
    }

    document.querySelectorAll(".gm-table-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeSFX("uiClick");
        gmState.highlightRefIds.clear();
        gmState.activeTableTab = btn.dataset.refTab || "isolated";
        ensureTablesLoaded().then(() => renderActiveTable());
      });
    });

    // キーボードショートカット（1/2/3で解答、Enter/Spaceで即次の問題）
    document.addEventListener("keydown", (e) => {
      const panel = document.getElementById("tab-genma-theory");
      if (!panel || !panel.classList.contains("active") || gmState.view !== "quiz") return;
      if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT")) return;

      if (!gmState.answered && gmState.quiz) {
        if (e.key === "1" || e.key === "2" || e.key === "3") {
          const idx = parseInt(e.key, 10) - 1;
          const opt = gmState.quiz.options && gmState.quiz.options[idx];
          if (opt) {
            e.preventDefault();
            submitQuizChoice(opt.choice_id);
          }
        }
      } else if (gmState.answered && (e.key === "Enter" || e.key === " ")) {
        e.preventDefault();
        loadNextQuiz();
      }
    });
  }

  window.initGenmaTheoryTab = function () {
    if (!gmState.initialized) {
      gmState.initialized = true;
      bindEvents();
      syncQuizFiltersUI();
      renderStatsBar();
      ensureTablesLoaded().catch(() => {});
    }
    if (gmState.view === "quiz" && !gmState.quiz) {
      loadNextQuiz();
    } else if (gmState.view === "tables") {
      ensureTablesLoaded().then(() => renderActiveTable());
    }
  };
})();
