"""
MIAI (Mikiri v2612) 麻雀AI 推論エンジンラッパー
- 公式オープンソース推論エンジン Mikiri (libmikiri_c.dll) と 4人麻雀モデル重み
  (riichi-4p-2612.safetensors / riichi-4p-H-2612.safetensors) をロードし、
  リアルタイム対局・何切る/牌効率ドリル・弱点診断・牌譜検討に提供する。
- Pyodide (ブラウザ単体実行) などネイティブDLLが利用できない環境では自動的に
  is_miai_available() == False となり、既存ヒューリスティックへフォールバックする。
"""

from __future__ import annotations

from collections import OrderedDict
import json
import math
import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.tiles import AKA_MAN_ID, AKA_PIN_ID, AKA_SOU_ID, is_aka

try:
    import numpy as np
except Exception:
    np = None  # type: ignore


ROOT_DIR = Path(__file__).resolve().parent.parent
MIAI_RUNTIME_DIR = ROOT_DIR / "miai_runtime"

MJAI_HONORS = ("E", "S", "W", "N", "P", "F", "C")
MJAI_HONOR_TO_34 = {h: 27 + i for i, h in enumerate(MJAI_HONORS)}
WIND_CHARS = ("E", "S", "W", "N")

# MIAI 4P 対戦AI・分析プロファイル定義
MIAI_BOT_META: Dict[str, Dict[str, str]] = {
    "A": {
        "bot_id": "A",
        "model_key": "4p",
        "name": "MIAI-A (トップ取り)",
        "short": "MIAI-A",
        "label": "トップ取り特化",
        "desc": "順位配点 [9,3,3,1]（+45/0/-15/-30pt相当）。トップ賞を最重視し、高打点と踏み込みを優先するMIAI。",
    },
    "B": {
        "bot_id": "B",
        "model_key": "4p",
        "name": "MIAI-B (バランス)",
        "short": "MIAI-B",
        "label": "バランス型",
        "desc": "順位配点 [6,6,6,1]（+45/+15/-15/-45pt相当）。攻守と速度・打点のバランスに優れた標準MIAI。",
    },
    "C": {
        "bot_id": "C",
        "model_key": "4p",
        "name": "MIAI-C (ラス回避)",
        "short": "MIAI-C",
        "label": "ラス回避特化",
        "desc": "順位配点 [3,3,9,1]（+30/+15/0/-45pt相当）。天鳳・雀魂段位戦向けのラス回避特化MIAI。",
    },
    "H": {
        "bot_id": "H",
        "model_key": "4p_h",
        "name": "MIAI-H (ラス回避・H)",
        "short": "MIAI-H",
        "label": "試験版ラス回避",
        "desc": "別学習モデル (riichi-4p-H-2612) を用いる人間的バランスのラス回避特化MIAI。",
    },
}


# ==================== 牌変換ユーティリティ ====================

def tile136_to_mjai(tid: int) -> str:
    """136牌ID -> MJAI文字列 (1m..9m, 5mr, 1p..9p, 5pr, 1s..9s, 5sr, E/S/W/N/P/F/C)"""
    if tid == AKA_MAN_ID:
        return "5mr"
    if tid == AKA_PIN_ID:
        return "5pr"
    if tid == AKA_SOU_ID:
        return "5sr"
    t34 = tid // 4
    if t34 < 9:
        return f"{t34 + 1}m"
    if t34 < 18:
        return f"{t34 - 9 + 1}p"
    if t34 < 27:
        return f"{t34 - 18 + 1}s"
    return MJAI_HONORS[t34 - 27]


def tile34_aka_to_mjai(t34: int, aka: bool = False) -> str:
    if aka:
        if t34 == 4:
            return "5mr"
        if t34 == 13:
            return "5pr"
        if t34 == 22:
            return "5sr"
    if t34 < 9:
        return f"{t34 + 1}m"
    if t34 < 18:
        return f"{t34 - 9 + 1}p"
    if t34 < 27:
        return f"{t34 - 18 + 1}s"
    return MJAI_HONORS[t34 - 27]


def mjai_to_tile34_aka(pai: str) -> Tuple[int, bool]:
    """MJAI文字列 -> (tile34, is_aka)"""
    if not pai or pai == "?":
        return -1, False
    if pai in MJAI_HONOR_TO_34:
        return MJAI_HONOR_TO_34[pai], False
    aka = pai.endswith("r")
    core = pai[:-1] if aka else pai
    if len(core) != 2 or not core[0].isdigit():
        return -1, False
    n = int(core[0])
    suit = core[1]
    if suit == "m":
        return (n - 1), aka
    if suit == "p":
        return 9 + (n - 1), aka
    if suit == "s":
        return 18 + (n - 1), aka
    return -1, False


def tile34_aka_to_tile37(t34: int, aka: bool = False) -> int:
    """Mikiri physical tile index (0..33 = normal, 34=5mr, 35=5pr, 36=5sr)"""
    if aka:
        if t34 == 4:
            return 34
        if t34 == 13:
            return 35
        if t34 == 22:
            return 36
    return t34


def rule_profile_to_miai_bot(rule_profile: Optional[str]) -> Tuple[str, str]:
    """rule_profile ('last_avoid' | 'top_prize') -> (model_key, bot_id)"""
    if rule_profile == "top_prize":
        return "4p", "A"
    return "4p", "C"


def ai_style_to_miai_bot(
    ai_style: Optional[str],
    rule_profile: Optional[str] = "last_avoid",
) -> Tuple[str, str]:
    """AIキャラクター/スタイルキー -> (model_key, bot_id)"""
    key = (ai_style or "").strip().lower()
    if key in ("miai_a", "a", "value_menzen"):
        return "4p", "A"
    if key in ("miai_b", "b"):
        return "4p", "B"
    if key in ("miai_c", "c", "speed_furo"):
        return "4p", "C"
    if key in ("miai_h", "h"):
        return "4p_h", "H"
    if key == "balanced":
        # コーチ・ドリル・汎用バランス時は rule_profile を尊重
        return rule_profile_to_miai_bot(rule_profile)
    return rule_profile_to_miai_bot(rule_profile)


# ==================== Mikiri ランタイム・シングルトン ====================

class MiaiRuntime:
    """Thread-safe singleton loader for Mikiri C library and MIAI 4P models."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._initialized = False
        self._available = False
        self._error: Optional[str] = None
        self._lib: Any = None
        self._models: Dict[str, Any] = {}
        self._scorings: Dict[str, Any] = {}
        self._value_supports: Dict[str, Any] = {}

    def _find_library_path(self) -> Optional[Path]:
        if sys.platform == "win32":
            candidates = [
                MIAI_RUNTIME_DIR / "libmikiri_c.dll",
                MIAI_RUNTIME_DIR / "mikiri_c.dll",
            ]
        elif sys.platform == "darwin":
            candidates = [MIAI_RUNTIME_DIR / "libmikiri_c.dylib"]
        else:
            candidates = [MIAI_RUNTIME_DIR / "libmikiri_c.so"]
        for p in candidates:
            if p.exists():
                return p
        return None

    def ensure_loaded(self) -> bool:
        if self._initialized:
            return self._available
        with self._lock:
            if self._initialized:
                return self._available
            self._initialized = True
            if np is None:
                self._error = "numpy is not installed"
                return False
            lib_path = self._find_library_path()
            model_4p_path = MIAI_RUNTIME_DIR / "riichi-4p-2612.safetensors"
            model_4ph_path = MIAI_RUNTIME_DIR / "riichi-4p-H-2612.safetensors"
            if lib_path is None or not model_4p_path.exists():
                self._error = "Mikiri native library or riichi-4p-2612.safetensors not found"
                return False
            try:
                runtime_str = str(MIAI_RUNTIME_DIR)
                if runtime_str not in sys.path:
                    sys.path.insert(0, runtime_str)
                from mikiri import MikiriLibrary  # type: ignore

                lib = MikiriLibrary(lib_path)
                m4 = lib.load_file(model_4p_path)
                self._lib = lib
                self._models["4p"] = m4
                info4 = m4.info
                self._value_supports["4p"] = np.linspace(
                    info4.value_support[0], info4.value_support[1], info4.value_bins, dtype=np.float64
                )
                if model_4ph_path.exists():
                    try:
                        m4h = lib.load_file(model_4ph_path)
                        self._models["4p_h"] = m4h
                        info4h = m4h.info
                        self._value_supports["4p_h"] = np.linspace(
                            info4h.value_support[0], info4h.value_support[1], info4h.value_bins, dtype=np.float64
                        )
                    except Exception:
                        pass
                for bid in lib.bots(4):
                    try:
                        self._scorings[bid] = lib.scoring(4, bid)
                    except Exception:
                        pass
                self._available = True
                return True
            except Exception as exc:
                self._error = str(exc)
                self._available = False
                return False

    @property
    def available(self) -> bool:
        return self.ensure_loaded()

    def get_model(self, model_key: str = "4p") -> Tuple[str, Any]:
        if not self.ensure_loaded():
            raise RuntimeError(self._error or "MIAI runtime is not available")
        if model_key in self._models:
            return model_key, self._models[model_key]
        return "4p", self._models["4p"]

    def get_scoring(self, bot_id: str) -> Any:
        return self._scorings.get(bot_id)

    def get_value_support(self, model_key: str) -> Any:
        return self._value_supports.get(model_key, self._value_supports.get("4p"))

    def status(self) -> Dict[str, Any]:
        ok = self.ensure_loaded()
        return {
            "available": ok,
            "engine": "MIAI (Mikiri v2612)" if ok else "Aegis-MJ (Fallback)",
            "models_loaded": sorted(self._models.keys()) if ok else [],
            "bots": list(self._scorings.keys()) if ok else [],
            "error": None if ok else self._error,
        }


_RUNTIME = MiaiRuntime()

# ==================== ブラウザ内 (Pyodide + WebGPU/WASM) ブリッジ ====================

# 4人麻雀公式モデル (riichi-4p-2612) の固定メタ（Pyodide で numpy / DLL なしでも厳密計算可能）
_BUILTIN_4P_PT_PER_UNIT: Dict[str, float] = {
    "A": 40.0 / 3.0,
    "B": 190.0 / 12.0,
    "C": 40.0 / 3.0,
    "H": 40.0 / 3.0,
}
_BUILTIN_4P_VALUE_SUPPORT: List[float] = [
    -6.0 + (15.0 * i) / 63.0 for i in range(64)
]

_WEB_BRIDGE: Any = None
_WEB_SEAT_STATE: Dict[int, Dict[str, Any]] = {}
_PRECOMPUTED_SEAT_CACHE: Dict[Tuple[int, int, str, bool], Dict[str, Any]] = {}


def register_web_miai_bridge(bridge: Any) -> None:
    """pyodide_worker.js から MiaiBrowserEngine インスタンスを登録する"""
    global _WEB_BRIDGE
    _WEB_BRIDGE = bridge
    _WEB_SEAT_STATE.clear()
    _PRECOMPUTED_SEAT_CACHE.clear()


def is_web_miai_available() -> bool:
    if _WEB_BRIDGE is None:
        return False
    try:
        return bool(getattr(_WEB_BRIDGE, "available", False))
    except Exception:
        return False


def is_webgpu_active() -> bool:
    if not is_web_miai_available():
        return False
    try:
        return str(getattr(_WEB_BRIDGE, "backendKind", "")) == "webgpu"
    except Exception:
        return False


def _web_status_dict() -> Dict[str, Any]:
    try:
        raw = _WEB_BRIDGE.getStatus()
        if hasattr(raw, "to_py"):
            return dict(raw.to_py())
        if isinstance(raw, dict):
            return dict(raw)
        return {
            "available": bool(getattr(raw, "available", False)),
            "engine": str(getattr(raw, "engine", "MIAI (Web)")),
            "backend": str(getattr(raw, "backend", "wasm")),
            "models_loaded": list(getattr(raw, "models_loaded", ["4p"])),
            "bots": list(getattr(raw, "bots", ["A", "B", "C", "H"])),
            "error": getattr(raw, "error", None),
        }
    except Exception as exc:
        return {
            "available": False,
            "engine": "Browser AI (Fallback)",
            "backend": "fallback",
            "models_loaded": [],
            "bots": [],
            "error": str(exc),
        }


def is_miai_available() -> bool:
    if is_web_miai_available():
        return True
    return _RUNTIME.available


def get_miai_status() -> Dict[str, Any]:
    if _WEB_BRIDGE is not None:
        return _web_status_dict()
    return _RUNTIME.status()


def _pt_from_unit(bot_id: str, value_unit: float) -> Optional[float]:
    scoring = _RUNTIME.get_scoring(bot_id)
    if scoring is not None:
        return float(scoring.pt(value_unit))
    scale = _BUILTIN_4P_PT_PER_UNIT.get(bot_id)
    if scale is not None:
        return value_unit * scale
    return None


def _value_support_list(model_key: str) -> List[float]:
    sup = _RUNTIME.get_value_support(model_key)
    if sup is not None:
        return [float(x) for x in sup]
    return _BUILTIN_4P_VALUE_SUPPORT


# ==================== 推論結果のパース＆EV/危険度抽出 ====================

def parse_miai_step_result(
    raw: Dict[str, Any],
    model_key: str,
    bot_id: str,
) -> Dict[str, Any]:
    """
    Mikiri session.feed(..., with_outcome=True) の出力を構造化パースする。
    - 各合法手の exact 確率・期待pt (reward -> pt)
    - 打牌候補ごとの (t34, aka) 集約（通常打牌 / リーチ打牌 / 合算確率 / 最良pt）
    - リーチ vs ダマ の合算確率＆期待pt差
    - 鳴き候補（ポン / チー / 大明槓 / ロン / スルー）と暗槓・加槓候補
    - ニューラル危険度（各 physical tile 0..36 の対他家放銃確率 %）
    """
    acted = bool(raw.get("acted", False))
    top_k = raw.get("top_k") or []
    support = _value_support_list(model_key)

    state_value_unit: Optional[float] = None
    state_value_pt: Optional[float] = None
    temperature = float(raw.get("temperature") or 0.0)
    value_probs = raw.get("value_probs")
    if value_probs and len(value_probs) == len(support):
        state_value_unit = sum(float(vp) * sv for vp, sv in zip(value_probs, support))
        state_value_pt = _pt_from_unit(bot_id, state_value_unit)

    # 全合法手について logit -> exact 確率 & reward(pt) を計算（純Python互換・numpy不要）
    parsed_actions: List[Dict[str, Any]] = []
    if top_k:
        logits = [float(row.get("logit", 0.0)) for row in top_k]
        max_l = max(logits)
        shifted = [lv - max_l for lv in logits]
        exp_vals = [math.exp(max(-60.0, sv)) for sv in shifted]
        sum_exp = sum(exp_vals) or 1.0
        log_sum_exp = math.log(sum_exp)
        logp = [sv - log_sum_exp for sv in shifted]
        probs = [ev / sum_exp for ev in exp_vals]
        expected_logp = sum(p * lp for p, lp in zip(probs, logp))
        for idx, row in enumerate(top_k):
            p_val = float(probs[idx])
            rew_unit: Optional[float] = None
            rew_pt: Optional[float] = None
            if state_value_unit is not None:
                rew_unit = state_value_unit + temperature * (float(logp[idx]) - expected_logp)
                rew_pt = _pt_from_unit(bot_id, rew_unit)
            parsed_actions.append({
                "action_id": int(row.get("action_id", -1)),
                "prob": p_val,
                "logit": float(logits[idx]),
                "label": str(row.get("label", "")),
                "mjai": row.get("mjai") or {},
                "reward_unit": rew_unit,
                "pt": rew_pt,
                "outcome": row.get("outcome") or [],
            })

    # タイル別打牌候補を集約
    discard_by_key: Dict[Tuple[int, bool], Dict[str, Any]] = {}
    reach_actions: List[Dict[str, Any]] = []
    dama_actions: List[Dict[str, Any]] = []
    self_kan_actions: List[Dict[str, Any]] = []
    call_actions: List[Dict[str, Any]] = []
    tsumo_action: Optional[Dict[str, Any]] = None
    ron_action: Optional[Dict[str, Any]] = None
    pass_action: Optional[Dict[str, Any]] = None

    for act in parsed_actions:
        mj = act["mjai"]
        mtype = mj.get("type", "")
        if mtype in ("dahai", "reach_dahai"):
            t34, aka = mjai_to_tile34_aka(mj.get("pai", ""))
            if t34 < 0:
                continue
            key = (t34, aka)
            entry = discard_by_key.get(key)
            if entry is None:
                entry = {
                    "tile34": t34,
                    "aka": aka,
                    "dama_prob": 0.0,
                    "riichi_prob": 0.0,
                    "total_prob": 0.0,
                    "best_pt": None,
                    "best_dama_pt": None,
                    "best_riichi_pt": None,
                    "best_logit": -1e9,
                }
                discard_by_key[key] = entry
            p = act["prob"]
            pt = act["pt"]
            entry["total_prob"] += p
            if act["logit"] > entry["best_logit"]:
                entry["best_logit"] = act["logit"]
            if pt is not None and (entry["best_pt"] is None or pt > entry["best_pt"]):
                entry["best_pt"] = pt
            if mtype == "reach_dahai":
                entry["riichi_prob"] += p
                if pt is not None and (entry["best_riichi_pt"] is None or pt > entry["best_riichi_pt"]):
                    entry["best_riichi_pt"] = pt
                reach_actions.append(act)
            else:
                entry["dama_prob"] += p
                if pt is not None and (entry["best_dama_pt"] is None or pt > entry["best_dama_pt"]):
                    entry["best_dama_pt"] = pt
                dama_actions.append(act)
        elif mtype in ("ankan", "kakan"):
            self_kan_actions.append(act)
        elif mtype == "hora":
            if mj.get("actor") == mj.get("target"):
                tsumo_action = act
            else:
                ron_action = act
                call_actions.append(act)
        elif mtype in ("pon", "chi", "daiminkan"):
            call_actions.append(act)
        elif mtype == "none":
            pass_action = act
            call_actions.append(act)

    # リーチ vs ダマ 集計
    riichi_summary: Optional[Dict[str, Any]] = None
    if reach_actions:
        r_prob_sum = sum(a["prob"] for a in reach_actions)
        d_prob_sum = sum(a["prob"] for a in dama_actions)
        tot_rd = r_prob_sum + d_prob_sum
        if tot_rd > 1e-12:
            r_pct = (r_prob_sum / tot_rd) * 100.0
            d_pct = 100.0 - r_pct
        else:
            r_pct, d_pct = 50.0, 50.0
        # 条件付き期待pt
        r_pt = None
        if r_prob_sum > 1e-12 and all(a["pt"] is not None for a in reach_actions):
            r_pt = sum(a["prob"] * a["pt"] for a in reach_actions) / r_prob_sum
        elif any(a["pt"] is not None for a in reach_actions):
            r_pt = max(a["pt"] for a in reach_actions if a["pt"] is not None)
        d_pt = None
        if d_prob_sum > 1e-12 and all(a["pt"] is not None for a in dama_actions):
            d_pt = sum(a["prob"] * a["pt"] for a in dama_actions) / d_prob_sum
        elif any(a["pt"] is not None for a in dama_actions):
            d_pt = max(a["pt"] for a in dama_actions if a["pt"] is not None)
        pt_diff = (r_pt - d_pt) if (r_pt is not None and d_pt is not None) else None
        best_r = max(reach_actions, key=lambda a: a["prob"])
        riichi_summary = {
            "can_riichi": True,
            "recommend_riichi": r_pct >= 50.0,
            "riichi_prob": round(r_pct, 1),
            "dama_prob": round(d_pct, 1),
            "riichi_pt": round(r_pt, 3) if r_pt is not None else None,
            "dama_pt": round(d_pt, 3) if d_pt is not None else None,
            "pt_diff": round(pt_diff, 3) if pt_diff is not None else None,
            "best_reach_pai": best_r["mjai"].get("pai"),
        }

    # ニューラル危険度パース: [37, 3, 7]（純Python互換・numpy不要）
    # class 0 = 放銃なし (safe), class 1..6 = 6段階の放銃打点帯
    tile_danger_pct: Dict[int, float] = {}
    tile_danger_by_opp: Dict[int, List[float]] = {}
    td = raw.get("tile_danger")
    if td:
        probs_flat = td.get("probs") or []
        p_tiles = int(td.get("physical_tiles", 37))
        n_opps = int(td.get("opponents", 3))
        n_cls = int(td.get("classes", 7))
        if len(probs_flat) == p_tiles * n_opps * n_cls and n_cls >= 2:
            stride_t = n_opps * n_cls
            for t37 in range(p_tiles):
                base_t = t37 * stride_t
                opp_dangers: List[float] = []
                combined_safe = 1.0
                for op_i in range(n_opps):
                    s_val = float(probs_flat[base_t + op_i * n_cls])
                    if s_val < 0.0:
                        s_val = 0.0
                    elif s_val > 1.0:
                        s_val = 1.0
                    opp_dangers.append(round((1.0 - s_val) * 100.0, 1))
                    combined_safe *= s_val
                combined_danger = max(0.0, min(99.9, (1.0 - combined_safe) * 100.0))
                tile_danger_pct[t37] = round(combined_danger, 1)
                tile_danger_by_opp[t37] = opp_dangers

    return {
        "engine": "MIAI (Mikiri v2612)",
        "model_key": model_key,
        "bot_id": bot_id,
        "acted": acted,
        "reply": raw.get("reply"),
        "state_value_pt": round(state_value_pt, 3) if state_value_pt is not None else None,
        "temperature": temperature,
        "actions": parsed_actions,
        "discard_by_key": discard_by_key,
        "riichi_summary": riichi_summary,
        "self_kan_actions": self_kan_actions,
        "call_actions": call_actions,
        "tsumo_action": tsumo_action,
        "ron_action": ron_action,
        "pass_action": pass_action,
        "tile_danger_pct": tile_danger_pct,
        "tile_danger_by_opp": tile_danger_by_opp,
    }


# ==================== 牌譜イベント列 -> 座席視点 MJAI イベント変換 ====================

def build_private_mjai_events_from_round(
    round_paifu: Dict[str, Any],
    viewer_seat: int,
    upto_event_index: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    LocalMatchGame の current_round_paifu (または保存済み牌譜の1局) から、
    指定座席 (viewer_seat: 0..3) のプライベート視点 MJAI イベント列を構築する。
    """
    kyoku_idx = int(round_paifu.get("kyoku_index", 0))
    bakaze = WIND_CHARS[min(3, kyoku_idx // 4)]
    kyoku_num = (kyoku_idx % 4) + 1
    oya = int(round_paifu.get("dealer_seat", 0))
    honba = int(round_paifu.get("honba", 0))
    kyotaku = int(round_paifu.get("riichi_sticks", 0))
    scores_start = [int(s) for s in (round_paifu.get("scores_start") or [25000, 25000, 25000, 25000])]
    dora_inds = round_paifu.get("dora_indicators") or [0]
    init_dora = tile136_to_mjai(int(dora_inds[0]))
    init_hands = round_paifu.get("initial_hands") or [[], [], [], []]

    tehais: List[List[str]] = []
    for s in range(4):
        if s == viewer_seat:
            tehais.append([tile136_to_mjai(int(t)) for t in sorted(init_hands[s])])
        else:
            tehais.append(["?"] * len(init_hands[s]))

    events: List[Dict[str, Any]] = [
        {"type": "start_game"},
        {
            "type": "start_kyoku",
            "bakaze": bakaze,
            "dora_marker": init_dora,
            "kyoku": kyoku_num,
            "honba": honba,
            "kyotaku": kyotaku,
            "oya": oya,
            "scores": scores_start,
            "tehais": tehais,
        },
    ]

    raw_events = round_paifu.get("events") or []
    limit = len(raw_events) if upto_event_index is None else min(len(raw_events), upto_event_index)
    pending_reach_actor: Optional[int] = None

    for idx in range(limit):
        ev = raw_events[idx]
        etype = ev.get("type")

        # リーチ宣言打牌の後、ロンされずに次イベント（ツモ/鳴き等）へ進んだら reach_accepted を挿入
        if pending_reach_actor is not None and etype not in ("hora",):
            events.append({"type": "reach_accepted", "actor": pending_reach_actor})
            pending_reach_actor = None

        if etype == "tsumo":
            actor = int(ev["seat"])
            pai = tile136_to_mjai(int(ev["tile136"])) if actor == viewer_seat else "?"
            events.append({"type": "tsumo", "actor": actor, "pai": pai})
        elif etype == "dahai":
            actor = int(ev["seat"])
            if ev.get("is_riichi"):
                events.append({"type": "reach", "actor": actor})
                pending_reach_actor = actor
            events.append({
                "type": "dahai",
                "actor": actor,
                "pai": tile136_to_mjai(int(ev["tile136"])),
                "tsumogiri": bool(ev.get("is_tsumogiri", False)),
            })
        elif etype in ("pon", "chi", "daiminkan"):
            events.append({
                "type": etype,
                "actor": int(ev["seat"]),
                "target": int(ev["from_seat"]),
                "pai": tile136_to_mjai(int(ev["called_tile136"])),
                "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
            })
        elif etype == "ankan":
            events.append({
                "type": "ankan",
                "actor": int(ev["seat"]),
                "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
            })
        elif etype == "kakan":
            events.append({
                "type": "kakan",
                "actor": int(ev["seat"]),
                "pai": tile136_to_mjai(int(ev["tile136"])),
                "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
            })
        elif etype == "dora":
            events.append({
                "type": "dora",
                "dora_marker": tile136_to_mjai(int(ev["indicator136"])),
            })

    return events


# ==================== 対局用ステートフル MIAI セッション管理 ====================

class MiaiSeatRunner:
    """
    1座席分のステートフル MikiriMjaiSession を管理し、
    LocalMatchGame の進行に合わせて増分イベントのみを feed して高速推論する。
    """

    def __init__(
        self,
        viewer_seat: int,
        model_key: str,
        bot_id: str,
        east_only: bool = False,
    ) -> None:
        self.viewer_seat = viewer_seat
        self.model_key, self._model = _RUNTIME.get_model(model_key)
        self.bot_id = bot_id
        self.east_only = east_only
        self._session = self._model.new_mjai_session(
            seat=viewer_seat,
            bot=bot_id,
            east_only=east_only,
            top_k=128,
        )
        self._synced_event_count = 0
        self._pending_reach_actor: Optional[int] = None
        self._initialized_round = False
        self._last_result: Optional[Dict[str, Any]] = None
        self._last_with_outcome: bool = False

    def close(self) -> None:
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
            self._session = None

    def sync_and_eval(
        self,
        round_paifu: Dict[str, Any],
        with_outcome: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """
        round_paifu の未送信イベントだけを増分 feed し、現在局面の MIAI 推論結果を返す。
        """
        if self._session is None:
            return None

        raw_events = round_paifu.get("events") or []
        if self._initialized_round and len(raw_events) == self._synced_event_count:
            if self._last_result is not None and (not with_outcome or self._last_with_outcome):
                return self._last_result
            # outcome付きで再計算が必要ならフルリビルドして取得
            return self._full_rebuild_and_eval(round_paifu, with_outcome=with_outcome)

        if not self._initialized_round or len(raw_events) < self._synced_event_count:
            return self._full_rebuild_and_eval(round_paifu, with_outcome=with_outcome)

        # 未送信イベントのみ差分構築して feed
        delta: List[Dict[str, Any]] = []
        for idx in range(self._synced_event_count, len(raw_events)):
            ev = raw_events[idx]
            etype = ev.get("type")
            if self._pending_reach_actor is not None and etype not in ("hora",):
                delta.append({"type": "reach_accepted", "actor": self._pending_reach_actor})
                self._pending_reach_actor = None

            if etype == "tsumo":
                actor = int(ev["seat"])
                pai = tile136_to_mjai(int(ev["tile136"])) if actor == self.viewer_seat else "?"
                delta.append({"type": "tsumo", "actor": actor, "pai": pai})
            elif etype == "dahai":
                actor = int(ev["seat"])
                if ev.get("is_riichi"):
                    delta.append({"type": "reach", "actor": actor})
                    self._pending_reach_actor = actor
                delta.append({
                    "type": "dahai",
                    "actor": actor,
                    "pai": tile136_to_mjai(int(ev["tile136"])),
                    "tsumogiri": bool(ev.get("is_tsumogiri", False)),
                })
            elif etype in ("pon", "chi", "daiminkan"):
                delta.append({
                    "type": etype,
                    "actor": int(ev["seat"]),
                    "target": int(ev["from_seat"]),
                    "pai": tile136_to_mjai(int(ev["called_tile136"])),
                    "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
                })
            elif etype == "ankan":
                delta.append({
                    "type": "ankan",
                    "actor": int(ev["seat"]),
                    "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
                })
            elif etype == "kakan":
                delta.append({
                    "type": "kakan",
                    "actor": int(ev["seat"]),
                    "pai": tile136_to_mjai(int(ev["tile136"])),
                    "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
                })
            elif etype == "dora":
                delta.append({
                    "type": "dora",
                    "dora_marker": tile136_to_mjai(int(ev["indicator136"])),
                })

        self._synced_event_count = len(raw_events)
        if not delta:
            return self._last_result

        if with_outcome and len(delta) > 1:
            self._session.feed(delta[:-1], with_outcome=False)
            raw = self._session.feed(delta[-1], with_outcome=True)
        else:
            raw = self._session.feed(delta, with_outcome=with_outcome)
        parsed = parse_miai_step_result(raw, self.model_key, self.bot_id)
        self._last_result = parsed
        self._last_with_outcome = with_outcome
        return parsed

    def _full_rebuild_and_eval(
        self,
        round_paifu: Dict[str, Any],
        with_outcome: bool = True,
    ) -> Optional[Dict[str, Any]]:
        events = build_private_mjai_events_from_round(round_paifu, self.viewer_seat)
        raw_events = round_paifu.get("events") or []
        self._pending_reach_actor = None
        if raw_events and raw_events[-1].get("type") == "dahai" and raw_events[-1].get("is_riichi"):
            self._pending_reach_actor = int(raw_events[-1]["seat"])

        if with_outcome and len(events) > 1:
            self._session.feed(events[:-1], with_outcome=False)
            raw = self._session.feed(events[-1], with_outcome=True)
        else:
            raw = self._session.feed(events, with_outcome=with_outcome)
        self._initialized_round = True
        self._synced_event_count = len(raw_events)
        parsed = parse_miai_step_result(raw, self.model_key, self.bot_id)
        self._last_result = parsed
        self._last_with_outcome = with_outcome
        return parsed


def _prepare_web_seat_delta(
    round_paifu: Dict[str, Any],
    seat: int,
    bot_id: str,
    east_only: bool,
    with_outcome: bool,
) -> Tuple[Optional[Dict[str, Any]], Optional[List[Dict[str, Any]]], bool, int]:
    """
    ブラウザ側 MIAI セッション向けの差分MJAIイベントを計算する。
    キャッシュヒット時は (cached_result, None, False, n_events) を返す。
    """
    raw_events = round_paifu.get("events") or []
    n_events = len(raw_events)
    cur_gen = int(getattr(_WEB_BRIDGE, "resetGeneration", 0)) if _WEB_BRIDGE is not None else 0
    cfg = (bot_id, east_only, cur_gen)
    st = _WEB_SEAT_STATE.get(seat)

    if st is not None and st.get("cfg") == cfg and st.get("synced") == n_events:
        if st.get("last_result") is not None and (not with_outcome or st.get("last_with_outcome")):
            return st["last_result"], None, False, n_events

    need_rebuild = (
        st is None
        or st.get("cfg") != cfg
        or n_events < int(st.get("synced", 0))
        or (n_events == int(st.get("synced", 0)) and with_outcome and not st.get("last_with_outcome"))
    )

    if need_rebuild:
        events = build_private_mjai_events_from_round(round_paifu, seat)
        pending_r = None
        if raw_events and raw_events[-1].get("type") == "dahai" and raw_events[-1].get("is_riichi"):
            pending_r = int(raw_events[-1]["seat"])
        _WEB_SEAT_STATE[seat] = {
            "cfg": cfg,
            "synced": n_events,
            "pending_reach": pending_r,
            "last_result": None,
            "last_with_outcome": with_outcome,
        }
        return None, events, True, n_events

    # 差分のみ構築
    delta: List[Dict[str, Any]] = []
    pending_r = st.get("pending_reach")
    for idx in range(int(st["synced"]), n_events):
        ev = raw_events[idx]
        etype = ev.get("type")
        if pending_r is not None and etype not in ("hora",):
            delta.append({"type": "reach_accepted", "actor": pending_r})
            pending_r = None
        if etype == "tsumo":
            actor = int(ev["seat"])
            pai = tile136_to_mjai(int(ev["tile136"])) if actor == seat else "?"
            delta.append({"type": "tsumo", "actor": actor, "pai": pai})
        elif etype == "dahai":
            actor = int(ev["seat"])
            if ev.get("is_riichi"):
                delta.append({"type": "reach", "actor": actor})
                pending_r = actor
            delta.append({
                "type": "dahai",
                "actor": actor,
                "pai": tile136_to_mjai(int(ev["tile136"])),
                "tsumogiri": bool(ev.get("is_tsumogiri", False)),
            })
        elif etype in ("pon", "chi", "daiminkan"):
            delta.append({
                "type": etype,
                "actor": int(ev["seat"]),
                "target": int(ev["from_seat"]),
                "pai": tile136_to_mjai(int(ev["called_tile136"])),
                "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
            })
        elif etype == "ankan":
            delta.append({
                "type": "ankan",
                "actor": int(ev["seat"]),
                "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
            })
        elif etype == "kakan":
            delta.append({
                "type": "kakan",
                "actor": int(ev["seat"]),
                "pai": tile136_to_mjai(int(ev["tile136"])),
                "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
            })
        elif etype == "dora":
            delta.append({
                "type": "dora",
                "dora_marker": tile136_to_mjai(int(ev["indicator136"])),
            })

    st["synced"] = n_events
    st["pending_reach"] = pending_r
    st["last_with_outcome"] = with_outcome
    return None, delta, False, n_events


async def precompute_seat_webgpu(
    round_paifu: Optional[Dict[str, Any]],
    seat: int,
    bot_id: str,
    east_only: bool,
    with_outcome: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    WebGPU (非同期) で指定座席の推論を事前実行し、同期側 evaluate_seat が 0ms で取得できるようにキャッシュする。
    """
    if not round_paifu or not is_web_miai_available():
        return None
    raw_events = round_paifu.get("events") or []
    cache_key = (seat, len(raw_events), bot_id, with_outcome)
    if cache_key in _PRECOMPUTED_SEAT_CACHE:
        return _PRECOMPUTED_SEAT_CACHE[cache_key]

    cached, delta, is_rebuild, n_events = _prepare_web_seat_delta(
        round_paifu, seat, bot_id, east_only, with_outcome
    )
    if cached is not None:
        _PRECOMPUTED_SEAT_CACHE[cache_key] = cached
        return cached
    if not delta:
        return None

    try:
        out_str = await _WEB_BRIDGE.evalSeatDeltaAsync(
            f"seat_{seat}",
            int(seat),
            str(bot_id),
            bool(east_only),
            json.dumps(delta, separators=(",", ":")),
            bool(is_rebuild),
            bool(with_outcome),
        )
        if not out_str:
            _WEB_SEAT_STATE.clear()
            return None
        parsed = parse_miai_step_result(json.loads(str(out_str)), "4p", bot_id)
        if seat in _WEB_SEAT_STATE:
            _WEB_SEAT_STATE[seat]["last_result"] = parsed
        _PRECOMPUTED_SEAT_CACHE[(seat, n_events, bot_id, with_outcome)] = parsed
        if with_outcome:
            _PRECOMPUTED_SEAT_CACHE[(seat, n_events, bot_id, False)] = parsed
        return parsed
    except Exception:
        _WEB_SEAT_STATE.pop(seat, None)
        return None


class MiaiTableManager:
    """
    1対局（現在局）の4座席分（seat 0 = コーチ、seat 1..3 = 対戦AI）の
    MIAIステートフルセッションを統合管理する。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runners: Dict[int, MiaiSeatRunner] = {}
        self._configs: Dict[int, Tuple[str, str, bool]] = {}

    def reset_round(self) -> None:
        with self._lock:
            for r in self._runners.values():
                r.close()
            self._runners.clear()
            self._configs.clear()
            _WEB_SEAT_STATE.clear()
            _PRECOMPUTED_SEAT_CACHE.clear()
            if is_web_miai_available():
                try:
                    _WEB_BRIDGE.resetRound()
                except Exception:
                    pass

    def evaluate_seat(
        self,
        round_paifu: Optional[Dict[str, Any]],
        seat: int,
        model_key: str,
        bot_id: str,
        east_only: bool,
        with_outcome: bool = True,
    ) -> Optional[Dict[str, Any]]:
        if not round_paifu or not is_miai_available():
            return None

        # ブラウザ版（WebGPU 事前キャッシュ or 同期 WASM SIMD128）
        if is_web_miai_available():
            raw_events = round_paifu.get("events") or []
            n_events = len(raw_events)
            hit = _PRECOMPUTED_SEAT_CACHE.get((seat, n_events, bot_id, with_outcome))
            if hit is not None:
                return hit
            if not with_outcome:
                hit_o = _PRECOMPUTED_SEAT_CACHE.get((seat, n_events, bot_id, True))
                if hit_o is not None:
                    return hit_o
            cached, delta, is_rebuild, _ = _prepare_web_seat_delta(
                round_paifu, seat, bot_id, east_only, with_outcome
            )
            if cached is not None:
                return cached
            if not delta:
                return None
            try:
                out_str = _WEB_BRIDGE.evalSeatDeltaSync(
                    f"seat_{seat}",
                    int(seat),
                    str(bot_id),
                    bool(east_only),
                    json.dumps(delta, separators=(",", ":")),
                    bool(is_rebuild),
                    bool(with_outcome),
                )
                if not out_str:
                    _WEB_SEAT_STATE.pop(seat, None)
                    return None
                parsed = parse_miai_step_result(json.loads(str(out_str)), "4p", bot_id)
                if seat in _WEB_SEAT_STATE:
                    _WEB_SEAT_STATE[seat]["last_result"] = parsed
                _PRECOMPUTED_SEAT_CACHE[(seat, n_events, bot_id, with_outcome)] = parsed
                return parsed
            except Exception:
                _WEB_SEAT_STATE.pop(seat, None)
                return None

        with self._lock:
            cfg = (model_key, bot_id, east_only)
            runner = self._runners.get(seat)
            if runner is None or self._configs.get(seat) != cfg:
                if runner is not None:
                    runner.close()
                try:
                    runner = MiaiSeatRunner(
                        viewer_seat=seat,
                        model_key=model_key,
                        bot_id=bot_id,
                        east_only=east_only,
                    )
                    self._runners[seat] = runner
                    self._configs[seat] = cfg
                except Exception:
                    return None
            try:
                return runner.sync_and_eval(round_paifu, with_outcome=with_outcome)
            except Exception:
                # 特殊ルール等でズレた場合は一度セッションを破棄し安全にフォールバック
                runner.close()
                self._runners.pop(seat, None)
                self._configs.pop(seat, None)
                return None


# ==================== 牌譜全体（1局一括）の MIAI フルコンテキスト検討 ====================

def review_round_with_miai(
    round_paifu: Dict[str, Any],
    viewer_seat: int = 0,
    rule_profile: str = "last_avoid",
    east_only: bool = False,
) -> Dict[int, Dict[str, Any]]:
    """
    記録済み牌譜の1局を先頭から MIAI に通し、viewer_seat の各打牌巡 (turn: 1, 2, ...) の
    MIAI 推論結果マップ {turn_number: parsed_miai_result} を返す。
    """
    if not is_miai_available():
        return {}
    model_key, bot_id = rule_profile_to_miai_bot(rule_profile)

    # ブラウザ版（同期 WASM SIMD128）
    if is_web_miai_available():
        return _review_round_web_sync(round_paifu, viewer_seat, bot_id, east_only)

    actual_key, model = _RUNTIME.get_model(model_key)
    session = model.new_mjai_session(
        seat=viewer_seat,
        bot=bot_id,
        east_only=east_only,
        top_k=128,
    )
    results_by_turn: Dict[int, Dict[str, Any]] = {}
    try:
        kyoku_idx = int(round_paifu.get("kyoku_index", 0))
        bakaze = WIND_CHARS[min(3, kyoku_idx // 4)]
        kyoku_num = (kyoku_idx % 4) + 1
        oya = int(round_paifu.get("dealer_seat", 0))
        honba = int(round_paifu.get("honba", 0))
        kyotaku = int(round_paifu.get("riichi_sticks", 0))
        scores_start = [int(s) for s in (round_paifu.get("scores_start") or [25000, 25000, 25000, 25000])]
        dora_inds = round_paifu.get("dora_indicators") or [0]
        init_hands = round_paifu.get("initial_hands") or [[], [], [], []]
        tehais = [
            [tile136_to_mjai(int(t)) for t in sorted(init_hands[s])] if s == viewer_seat else ["?"] * len(init_hands[s])
            for s in range(4)
        ]

        buffer: List[Dict[str, Any]] = [
            {"type": "start_game"},
            {
                "type": "start_kyoku",
                "bakaze": bakaze,
                "dora_marker": tile136_to_mjai(int(dora_inds[0])),
                "kyoku": kyoku_num,
                "honba": honba,
                "kyotaku": kyotaku,
                "oya": oya,
                "scores": scores_start,
                "tehais": tehais,
            },
        ]

        pending_reach_actor: Optional[int] = None
        viewer_turn_idx = 0
        raw_events = round_paifu.get("events") or []

        for ev in raw_events:
            etype = ev.get("type")
            if pending_reach_actor is not None and etype not in ("hora",):
                buffer.append({"type": "reach_accepted", "actor": pending_reach_actor})
                pending_reach_actor = None

            if etype == "dahai" and int(ev["seat"]) == viewer_seat:
                # viewer_seat の打牌直前で推論を実行し、その巡の評価を保存
                viewer_turn_idx += 1
                if buffer:
                    if len(buffer) > 1:
                        session.feed(buffer[:-1], with_outcome=False)
                        raw = session.feed(buffer[-1], with_outcome=True)
                    else:
                        raw = session.feed(buffer, with_outcome=True)
                    buffer.clear()
                    parsed = parse_miai_step_result(raw, actual_key, bot_id)
                    if parsed.get("discard_by_key"):
                        results_by_turn[viewer_turn_idx] = parsed
                if ev.get("is_riichi"):
                    buffer.append({"type": "reach", "actor": viewer_seat})
                    pending_reach_actor = viewer_seat
                buffer.append({
                    "type": "dahai",
                    "actor": viewer_seat,
                    "pai": tile136_to_mjai(int(ev["tile136"])),
                    "tsumogiri": bool(ev.get("is_tsumogiri", False)),
                })
            elif etype == "tsumo":
                actor = int(ev["seat"])
                pai = tile136_to_mjai(int(ev["tile136"])) if actor == viewer_seat else "?"
                buffer.append({"type": "tsumo", "actor": actor, "pai": pai})
            elif etype == "dahai":
                actor = int(ev["seat"])
                if ev.get("is_riichi"):
                    buffer.append({"type": "reach", "actor": actor})
                    pending_reach_actor = actor
                buffer.append({
                    "type": "dahai",
                    "actor": actor,
                    "pai": tile136_to_mjai(int(ev["tile136"])),
                    "tsumogiri": bool(ev.get("is_tsumogiri", False)),
                })
            elif etype in ("pon", "chi", "daiminkan"):
                buffer.append({
                    "type": etype,
                    "actor": int(ev["seat"]),
                    "target": int(ev["from_seat"]),
                    "pai": tile136_to_mjai(int(ev["called_tile136"])),
                    "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
                })
            elif etype == "ankan":
                buffer.append({
                    "type": "ankan",
                    "actor": int(ev["seat"]),
                    "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
                })
            elif etype == "kakan":
                buffer.append({
                    "type": "kakan",
                    "actor": int(ev["seat"]),
                    "pai": tile136_to_mjai(int(ev["tile136"])),
                    "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
                })
            elif etype == "dora":
                buffer.append({
                    "type": "dora",
                    "dora_marker": tile136_to_mjai(int(ev["indicator136"])),
                })
    except Exception:
        pass
    finally:
        try:
            session.close()
        except Exception:
            pass
    return results_by_turn


def _build_review_turn_chunks(
    round_paifu: Dict[str, Any],
    viewer_seat: int,
) -> List[Tuple[int, List[Dict[str, Any]]]]:
    """牌譜の1局を viewer_seat の各打牌直前までの MJAI チャンク列へ分割する"""
    kyoku_idx = int(round_paifu.get("kyoku_index", 0))
    bakaze = WIND_CHARS[min(3, kyoku_idx // 4)]
    kyoku_num = (kyoku_idx % 4) + 1
    oya = int(round_paifu.get("dealer_seat", 0))
    honba = int(round_paifu.get("honba", 0))
    kyotaku = int(round_paifu.get("riichi_sticks", 0))
    scores_start = [int(s) for s in (round_paifu.get("scores_start") or [25000, 25000, 25000, 25000])]
    dora_inds = round_paifu.get("dora_indicators") or [0]
    init_hands = round_paifu.get("initial_hands") or [[], [], [], []]
    tehais = [
        [tile136_to_mjai(int(t)) for t in sorted(init_hands[s])] if s == viewer_seat else ["?"] * len(init_hands[s])
        for s in range(4)
    ]
    buffer: List[Dict[str, Any]] = [
        {"type": "start_game"},
        {
            "type": "start_kyoku",
            "bakaze": bakaze,
            "dora_marker": tile136_to_mjai(int(dora_inds[0])),
            "kyoku": kyoku_num,
            "honba": honba,
            "kyotaku": kyotaku,
            "oya": oya,
            "scores": scores_start,
            "tehais": tehais,
        },
    ]
    chunks: List[Tuple[int, List[Dict[str, Any]]]] = []
    pending_reach_actor: Optional[int] = None
    viewer_turn_idx = 0
    for ev in round_paifu.get("events") or []:
        etype = ev.get("type")
        if pending_reach_actor is not None and etype not in ("hora",):
            buffer.append({"type": "reach_accepted", "actor": pending_reach_actor})
            pending_reach_actor = None
        if etype == "dahai" and int(ev["seat"]) == viewer_seat:
            viewer_turn_idx += 1
            if buffer:
                chunks.append((viewer_turn_idx, list(buffer)))
                buffer.clear()
            if ev.get("is_riichi"):
                buffer.append({"type": "reach", "actor": viewer_seat})
                pending_reach_actor = viewer_seat
            buffer.append({
                "type": "dahai",
                "actor": viewer_seat,
                "pai": tile136_to_mjai(int(ev["tile136"])),
                "tsumogiri": bool(ev.get("is_tsumogiri", False)),
            })
        elif etype == "tsumo":
            actor = int(ev["seat"])
            pai = tile136_to_mjai(int(ev["tile136"])) if actor == viewer_seat else "?"
            buffer.append({"type": "tsumo", "actor": actor, "pai": pai})
        elif etype == "dahai":
            actor = int(ev["seat"])
            if ev.get("is_riichi"):
                buffer.append({"type": "reach", "actor": actor})
                pending_reach_actor = actor
            buffer.append({
                "type": "dahai",
                "actor": actor,
                "pai": tile136_to_mjai(int(ev["tile136"])),
                "tsumogiri": bool(ev.get("is_tsumogiri", False)),
            })
        elif etype in ("pon", "chi", "daiminkan"):
            buffer.append({
                "type": etype,
                "actor": int(ev["seat"]),
                "target": int(ev["from_seat"]),
                "pai": tile136_to_mjai(int(ev["called_tile136"])),
                "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
            })
        elif etype == "ankan":
            buffer.append({
                "type": "ankan",
                "actor": int(ev["seat"]),
                "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
            })
        elif etype == "kakan":
            buffer.append({
                "type": "kakan",
                "actor": int(ev["seat"]),
                "pai": tile136_to_mjai(int(ev["tile136"])),
                "consumed": [tile136_to_mjai(int(t)) for t in ev.get("consumed_tiles136", [])],
            })
        elif etype == "dora":
            buffer.append({
                "type": "dora",
                "dora_marker": tile136_to_mjai(int(ev["indicator136"])),
            })
    return chunks


def _review_round_web_sync(
    round_paifu: Dict[str, Any],
    viewer_seat: int,
    bot_id: str,
    east_only: bool,
) -> Dict[int, Dict[str, Any]]:
    results_by_turn: Dict[int, Dict[str, Any]] = {}
    try:
        chunks = _build_review_turn_chunks(round_paifu, viewer_seat)
        for idx, (turn_num, chunk) in enumerate(chunks):
            out_str = _WEB_BRIDGE.evalSeatDeltaSync(
                "review_tmp",
                int(viewer_seat),
                str(bot_id),
                bool(east_only),
                json.dumps(chunk, separators=(",", ":")),
                bool(idx == 0),
                True,
            )
            if out_str:
                parsed = parse_miai_step_result(json.loads(str(out_str)), "4p", bot_id)
                if parsed.get("discard_by_key"):
                    results_by_turn[turn_num] = parsed
    except Exception:
        pass
    return results_by_turn


# ==================== 単発スナップショット評価（何切る・牌効率・診断用） ====================

_SNAPSHOT_CACHE_LOCK = threading.Lock()
_SNAPSHOT_CACHE: "OrderedDict[Tuple[Any, ...], Optional[Dict[str, Any]]]" = OrderedDict()
_SNAPSHOT_CACHE_MAX = 256


def _run_tail_events(
    model: Any,
    actual_key: str,
    bot_id: str,
    viewer: int,
    events: List[Dict[str, Any]],
    tail_frames: int,
) -> Optional[Dict[str, Any]]:
    """
    合成MJAIイベント列のうち前半は状態更新のみ (apply_event_only) で高速スキップし、
    直近 tail_frames フレームのみを KV リングへ投入、最終フレームのみ outcome デコーダを実行する。
    """
    if np is None or not events:
        return None
    sess = model.new_mjai_session(seat=viewer, bot=bot_id, east_only=False, top_k=128)
    ring = model.new_ring()
    try:
        frames: List[Tuple[Any, Any]] = []
        keep_from = max(0, len(events) - max(2, tail_frames * 2 + 2))
        for idx, ev in enumerate(events):
            if idx < keep_from:
                sess.apply_event_only(ev)
            else:
                emitted, _, cells, mask = sess.apply_and_project(ev)
                if emitted and cells is not None and mask is not None:
                    frames.append((cells, mask))
        if not frames:
            return None
        frames = frames[-max(1, tail_frames):]
        if len(frames) > 1:
            c_pre = np.stack([f[0] for f in frames[:-1]])
            m_pre = np.stack([f[1] for f in frames[:-1]])
            model.advance(ring, c_pre, m_pre, with_outcome=False)
        c_last, m_last = frames[-1]
        out = model.advance(ring, c_last[None], m_last[None], with_outcome=True)
        raw = sess.format_external_result(
            out.logits[0], out.probabilities[0], m_last,
            frames_consumed=len(frames), is_live_write=False,
        )
        if out.outcome_temperature is not None and out.outcome_value_probs is not None:
            raw["temperature"] = float(out.outcome_temperature[0])
            raw["value_probs"] = out.outcome_value_probs[0].tolist()
        if out.outcome_tile_danger is not None:
            raw["tile_danger"] = {
                "physical_tiles": model.info.physical_tiles,
                "opponents": model.info.opponents,
                "classes": model.info.tile_danger_classes,
                "probs": out.outcome_tile_danger[0].reshape(-1).tolist(),
            }
        return parse_miai_step_result(raw, actual_key, bot_id)
    except Exception:
        return None
    finally:
        try:
            ring.close()
        except Exception:
            pass
        try:
            sess.close()
        except Exception:
            pass


def _score_list_for_situation(score_situation: str, seat_wind: int) -> List[int]:
    if score_situation == "leading":
        return [38000, 23000, 20000, 19000]
    if score_situation == "trailing":
        return [14000, 31000, 29000, 26000]
    if score_situation == "dealer_attack":
        return [27000, 25000, 24000, 24000]
    return [25000, 25000, 25000, 25000]


def _extract_opp_discards_mjai(opp: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    raw_d = opp.get("discards") or []
    for d in raw_d:
        if isinstance(d, int):
            out.append(tile136_to_mjai(d))
        elif isinstance(d, dict) and "id" in d:
            out.append(tile136_to_mjai(int(d["id"])))
    if not out:
        for s34 in opp.get("safe_tiles34") or []:
            t34 = int(s34)
            if 0 <= t34 < 34:
                out.append(tile34_aka_to_mjai(t34, False))
    return out


def evaluate_snapshot_with_miai(
    tiles136: List[int],
    dora_indicators136: Optional[List[int]] = None,
    visible34: Optional[List[int]] = None,
    opponents: Optional[List[Dict[str, Any]]] = None,
    round_wind: int = 0,
    seat_wind: int = 0,
    turn: int = 6,
    open_melds: Optional[List[Dict[str, Any]]] = None,
    score_situation: str = "flat",
    ai_style: str = "balanced",
    rule_profile: str = "last_avoid",
) -> Optional[Dict[str, Any]]:
    """
    何切る問題・牌効率ドリル・カスタム手牌・実力診断など、完全な対局履歴がない単発局面から
    合法なMJAIシーケンスを合成し、MIAI (Mikiri) で推論を実行して構造化結果を返す。
    """
    if not is_miai_available() or not tiles136:
        return None
    if len(tiles136) % 3 != 2:
        return None

    model_key, bot_id = ai_style_to_miai_bot(ai_style, rule_profile)
    use_web = is_web_miai_available()
    if use_web:
        actual_key, model = "4p", None
    else:
        actual_key, model = _RUNTIME.get_model(model_key)

    dora_inds = list(dora_indicators136 or [0])
    open_melds_list = list(open_melds or [])
    opps_list = list(opponents or [])

    # スナップショットLRUキャッシュ照会
    opp_sig = tuple(
        (
            str(o.get("name", "")),
            bool(o.get("is_riichi", False)),
            tuple(_extract_opp_discards_mjai(o)),
            len(o.get("melds") or []),
        )
        for o in opps_list[:3]
    )
    meld_sig = tuple(
        (str(m.get("type", "")), tuple(int(t["id"]) for t in (m.get("tiles") or [])))
        for m in open_melds_list
    )
    cache_key = (
        tuple(sorted(tiles136)),
        tuple(dora_inds),
        opp_sig,
        meld_sig,
        int(round_wind),
        int(seat_wind),
        int(turn),
        str(score_situation),
        actual_key,
        bot_id,
    )
    with _SNAPSHOT_CACHE_LOCK:
        if cache_key in _SNAPSHOT_CACHE:
            _SNAPSHOT_CACHE.move_to_end(cache_key)
            return _SNAPSHOT_CACHE[cache_key]

    # 座席配置: viewer = seat 0, oya = (0 - seat_wind) % 4
    viewer = 0
    oya = (0 - (seat_wind % 4)) % 4
    bakaze = WIND_CHARS[round_wind % 4]
    kyoku_num = 1
    scores = _score_list_for_situation(score_situation, seat_wind)

    # 残り山からダミー捨て牌用プールを作成（4枚制限を厳守）
    used_counts = [0] * 34
    for tid in tiles136:
        used_counts[tid // 4] += 1
    for d in dora_inds:
        used_counts[d // 4] += 1
    for m in open_melds_list:
        for mt in m.get("tiles", []):
            t34 = int(mt["tile34"])
            if 0 <= t34 < 34:
                used_counts[t34] += 1

    # 相手座席 (1, 2, 3) へ opponents を割り当て
    opp_by_seat: Dict[int, Dict[str, Any]] = {}
    used_seats = set()
    for idx, opp in enumerate(opps_list[:3]):
        s_raw = opp.get("seat")
        if isinstance(s_raw, int) and s_raw in (1, 2, 3) and s_raw not in used_seats:
            target_seat = s_raw
        else:
            # 名前から推定（「対家」「下家」「上家」「親」など）
            name = str(opp.get("name", ""))
            if "下家" in name and 1 not in used_seats:
                target_seat = 1
            elif "対家" in name and 2 not in used_seats:
                target_seat = 2
            elif "上家" in name and 3 not in used_seats:
                target_seat = 3
            elif "親" in name and oya in (1, 2, 3) and oya not in used_seats:
                target_seat = oya
            else:
                target_seat = next(s for s in (2, 1, 3) if s not in used_seats)
        used_seats.add(target_seat)
        opp_by_seat[target_seat] = opp

    opp_rivers: Dict[int, List[str]] = {1: [], 2: [], 3: []}
    opp_is_riichi: Dict[int, bool] = {1: False, 2: False, 3: False}
    for s, opp in opp_by_seat.items():
        opp_rivers[s] = _extract_opp_discards_mjai(opp)
        opp_is_riichi[s] = bool(opp.get("is_riichi", False))
        for pai in opp_rivers[s]:
            t34, _ = mjai_to_tile34_aka(pai)
            if 0 <= t34 < 34:
                used_counts[t34] += 1

    # ダミー捨て牌候補（字牌→19牌→端寄り牌の順で手牌と干渉しにくい牌を使用）
    dummy_order = [
        30, 29, 28, 27, 31, 32, 33,
        0, 8, 9, 17, 18, 26,
        1, 7, 10, 16, 19, 25,
        2, 6, 11, 15, 20, 24,
        3, 5, 12, 14, 21, 23,
        4, 13, 22,
    ]
    dummy_pool: List[str] = []
    for t34 in dummy_order:
        rem = max(0, 4 - used_counts[t34])
        for _ in range(rem):
            dummy_pool.append(tile34_aka_to_mjai(t34, False))

    def pop_dummy() -> str:
        if dummy_pool:
            return dummy_pool.pop(0)
        return "N"

    # 副露がある場合は配牌13枚に副露消費牌も含める
    # ただし単純化＆確実性のため、副露あり局面でも viewer の開いた面子を再現する
    hand_sorted = sorted(tiles136)
    drawn_tid = hand_sorted[-1]
    remaining_hand = hand_sorted[:-1]  # 13 - 3*melds 枚

    # 副露再構築用リスト
    viewer_melds_to_play: List[Dict[str, Any]] = []
    init_viewer_tiles: List[str] = [tile136_to_mjai(t) for t in remaining_hand]
    for m in open_melds_list:
        mtype = m.get("type", "")
        mtiles = m.get("tiles") or []
        if mtype in ("pon", "chi") and len(mtiles) >= 3:
            called_t = m.get("called_tile") or mtiles[0]
            called_id = int(called_t["id"])
            consumed_ids = [int(t["id"]) for t in mtiles if int(t["id"]) != called_id][:2]
            if len(consumed_ids) == 2:
                for cid in consumed_ids:
                    init_viewer_tiles.append(tile136_to_mjai(cid))
                viewer_melds_to_play.append({
                    "type": mtype,
                    "pai": tile136_to_mjai(called_id),
                    "consumed": [tile136_to_mjai(cid) for cid in consumed_ids],
                })
        elif mtype == "ankan" and len(mtiles) == 4:
            consumed_ids = [int(t["id"]) for t in mtiles]
            # 暗槓は3枚を配牌に、1枚をツモとして実行
            for cid in consumed_ids[:3]:
                init_viewer_tiles.append(tile136_to_mjai(cid))
            viewer_melds_to_play.append({
                "type": "ankan",
                "draw": tile136_to_mjai(consumed_ids[3]),
                "consumed": [tile136_to_mjai(cid) for cid in consumed_ids],
            })
        elif mtype in ("daiminkan", "kakan") and len(mtiles) >= 4:
            called_t = m.get("called_tile") or mtiles[0]
            called_id = int(called_t["id"])
            consumed_ids = [int(t["id"]) for t in mtiles if int(t["id"]) != called_id][:3]
            if len(consumed_ids) == 3:
                for cid in consumed_ids:
                    init_viewer_tiles.append(tile136_to_mjai(cid))
                viewer_melds_to_play.append({
                    "type": "daiminkan",
                    "pai": tile136_to_mjai(called_id),
                    "consumed": [tile136_to_mjai(cid) for cid in consumed_ids],
                })

    # 配牌枚数が13枚ちょうどになるように安全チェック
    if len(init_viewer_tiles) != 13:
        return None

    events: List[Dict[str, Any]] = [
        {"type": "start_game"},
        {
            "type": "start_kyoku",
            "bakaze": bakaze,
            "dora_marker": tile136_to_mjai(dora_inds[0]),
            "kyoku": kyoku_num,
            "honba": 0,
            "kyotaku": 0,
            "oya": oya,
            "scores": scores,
            "tehais": [
                init_viewer_tiles,
                ["?"] * 13,
                ["?"] * 13,
                ["?"] * 13,
            ],
        },
    ]

    # 追加カンドラ表示牌があれば登録
    for extra_d in dora_inds[1:5]:
        events.append({"type": "dora", "dora_marker": tile136_to_mjai(extra_d)})

    # 進行巡数を決定（相手河の最大長と指定 turn の大きい方、ただし山残り整合のため上限14）
    max_opp_len = max((len(r) for r in opp_rivers.values()), default=0)
    target_rounds = max(0, min(14, max(turn - 1, max_opp_len, len(viewer_melds_to_play))))

    # 各相手のリバーを target_rounds 分にパディング（実捨て牌を後ろに配置して直近リーチが正確になるように）
    opp_padded: Dict[int, List[str]] = {}
    for s in (1, 2, 3):
        real_r = list(opp_rivers[s])
        if len(real_r) < target_rounds:
            pad = [pop_dummy() for _ in range(target_rounds - len(real_r))]
            opp_padded[s] = pad + real_r
        else:
            opp_padded[s] = real_r[:target_rounds]

    # 親から時計回りに target_rounds 周＋最後に viewer (seat 0) のツモまで進行
    opp_idx = {1: 0, 2: 0, 3: 0}
    opp_riichi_done = {1: False, 2: False, 3: False}
    meld_cursor = 0

    def emit_opp_turn(seat: int, is_last_cycle: bool) -> None:
        idx = opp_idx[seat]
        opp_idx[seat] = idx + 1
        pai = opp_padded[seat][idx] if idx < len(opp_padded[seat]) else pop_dummy()
        events.append({"type": "tsumo", "actor": seat, "pai": "?"})
        # リーチ者は最後の打牌でリーチ宣言
        should_riichi = (
            opp_is_riichi[seat]
            and not opp_riichi_done[seat]
            and (idx + 1 >= len(opp_padded[seat]) or is_last_cycle)
        )
        if should_riichi:
            events.append({"type": "reach", "actor": seat})
            events.append({"type": "dahai", "actor": seat, "pai": pai, "tsumogiri": False})
            events.append({"type": "reach_accepted", "actor": seat})
            opp_riichi_done[seat] = True
        else:
            events.append({"type": "dahai", "actor": seat, "pai": pai, "tsumogiri": False})

    # まず親から seat 0 の直前までの初回半周（oya != 0 の場合）
    cur = oya
    if target_rounds > 0:
        for cyc in range(target_rounds):
            is_last = (cyc == target_rounds - 1)
            for _ in range(4):
                if cur == viewer:
                    # viewerの副露が残っていれば暗槓または通常ツモ切り
                    if meld_cursor < len(viewer_melds_to_play) and viewer_melds_to_play[meld_cursor]["type"] == "ankan":
                        vm = viewer_melds_to_play[meld_cursor]
                        meld_cursor += 1
                        events.append({"type": "tsumo", "actor": viewer, "pai": vm["draw"]})
                        events.append({"type": "ankan", "actor": viewer, "consumed": vm["consumed"]})
                        dp = pop_dummy()
                        events.append({"type": "tsumo", "actor": viewer, "pai": dp})
                        events.append({"type": "dahai", "actor": viewer, "pai": dp, "tsumogiri": True})
                    else:
                        dp = pop_dummy()
                        events.append({"type": "tsumo", "actor": viewer, "pai": dp})
                        events.append({"type": "dahai", "actor": viewer, "pai": dp, "tsumogiri": True})
                else:
                    # もし上家(seat 3)の番で viewer に未処理の chi/pon/daiminkan があれば鳴かせる
                    if cur == 3 and meld_cursor < len(viewer_melds_to_play) and viewer_melds_to_play[meld_cursor]["type"] in ("pon", "chi", "daiminkan"):
                        vm = viewer_melds_to_play[meld_cursor]
                        meld_cursor += 1
                        events.append({"type": "tsumo", "actor": 3, "pai": "?"})
                        events.append({"type": "dahai", "actor": 3, "pai": vm["pai"], "tsumogiri": False})
                        events.append({
                            "type": vm["type"],
                            "actor": viewer,
                            "target": 3,
                            "pai": vm["pai"],
                            "consumed": vm["consumed"],
                        })
                        if vm["type"] == "daiminkan":
                            dp = pop_dummy()
                            events.append({"type": "tsumo", "actor": viewer, "pai": dp})
                            events.append({"type": "dahai", "actor": viewer, "pai": dp, "tsumogiri": True})
                        else:
                            # ポン・チー後は手牌からダミーを切れないのでここは鳴き前の枚数整合を保つため
                            # init_viewer_tilesにダミーを混ぜずに済むよう、鳴いた直後はツモ→切りスキップせず1枚不要牌が必要。
                            # ※ 下の安全ガードで副露ありスナップショットは専用パスで処理する。
                            pass
                    else:
                        emit_opp_turn(cur, is_last)
                cur = (cur + 1) % 4

    # もし cur != viewer なら viewer の直前まで他家を進める
    while cur != viewer:
        emit_opp_turn(cur, True)
        cur = (cur + 1) % 4

    # 副露ありスナップショットの正確な再現（上家から鳴いてダミー牌を切る形だと配牌に余剰牌が要るため、
    # 副露がある場合は配牌を最小構成で再構築）
    if viewer_melds_to_play:
        res = _evaluate_open_hand_snapshot(
            model=model,
            actual_key=actual_key,
            bot_id=bot_id,
            remaining_hand=remaining_hand,
            drawn_tid=drawn_tid,
            viewer_melds=viewer_melds_to_play,
            dora_inds=dora_inds,
            bakaze=bakaze,
            kyoku_num=kyoku_num,
            oya=oya,
            scores=scores,
            opp_padded=opp_padded,
            opp_is_riichi=opp_is_riichi,
            pop_dummy=pop_dummy,
        )
    else:
        # 最後に viewer が14枚目をツモ！
        events.append({"type": "tsumo", "actor": viewer, "pai": tile136_to_mjai(drawn_tid)})
        has_threat = any(opp_is_riichi.values()) or any(len(o.get("melds") or []) >= 1 for o in opps_list)
        tail = 6 if has_threat else 2
        if use_web:
            res = _run_tail_events_web_sync(actual_key, bot_id, viewer, events, tail_frames=tail)
        else:
            res = _run_tail_events(model, actual_key, bot_id, viewer, events, tail_frames=tail)

    with _SNAPSHOT_CACHE_LOCK:
        _SNAPSHOT_CACHE[cache_key] = res
        while len(_SNAPSHOT_CACHE) > _SNAPSHOT_CACHE_MAX:
            _SNAPSHOT_CACHE.popitem(last=False)
    return res


def _run_tail_events_web_sync(
    actual_key: str,
    bot_id: str,
    viewer: int,
    events: List[Dict[str, Any]],
    tail_frames: int,
) -> Optional[Dict[str, Any]]:
    if not is_web_miai_available() or not events:
        return None
    try:
        out_str = _WEB_BRIDGE.evalTailEventsSync(
            int(viewer),
            str(bot_id),
            False,
            json.dumps(events, separators=(",", ":")),
            int(tail_frames),
            True,
        )
        if not out_str:
            return None
        return parse_miai_step_result(json.loads(str(out_str)), actual_key, bot_id)
    except Exception:
        return None


async def precompute_snapshot_webgpu(
    tiles136: List[int],
    dora_indicators136: Optional[List[int]] = None,
    opponents: Optional[List[Dict[str, Any]]] = None,
    round_wind: int = 0,
    seat_wind: int = 0,
    turn: int = 6,
    open_melds: Optional[List[Dict[str, Any]]] = None,
    score_situation: str = "flat",
    ai_style: str = "balanced",
    rule_profile: str = "last_avoid",
) -> Optional[Dict[str, Any]]:
    """
    WebGPU (非同期) で単発スナップショットを事前推論し _SNAPSHOT_CACHE へ格納する。
    直後の同期 evaluate_hand_with_ai が 0ms キャッシュヒットする。
    """
    if not is_webgpu_active() or not tiles136 or len(tiles136) % 3 != 2:
        return None
    _, bot_id = ai_style_to_miai_bot(ai_style, rule_profile)
    actual_key = "4p"
    dora_inds = list(dora_indicators136 or [0])
    open_melds_list = list(open_melds or [])
    opps_list = list(opponents or [])

    opp_sig = tuple(
        (
            str(o.get("name", "")),
            bool(o.get("is_riichi", False)),
            tuple(_extract_opp_discards_mjai(o)),
            len(o.get("melds") or []),
        )
        for o in opps_list[:3]
    )
    meld_sig = tuple(
        (str(m.get("type", "")), tuple(int(t["id"]) for t in (m.get("tiles") or [])))
        for m in open_melds_list
    )
    cache_key = (
        tuple(sorted(tiles136)),
        tuple(dora_inds),
        opp_sig,
        meld_sig,
        int(round_wind),
        int(seat_wind),
        int(turn),
        str(score_situation),
        actual_key,
        bot_id,
    )
    with _SNAPSHOT_CACHE_LOCK:
        if cache_key in _SNAPSHOT_CACHE:
            _SNAPSHOT_CACHE.move_to_end(cache_key)
            return _SNAPSHOT_CACHE[cache_key]

    # 簡易門前スナップショット用イベント合成（副露ありは同期WASMへ任せる）
    if open_melds_list:
        return None

    viewer = 0
    oya = (0 - (seat_wind % 4)) % 4
    bakaze = WIND_CHARS[round_wind % 4]
    scores = _score_list_for_situation(score_situation, seat_wind)
    used_counts = [0] * 34
    for tid in tiles136:
        used_counts[tid // 4] += 1
    for d in dora_inds:
        used_counts[d // 4] += 1

    opp_rivers: Dict[int, List[str]] = {1: [], 2: [], 3: []}
    opp_is_riichi: Dict[int, bool] = {1: False, 2: False, 3: False}
    used_seats = set()
    for opp in opps_list[:3]:
        s_raw = opp.get("seat")
        if isinstance(s_raw, int) and s_raw in (1, 2, 3) and s_raw not in used_seats:
            ts = s_raw
        else:
            name = str(opp.get("name", ""))
            if "下家" in name and 1 not in used_seats:
                ts = 1
            elif "対家" in name and 2 not in used_seats:
                ts = 2
            elif "上家" in name and 3 not in used_seats:
                ts = 3
            elif "親" in name and oya in (1, 2, 3) and oya not in used_seats:
                ts = oya
            else:
                ts = next(s for s in (2, 1, 3) if s not in used_seats)
        used_seats.add(ts)
        opp_rivers[ts] = _extract_opp_discards_mjai(opp)
        opp_is_riichi[ts] = bool(opp.get("is_riichi", False))
        for pai in opp_rivers[ts]:
            t34, _ = mjai_to_tile34_aka(pai)
            if 0 <= t34 < 34:
                used_counts[t34] += 1

    dummy_order = [
        30, 29, 28, 27, 31, 32, 33,
        0, 8, 9, 17, 18, 26,
        1, 7, 10, 16, 19, 25,
        2, 6, 11, 15, 20, 24,
        3, 5, 12, 14, 21, 23,
        4, 13, 22,
    ]
    dummy_pool = [
        tile34_aka_to_mjai(t34, False)
        for t34 in dummy_order
        for _ in range(max(0, 4 - used_counts[t34]))
    ]

    def pop_dummy() -> str:
        return dummy_pool.pop(0) if dummy_pool else "N"

    hand_sorted = sorted(tiles136)
    drawn_tid = hand_sorted[-1]
    init_viewer_tiles = [tile136_to_mjai(t) for t in hand_sorted[:-1]]
    if len(init_viewer_tiles) != 13:
        return None

    events: List[Dict[str, Any]] = [
        {"type": "start_game"},
        {
            "type": "start_kyoku",
            "bakaze": bakaze,
            "dora_marker": tile136_to_mjai(dora_inds[0]),
            "kyoku": 1,
            "honba": 0,
            "kyotaku": 0,
            "oya": oya,
            "scores": scores,
            "tehais": [init_viewer_tiles, ["?"] * 13, ["?"] * 13, ["?"] * 13],
        },
    ]
    for extra_d in dora_inds[1:5]:
        events.append({"type": "dora", "dora_marker": tile136_to_mjai(extra_d)})

    max_opp_len = max((len(r) for r in opp_rivers.values()), default=0)
    target_rounds = max(0, min(14, max(turn - 1, max_opp_len)))
    opp_padded: Dict[int, List[str]] = {}
    for s in (1, 2, 3):
        real_r = list(opp_rivers[s])
        opp_padded[s] = ([pop_dummy() for _ in range(target_rounds - len(real_r))] + real_r) if len(real_r) < target_rounds else real_r[:target_rounds]
    opp_idx = {1: 0, 2: 0, 3: 0}
    opp_riichi_done = {1: False, 2: False, 3: False}

    def emit_opp(seat: int, is_last: bool) -> None:
        idx = opp_idx[seat]
        opp_idx[seat] = idx + 1
        pai = opp_padded[seat][idx] if idx < len(opp_padded[seat]) else pop_dummy()
        events.append({"type": "tsumo", "actor": seat, "pai": "?"})
        if opp_is_riichi[seat] and not opp_riichi_done[seat] and (idx + 1 >= len(opp_padded[seat]) or is_last):
            events.append({"type": "reach", "actor": seat})
            events.append({"type": "dahai", "actor": seat, "pai": pai, "tsumogiri": False})
            events.append({"type": "reach_accepted", "actor": seat})
            opp_riichi_done[seat] = True
        else:
            events.append({"type": "dahai", "actor": seat, "pai": pai, "tsumogiri": False})

    cur = oya
    for cyc in range(target_rounds):
        is_last = (cyc == target_rounds - 1)
        for _ in range(4):
            if cur == viewer:
                dp = pop_dummy()
                events.append({"type": "tsumo", "actor": viewer, "pai": dp})
                events.append({"type": "dahai", "actor": viewer, "pai": dp, "tsumogiri": True})
            else:
                emit_opp(cur, is_last)
            cur = (cur + 1) % 4
    while cur != viewer:
        emit_opp(cur, True)
        cur = (cur + 1) % 4
    events.append({"type": "tsumo", "actor": viewer, "pai": tile136_to_mjai(drawn_tid)})

    has_threat = any(opp_is_riichi.values()) or any(len(o.get("melds") or []) >= 1 for o in opps_list)
    tail = 6 if has_threat else 2
    try:
        out_str = await _WEB_BRIDGE.evalTailEventsAsync(
            viewer, str(bot_id), False, json.dumps(events, separators=(",", ":")), tail, True
        )
        if not out_str:
            return None
        res = parse_miai_step_result(json.loads(str(out_str)), actual_key, bot_id)
        with _SNAPSHOT_CACHE_LOCK:
            _SNAPSHOT_CACHE[cache_key] = res
            while len(_SNAPSHOT_CACHE) > _SNAPSHOT_CACHE_MAX:
                _SNAPSHOT_CACHE.popitem(last=False)
        return res
    except Exception:
        return None


def _evaluate_open_hand_snapshot(
    model: Any,
    actual_key: str,
    bot_id: str,
    remaining_hand: List[int],
    drawn_tid: int,
    viewer_melds: List[Dict[str, Any]],
    dora_inds: List[int],
    bakaze: str,
    kyoku_num: int,
    oya: int,
    scores: List[int],
    opp_padded: Dict[int, List[str]],
    opp_is_riichi: Dict[int, bool],
    pop_dummy: Any,
) -> Optional[Dict[str, Any]]:
    """副露済み単発手牌スナップショットを合法MJAIストリームとして再現しMIAIで推論する"""
    viewer = 0
    # ポン/チー1回につき消費2枚＋打牌1枚＝配牌から3枚減るため、打牌用のダミー牌を配牌に含めておく
    call_dummies: List[str] = []
    init_tiles: List[str] = [tile136_to_mjai(t) for t in remaining_hand]
    for vm in viewer_melds:
        if vm["type"] in ("pon", "chi"):
            init_tiles.extend(vm["consumed"])
            d = pop_dummy()
            init_tiles.append(d)
            call_dummies.append(d)
        elif vm["type"] == "daiminkan":
            init_tiles.extend(vm["consumed"])
            call_dummies.append("")
        elif vm["type"] == "ankan":
            init_tiles.extend(vm["consumed"][:3])
            call_dummies.append("")

    if len(init_tiles) != 13:
        return None

    events: List[Dict[str, Any]] = [
        {"type": "start_game"},
        {
            "type": "start_kyoku",
            "bakaze": bakaze,
            "dora_marker": tile136_to_mjai(dora_inds[0]),
            "kyoku": kyoku_num,
            "honba": 0,
            "kyotaku": 0,
            "oya": oya,
            "scores": scores,
            "tehais": [init_tiles, ["?"] * 13, ["?"] * 13, ["?"] * 13],
        },
    ]
    for extra_d in dora_inds[1:5]:
        events.append({"type": "dora", "dora_marker": tile136_to_mjai(extra_d)})

    # まず親から席3まで進めてから副露を実行
    cur = oya
    while cur != 3:
        if cur == viewer:
            dp = pop_dummy()
            events.append({"type": "tsumo", "actor": viewer, "pai": dp})
            events.append({"type": "dahai", "actor": viewer, "pai": dp, "tsumogiri": True})
        else:
            events.append({"type": "tsumo", "actor": cur, "pai": "?"})
            events.append({"type": "dahai", "actor": cur, "pai": pop_dummy(), "tsumogiri": False})
        cur = (cur + 1) % 4

    for vm, cdummy in zip(viewer_melds, call_dummies):
        if vm["type"] in ("pon", "chi"):
            events.append({"type": "tsumo", "actor": 3, "pai": "?"})
            events.append({"type": "dahai", "actor": 3, "pai": vm["pai"], "tsumogiri": False})
            events.append({
                "type": vm["type"],
                "actor": viewer,
                "target": 3,
                "pai": vm["pai"],
                "consumed": vm["consumed"],
            })
            events.append({"type": "dahai", "actor": viewer, "pai": cdummy, "tsumogiri": False})
            for s in (1, 2):
                events.append({"type": "tsumo", "actor": s, "pai": "?"})
                events.append({"type": "dahai", "actor": s, "pai": pop_dummy(), "tsumogiri": False})
        elif vm["type"] == "daiminkan":
            events.append({"type": "tsumo", "actor": 3, "pai": "?"})
            events.append({"type": "dahai", "actor": 3, "pai": vm["pai"], "tsumogiri": False})
            events.append({
                "type": "daiminkan",
                "actor": viewer,
                "target": 3,
                "pai": vm["pai"],
                "consumed": vm["consumed"],
            })
            dp = pop_dummy()
            events.append({"type": "tsumo", "actor": viewer, "pai": dp})
            events.append({"type": "dahai", "actor": viewer, "pai": dp, "tsumogiri": True})
            for s in (1, 2):
                events.append({"type": "tsumo", "actor": s, "pai": "?"})
                events.append({"type": "dahai", "actor": s, "pai": pop_dummy(), "tsumogiri": False})
        elif vm["type"] == "ankan":
            events.append({"type": "tsumo", "actor": 3, "pai": "?"})
            events.append({"type": "dahai", "actor": 3, "pai": pop_dummy(), "tsumogiri": False})
            events.append({"type": "tsumo", "actor": viewer, "pai": vm["draw"]})
            events.append({"type": "ankan", "actor": viewer, "consumed": vm["consumed"]})
            dp = pop_dummy()
            events.append({"type": "tsumo", "actor": viewer, "pai": dp})
            events.append({"type": "dahai", "actor": viewer, "pai": dp, "tsumogiri": True})
            for s in (1, 2):
                events.append({"type": "tsumo", "actor": s, "pai": "?"})
                events.append({"type": "dahai", "actor": s, "pai": pop_dummy(), "tsumogiri": False})

    # 相手の河とリーチを反映
    max_r = max((len(r) for r in opp_padded.values()), default=0)
    riichi_done = {1: False, 2: False, 3: False}
    # cur は 3 の位置にいる
    events.append({"type": "tsumo", "actor": 3, "pai": "?"})
    last3 = opp_padded[3][-1] if opp_padded[3] else pop_dummy()
    if opp_is_riichi[3] and not riichi_done[3]:
        events.append({"type": "reach", "actor": 3})
        events.append({"type": "dahai", "actor": 3, "pai": last3, "tsumogiri": False})
        events.append({"type": "reach_accepted", "actor": 3})
        riichi_done[3] = True
    else:
        events.append({"type": "dahai", "actor": 3, "pai": last3, "tsumogiri": False})

    # 他家(1, 2)のリーチが未反映ならもう1周だけ回す
    if any(opp_is_riichi[s] and not riichi_done[s] for s in (1, 2)):
        dp = pop_dummy()
        events.append({"type": "tsumo", "actor": viewer, "pai": dp})
        events.append({"type": "dahai", "actor": viewer, "pai": dp, "tsumogiri": True})
        for s in (1, 2, 3):
            p = opp_padded[s][-1] if opp_padded[s] else pop_dummy()
            events.append({"type": "tsumo", "actor": s, "pai": "?"})
            if opp_is_riichi[s] and not riichi_done[s]:
                events.append({"type": "reach", "actor": s})
                events.append({"type": "dahai", "actor": s, "pai": p, "tsumogiri": False})
                events.append({"type": "reach_accepted", "actor": s})
                riichi_done[s] = True
            else:
                events.append({"type": "dahai", "actor": s, "pai": p, "tsumogiri": False})

    events.append({"type": "tsumo", "actor": viewer, "pai": tile136_to_mjai(drawn_tid)})
    has_threat = any(opp_is_riichi.values())
    tail = 6 if has_threat else 2
    if is_web_miai_available():
        return _run_tail_events_web_sync(actual_key, bot_id, viewer, events, tail_frames=tail)
    return _run_tail_events(model, actual_key, bot_id, viewer, events, tail_frames=tail)
