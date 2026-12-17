import random
import time
import uuid
from datetime import datetime
from typing import List, Dict, Optional, Any, Tuple
from mahjong.meld import Meld
from backend.tiles import (
    is_aka,
    tile136_to_dict,
    tile34_to_dict,
    tiles136_to_counts34,
    tiles136_to_hand_string,
    get_dora_tile34,
)
from backend.engine import (
    calculate_shanten,
    get_ukeire_for_13_tiles,
    evaluate_win_hand,
)
from backend.ai_brain import (
    RULE_PROFILES,
    normalize_rule_profile,
    evaluate_hand_with_ai,
    decide_ai_meld_call,
    decide_ai_self_kan,
    classify_decision_mistake,
    evaluate_user_meld_decision,
    evaluate_meld_options_for_coach,
    evaluate_self_kan_for_coach,
)
from backend.storage import record_match_round
from backend.paifu import (
    save_paifu_record,
    build_paifu_review_summary,
    compute_rule_rankings,
)
from backend.miai_engine import (
    MiaiTableManager,
    MIAI_BOT_META,
    is_miai_available,
    is_webgpu_active,
    get_miai_status,
    ai_style_to_miai_bot,
    rule_profile_to_miai_bot,
    mjai_to_tile34_aka,
    precompute_seat_webgpu,
)

WIND_NAMES = ["東", "南", "西", "北"]
STARTING_WIND_TO_DEALER = {
    "east": 0,   # 自分が東家 -> 親はseat 0
    "south": 3,  # 自分が南家 -> 親はseat 3(上家)
    "west": 2,   # 自分が西家 -> 親はseat 2(対家)
    "north": 1,  # 自分が北家 -> 親はseat 1(下家)
}
AI_CHARACTER_CATALOG: Dict[str, Dict[str, str]] = {
    "miai_a": {
        "key": "miai_a",
        "name": "MIAI-A (トップ取り)",
        "label": "トップ取り特化",
        "desc": MIAI_BOT_META["A"]["desc"],
    },
    "miai_b": {
        "key": "miai_b",
        "name": "MIAI-B (バランス)",
        "label": "バランス型",
        "desc": MIAI_BOT_META["B"]["desc"],
    },
    "miai_c": {
        "key": "miai_c",
        "name": "MIAI-C (ラス回避)",
        "label": "ラス回避特化",
        "desc": MIAI_BOT_META["C"]["desc"],
    },
    "miai_h": {
        "key": "miai_h",
        "name": "MIAI-H (ラス回避・H)",
        "label": "試験版ラス回避",
        "desc": MIAI_BOT_META["H"]["desc"],
    },
}
LEGACY_STYLE_MAP: Dict[str, str] = {
    "value_menzen": "miai_a",
    "balanced": "miai_b",
    "speed_furo": "miai_c",
}
AI_STYLE_KEYS = ["miai_a", "miai_b", "miai_c", "miai_h"]
SEAT_POS_LABELS = {0: "自家", 1: "下家", 2: "対家", 3: "上家"}


def _normalize_ai_style_key(val: Optional[str]) -> str:
    k = str(val or "").strip()
    if k in AI_CHARACTER_CATALOG:
        return k
    if k in LEGACY_STYLE_MAP:
        return LEGACY_STYLE_MAP[k]
    return "miai_b"


class LocalMatchGame:
    """
    雀魂ルール準拠・ローカルAI 3人との対局＆リアルタイムAI検討エンジン
    - 東風戦 / 半荘戦の選択
    - 開始自風選択（ランダム / 東 / 南 / 西 / 北）
    - 人間らしい3タイプのAI雀風（ポン・チー・暗槓・加槓・リーチ判断）
    - 天鳳6 JSON / MJAI JSONL / 雀神スタジオ詳細検討用の全巡牌譜記録
    """

    def __init__(self):
        self.match_mode: str = "tonpu"             # "tonpu" | "hanchan"
        self.rule_profile: str = "last_avoid"      # "last_avoid" | "top_prize"
        self.starting_wind_setting: str = "random" # "random" | "east" | "south" | "west" | "north"
        self.initial_dealer_seat: int = 0
        self.kyoku_index: int = 0                  # 0..3: 東1〜東4, 4..7: 南1〜南4
        self.round_wind: int = 0                   # 0: 東, 1: 南
        self.dealer_seat: int = 0                  # 0..3
        self.honba: int = 0
        self.riichi_sticks: int = 0
        self.scores: List[int] = [25000, 25000, 25000, 25000]
        # 初期状態はMIAIモデルをランダムに下家・対家・上家へ配置
        init_order = list(AI_STYLE_KEYS)
        random.shuffle(init_order)
        self.seat_ai_styles: Dict[int, str] = {
            1: init_order[0],
            2: init_order[1],
            3: init_order[2],
        }
        self._miai_table = MiaiTableManager()
        self.player_names: List[str] = ["あなた (自家)", "", "", ""]
        self._sync_player_names_from_styles()
        self.step_events: List[Dict[str, Any]] = []
        self.blind_mode: bool = False
        self.yakuman_mode: bool = False  # 戦績反映なしのドパガキ向け役満配牌モード
        self.yakuman_target_label: str = ""
        self.rule_options: Dict[str, bool] = {
            "hakoshita": False,                        # 箱下あり（マイナス点でもトビ終了せず続行）
            "double_yakuman_suuankou_daisuushii": True,  # 四暗刻単騎・大四喜をダブル役満扱い
            "double_yakuman_furiten_13_chuuren": True,   # フリテン国士13面・フリテン純正九蓮をダブル役満扱い
        }
        self.match_ended: bool = False
        self.match_summary: Optional[Dict[str, Any]] = None
        self.match_id: str = ""
        self.match_created_at: str = ""
        self.match_rounds_paifu: List[Dict[str, Any]] = []
        self.current_round_paifu: Optional[Dict[str, Any]] = None
        self.next_kyoku_index: int = 0
        self.next_honba: int = 0
        self.start_new_round(reset_match=True, match_mode="tonpu", starting_wind="east")

    def _sync_player_names_from_styles(self) -> None:
        self.player_names = ["あなた (自家)"]
        for seat in (1, 2, 3):
            st_key = _normalize_ai_style_key(self.seat_ai_styles.get(seat, "miai_b"))
            self.seat_ai_styles[seat] = st_key
            meta = AI_CHARACTER_CATALOG.get(st_key, AI_CHARACTER_CATALOG["miai_b"])
            self.player_names.append(f"{meta['name']} ({SEAT_POS_LABELS[seat]})")

    def _eval_seat_with_miai(self, seat: int, with_outcome: bool = False) -> Optional[Dict[str, Any]]:
        """現在局のステートフル MIAI セッションから指定座席の推論結果を取得する"""
        if not is_miai_available() or self.current_round_paifu is None:
            return None
        if seat == 0:
            model_key, bot_id = rule_profile_to_miai_bot(self.rule_profile)
        else:
            model_key, bot_id = ai_style_to_miai_bot(self.seat_ai_styles.get(seat, "miai_b"), self.rule_profile)
        return self._miai_table.evaluate_seat(
            round_paifu=self.current_round_paifu,
            seat=seat,
            model_key=model_key,
            bot_id=bot_id,
            east_only=(self.match_mode == "tonpu"),
            with_outcome=with_outcome,
        )

    def _pick_hand_tile_for_mjai(
        self,
        seat: int,
        pai: str,
        prefer_tsumogiri: bool = False,
    ) -> Optional[int]:
        """MJAI牌文字列に対応する手牌内の実136牌IDを選択する"""
        t34, aka = mjai_to_tile34_aka(pai)
        if t34 < 0:
            return None
        hand = self.hands[seat]
        exact = [tid for tid in hand if (tid // 4) == t34 and is_aka(tid) == aka]
        if not exact:
            exact = [tid for tid in hand if (tid // 4) == t34]
        if not exact:
            return None
        if prefer_tsumogiri and self.last_drawn_tile in exact:
            return self.last_drawn_tile
        if not prefer_tsumogiri and len(exact) > 1 and self.last_drawn_tile in exact:
            non_drawn = [tid for tid in exact if tid != self.last_drawn_tile]
            if non_drawn:
                return non_drawn[0]
        return exact[0]

    def _match_consumed_tiles_in_hand(self, seat: int, consumed_mjai: List[str]) -> Optional[List[int]]:
        """MJAI consumed 牌リストを手牌内の実136牌IDリストへ重複なく対応付ける"""
        pool = list(self.hands[seat])
        picked: List[int] = []
        for pai in consumed_mjai:
            t34, aka = mjai_to_tile34_aka(pai)
            if t34 < 0:
                return None
            match = next((tid for tid in pool if (tid // 4) == t34 and is_aka(tid) == aka), None)
            if match is None:
                match = next((tid for tid in pool if (tid // 4) == t34), None)
            if match is None:
                return None
            pool.remove(match)
            picked.append(match)
        return picked

    def export_snapshot(self) -> Dict[str, Any]:
        """対局中の完全な状態をJSONシリアライズ可能な辞書としてエクスポートする（誤リロード復旧用）"""
        return {
            "version": 1,
            "match_mode": self.match_mode,
            "rule_profile": self.rule_profile,
            "starting_wind_setting": self.starting_wind_setting,
            "initial_dealer_seat": self.initial_dealer_seat,
            "kyoku_index": self.kyoku_index,
            "round_wind": self.round_wind,
            "dealer_seat": self.dealer_seat,
            "honba": self.honba,
            "riichi_sticks": self.riichi_sticks,
            "scores": list(self.scores),
            "seat_ai_styles": {str(k): v for k, v in self.seat_ai_styles.items()},
            "player_names": list(self.player_names),
            "blind_mode": self.blind_mode,
            "yakuman_mode": self.yakuman_mode,
            "yakuman_target_label": self.yakuman_target_label,
            "rule_options": dict(self.rule_options),
            "match_ended": self.match_ended,
            "match_summary": self.match_summary,
            "match_id": self.match_id,
            "match_created_at": self.match_created_at,
            "match_rounds_paifu": self.match_rounds_paifu,
            "current_round_paifu": self.current_round_paifu,
            "next_kyoku_index": self.next_kyoku_index,
            "next_honba": self.next_honba,
            "dead_wall": list(self.dead_wall),
            "kan_count": self.kan_count,
            "dora_indicators": list(self.dora_indicators),
            "ura_indicators": list(self.ura_indicators),
            "live_wall": list(self.live_wall),
            "hands": [list(h) for h in self.hands],
            "discards": self.discards,
            "melds": self.melds,
            "is_riichi": list(self.is_riichi),
            "riichi_turn": list(self.riichi_turn),
            "furiten_temp": list(self.furiten_temp),
            "current_turn_seat": self.current_turn_seat,
            "turn_count": self.turn_count,
            "last_drawn_tile": self.last_drawn_tile,
            "last_discard_tile": self.last_discard_tile,
            "last_discard_seat": self.last_discard_seat,
            "phase": self.phase,
            "pending_call_options": self.pending_call_options,
            "round_result": self.round_result,
            "action_logs": list(self.action_logs),
            "user_turn_reviews": self.user_turn_reviews,
            "user_meld_reviews": self.user_meld_reviews,
            "_round_recorded": self._round_recorded,
        }

    def import_snapshot(self, snap: Dict[str, Any]) -> bool:
        """保存済みの対局スナップショットから完全な状態を復元する"""
        if not isinstance(snap, dict) or snap.get("version") != 1:
            return False
        hands = snap.get("hands")
        scores = snap.get("scores")
        if not isinstance(hands, list) or len(hands) != 4 or not isinstance(scores, list) or len(scores) != 4:
            return False
        try:
            self.match_mode = str(snap.get("match_mode", "tonpu"))
            self.rule_profile = normalize_rule_profile(snap.get("rule_profile", "last_avoid"))
            self.starting_wind_setting = str(snap.get("starting_wind_setting", "random"))
            self.initial_dealer_seat = int(snap.get("initial_dealer_seat", 0))
            self.kyoku_index = int(snap.get("kyoku_index", 0))
            self.round_wind = int(snap.get("round_wind", 0))
            self.dealer_seat = int(snap.get("dealer_seat", 0))
            self.honba = int(snap.get("honba", 0))
            self.riichi_sticks = int(snap.get("riichi_sticks", 0))
            self.scores = [int(s) for s in scores]
            raw_styles = snap.get("seat_ai_styles") or {}
            self.seat_ai_styles = {
                seat: _normalize_ai_style_key(raw_styles.get(str(seat), raw_styles.get(seat, "miai_b")))
                for seat in (1, 2, 3)
            }
            self._miai_table.reset_round()
            self._sync_player_names_from_styles()
            self.blind_mode = bool(snap.get("blind_mode", False))
            self.yakuman_mode = bool(snap.get("yakuman_mode", False))
            self.yakuman_target_label = str(snap.get("yakuman_target_label", ""))
            ro = snap.get("rule_options")
            if isinstance(ro, dict):
                self.rule_options.update({k: bool(v) for k, v in ro.items() if k in self.rule_options})
            self.match_ended = bool(snap.get("match_ended", False))
            self.match_summary = snap.get("match_summary")
            self.match_id = str(snap.get("match_id", ""))
            self.match_created_at = str(snap.get("match_created_at", ""))
            self.match_rounds_paifu = list(snap.get("match_rounds_paifu") or [])
            self.current_round_paifu = snap.get("current_round_paifu")
            self.next_kyoku_index = int(snap.get("next_kyoku_index", 0))
            self.next_honba = int(snap.get("next_honba", 0))
            self.dead_wall = [int(t) for t in (snap.get("dead_wall") or [])]
            self.kan_count = int(snap.get("kan_count", 0))
            self.dora_indicators = [int(t) for t in (snap.get("dora_indicators") or [])]
            self.ura_indicators = [int(t) for t in (snap.get("ura_indicators") or [])]
            self.live_wall = [int(t) for t in (snap.get("live_wall") or [])]
            self.hands = [[int(t) for t in h] for h in hands]
            self.discards = snap.get("discards") or [[], [], [], []]
            self.melds = snap.get("melds") or [[], [], [], []]
            self.is_riichi = [bool(x) for x in (snap.get("is_riichi") or [False, False, False, False])]
            self.riichi_turn = [int(x) for x in (snap.get("riichi_turn") or [-1, -1, -1, -1])]
            self.furiten_temp = [bool(x) for x in (snap.get("furiten_temp") or [False, False, False, False])]
            self.current_turn_seat = int(snap.get("current_turn_seat", 0))
            self.turn_count = int(snap.get("turn_count", 1))
            self.last_drawn_tile = int(snap["last_drawn_tile"]) if snap.get("last_drawn_tile") is not None else None
            self.last_discard_tile = int(snap["last_discard_tile"]) if snap.get("last_discard_tile") is not None else None
            self.last_discard_seat = int(snap["last_discard_seat"]) if snap.get("last_discard_seat") is not None else None
            self.phase = str(snap.get("phase", "wait_user_discard"))
            self.pending_call_options = snap.get("pending_call_options") or {}
            self.round_result = snap.get("round_result")
            self.action_logs = list(snap.get("action_logs") or [])
            self.user_turn_reviews = list(snap.get("user_turn_reviews") or [])
            self.user_meld_reviews = list(snap.get("user_meld_reviews") or [])
            self._round_recorded = bool(snap.get("_round_recorded", False))
            self.step_events = []
            return True
        except Exception:
            return False

    def set_ai_opponents(
        self,
        mode: Optional[str] = None,
        styles: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """対戦AIのラインナップをランダム配置または各席指定で変更する"""
        if mode == "shuffle":
            order = list(AI_STYLE_KEYS)
            random.shuffle(order)
            # 同じ並びにならないよう1回再シャッフルを試みる
            cur = [self.seat_ai_styles.get(1), self.seat_ai_styles.get(2), self.seat_ai_styles.get(3)]
            if order == cur:
                order = order[1:] + order[:1]
            self.seat_ai_styles = {1: order[0], 2: order[1], 3: order[2]}
        elif mode == "random_all":
            self.seat_ai_styles = {
                1: random.choice(AI_STYLE_KEYS),
                2: random.choice(AI_STYLE_KEYS),
                3: random.choice(AI_STYLE_KEYS),
            }
        elif styles and len(styles) >= 3:
            for idx, seat in enumerate((1, 2, 3)):
                val = str(styles[idx] or "random")
                if val in AI_CHARACTER_CATALOG or val in LEGACY_STYLE_MAP:
                    self.seat_ai_styles[seat] = _normalize_ai_style_key(val)
                else:
                    self.seat_ai_styles[seat] = random.choice(AI_STYLE_KEYS)

        self._sync_player_names_from_styles()
        return self.get_public_state()

    def set_blind_mode(self, enabled: bool) -> Dict[str, Any]:
        self.blind_mode = bool(enabled)
        return self.get_public_state()

    def set_rule_profile(self, rule_profile: str) -> Dict[str, Any]:
        self.rule_profile = normalize_rule_profile(rule_profile)
        return self.get_public_state()

    def set_match_rules(
        self,
        yakuman_mode: Optional[bool] = None,
        hakoshita: Optional[bool] = None,
        double_yakuman_suuankou_daisuushii: Optional[bool] = None,
        double_yakuman_furiten_13_chuuren: Optional[bool] = None,
    ) -> Dict[str, Any]:
        if yakuman_mode is not None:
            self.yakuman_mode = bool(yakuman_mode)
        if hakoshita is not None:
            self.rule_options["hakoshita"] = bool(hakoshita)
        if double_yakuman_suuankou_daisuushii is not None:
            self.rule_options["double_yakuman_suuankou_daisuushii"] = bool(double_yakuman_suuankou_daisuushii)
        if double_yakuman_furiten_13_chuuren is not None:
            self.rule_options["double_yakuman_furiten_13_chuuren"] = bool(double_yakuman_furiten_13_chuuren)
        return self.get_public_state()

    def _deal_yakuman_haipai_for_user(self, deck: List[int], dora_ind136: int) -> Tuple[List[int], List[int], str]:
        """
        ドパガキ向け役満配牌リセマラ処理：
        実在の136枚山（deck）から重複ゼロで、役満12種のいずれかまたは数え役満を
        非常に目指しやすい13枚配牌をプレイヤー（seat 0）へ構築し、(user_hand13, remaining_deck, target_label) を返す。
        """
        pool = list(deck)

        def pull_t34(t34: int, count: int) -> List[int]:
            taken: List[int] = []
            for tid in list(pool):
                if tid // 4 == t34:
                    pool.remove(tid)
                    taken.append(tid)
                    if len(taken) >= count:
                        break
            return taken

        def pull_specific(tids: List[int]) -> List[int]:
            taken: List[int] = []
            for tid in tids:
                if tid in pool:
                    pool.remove(tid)
                    taken.append(tid)
            return taken

        targets = [
            "国士無双",
            "四暗刻",
            "大三元",
            "小四喜",
            "大四喜",
            "字一色",
            "清老頭",
            "緑一色",
            "九蓮宝燈",
            "四槓子",
            "天和・地和チャンス",
            "数え役満（ドラ爆）",
        ]
        target = random.choice(targets)
        hand: List[int] = []

        if target == "国士無双":
            yaochu = [0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33]
            chosen = random.sample(yaochu, random.choice([10, 11]))
            for t in chosen:
                hand.extend(pull_t34(t, 1))
            # 1〜2枚はランダム対子化（13面待ちも通常国士も狙える）
            if len(hand) < 12 and random.random() < 0.45:
                hand.extend(pull_t34(random.choice(chosen), 1))

        elif target == "四暗刻":
            tiles_all = list(range(34))
            random.shuffle(tiles_all)
            # 暗刻2〜3組＋対子2組
            trip_cnt = random.choice([2, 3])
            for t in tiles_all[:trip_cnt]:
                hand.extend(pull_t34(t, 3))
            for t in tiles_all[trip_cnt:trip_cnt + 2]:
                if len(hand) + 2 <= 13:
                    hand.extend(pull_t34(t, 2))

        elif target == "大三元":
            dragons = [31, 32, 33]
            random.shuffle(dragons)
            # 2種は刻子または対子、残りも対子〜刻子（合計7〜8枚）
            counts = random.choice([[3, 3, 2], [3, 2, 2], [3, 3, 1]])
            for t, cnt in zip(dragons, counts):
                hand.extend(pull_t34(t, cnt))
            # 残りは良形ターツ
            s = random.choice([0, 9, 18])
            st = random.randint(1, 5)
            for off in (0, 1, 2):
                if len(hand) < 12:
                    hand.extend(pull_t34(s + st + off, 1))

        elif target == "小四喜":
            winds = [27, 28, 29, 30]
            random.shuffle(winds)
            counts = random.choice([[3, 3, 2, 1], [3, 2, 2, 2], [3, 2, 2, 1]])
            for t, cnt in zip(winds, counts):
                hand.extend(pull_t34(t, cnt))

        elif target == "大四喜":
            winds = [27, 28, 29, 30]
            random.shuffle(winds)
            counts = random.choice([[3, 3, 2, 2], [3, 2, 2, 2], [3, 3, 3, 1]])
            for t, cnt in zip(winds, counts):
                hand.extend(pull_t34(t, cnt))

        elif target == "字一色":
            honors = [27, 28, 29, 30, 31, 32, 33]
            random.shuffle(honors)
            for t in honors[:2]:
                hand.extend(pull_t34(t, 3))
            for t in honors[2:4]:
                hand.extend(pull_t34(t, 2))
            hand.extend(pull_t34(honors[4], 1))

        elif target == "清老頭":
            terms = [0, 8, 9, 17, 18, 26]
            random.shuffle(terms)
            for t in terms[:2]:
                hand.extend(pull_t34(t, 3))
            for t in terms[2:4]:
                hand.extend(pull_t34(t, 2))
            hand.extend(pull_t34(terms[4], 1))

        elif target == "緑一色":
            greens = [19, 20, 21, 23, 25, 32]  # 2s, 3s, 4s, 6s, 8s, 發
            random.shuffle(greens)
            hand.extend(pull_t34(32, random.choice([2, 3])))
            for t in [19, 20, 21]:
                hand.extend(pull_t34(t, 2))
            for t in [23, 25]:
                if len(hand) + 2 <= 12:
                    hand.extend(pull_t34(t, random.choice([1, 2])))

        elif target == "九蓮宝燈":
            base = random.choice([0, 9, 18])
            # 1と9を厚く＋2〜8を幅広く10〜11枚
            hand.extend(pull_t34(base + 0, random.choice([2, 3])))
            hand.extend(pull_t34(base + 8, random.choice([2, 3])))
            mids = list(range(1, 8))
            random.shuffle(mids)
            for m in mids[:6]:
                if len(hand) < 11:
                    hand.extend(pull_t34(base + m, 1))

        elif target == "四槓子":
            tiles_all = list(range(34))
            random.shuffle(tiles_all)
            # 3〜4枚持ちの刻子・槓子種を3組＋対子
            hand.extend(pull_t34(tiles_all[0], 4))
            hand.extend(pull_t34(tiles_all[1], 3))
            hand.extend(pull_t34(tiles_all[2], 3))
            hand.extend(pull_t34(tiles_all[3], 2))

        elif target == "天和・地和チャンス":
            # 1シャンテン（3面子＋良形1ターツ＋雀頭候補）の超高速メンゼン手
            suits = [0, 9, 18]
            random.shuffle(suits)
            for s in suits[:3]:
                st = random.randint(1, 5)
                for off in (0, 1, 2):
                    hand.extend(pull_t34(s + st + off, 1))
            pair_t = random.choice([suits[0] + 4, suits[1] + 4, 31, 32, 33])
            hand.extend(pull_t34(pair_t, 2))

        else:
            # 数え役満（ドラ爆）：ドラ表示牌のドラ3〜4枚＋赤ドラ3枚＋同色ホンイツ/清一色パーツ
            dora_t34 = get_dora_tile34(dora_ind136 // 4)
            hand.extend(pull_t34(dora_t34, 3))
            # 赤5m(16), 赤5p(52), 赤5s(88) を可能な限り引き込む
            hand.extend(pull_specific([16, 52, 88]))
            suit_base = (dora_t34 // 9) * 9 if dora_t34 < 27 else random.choice([0, 9, 18])
            cands = [suit_base + i for i in range(1, 8)]
            random.shuffle(cands)
            for t in cands:
                if len(hand) < 11:
                    hand.extend(pull_t34(t, 1))

        # 足りない分を山からランダム補充してちょうど13枚にする
        random.shuffle(pool)
        while len(hand) < 13 and pool:
            hand.append(pool.pop(0))

        return sorted(hand[:13]), pool, target

    def _is_menzen(self, seat: int) -> bool:
        """暗槓のみの副露であれば門前（リーチ可能）と判定する"""
        return not any(m.get("opened", True) for m in self.melds[seat])

    def _get_waiting_tiles34(self, counts34: List[int], melds_cnt: int) -> set:
        waits = set()
        for w in range(34):
            if counts34[w] < 4:
                counts34[w] += 1
                if calculate_shanten(counts34, melds_cnt) == -1:
                    waits.add(w)
                counts34[w] -= 1
        return waits

    def _can_riichi_ankan(self, seat: int, tile34: int) -> bool:
        """
        リーチ中の暗槓が日本麻雀ルール上合法か厳密判定する：
        1. 直前にツモった牌による暗槓であること（送りカン禁止）
        2. 暗槓の前後で待ち牌の集合が一切変わらないこと
        3. どの待ちで和了した際も、当該牌が順子の一部として解釈される面子構成変化がないこと
        """
        if self.last_drawn_tile is None or (self.last_drawn_tile // 4) != tile34:
            return False

        melds_cnt = len(self.melds[seat])
        hand_before = list(self.hands[seat])
        if self.last_drawn_tile in hand_before:
            hand_before.remove(self.last_drawn_tile)
        else:
            return False

        before_c34 = tiles136_to_counts34(hand_before)
        if before_c34[tile34] != 3:
            return False

        before_waits = self._get_waiting_tiles34(before_c34, melds_cnt)
        if not before_waits:
            return False

        after_c34 = tiles136_to_counts34(self.hands[seat])
        if after_c34[tile34] < 4:
            return False
        after_c34[tile34] -= 4
        after_waits = self._get_waiting_tiles34(after_c34, melds_cnt + 1)

        if after_waits != before_waits:
            return False

        # 数牌の場合：待ち牌で和了した手牌に「tile34を含む順子」を切り出しても和了形が成立するなら面子構成変化あり（不可）
        if tile34 < 27:
            suit_base = (tile34 // 9) * 9
            idx_in_suit = tile34 % 9
            seq_starts = [s for s in (idx_in_suit - 2, idx_in_suit - 1, idx_in_suit) if 0 <= s <= 6]
            for w in before_waits:
                test_c34 = list(before_c34)
                test_c34[w] += 1
                for st in seq_starts:
                    a, b, c = suit_base + st, suit_base + st + 1, suit_base + st + 2
                    if test_c34[a] >= 1 and test_c34[b] >= 1 and test_c34[c] >= 1:
                        test_c34[a] -= 1
                        test_c34[b] -= 1
                        test_c34[c] -= 1
                        if calculate_shanten(test_c34, melds_cnt + 1) == -1:
                            return False
                        test_c34[a] += 1
                        test_c34[b] += 1
                        test_c34[c] += 1

        return True

    def _max_kyoku(self) -> int:
        return 4 if self.match_mode == "tonpu" else 8

    def _round_label_from_index(self, kyoku_idx: int) -> str:
        w = min(3, kyoku_idx // 4)
        k = (kyoku_idx % 4) + 1
        return f"{WIND_NAMES[w]}{k}局"

    def _infer_score_situation(self, seat: int) -> str:
        my_score = self.scores[seat]
        max_other = max(self.scores[p] for p in range(4) if p != seat)
        min_other = min(self.scores[p] for p in range(4) if p != seat)
        is_late_match = self.kyoku_index >= (self._max_kyoku() - 2)
        if (my_score - max_other >= 7000 and is_late_match) or (my_score >= 36000 and my_score > max_other + 5000):
            return "leading"
        if (min_other - my_score >= 5000 and is_late_match) or (my_score <= 18000 and my_score < min_other):
            return "trailing"
        if seat == self.dealer_seat:
            return "dealer_attack"
        return "flat"

    def _resolve_initial_dealer(self, starting_wind: str) -> int:
        if starting_wind in STARTING_WIND_TO_DEALER:
            return STARTING_WIND_TO_DEALER[starting_wind]
        return random.choice([0, 1, 2, 3])

    def start_new_round(
        self,
        reset_match: bool = False,
        match_mode: Optional[str] = None,
        starting_wind: Optional[str] = None,
        rule_profile: Optional[str] = None,
        yakuman_mode: Optional[bool] = None,
        _auto_advance: bool = True,
    ) -> Dict[str, Any]:
        if match_mode in ("tonpu", "hanchan"):
            self.match_mode = match_mode
        if starting_wind in ("random", "east", "south", "west", "north"):
            self.starting_wind_setting = starting_wind
        if rule_profile in ("last_avoid", "top_prize"):
            self.rule_profile = rule_profile
        if yakuman_mode is not None:
            self.yakuman_mode = bool(yakuman_mode)

        if reset_match or self.match_ended:
            self.initial_dealer_seat = self._resolve_initial_dealer(self.starting_wind_setting)
            self.kyoku_index = 0
            self.next_kyoku_index = 0
            self.honba = 0
            self.next_honba = 0
            self.riichi_sticks = 0
            self.scores = [25000, 25000, 25000, 25000]
            self.match_ended = False
            self.match_summary = None
            self.match_id = f"match_{int(time.time())}_{uuid.uuid4().hex[:6]}"
            self.match_created_at = datetime.now().strftime("%Y-%m-%d %H:%M")
            self.match_rounds_paifu = []
        else:
            self.kyoku_index = self.next_kyoku_index
            self.honba = self.next_honba

        self.round_wind = min(3, self.kyoku_index // 4)
        self.dealer_seat = (self.initial_dealer_seat + self.kyoku_index) % 4

        deck = list(range(136))
        random.shuffle(deck)

        # 王牌14枚を確保
        self.dead_wall = deck[:14]
        self.kan_count = 0
        self.dora_indicators = [self.dead_wall[0]]
        self.ura_indicators = [self.dead_wall[5]]
        self.live_wall = deck[14:]

        self.hands: List[List[int]] = [[], [], [], []]
        if self.yakuman_mode:
            # ドパガキ向け役満配牌リセマラ（実山から重複ゼロで高ポテンシャル配牌を配る）
            u_hand, rem_wall, y_label = self._deal_yakuman_haipai_for_user(self.live_wall, self.dora_indicators[0])
            self.hands[0] = u_hand
            self.live_wall = rem_wall
            self.yakuman_target_label = y_label
            for p in (1, 2, 3):
                self.hands[p] = sorted(self.live_wall[:13])
                self.live_wall = self.live_wall[13:]
        else:
            self.yakuman_target_label = ""
            for p in range(4):
                self.hands[p] = sorted(self.live_wall[:13])
                self.live_wall = self.live_wall[13:]

        self.discards: List[List[Dict]] = [[], [], [], []]
        self.melds: List[List[Dict]] = [[], [], [], []]
        self.is_riichi = [False, False, False, False]
        self.riichi_turn = [-1, -1, -1, -1]
        self.furiten_temp = [False, False, False, False]

        self.current_turn_seat = self.dealer_seat
        self.turn_count = 1
        self.last_drawn_tile: Optional[int] = None
        self.last_discard_tile: Optional[int] = None
        self.last_discard_seat: Optional[int] = None

        self.phase = "playing"  # 'playing', 'wait_user_discard', 'wait_user_call', 'round_end'
        self.pending_call_options: Dict[str, Any] = {}
        self.round_result: Optional[Dict[str, Any]] = None
        self.action_logs: List[str] = []
        self.user_turn_reviews: List[Dict[str, Any]] = []
        self.user_meld_reviews: List[Dict[str, Any]] = []
        self._round_recorded = False
        self.step_events = []
        self._miai_table.reset_round()

        # 今局の牌譜レコーダーを初期化
        self.current_round_paifu = {
            "kyoku_index": self.kyoku_index,
            "round_label": self._round_label_from_index(self.kyoku_index),
            "round_wind": self.round_wind,
            "dealer_seat": self.dealer_seat,
            "honba": self.honba,
            "riichi_sticks": self.riichi_sticks,
            "scores_start": list(self.scores),
            "dora_indicators": list(self.dora_indicators),
            "ura_indicators": list(self.ura_indicators),
            "initial_hands": [list(h) for h in self.hands],
            "events": [],
            "user_reviews": [],
            "user_meld_reviews": [],
            "result": None,
            "result_public": None,
        }

        mode_ja = "東風戦" if self.match_mode == "tonpu" else "半荘戦"
        user_wind_ja = WIND_NAMES[self._get_seat_wind(0)]
        self.action_logs.append(
            f"🀄 {self._round_label_from_index(self.kyoku_index)} {self.honba}本場 開始（{mode_ja} / あなた: {user_wind_ja}家）"
        )

        # 親の第1ツモを実行してAIの手番なら自動で進める
        self._draw_tile(self.current_turn_seat)
        if _auto_advance:
            self._advance_until_user_action()
            return self.get_public_state()
        return {}

    def _record_paifu_event(self, ev: Dict[str, Any]) -> None:
        if self.current_round_paifu is not None:
            self.current_round_paifu["events"].append(ev)

    def _get_seat_wind(self, seat: int) -> int:
        return (seat - self.dealer_seat) % 4

    def _get_visible34(self) -> List[int]:
        vis = [0] * 34
        for ind in self.dora_indicators:
            vis[ind // 4] = min(4, vis[ind // 4] + 1)
        for p in range(4):
            for d in self.discards[p]:
                t34 = d["tile"]["tile34"]
                vis[t34] = min(4, vis[t34] + 1)
            for m in self.melds[p]:
                for t in m["tiles"]:
                    t34 = t["tile34"]
                    vis[t34] = min(4, vis[t34] + 1)
        return vis

    def _get_opponents_info(self, seat: int) -> List[Dict]:
        opps = []
        for p in range(4):
            if p == seat:
                continue
            safe34 = [d["tile"]["tile34"] for d in self.discards[p]]
            opps.append({
                "seat": p,
                "name": self.player_names[p],
                "is_riichi": self.is_riichi[p],
                "discards": [d["tile"]["id"] for d in self.discards[p]],
                "safe_tiles34": safe34,
                "melds": self.melds[p],
            })
        return opps

    def _build_mahjong_melds(self, seat: int) -> List[Meld]:
        result = []
        for m in self.melds[seat]:
            if m["type"] == "pon":
                m_type = Meld.PON
            elif m["type"] == "chi":
                m_type = Meld.CHI
            else:
                m_type = Meld.KAN
            t_ids = [t["id"] for t in m["tiles"]]
            opened = m.get("opened", True)
            result.append(Meld(meld_type=m_type, tiles=t_ids, opened=opened))
        return result

    def _can_win_on_tile(self, seat: int, win_tile136: int, is_tsumo: bool) -> Optional[Dict]:
        full_tiles = sorted(self.hands[seat] + ([win_tile136] if not is_tsumo else []))
        c34 = tiles136_to_counts34(full_tiles)
        melds_cnt = len(self.melds[seat])
        if calculate_shanten(c34, melds_cnt) != -1:
            return None

        # フリテン判定（ツモ時にも13面待ち国士・純正九蓮のダブル役満ルール判定に使用）
        is_furiten = False
        hand13_for_wait = list(self.hands[seat])
        if is_tsumo and win_tile136 in hand13_for_wait:
            hand13_for_wait.remove(win_tile136)
        if len(hand13_for_wait) % 3 == 1:
            hand13_c34 = tiles136_to_counts34(hand13_for_wait)
            uk = get_ukeire_for_13_tiles(hand13_c34, melds_count=melds_cnt)
            waiting_t34s = {u["tile34"] for u in uk["tiles"]}
            my_discard_t34s = {d["tile"]["tile34"] for d in self.discards[seat]}
            if waiting_t34s & my_discard_t34s:
                is_furiten = True

        if not is_tsumo:
            if self.furiten_temp[seat] or is_furiten:
                return None

        melds_obj = self._build_mahjong_melds(seat)
        all_tiles_for_calc = list(full_tiles)
        for m in self.melds[seat]:
            # 槓子(4枚)でもhand_calculatorには副露牌3枚（or 4枚）を正しく渡す
            if m["type"] in ("ankan", "kakan", "daiminkan"):
                all_tiles_for_calc.extend([t["id"] for t in m["tiles"][:4]])
            else:
                all_tiles_for_calc.extend([t["id"] for t in m["tiles"][:3]])

        res = evaluate_win_hand(
            tiles136=sorted(all_tiles_for_calc),
            win_tile136=win_tile136,
            melds=melds_obj,
            dora_indicators136=list(self.dora_indicators),
            ura_dora_indicators136=list(self.ura_indicators) if self.is_riichi[seat] else [],
            is_tsumo=is_tsumo,
            is_riichi=self.is_riichi[seat],
            is_ippatsu=False,
            player_wind=self._get_seat_wind(seat),
            round_wind=self.round_wind,
            is_furiten=is_furiten,
            double_yakuman_suuankou_daisuushii=self.rule_options.get("double_yakuman_suuankou_daisuushii", True),
            double_yakuman_furiten_13_chuuren=self.rule_options.get("double_yakuman_furiten_13_chuuren", True),
        )
        if res.get("valid") and res.get("han", 0) >= 1:
            return res
        return None

    def _draw_tile(self, seat: int, is_rinshan: bool = False) -> bool:
        if not self.live_wall:
            self._handle_exhaustive_draw()
            return False

        tile = self.live_wall.pop(0)
        self.hands[seat].append(tile)
        self.last_drawn_tile = tile
        self.current_turn_seat = seat
        self.furiten_temp[seat] = False
        if seat == 0 and not is_rinshan:
            self.turn_count = len(self.discards[0]) + 1
        self._record_paifu_event({
            "type": "tsumo",
            "seat": seat,
            "tile136": tile,
            "is_rinshan": is_rinshan,
        })
        return True

    def _reveal_new_dora(self) -> None:
        if self.kan_count < 4:
            self.kan_count += 1
            new_ind = self.dead_wall[self.kan_count]
            new_ura = self.dead_wall[5 + self.kan_count]
            self.dora_indicators.append(new_ind)
            self.ura_indicators.append(new_ura)
            if self.current_round_paifu is not None:
                self.current_round_paifu["dora_indicators"].append(new_ind)
                self.current_round_paifu["ura_indicators"].append(new_ura)
            self._record_paifu_event({"type": "dora", "indicator136": new_ind})
            self.action_logs.append(f"✨ カンドラが開かれました: 表示牌 {tile136_to_dict(new_ind)['name']}")

    def _execute_ai_self_kan(self, seat: int, kan_type: str, tile34: int) -> bool:
        if len(self.live_wall) == 0 or self.kan_count >= 4:
            return False

        if kan_type == "ankan":
            kan_tids = sorted([t for t in self.hands[seat] if t // 4 == tile34])
            if len(kan_tids) != 4:
                return False
            for tid in kan_tids:
                self.hands[seat].remove(tid)
            self.melds[seat].append({
                "type": "ankan",
                "opened": False,
                "tiles": [tile136_to_dict(t) for t in kan_tids],
                "from_seat": seat,
            })
            self._record_paifu_event({
                "type": "ankan",
                "seat": seat,
                "consumed_tiles136": kan_tids,
            })
            t_dict = tile34_to_dict(tile34)
            self.action_logs.append(f"🔥 {self.player_names[seat]} が {t_dict['name']} を暗槓！")
            self.step_events.append({
                "type": "meld",
                "meld_type": "ankan",
                "seat": seat,
                "player_name": self.player_names[seat],
                "tile": t_dict,
                "meld_index": len(self.melds[seat]) - 1,
                "remaining_tiles_after": len(self.live_wall),
            })
        else:
            fourth_tid = next((t for t in self.hands[seat] if t // 4 == tile34), None)
            if fourth_tid is None:
                return False
            pon_meld = next(
                (m for m in self.melds[seat] if m["type"] == "pon" and m["tiles"][0]["tile34"] == tile34),
                None,
            )
            if pon_meld is None:
                return False
            prev_ids = [t["id"] for t in pon_meld["tiles"]]
            self.hands[seat].remove(fourth_tid)
            pon_meld["type"] = "kakan"
            pon_meld["tiles"].append(tile136_to_dict(fourth_tid))
            self._record_paifu_event({
                "type": "kakan",
                "seat": seat,
                "tile136": fourth_tid,
                "consumed_tiles136": prev_ids,
            })
            t_dict = tile136_to_dict(fourth_tid)
            self.action_logs.append(f"🔥 {self.player_names[seat]} が {t_dict['name']} を加槓！")
            self.step_events.append({
                "type": "meld",
                "meld_type": "kakan",
                "seat": seat,
                "player_name": self.player_names[seat],
                "tile": t_dict,
                "meld_index": self.melds[seat].index(pon_meld),
                "remaining_tiles_after": len(self.live_wall),
            })

        self._reveal_new_dora()
        return self._draw_tile(seat, is_rinshan=True)

    def _step_one_ai_turn(self) -> bool:
        """AI 1手番を実行する。継続すべきなら True、ユーザー待ち/局終了なら False を返す"""
        seat = self.current_turn_seat
        if seat == 0:
            self.phase = "wait_user_discard"
            return False

        # AI (seat 1..3) の手番
        if self.last_drawn_tile is not None:
            win_res = self._can_win_on_tile(seat, self.last_drawn_tile, is_tsumo=True)
            if win_res:
                self._finish_round_by_win(
                    winner_seat=seat,
                    loser_seat=None,
                    win_tile136=self.last_drawn_tile,
                    win_res=win_res,
                    is_tsumo=True,
                )
                return False

            # リーチ中で暗槓不可の場合はツモ切り確定なので推論をスキップして高速化
            riichi_locked = (
                self.is_riichi[seat]
                and not (
                    self.kan_count < 4
                    and len(self.live_wall) > 0
                    and self._can_riichi_ankan(seat, self.last_drawn_tile // 4)
                )
            )
            if riichi_locked:
                miai_ai = None
                kan_dec = None
            else:
                # AIの暗槓・加槓チェック（MIAI優先・非対応時フォールバック）
                miai_ai = self._eval_seat_with_miai(seat, with_outcome=False)
                kan_dec = None
                if miai_ai and miai_ai.get("acted"):
                    reply_mj = miai_ai.get("reply") or {}
                    rtype = reply_mj.get("type", "")
                    if rtype == "ankan":
                        cons = reply_mj.get("consumed") or []
                        t34_k = mjai_to_tile34_aka(cons[0])[0] if cons else -1
                        if t34_k >= 0:
                            kan_dec = {"kan_type": "ankan", "tile34": t34_k}
                    elif rtype == "kakan":
                        t34_k = mjai_to_tile34_aka(reply_mj.get("pai", ""))[0]
                        if t34_k >= 0:
                            kan_dec = {"kan_type": "kakan", "tile34": t34_k}
                else:
                    opps_ai = self._get_opponents_info(seat)
                    has_riichi_threat = any(opp.get("is_riichi", False) for opp in opps_ai)
                    kan_dec = decide_ai_self_kan(
                        hand136=self.hands[seat],
                        melds=self.melds[seat],
                        is_riichi=self.is_riichi[seat],
                        has_riichi_threat=has_riichi_threat,
                        remaining_tiles=len(self.live_wall),
                        kan_count=self.kan_count,
                        ai_style=self.seat_ai_styles.get(seat, "miai_b"),
                    )
                if kan_dec:
                    if kan_dec["kan_type"] == "ankan" and self.is_riichi[seat] and not self._can_riichi_ankan(seat, kan_dec["tile34"]):
                        kan_dec = None
                if kan_dec:
                    if not self._execute_ai_self_kan(seat, kan_dec["kan_type"], kan_dec["tile34"]):
                        return False
                    return True
        else:
            miai_ai = self._eval_seat_with_miai(seat, with_outcome=False)

        if self.is_riichi[seat] and self.last_drawn_tile is not None:
            discard_tid = self.last_drawn_tile
            declare_riichi = False
        else:
            discard_tid = None
            declare_riichi = False
            if miai_ai and miai_ai.get("acted"):
                # MIAI の最善打牌（またはリーチ打牌）を採用
                disc_acts = [
                    a for a in (miai_ai.get("actions") or [])
                    if a.get("mjai", {}).get("type") in ("dahai", "reach_dahai")
                ]
                if disc_acts:
                    best_act = max(disc_acts, key=lambda x: x["prob"])
                    mj = best_act["mjai"]
                    picked_tid = self._pick_hand_tile_for_mjai(
                        seat, mj.get("pai", ""), prefer_tsumogiri=bool(mj.get("tsumogiri", False))
                    )
                    if picked_tid is not None:
                        discard_tid = picked_tid
                        if mj.get("type") == "reach_dahai":
                            can_r = (
                                not self.is_riichi[seat]
                                and self._is_menzen(seat)
                                and self.scores[seat] >= 1000
                                and len(self.live_wall) >= 4
                            )
                            if can_r:
                                rem_h = [t for t in self.hands[seat] if t != discard_tid]
                                rem_c34 = tiles136_to_counts34(rem_h)
                                if calculate_shanten(rem_c34, len(self.melds[seat])) == 0:
                                    uk_chk = get_ukeire_for_13_tiles(rem_c34, melds_count=len(self.melds[seat]))
                                    if uk_chk["total_count"] > 0:
                                        declare_riichi = True

            if discard_tid is None:
                ai_eval = evaluate_hand_with_ai(
                    tiles136=self.hands[seat],
                    dora_indicators136=self.dora_indicators,
                    visible34=self._get_visible34(),
                    opponents=self._get_opponents_info(seat),
                    round_wind=self.round_wind,
                    seat_wind=self._get_seat_wind(seat),
                    turn=max(1, len(self.discards[seat]) + 1),
                    melds_count=len(self.melds[seat]),
                    open_melds=self.melds[seat],
                    score_situation=self._infer_score_situation(seat),
                    ai_style=self.seat_ai_styles.get(seat, "miai_b"),
                    rule_profile=self.rule_profile,
                    miai_result=miai_ai,
                    use_miai=False,
                )
                best_cand = ai_eval["best_choice"]
                discard_tid = best_cand["tile"]["id"] if best_cand else self.hands[seat][-1]
                declare_riichi = (
                    not self.is_riichi[seat]
                    and self._is_menzen(seat)
                    and self.scores[seat] >= 1000
                    and len(self.live_wall) >= 4
                    and best_cand is not None
                    and best_cand["shanten_after"] == 0
                    and best_cand["ukeire_count"] > 0
                    and bool(ai_eval.get("riichi_advice", {}).get("recommend_riichi", False))
                )

        self._execute_discard(seat, discard_tid, declare_riichi)
        return self.phase not in ("round_end", "wait_user_call")

    def _advance_until_user_action(self) -> None:
        safety_counter = 0
        while self.phase not in ("round_end", "wait_user_discard", "wait_user_call") and safety_counter < 240:
            safety_counter += 1
            if not self._step_one_ai_turn():
                return

    async def precompute_coach_async(self) -> None:
        """ブラウザ WebGPU 有効時、ユーザー座席 (seat 0) のコーチ推論を非同期実行してキャッシュする"""
        if not is_webgpu_active() or self.current_round_paifu is None:
            return
        _, bot_id = rule_profile_to_miai_bot(self.rule_profile)
        east_only = (self.match_mode == "tonpu")
        if self.phase == "wait_user_discard" and len(self.hands[0]) % 3 == 2:
            self_kan_opts = self._get_user_self_kan_options()
            if not self.is_riichi[0] or self_kan_opts:
                await precompute_seat_webgpu(self.current_round_paifu, 0, bot_id, east_only, with_outcome=True)
        elif self.phase == "wait_user_call" and self.pending_call_options:
            pcall = self.pending_call_options
            if pcall.get("can_pon") or pcall.get("can_chi") or pcall.get("can_kan"):
                await precompute_seat_webgpu(self.current_round_paifu, 0, bot_id, east_only, with_outcome=True)

    async def _advance_until_user_action_async(self) -> None:
        """ブラウザ WebGPU 有効時、各 AI 座席の推論を WebGPU で事前実行しながら進行する"""
        safety_counter = 0
        east_only = (self.match_mode == "tonpu")
        while self.phase not in ("round_end", "wait_user_discard", "wait_user_call") and safety_counter < 240:
            safety_counter += 1
            seat = self.current_turn_seat
            if seat != 0 and is_webgpu_active() and self.current_round_paifu is not None:
                riichi_locked = (
                    self.is_riichi[seat]
                    and self.last_drawn_tile is not None
                    and not (
                        self.kan_count < 4
                        and len(self.live_wall) > 0
                        and self._can_riichi_ankan(seat, self.last_drawn_tile // 4)
                    )
                )
                if not riichi_locked:
                    _, bot_id = ai_style_to_miai_bot(self.seat_ai_styles.get(seat, "miai_b"), self.rule_profile)
                    await precompute_seat_webgpu(self.current_round_paifu, seat, bot_id, east_only, with_outcome=False)
            if not self._step_one_ai_turn():
                return

    async def start_new_round_async(
        self,
        reset_match: bool = False,
        match_mode: Optional[str] = None,
        starting_wind: Optional[str] = None,
        rule_profile: Optional[str] = None,
        yakuman_mode: Optional[bool] = None,
    ) -> Dict[str, Any]:
        self.start_new_round(
            reset_match=reset_match,
            match_mode=match_mode,
            starting_wind=starting_wind,
            rule_profile=rule_profile,
            yakuman_mode=yakuman_mode,
            _auto_advance=False,
        )
        await self._advance_until_user_action_async()
        await self.precompute_coach_async()
        return self.get_public_state()

    async def get_public_state_async(self) -> Dict[str, Any]:
        await self.precompute_coach_async()
        return self.get_public_state()

    async def user_discard_async(self, tile_id: int, declare_riichi: bool = False) -> Dict[str, Any]:
        await self.precompute_coach_async()
        self.user_discard(tile_id=tile_id, declare_riichi=declare_riichi, _auto_advance=False)
        if self.phase == "playing":
            await self._advance_until_user_action_async()
        await self.precompute_coach_async()
        return self.get_public_state()

    async def user_call_action_async(self, action: str, meld_tile_ids: Optional[List[int]] = None) -> Dict[str, Any]:
        await self.precompute_coach_async()
        self.user_call_action(action=action, meld_tile_ids=meld_tile_ids, _auto_advance=False)
        if self.phase == "playing":
            await self._advance_until_user_action_async()
        await self.precompute_coach_async()
        return self.get_public_state()

    def _can_seat_pon_or_kan(self, seat: int, discard_tid: int) -> bool:
        t34 = discard_tid // 4
        return sum(1 for t in self.hands[seat] if (t // 4) == t34) >= 2

    def _can_seat_chi(self, seat: int, discard_tid: int) -> bool:
        t34 = discard_tid // 4
        if t34 >= 27:
            return False
        base = (t34 // 9) * 9
        n = t34 % 9
        h34 = tiles136_to_counts34(self.hands[seat])
        if n >= 2 and h34[base + n - 2] > 0 and h34[base + n - 1] > 0:
            return True
        if 1 <= n <= 7 and h34[base + n - 1] > 0 and h34[base + n + 1] > 0:
            return True
        if n <= 6 and h34[base + n + 1] > 0 and h34[base + n + 2] > 0:
            return True
        return False

    def _execute_ai_daiminkan(
        self,
        ai_seat: int,
        from_seat: int,
        discard_tid: int,
        meld_tile_ids: List[int],
    ) -> bool:
        if len(self.live_wall) == 0 or self.kan_count >= 4:
            return False
        actual_consumed: List[int] = []
        for tid in meld_tile_ids:
            if tid in self.hands[ai_seat]:
                self.hands[ai_seat].remove(tid)
                actual_consumed.append(tid)
        if len(actual_consumed) != 3:
            self.hands[ai_seat].extend(actual_consumed)
            self.hands[ai_seat].sort()
            return False
        if self.discards[from_seat]:
            self.discards[from_seat][-1]["called"] = True
            called_d_idx = len(self.discards[from_seat]) - 1
        else:
            called_d_idx = -1
        meld_tiles = sorted(actual_consumed + [discard_tid])
        self.melds[ai_seat].append({
            "type": "daiminkan",
            "opened": True,
            "tiles": [tile136_to_dict(t) for t in meld_tiles],
            "called_tile": tile136_to_dict(discard_tid),
            "from_seat": from_seat,
            "from_rel": (from_seat - ai_seat) % 4,
        })
        self._record_paifu_event({
            "type": "daiminkan",
            "seat": ai_seat,
            "from_seat": from_seat,
            "called_tile136": discard_tid,
            "consumed_tiles136": actual_consumed,
        })
        t_dict = tile136_to_dict(discard_tid)
        self.action_logs.append(f"🔥 {self.player_names[ai_seat]} が {t_dict['name']} を大明槓！")
        self.step_events.append({
            "type": "meld",
            "meld_type": "daiminkan",
            "seat": ai_seat,
            "from_seat": from_seat,
            "called_discard_index": called_d_idx,
            "player_name": self.player_names[ai_seat],
            "tile": t_dict,
            "meld_index": len(self.melds[ai_seat]) - 1,
            "remaining_tiles_after": len(self.live_wall),
        })
        self.current_turn_seat = ai_seat
        self._reveal_new_dora()
        if self._draw_tile(ai_seat, is_rinshan=True):
            self.phase = "playing"
        return True

    def _check_ai_meld_calls(self, discard_tid: int, from_seat: int) -> bool:
        """
        他家AI（seat 1..3）がポン・大明槓またはチーを行うか判定し、鳴いた場合は状態を更新して True を返す
        （優先順位: ポン・大明槓 ＞ チー）
        """
        if len(self.live_wall) < 4:
            return False

        use_miai = is_miai_available()
        vis34 = self._get_visible34()

        # 1. AIのポン・大明槓チェック
        for offset in range(1, 4):
            ai_seat = (from_seat + offset) % 4
            if ai_seat == 0 or self.is_riichi[ai_seat]:
                continue
            if not self._can_seat_pon_or_kan(ai_seat, discard_tid):
                continue
            if use_miai:
                miai_call = self._eval_seat_with_miai(ai_seat, with_outcome=False)
                if miai_call and miai_call.get("acted"):
                    rep = miai_call.get("reply") or {}
                    rtype = rep.get("type", "")
                    if rtype == "pon":
                        c_ids = self._match_consumed_tiles_in_hand(ai_seat, rep.get("consumed") or [])
                        if c_ids and len(c_ids) == 2:
                            self._execute_ai_meld(ai_seat, from_seat, discard_tid, "pon", c_ids)
                            return True
                    elif rtype == "daiminkan" and self.kan_count < 4:
                        c_ids = self._match_consumed_tiles_in_hand(ai_seat, rep.get("consumed") or [])
                        if c_ids and len(c_ids) == 3:
                            if self._execute_ai_daiminkan(ai_seat, from_seat, discard_tid, c_ids):
                                return True
                    continue

            rel = (from_seat - ai_seat) % 4
            opps_ai = self._get_opponents_info(ai_seat)
            has_riichi = any(o.get("is_riichi", False) for o in opps_ai)
            decision = decide_ai_meld_call(
                hand136=self.hands[ai_seat],
                melds=self.melds[ai_seat],
                discard_tid=discard_tid,
                from_seat_rel=rel,
                dora_indicators136=self.dora_indicators,
                round_wind=self.round_wind,
                seat_wind=self._get_seat_wind(ai_seat),
                turn=max(1, len(self.discards[ai_seat]) + 1),
                visible34=vis34,
                has_riichi_threat=has_riichi,
                score_situation=self._infer_score_situation(ai_seat),
                ai_style=self.seat_ai_styles.get(ai_seat, "miai_b"),
                rule_profile=self.rule_profile,
            )
            if decision and decision["type"] == "pon":
                self._execute_ai_meld(ai_seat, from_seat, discard_tid, "pon", decision["meld_tile_ids"])
                return True

        # 2. AIのチーチェック（直後の下家AIのみ）
        next_seat = (from_seat + 1) % 4
        if next_seat != 0 and not self.is_riichi[next_seat] and self._can_seat_chi(next_seat, discard_tid):
            if use_miai:
                miai_call = self._eval_seat_with_miai(next_seat, with_outcome=False)
                if miai_call and miai_call.get("acted"):
                    rep = miai_call.get("reply") or {}
                    if rep.get("type") == "chi":
                        c_ids = self._match_consumed_tiles_in_hand(next_seat, rep.get("consumed") or [])
                        if c_ids and len(c_ids) == 2:
                            self._execute_ai_meld(next_seat, from_seat, discard_tid, "chi", c_ids)
                            return True
                    return False

            opps_ai = self._get_opponents_info(next_seat)
            has_riichi = any(o.get("is_riichi", False) for o in opps_ai)
            decision = decide_ai_meld_call(
                hand136=self.hands[next_seat],
                melds=self.melds[next_seat],
                discard_tid=discard_tid,
                from_seat_rel=3,
                dora_indicators136=self.dora_indicators,
                round_wind=self.round_wind,
                seat_wind=self._get_seat_wind(next_seat),
                turn=max(1, len(self.discards[next_seat]) + 1),
                visible34=vis34,
                has_riichi_threat=has_riichi,
                score_situation=self._infer_score_situation(next_seat),
                ai_style=self.seat_ai_styles.get(next_seat, "miai_b"),
                rule_profile=self.rule_profile,
            )
            if decision and decision["type"] == "chi":
                self._execute_ai_meld(next_seat, from_seat, discard_tid, "chi", decision["meld_tile_ids"])
                return True

        return False

    def _execute_ai_meld(
        self,
        ai_seat: int,
        from_seat: int,
        discard_tid: int,
        meld_type: str,
        meld_tile_ids: List[int],
    ) -> None:
        actual_consumed: List[int] = []
        for tid in meld_tile_ids:
            if tid in self.hands[ai_seat]:
                self.hands[ai_seat].remove(tid)
                actual_consumed.append(tid)
        if self.discards[from_seat]:
            self.discards[from_seat][-1]["called"] = True
            called_d_idx = len(self.discards[from_seat]) - 1
        else:
            called_d_idx = -1

        meld_tiles = sorted(actual_consumed + [discard_tid])
        self.melds[ai_seat].append({
            "type": meld_type,
            "opened": True,
            "tiles": [tile136_to_dict(t) for t in meld_tiles],
            "called_tile": tile136_to_dict(discard_tid),
            "from_seat": from_seat,
            "from_rel": (from_seat - ai_seat) % 4,
        })
        self._record_paifu_event({
            "type": meld_type,
            "seat": ai_seat,
            "from_seat": from_seat,
            "called_tile136": discard_tid,
            "consumed_tiles136": actual_consumed,
        })
        call_ja = "ポン" if meld_type == "pon" else "チー"
        t_dict = tile136_to_dict(discard_tid)
        self.action_logs.append(f"📣 {self.player_names[ai_seat]} が {t_dict['name']} を{call_ja}！")
        self.step_events.append({
            "type": "meld",
            "meld_type": meld_type,
            "seat": ai_seat,
            "from_seat": from_seat,
            "called_discard_index": called_d_idx,
            "player_name": self.player_names[ai_seat],
            "tile": t_dict,
            "meld_index": len(self.melds[ai_seat]) - 1,
            "remaining_tiles_after": len(self.live_wall),
        })
        self.current_turn_seat = ai_seat
        self.last_drawn_tile = None
        self.phase = "playing"

    def _execute_discard(self, seat: int, discard_tid: int, declare_riichi: bool = False) -> None:
        if discard_tid not in self.hands[seat]:
            target34 = discard_tid // 4
            matches = [t for t in self.hands[seat] if t // 4 == target34]
            discard_tid = matches[0] if matches else self.hands[seat][-1]

        is_tsumogiri = (discard_tid == self.last_drawn_tile)
        sorted_before = sorted([t for t in self.hands[seat] if t != self.last_drawn_tile])
        if is_tsumogiri:
            from_hand_index = len(sorted_before)
        else:
            try:
                from_hand_index = sorted_before.index(discard_tid)
            except ValueError:
                from_hand_index = len(sorted_before) // 2

        self.hands[seat].remove(discard_tid)
        self.hands[seat].sort()

        actual_riichi = bool(declare_riichi and not self.is_riichi[seat] and self._is_menzen(seat) and self.scores[seat] >= 1000)
        if actual_riichi:
            self.is_riichi[seat] = True
            self.riichi_turn[seat] = len(self.discards[seat])
            self.scores[seat] -= 1000
            self.riichi_sticks += 1
            self.action_logs.append(f"⚡ {self.player_names[seat]} がリーチを宣言！")

        discard_obj = {
            "tile": tile136_to_dict(discard_tid),
            "is_riichi": actual_riichi,
            "is_tsumogiri": is_tsumogiri,
            "turn": len(self.discards[seat]) + 1,
            "called": False,
        }
        self.discards[seat].append(discard_obj)
        self.last_discard_tile = discard_tid
        self.last_discard_seat = seat
        self.last_drawn_tile = None

        self._record_paifu_event({
            "type": "dahai",
            "seat": seat,
            "tile136": discard_tid,
            "is_tsumogiri": is_tsumogiri,
            "is_riichi": actual_riichi,
            "turn": discard_obj["turn"],
        })

        mode_ja = "ツモ切り" if is_tsumogiri else "手出し"
        self.action_logs.append(
            f"🀄 {self.player_names[seat]}: 打 {discard_obj['tile']['name']} ({mode_ja})"
            + (" 【リーチ！】" if actual_riichi else "")
        )

        self.step_events.append({
            "type": "discard",
            "seat": seat,
            "player_name": self.player_names[seat],
            "tile": discard_obj["tile"],
            "is_tsumogiri": is_tsumogiri,
            "is_riichi": actual_riichi,
            "from_hand_index": from_hand_index,
            "discard_index": len(self.discards[seat]) - 1,
            "remaining_tiles_after": len(self.live_wall),
            "riichi_sticks_after": self.riichi_sticks,
            "scores_after": list(self.scores),
        })

        # 1. ユーザーがロン可能か最優先チェック
        user_ron = self._can_win_on_tile(0, discard_tid, is_tsumo=False) if seat != 0 else None

        # 2. 他家AIのロンチェック（ユーザーがロンできない場合）
        if not user_ron:
            for offset in range(1, 4):
                other = (seat + offset) % 4
                if other == 0:
                    continue
                ai_ron = self._can_win_on_tile(other, discard_tid, is_tsumo=False)
                if ai_ron:
                    self._finish_round_by_win(
                        winner_seat=other,
                        loser_seat=seat,
                        win_tile136=discard_tid,
                        win_res=ai_ron,
                        is_tsumo=False,
                    )
                    return

        # 3. ユーザーがロンまたは鳴き（ポン・チー・大明槓）可能かチェック
        if seat != 0:
            user_calls = self._get_user_call_options(discard_tid, from_seat=seat)
            if (
                user_ron
                or user_calls["can_pon"]
                or user_calls["can_chi"]
                or user_calls["can_kan"]
            ):
                self.phase = "wait_user_call"
                highlight_ids = set()
                for t in user_calls["pon_tiles"]:
                    highlight_ids.add(t["id"])
                for t in user_calls["kan_tiles"]:
                    highlight_ids.add(t["id"])
                for opt in user_calls["chi_options"]:
                    for t in opt:
                        highlight_ids.add(t["id"])

                self.pending_call_options = {
                    "discard_tile": tile136_to_dict(discard_tid),
                    "from_seat": seat,
                    "from_name": self.player_names[seat],
                    "can_ron": user_ron is not None,
                    "ron_info": user_ron,
                    "can_pon": user_calls["can_pon"],
                    "pon_tiles": user_calls["pon_tiles"],
                    "can_kan": user_calls["can_kan"],
                    "kan_tiles": user_calls["kan_tiles"],
                    "can_chi": user_calls["can_chi"],
                    "chi_options": user_calls["chi_options"],
                    "highlight_hand_ids": list(highlight_ids),
                }
                return

        # 4. AIのポン・チー判定
        if self._check_ai_meld_calls(discard_tid, from_seat=seat):
            return

        # 5. 誰も鳴かなければ次の手番のツモへ進める
        next_seat = (seat + 1) % 4
        if self._draw_tile(next_seat):
            self.phase = "playing"

    def _get_user_call_options(self, discard_tid: int, from_seat: int) -> Dict[str, Any]:
        if self.is_riichi[0] or len(self.live_wall) == 0:
            return {
                "can_pon": False,
                "pon_tiles": [],
                "can_kan": False,
                "kan_tiles": [],
                "can_chi": False,
                "chi_options": [],
            }

        t34 = discard_tid // 4
        same_tiles = [t for t in self.hands[0] if t // 4 == t34]
        can_pon = len(same_tiles) >= 2
        pon_tiles = [tile136_to_dict(t) for t in same_tiles[:2]] if can_pon else []

        can_kan = len(same_tiles) >= 3 and self.kan_count < 4
        kan_tiles = [tile136_to_dict(t) for t in same_tiles[:3]] if can_kan else []

        chi_options = []
        # チーは上家（seat=3）からの数牌のみ可能
        if from_seat == 3 and t34 < 27:
            suit_base = (t34 // 9) * 9
            n = t34 % 9  # 0..8
            patterns = []
            if n >= 2:
                patterns.append((suit_base + n - 2, suit_base + n - 1))
            if 1 <= n <= 7:
                patterns.append((suit_base + n - 1, suit_base + n + 1))
            if n <= 6:
                patterns.append((suit_base + n + 1, suit_base + n + 2))

            for a34, b34 in patterns:
                a_matches = [t for t in self.hands[0] if t // 4 == a34]
                b_matches = [t for t in self.hands[0] if t // 4 == b34]
                if a_matches and b_matches:
                    chi_options.append([
                        tile136_to_dict(a_matches[0]),
                        tile136_to_dict(b_matches[0]),
                    ])

        return {
            "can_pon": can_pon,
            "pon_tiles": pon_tiles,
            "can_kan": can_kan,
            "kan_tiles": kan_tiles,
            "can_chi": len(chi_options) > 0,
            "chi_options": chi_options,
        }

    def _get_user_self_kan_options(self) -> List[Dict[str, Any]]:
        if self.phase != "wait_user_discard" or len(self.live_wall) == 0 or self.kan_count >= 4:
            return []

        options = []
        c34 = tiles136_to_counts34(self.hands[0])

        for t34 in range(34):
            if c34[t34] == 4:
                # リーチ中は待ち・面子構成が変わらないツモ牌暗槓のみ許可（それ以外はポップアップを出さない）
                if self.is_riichi[0] and not self._can_riichi_ankan(0, t34):
                    continue
                tiles_4 = [t for t in self.hands[0] if t // 4 == t34]
                options.append({
                    "kan_type": "ankan",
                    "tile34": t34,
                    "tile": tile34_to_dict(t34),
                    "tiles": [tile136_to_dict(t) for t in tiles_4],
                    "highlight_ids": tiles_4,
                })

        if not self.is_riichi[0]:
            for m in self.melds[0]:
                if m["type"] == "pon":
                    m_t34 = m["tiles"][0]["tile34"]
                    fourth = [t for t in self.hands[0] if t // 4 == m_t34]
                    if fourth:
                        options.append({
                            "kan_type": "kakan",
                            "tile34": m_t34,
                            "tile": tile136_to_dict(fourth[0]),
                            "tiles": [tile136_to_dict(fourth[0])],
                            "highlight_ids": fourth,
                        })

        return options

    def user_self_kan(self, tile34: int) -> Dict[str, Any]:
        self.step_events = []
        options = self._get_user_self_kan_options()
        opt = next((o for o in options if o["tile34"] == tile34), None)
        if not opt:
            return self.get_public_state()

        if opt["kan_type"] == "ankan":
            kan_tids = sorted([t for t in self.hands[0] if t // 4 == tile34])
            for tid in kan_tids:
                self.hands[0].remove(tid)
            self.melds[0].append({
                "type": "ankan",
                "opened": False,
                "tiles": [tile136_to_dict(t) for t in kan_tids],
                "from_seat": 0,
            })
            self._record_paifu_event({
                "type": "ankan",
                "seat": 0,
                "consumed_tiles136": kan_tids,
            })
            self.action_logs.append(f"🔥 あなたが {tile34_to_dict(tile34)['name']} を暗槓（アンカン）しました！")
        else:
            fourth_tid = next(t for t in self.hands[0] if t // 4 == tile34)
            self.hands[0].remove(fourth_tid)
            prev_ids: List[int] = []
            for m in self.melds[0]:
                if m["type"] == "pon" and m["tiles"][0]["tile34"] == tile34:
                    prev_ids = [t["id"] for t in m["tiles"]]
                    m["type"] = "kakan"
                    m["tiles"].append(tile136_to_dict(fourth_tid))
                    break
            self._record_paifu_event({
                "type": "kakan",
                "seat": 0,
                "tile136": fourth_tid,
                "consumed_tiles136": prev_ids,
            })
            self.action_logs.append(f"🔥 あなたが {tile34_to_dict(tile34)['name']} を加槓（カカン）しました！")

        self._reveal_new_dora()
        self._draw_tile(0, is_rinshan=True)
        self.phase = "wait_user_discard"
        return self.get_public_state()

    def user_discard(self, tile_id: int, declare_riichi: bool = False, _auto_advance: bool = True) -> Dict[str, Any]:
        if self.phase != "wait_user_discard":
            return self.get_public_state() if _auto_advance else {}

        self.step_events = []

        opps = self._get_opponents_info(0)
        has_threat = any(opp.get("is_riichi", False) or len(opp.get("melds", [])) >= 2 for opp in opps)
        miai_coach = self._eval_seat_with_miai(0, with_outcome=True)
        ai_before = evaluate_hand_with_ai(
            tiles136=self.hands[0],
            dora_indicators136=self.dora_indicators,
            visible34=self._get_visible34(),
            opponents=opps,
            round_wind=self.round_wind,
            seat_wind=self._get_seat_wind(0),
            turn=self.turn_count,
            melds_count=len(self.melds[0]),
            open_melds=self.melds[0],
            score_situation=self._infer_score_situation(0),
            rule_profile=self.rule_profile,
            miai_result=miai_coach,
            from_live_session=(miai_coach is not None),
        )
        best_c = ai_before.get("best_choice")
        chosen_t34 = tile_id // 4
        chosen_aka = is_aka(tile_id)
        chosen_cand = next(
            (c for c in ai_before.get("candidates", []) if c["tile"]["id"] == tile_id or (c["tile"]["tile34"] == chosen_t34 and c["tile"]["aka"] == chosen_aka)),
            None,
        ) or next(
            (c for c in ai_before.get("candidates", []) if c["tile"]["tile34"] == chosen_t34),
            None,
        )
        if best_c and chosen_cand and not self.is_riichi[0]:
            user_riichi_arg = declare_riichi if (ai_before.get("current_shanten") == 0 and len(self.melds[0]) == 0) else None
            diag = classify_decision_mistake(
                ai_eval=ai_before,
                chosen_tile34=chosen_t34,
                chosen_aka=chosen_aka,
                has_threat=has_threat,
                user_declared_riichi=user_riichi_arg,
            )
            # 牌譜検討用の軽量ボードスナップショットを保存
            top_cands_compact = [
                {
                    "rank": c["rank"],
                    "tile": c["tile"],
                    "ai_prob": c["ai_prob"],
                    "shanten_after": c["shanten_after"],
                    "ukeire_types": c["ukeire_types"],
                    "ukeire_count": c["ukeire_count"],
                    "good_shape_rate": c["good_shape_rate"],
                    "est_points": c["est_points"],
                    "safety": {
                        "danger_pct": c["safety"]["danger_pct"],
                        "safety_tag": c["safety"]["safety_tag"],
                        "detail_reason": c["safety"].get("detail_reason", ""),
                    },
                    "tags": c.get("tags", []),
                }
                for c in ai_before.get("candidates", [])[:6]
            ]
            review_entry = {
                "turn": self.turn_count,
                "round_label": self._round_label_from_index(self.kyoku_index),
                "round_wind": self.round_wind,
                "seat_wind": self._get_seat_wind(0),
                "seat_wind_name": WIND_NAMES[self._get_seat_wind(0)],
                "score_situation": self._infer_score_situation(0),
                "rule_profile": self.rule_profile,
                "dora_indicators": [tile136_to_dict(d) for d in self.dora_indicators],
                "dora_tiles": [tile34_to_dict(get_dora_tile34(d // 4)) for d in self.dora_indicators],
                "hand_str": tiles136_to_hand_string(self.hands[0]),
                "hand": [tile136_to_dict(t) for t in sorted(self.hands[0])],
                "user_melds": list(self.melds[0]),
                "opponents_snapshot": [
                    {
                        "seat": p,
                        "name": self.player_names[p],
                        "wind": WIND_NAMES[self._get_seat_wind(p)],
                        "score": self.scores[p],
                        "is_riichi": self.is_riichi[p],
                        "discards": [d["tile"] for d in self.discards[p] if not d.get("called")],
                        "discards_full": [
                            {
                                "tile": d["tile"],
                                "is_riichi": bool(d.get("is_riichi")),
                                "is_tsumogiri": bool(d.get("is_tsumogiri")),
                            }
                            for d in self.discards[p]
                            if not d.get("called")
                        ],
                        "melds": list(self.melds[p]),
                    }
                    for p in range(4)
                ],
                "chosen_tile": chosen_cand["tile"],
                "chosen_prob": chosen_cand["ai_prob"],
                "chosen_ukeire": chosen_cand["ukeire_count"],
                "chosen_riichi": bool(declare_riichi),
                "best_tile": best_c["tile"],
                "best_prob": best_c["ai_prob"],
                "best_ukeire": best_c["ukeire_count"],
                "is_match": diag["is_optimal"],
                "ev_loss": diag["ev_loss"],
                "severity": diag["severity"],
                "score": diag["score"],
                "mistake_tag": diag["mistake_tag"],
                "mistake_label": diag["mistake_label"],
                "skill_axis": diag["skill_axis"],
                "diagnosis_reason": diag["diagnosis_reason"],
                "commentary": ai_before.get("commentary", ""),
                "riichi_advice": ai_before.get("riichi_advice"),
                "focus_advices": ai_before.get("focus_advices", []),
                "top_candidates": top_cands_compact,
            }
            self.user_turn_reviews.append(review_entry)

        self._execute_discard(0, tile_id, declare_riichi)
        if not _auto_advance:
            return {}
        if self.phase == "playing":
            self._advance_until_user_action()
        return self.get_public_state()

    def user_tsumo(self) -> Dict[str, Any]:
        if self.phase != "wait_user_discard" or self.last_drawn_tile is None:
            return self.get_public_state()
        self.step_events = []
        win_res = self._can_win_on_tile(0, self.last_drawn_tile, is_tsumo=True)
        if win_res:
            self._finish_round_by_win(
                winner_seat=0,
                loser_seat=None,
                win_tile136=self.last_drawn_tile,
                win_res=win_res,
                is_tsumo=True,
            )
        return self.get_public_state()

    def user_call_action(self, action: str, meld_tile_ids: Optional[List[int]] = None, _auto_advance: bool = True) -> Dict[str, Any]:
        if self.phase != "wait_user_call" or self.last_discard_tile is None or self.last_discard_seat is None:
            return self.get_public_state() if _auto_advance else {}

        self.step_events = []
        discard_tid = self.last_discard_tile
        from_seat = self.last_discard_seat

        # 鳴き判断レビュー（ロン以外のポン/チー/カン/スルー機会を評価値＆局面スナップショット付きで記録）
        if action in ("pon", "chi", "kan", "skip") and (
            self.pending_call_options.get("can_pon")
            or self.pending_call_options.get("can_chi")
            or self.pending_call_options.get("can_kan")
        ):
            rel = (from_seat - 0) % 4
            opps_for_user = self._get_opponents_info(0)
            has_riichi_threat = any(o.get("is_riichi", False) for o in opps_for_user)
            miai_call_coach = self._eval_seat_with_miai(0, with_outcome=True)
            call_eval = evaluate_meld_options_for_coach(
                hand136=self.hands[0],
                melds=self.melds[0],
                discard_tid=discard_tid,
                pending_call=self.pending_call_options,
                from_seat_rel=rel,
                dora_indicators136=self.dora_indicators,
                round_wind=self.round_wind,
                seat_wind=self._get_seat_wind(0),
                turn=self.turn_count,
                visible34=self._get_visible34(),
                has_riichi_threat=has_riichi_threat,
                score_situation=self._infer_score_situation(0),
                rule_profile=self.rule_profile,
                miai_result=miai_call_coach,
            )
            opts = call_eval.get("options", [])
            best_opt = opts[0] if opts else None
            chosen_opt = None
            if action == "chi" and meld_tile_ids:
                target_set = set(meld_tile_ids)
                chosen_opt = next(
                    (o for o in opts if o["action"] == "chi" and set(o.get("consume_ids", [])) == target_set),
                    None,
                )
            if chosen_opt is None:
                chosen_opt = next((o for o in opts if o["action"] == action), None)

            action_ja_map = {"pon": "ポン", "chi": "チー", "kan": "大明槓", "skip": "スルー"}
            best_raw = float(best_opt["raw_score"]) if best_opt else 0.0
            chosen_raw = float(chosen_opt["raw_score"]) if chosen_opt else best_raw - 80.0
            ev_loss = round(max(0.0, best_raw - chosen_raw), 1)
            is_match = bool(best_opt and chosen_opt and (best_opt["action"] == chosen_opt["action"] or ev_loss <= 15.0))
            meld_score = round(max(0.0, min(100.0, 100.0 - ev_loss * 0.45)), 1)
            severity = "optimal" if is_match else ("blunder" if ev_loss >= 110.0 else ("mistake" if ev_loss >= 40.0 else "minor"))

            meld_rev = evaluate_user_meld_decision(
                hand136=self.hands[0],
                melds=self.melds[0],
                discard_tid=discard_tid,
                from_seat_rel=rel,
                dora_indicators136=self.dora_indicators,
                round_wind=self.round_wind,
                seat_wind=self._get_seat_wind(0),
                user_action=action,
                rule_profile=self.rule_profile,
                turn=self.turn_count,
                visible34=self._get_visible34(),
                has_riichi_threat=has_riichi_threat,
                score_situation=self._infer_score_situation(0),
                miai_result=miai_call_coach,
            )
            meld_rev.update({
                "kind": "meld",
                "turn": self.turn_count,
                "round_label": self._round_label_from_index(self.kyoku_index),
                "seat_wind_name": WIND_NAMES[self._get_seat_wind(0)],
                "rule_profile": self.rule_profile,
                "is_match": is_match,
                "ev_loss": ev_loss,
                "score": meld_score,
                "severity": severity,
                "user_action_label": chosen_opt["label"] if chosen_opt else action_ja_map.get(action, action),
                "best_action_label": best_opt["label"] if best_opt else "スルー",
                "chosen_prob": chosen_opt["ai_prob"] if chosen_opt else 0.0,
                "best_prob": best_opt["ai_prob"] if best_opt else 100.0,
                "discard_tile": tile136_to_dict(discard_tid),
                "from_name": self.player_names[from_seat],
                "dora_indicators": [tile136_to_dict(d) for d in self.dora_indicators],
                "dora_tiles": [tile34_to_dict(get_dora_tile34(d // 4)) for d in self.dora_indicators],
                "hand": [tile136_to_dict(t) for t in sorted(self.hands[0])],
                "hand_str": tiles136_to_hand_string(self.hands[0]),
                "user_melds": list(self.melds[0]),
                "opponents_snapshot": [
                    {
                        "seat": p,
                        "name": self.player_names[p],
                        "wind": WIND_NAMES[self._get_seat_wind(p)],
                        "score": self.scores[p],
                        "is_riichi": self.is_riichi[p],
                        "discards": [d["tile"] for d in self.discards[p] if not d.get("called")],
                        "discards_full": [
                            {
                                "tile": d["tile"],
                                "is_riichi": bool(d.get("is_riichi")),
                                "is_tsumogiri": bool(d.get("is_tsumogiri")),
                            }
                            for d in self.discards[p]
                            if not d.get("called")
                        ],
                        "melds": list(self.melds[p]),
                    }
                    for p in range(4)
                ],
                "meld_options": opts,
                "summary": call_eval.get("summary", ""),
            })
            self.user_meld_reviews.append(meld_rev)

        if action == "ron":
            win_res = self._can_win_on_tile(0, discard_tid, is_tsumo=False)
            if win_res:
                self.pending_call_options = {}
                self._finish_round_by_win(
                    winner_seat=0,
                    loser_seat=from_seat,
                    win_tile136=discard_tid,
                    win_res=win_res,
                    is_tsumo=False,
                )
                return self.get_public_state()

        elif action in ("pon", "chi") and meld_tile_ids and len(meld_tile_ids) == 2:
            actual_consumed: List[int] = []
            for tid in meld_tile_ids:
                if tid in self.hands[0]:
                    self.hands[0].remove(tid)
                    actual_consumed.append(tid)
                else:
                    t34 = tid // 4
                    alt = next((h for h in self.hands[0] if h // 4 == t34), None)
                    if alt is not None:
                        self.hands[0].remove(alt)
                        actual_consumed.append(alt)
            if self.discards[from_seat]:
                self.discards[from_seat][-1]["called"] = True

            meld_tiles = sorted(actual_consumed + [discard_tid])
            self.melds[0].append({
                "type": action,
                "opened": True,
                "tiles": [tile136_to_dict(t) for t in meld_tiles],
                "called_tile": tile136_to_dict(discard_tid),
                "from_seat": from_seat,
                "from_rel": (from_seat - 0) % 4,
            })
            self._record_paifu_event({
                "type": action,
                "seat": 0,
                "from_seat": from_seat,
                "called_tile136": discard_tid,
                "consumed_tiles136": actual_consumed,
            })
            self.action_logs.append(f"📣 あなたが {tile136_to_dict(discard_tid)['name']} を{'ポン' if action == 'pon' else 'チー'}しました！")
            self.pending_call_options = {}
            self.current_turn_seat = 0
            self.last_drawn_tile = None
            self.phase = "wait_user_discard"
            return self.get_public_state()

        elif action == "kan" and meld_tile_ids and len(meld_tile_ids) == 3:
            actual_consumed = []
            for tid in meld_tile_ids:
                if tid in self.hands[0]:
                    self.hands[0].remove(tid)
                    actual_consumed.append(tid)
            if self.discards[from_seat]:
                self.discards[from_seat][-1]["called"] = True

            meld_tiles = sorted(actual_consumed + [discard_tid])
            self.melds[0].append({
                "type": "daiminkan",
                "opened": True,
                "tiles": [tile136_to_dict(t) for t in meld_tiles],
                "called_tile": tile136_to_dict(discard_tid),
                "from_seat": from_seat,
                "from_rel": (from_seat - 0) % 4,
            })
            self._record_paifu_event({
                "type": "daiminkan",
                "seat": 0,
                "from_seat": from_seat,
                "called_tile136": discard_tid,
                "consumed_tiles136": actual_consumed,
            })
            self.action_logs.append(f"🔥 あなたが {tile136_to_dict(discard_tid)['name']} を大明槓（カン）しました！")
            self.pending_call_options = {}
            self._reveal_new_dora()
            self._draw_tile(0, is_rinshan=True)
            self.phase = "wait_user_discard"
            return self.get_public_state()

        # skip の場合（ロン見逃しなら同巡フリテン設定）
        if self.pending_call_options.get("can_ron"):
            self.furiten_temp[0] = True

        self.pending_call_options = {}

        # ユーザーがスルーした後、他家AIがポン・チーするかチェック
        if self._check_ai_meld_calls(discard_tid, from_seat=from_seat):
            if not _auto_advance:
                return {}
            self._advance_until_user_action()
            return self.get_public_state()

        next_seat = (from_seat + 1) % 4
        if self._draw_tile(next_seat):
            self.phase = "playing"
            if not _auto_advance:
                return {}
            self._advance_until_user_action()
        return self.get_public_state() if _auto_advance else {}

    def _finalize_round_progression(self, is_renchan: bool, is_draw: bool) -> None:
        """局終了後の連荘・次局進行・東風戦/半荘戦の終局判定＆牌譜保存を行う"""
        max_k = self._max_kyoku()
        is_all_last = (self.kyoku_index == max_k - 1)
        # 箱下ありのときは 0 点未満でもトビ終了せず続行する
        someone_busted = (not self.rule_options.get("hakoshita", False)) and any(s < 0 for s in self.scores)

        # オーラス親のアガリ止め / テンパイ止め（単独トップかつ30000点以上）
        dealer_score = self.scores[self.dealer_seat]
        other_max = max(self.scores[p] for p in range(4) if p != self.dealer_seat)
        agari_yame = is_all_last and is_renchan and dealer_score >= 30000 and dealer_score > other_max

        if is_renchan:
            self.next_kyoku_index = self.kyoku_index
            self.next_honba = self.honba + 1
        else:
            self.next_kyoku_index = self.kyoku_index + 1
            self.next_honba = (self.honba + 1) if is_draw else 0

        if someone_busted or agari_yame or (not is_renchan and self.next_kyoku_index >= max_k):
            self.match_ended = True
            # 残りの供託リーチ棒はトップが獲得（雀魂ルール）
            if self.riichi_sticks > 0:
                order_top = sorted(
                    range(4),
                    key=lambda s: (-self.scores[s], (s - self.initial_dealer_seat) % 4),
                )
                self.scores[order_top[0]] += self.riichi_sticks * 1000
                self.riichi_sticks = 0
            self._build_and_save_match_summary(finished=True)
        else:
            # 途中経過でも最新牌譜を保存しておく
            self._build_and_save_match_summary(finished=False)

    def _build_rankings(self) -> List[Dict[str, Any]]:
        return compute_rule_rankings(
            scores=self.scores,
            player_names=self.player_names,
            initial_dealer_seat=self.initial_dealer_seat,
            rule_profile=self.rule_profile,
        )

    def get_current_paifu_record(self, finished: Optional[bool] = None) -> Dict[str, Any]:
        rankings = self._build_rankings()
        return {
            "match_id": self.match_id,
            "created_at": self.match_created_at,
            "match_mode": self.match_mode,
            "rule_profile": self.rule_profile,
            "starting_wind": self.starting_wind_setting,
            "initial_dealer_seat": self.initial_dealer_seat,
            "user_starting_wind_idx": (0 - self.initial_dealer_seat) % 4,
            "player_names": list(self.player_names),
            "final_scores": list(self.scores),
            "rankings": rankings,
            "finished": self.match_ended if finished is None else finished,
            "rounds": list(self.match_rounds_paifu),
        }

    def _build_and_save_match_summary(self, finished: bool) -> None:
        rec = self.get_current_paifu_record(finished=finished)
        if self.match_rounds_paifu:
            save_paifu_record(rec)
        if finished:
            self.match_summary = build_paifu_review_summary(rec)

    def _build_round_grade(self) -> Dict[str, Any]:
        """打牌評価値（EVロス・連続スコア）＋鳴き判断評価値を統合した局後成績レポートを生成する"""
        d_revs = self.user_turn_reviews
        m_revs = self.user_meld_reviews

        d_cnt = len(d_revs)
        m_cnt = len(m_revs)
        total_cnt = d_cnt + m_cnt

        d_scores = [float(r.get("score", 100.0 if r.get("is_match") else 60.0)) for r in d_revs]
        m_scores = [float(m.get("score", 100.0 if m.get("is_match") else 55.0)) for m in m_revs]
        all_scores = d_scores + m_scores

        discard_score = round(sum(d_scores) / d_cnt, 1) if d_cnt > 0 else 100.0
        meld_score = round(sum(m_scores) / m_cnt, 1) if m_cnt > 0 else None
        overall_score = round(sum(all_scores) / total_cnt, 1) if total_cnt > 0 else 100.0

        exact_matches = sum(1 for r in d_revs if r.get("is_match"))
        exact_match_rate = round((exact_matches / d_cnt) * 100.0, 1) if d_cnt > 0 else 100.0

        # 良手率（最善または僅差の次善手：打牌・鳴き込み）
        good_cnt = sum(1 for r in d_revs if r.get("is_match") or float(r.get("ev_loss", 0.0)) <= 18.0 or float(r.get("score", 0.0)) >= 85.0)
        good_cnt += sum(1 for m in m_revs if m.get("is_match") or float(m.get("ev_loss", 0.0)) <= 18.0 or float(m.get("score", 0.0)) >= 85.0)
        good_rate = round((good_cnt / total_cnt) * 100.0, 1) if total_cnt > 0 else 100.0

        meld_matches = sum(1 for m in m_revs if m.get("is_match"))
        meld_match_rate = round((meld_matches / m_cnt) * 100.0, 1) if m_cnt > 0 else None

        total_ev_loss = round(
            sum(float(r.get("ev_loss", 0.0)) for r in d_revs) + sum(float(m.get("ev_loss", 0.0)) for m in m_revs),
            1,
        )
        avg_ev_loss = round(total_ev_loss / total_cnt, 1) if total_cnt > 0 else 0.0

        blunders = sum(1 for r in d_revs if r.get("severity") == "blunder") + sum(1 for m in m_revs if m.get("severity") == "blunder")
        mistakes = sum(1 for r in d_revs if r.get("severity") == "mistake") + sum(1 for m in m_revs if m.get("severity") == "mistake")

        # 総合ランク算出
        if overall_score >= 93.0 and blunders == 0:
            grade, grade_color = "S+", "#fde047"
            comment = "圧巻の精度です！打牌・鳴き判断ともに期待値ロスが極めて小さく、雀聖レベルの選択でした。"
        elif overall_score >= 86.0:
            grade, grade_color = "S", "#34d399"
            comment = "非常に高水準な内容です。細かい次善手を詰めればさらに安定した収支に繋がります。"
        elif overall_score >= 78.0:
            grade, grade_color = "A", "#38bdf8"
            comment = "良好なバランスで打てています。下の注目ミス局面をタップして振り返るとさらに伸びます。"
        elif overall_score >= 68.0:
            grade, grade_color = "B", "#fbbf24"
            comment = "いくつか大きめの期待値ロスがありました。悪手カードをタップして最善手順を確認しましょう。"
        elif overall_score >= 55.0:
            grade, grade_color = "C", "#fb923c"
            comment = "損失の大きい選択が複数見られます。牌効率・押し引き・鳴き基準を局面再現で復習しましょう。"
        else:
            grade, grade_color = "D", "#f43f5e"
            comment = "大きな期待値ロスが重なった局でした。ワースト局面をタップしてAIの評価値を確認しましょう。"

        # 打牌ミス＋鳴きミスをEVロス降順で統合した再現可能リスト
        notable: List[Dict[str, Any]] = []
        for idx, r in enumerate(d_revs):
            if not r.get("is_match") and float(r.get("ev_loss", 0.0)) >= 12.0:
                entry = dict(r)
                entry["kind"] = "discard"
                entry["review_index"] = idx
                notable.append(entry)
        for idx, m in enumerate(m_revs):
            if not m.get("is_match") and float(m.get("ev_loss", 0.0)) >= 15.0:
                entry = dict(m)
                entry["kind"] = "meld"
                entry["review_index"] = idx
                notable.append(entry)

        notable.sort(key=lambda x: -float(x.get("ev_loss", 0.0)))

        return {
            "overall_score": overall_score,
            "grade": grade,
            "grade_color": grade_color,
            "comment": comment,
            "discard_score": discard_score,
            "meld_score": meld_score,
            "exact_match_rate": exact_match_rate,
            "good_rate": good_rate,
            "meld_match_rate": meld_match_rate,
            "total_decisions": total_cnt,
            "discard_count": d_cnt,
            "meld_count": m_cnt,
            "blunders": blunders,
            "mistakes": mistakes,
            "total_ev_loss": total_ev_loss,
            "avg_ev_loss": avg_ev_loss,
            "notable_mistakes": notable[:6],
        }

    def _finish_round_by_win(
        self,
        winner_seat: int,
        loser_seat: Optional[int],
        win_tile136: int,
        win_res: Dict,
        is_tsumo: bool,
    ) -> None:
        self.phase = "round_end"
        score_deltas = [0, 0, 0, 0]
        total_pts = win_res["total_points"]
        honba_pts = self.honba * 300
        riichi_bonus = self.riichi_sticks * 1000

        if is_tsumo:
            is_winner_dealer = (winner_seat == self.dealer_seat)
            for p in range(4):
                if p == winner_seat:
                    continue
                if is_winner_dealer:
                    pay = win_res["points_main"] + self.honba * 100
                else:
                    base_pay = win_res["points_main"] if p == self.dealer_seat else win_res["points_additional"]
                    pay = base_pay + self.honba * 100
                score_deltas[p] -= pay
                score_deltas[winner_seat] += pay
            score_deltas[winner_seat] += riichi_bonus
        else:
            assert loser_seat is not None
            pay = total_pts + honba_pts
            score_deltas[loser_seat] -= pay
            score_deltas[winner_seat] += pay + riichi_bonus

        for p in range(4):
            self.scores[p] += score_deltas[p]

        self.riichi_sticks = 0
        win_type_ja = "ツモ和了" if is_tsumo else f"ロン和了（放銃: {self.player_names[loser_seat]}）"
        self.action_logs.append(
            f"🎉 {self.player_names[winner_seat]} が {win_type_ja}！ {win_res['han']}翻{win_res['fu']}符 {total_pts}点"
        )

        current_round_label = self._round_label_from_index(self.kyoku_index)
        round_grade = self._build_round_grade()
        worst_plays = sorted(
            [r for r in self.user_turn_reviews if not r["is_match"]],
            key=lambda x: -x["ev_loss"],
        )[:3]

        if not self._round_recorded:
            self._round_recorded = True
            if not self.yakuman_mode:
                record_match_round(
                    round_label=current_round_label,
                    result_type="tsumo" if is_tsumo else "ron",
                    user_won=(winner_seat == 0),
                    user_dealt_in=(loser_seat == 0),
                    user_riichi=self.is_riichi[0],
                    user_melded=(len(self.melds[0]) > 0),
                    win_points=total_pts if winner_seat == 0 else 0,
                    reviews=self.user_turn_reviews,
                    meld_reviews=self.user_meld_reviews,
                    blind_mode=self.blind_mode,
                )

        # 和了者の手牌（ツモ時はアガリ牌を除いた3n+1枚に整理し、アガリ牌は別枠表示）
        winner_hand_closed_ids = list(self.hands[winner_seat])
        if is_tsumo and win_tile136 in winner_hand_closed_ids:
            winner_hand_closed_ids.remove(win_tile136)
        winner_hand_closed_ids.sort()
        winner_is_riichi = bool(self.is_riichi[winner_seat])

        # 点数ランク表記（満貫・跳満・倍満・三倍満・役満・W役満など）
        han_val = int(win_res["han"])
        fu_val = int(win_res["fu"])
        is_yakuman_win = any(int(y.get("han", 0)) >= 13 for y in (win_res.get("yaku") or []))
        if is_yakuman_win:
            ym_mult = max(1, han_val // 13)
            score_rank_label = "役満" if ym_mult == 1 else ("W役満" if ym_mult == 2 else f"{ym_mult}倍役満")
        elif han_val >= 13:
            score_rank_label = "数え役満"
        elif han_val >= 11:
            score_rank_label = "三倍満"
        elif han_val >= 8:
            score_rank_label = "倍満"
        elif han_val >= 6:
            score_rank_label = "跳満"
        elif han_val >= 5 or (han_val == 4 and fu_val >= 40) or (han_val == 3 and fu_val >= 70):
            score_rank_label = "満貫"
        else:
            score_rank_label = ""

        self.round_result = {
            "type": "tsumo" if is_tsumo else "ron",
            "round_label": current_round_label,
            "winner_seat": winner_seat,
            "winner_name": self.player_names[winner_seat],
            "loser_seat": loser_seat,
            "loser_name": self.player_names[loser_seat] if loser_seat is not None else None,
            "winner_is_riichi": winner_is_riichi,
            "winner_is_dealer": (winner_seat == self.dealer_seat),
            "win_tile": tile136_to_dict(win_tile136),
            "winner_hand": [tile136_to_dict(t) for t in winner_hand_closed_ids],
            "winner_melds": list(self.melds[winner_seat]),
            "dora_indicators": [tile136_to_dict(d) for d in self.dora_indicators],
            "dora_tiles": [tile34_to_dict(get_dora_tile34(d // 4)) for d in self.dora_indicators],
            "ura_dora_indicators": [tile136_to_dict(u) for u in self.ura_indicators] if winner_is_riichi else [],
            "ura_dora_tiles": [tile34_to_dict(get_dora_tile34(u // 4)) for u in self.ura_indicators] if winner_is_riichi else [],
            "han": han_val,
            "fu": fu_val,
            "score_rank_label": score_rank_label,
            "yaku": win_res["yaku"],
            "total_points": total_pts,
            "points_main": win_res.get("points_main", total_pts),
            "points_additional": win_res.get("points_additional", 0),
            "score_deltas": score_deltas,
            "player_names": list(self.player_names),
            "reviews": self.user_turn_reviews,
            "worst_plays": worst_plays,
            "meld_reviews": self.user_meld_reviews,
            "round_grade": round_grade,
            "notable_mistakes": round_grade["notable_mistakes"],
            "blind_mode": self.blind_mode,
        }

        if self.current_round_paifu is not None:
            self.current_round_paifu["user_reviews"] = list(self.user_turn_reviews)
            self.current_round_paifu["user_meld_reviews"] = list(self.user_meld_reviews)
            self.current_round_paifu["result"] = {
                "type": "tsumo" if is_tsumo else "ron",
                "winner_seat": winner_seat,
                "loser_seat": loser_seat,
                "win_tile136": win_tile136,
                "winner_hand136": sorted(self.hands[winner_seat]),
                "winner_is_riichi": self.is_riichi[winner_seat],
                "han": win_res["han"],
                "fu": win_res["fu"],
                "yaku": win_res["yaku"],
                "total_points": total_pts,
                "score_deltas": score_deltas,
                "scores_end": list(self.scores),
            }
            self.current_round_paifu["result_public"] = {
                "type": "tsumo" if is_tsumo else "ron",
                "winner_name": self.player_names[winner_seat],
                "loser_name": self.player_names[loser_seat] if loser_seat is not None else None,
                "han": win_res["han"],
                "fu": win_res["fu"],
                "total_points": total_pts,
                "yaku": win_res["yaku"],
                "score_deltas": score_deltas,
            }
            self.match_rounds_paifu.append(self.current_round_paifu)
            self.current_round_paifu = None

        self._finalize_round_progression(is_renchan=(winner_seat == self.dealer_seat), is_draw=False)

    def _handle_exhaustive_draw(self) -> None:
        self.phase = "round_end"
        tenpai_seats = []
        for p in range(4):
            c34 = tiles136_to_counts34(self.hands[p])
            if calculate_shanten(c34, len(self.melds[p])) == 0:
                tenpai_seats.append(p)

        score_deltas = [0, 0, 0, 0]
        if 0 < len(tenpai_seats) < 4:
            recv = 3000 // len(tenpai_seats)
            pay = 3000 // (4 - len(tenpai_seats))
            for p in range(4):
                score_deltas[p] = recv if p in tenpai_seats else -pay
                self.scores[p] += score_deltas[p]

        current_round_label = self._round_label_from_index(self.kyoku_index)
        round_grade = self._build_round_grade()
        worst_plays = sorted(
            [r for r in self.user_turn_reviews if not r["is_match"]],
            key=lambda x: -x["ev_loss"],
        )[:3]

        if not self._round_recorded:
            self._round_recorded = True
            if not self.yakuman_mode:
                record_match_round(
                    round_label=current_round_label,
                    result_type="draw",
                    user_won=False,
                    user_dealt_in=False,
                    user_riichi=self.is_riichi[0],
                    user_melded=(len(self.melds[0]) > 0),
                    win_points=0,
                    reviews=self.user_turn_reviews,
                    meld_reviews=self.user_meld_reviews,
                    blind_mode=self.blind_mode,
                )

        self.action_logs.append(f"🌊 流局（荒牌平局） - 聴牌: {len(tenpai_seats)}名")
        self.round_result = {
            "type": "draw",
            "round_label": current_round_label,
            "tenpai_seats": tenpai_seats,
            "score_deltas": score_deltas,
            "reviews": self.user_turn_reviews,
            "worst_plays": worst_plays,
            "meld_reviews": self.user_meld_reviews,
            "round_grade": round_grade,
            "notable_mistakes": round_grade["notable_mistakes"],
            "blind_mode": self.blind_mode,
        }

        if self.current_round_paifu is not None:
            self.current_round_paifu["user_reviews"] = list(self.user_turn_reviews)
            self.current_round_paifu["user_meld_reviews"] = list(self.user_meld_reviews)
            self.current_round_paifu["result"] = {
                "type": "draw",
                "tenpai_seats": tenpai_seats,
                "score_deltas": score_deltas,
                "scores_end": list(self.scores),
                "end_hands136": [sorted(h) for h in self.hands],
            }
            self.current_round_paifu["result_public"] = {
                "type": "draw",
                "tenpai_seats": tenpai_seats,
                "score_deltas": score_deltas,
            }
            self.match_rounds_paifu.append(self.current_round_paifu)
            self.current_round_paifu = None

        self._finalize_round_progression(is_renchan=(self.dealer_seat in tenpai_seats), is_draw=True)

    def get_public_state(self) -> Dict[str, Any]:
        can_tsumo = False
        can_riichi = False
        riichi_discard_ids: List[int] = []
        self_kan_options: List[Dict[str, Any]] = []

        if self.phase == "wait_user_discard":
            if self.last_drawn_tile is not None:
                win_check = self._can_win_on_tile(0, self.last_drawn_tile, is_tsumo=True)
                can_tsumo = (win_check is not None)
            self_kan_options = self._get_user_self_kan_options()

        need_miai_coach = (
            self.phase == "wait_user_discard"
            and len(self.hands[0]) % 3 == 2
            and (not self.is_riichi[0] or bool(self_kan_options))
        )
        miai_coach: Optional[Dict[str, Any]] = None
        if need_miai_coach:
            miai_coach = self._eval_seat_with_miai(0, with_outcome=True)

        coach_analysis = evaluate_hand_with_ai(
            tiles136=self.hands[0],
            dora_indicators136=self.dora_indicators,
            visible34=self._get_visible34(),
            opponents=self._get_opponents_info(0),
            round_wind=self.round_wind,
            seat_wind=self._get_seat_wind(0),
            turn=self.turn_count,
            melds_count=len(self.melds[0]),
            open_melds=self.melds[0],
            score_situation=self._infer_score_situation(0),
            rule_profile=self.rule_profile,
            miai_result=miai_coach,
            use_miai=need_miai_coach,
            from_live_session=(miai_coach is not None),
        )

        if self.phase == "wait_user_discard":
            if not self.is_riichi[0] and self._is_menzen(0) and self.scores[0] >= 1000 and len(self.live_wall) >= 4:
                for c in coach_analysis.get("candidates", []):
                    if c["shanten_after"] == 0 and c["ukeire_count"] > 0:
                        riichi_discard_ids.append(c["tile"]["id"])
                can_riichi = len(riichi_discard_ids) > 0

        call_coach_analysis: Optional[Dict[str, Any]] = None
        opps_for_user = self._get_opponents_info(0)
        has_riichi_threat = any(o.get("is_riichi", False) for o in opps_for_user)

        if self.phase == "wait_user_call" and self.pending_call_options:
            pcall = self.pending_call_options
            if pcall.get("can_pon") or pcall.get("can_chi") or pcall.get("can_kan"):
                from_rel = (int(pcall.get("from_seat", 1)) - 0) % 4
                miai_call_coach = self._eval_seat_with_miai(0, with_outcome=True)
                call_coach_analysis = evaluate_meld_options_for_coach(
                    hand136=self.hands[0],
                    melds=self.melds[0],
                    discard_tid=int(pcall["discard_tile"]["id"]),
                    pending_call=pcall,
                    from_seat_rel=from_rel,
                    dora_indicators136=self.dora_indicators,
                    round_wind=self.round_wind,
                    seat_wind=self._get_seat_wind(0),
                    turn=self.turn_count,
                    visible34=self._get_visible34(),
                    has_riichi_threat=has_riichi_threat,
                    score_situation=self._infer_score_situation(0),
                    rule_profile=self.rule_profile,
                    miai_result=miai_call_coach,
                )
        elif self.phase == "wait_user_discard" and self_kan_options:
            call_coach_analysis = evaluate_self_kan_for_coach(
                hand136=self.hands[0],
                melds=self.melds[0],
                self_kan_options=self_kan_options,
                is_riichi=self.is_riichi[0],
                has_riichi_threat=has_riichi_threat,
                remaining_tiles=len(self.live_wall),
                kan_count=self.kan_count,
                miai_result=miai_coach,
            )

        round_label = self._round_label_from_index(self.kyoku_index)

        players_state = []
        for p in range(4):
            seat_wind_idx = self._get_seat_wind(p)
            st_key = self.seat_ai_styles.get(p, "") if p > 0 else "human"
            st_meta = AI_CHARACTER_CATALOG.get(st_key, {}) if p > 0 else {}
            players_state.append({
                "seat": p,
                "name": self.player_names[p],
                "ai_style_key": st_key,
                "ai_style_label": st_meta.get("label", "プレイヤー" if p == 0 else ""),
                "ai_style_desc": st_meta.get("desc", "あなた自身の操作席です。" if p == 0 else ""),
                "score": self.scores[p],
                "seat_wind": seat_wind_idx,
                "seat_wind_name": WIND_NAMES[seat_wind_idx],
                "is_dealer": p == self.dealer_seat,
                "is_riichi": self.is_riichi[p],
                "riichi_turn": self.riichi_turn[p],
                "hand_count": len(self.hands[p]),
                "hand": [tile136_to_dict(t) for t in self.hands[p]] if (p == 0 or self.phase == "round_end") else [],
                "discards": self.discards[p],
                "melds": self.melds[p],
            })

        total_rev = len(self.user_turn_reviews)
        match_rev = sum(1 for r in self.user_turn_reviews if r["is_match"])
        ai_match_rate = round((match_rev / total_rev) * 100.0, 1) if total_rev > 0 else 100.0

        return {
            "match_id": self.match_id,
            "match_mode": self.match_mode,
            "match_mode_label": "東風戦" if self.match_mode == "tonpu" else "半荘戦",
            "rule_profile": self.rule_profile,
            "rule_meta": RULE_PROFILES[self.rule_profile],
            "starting_wind": self.starting_wind_setting,
            "user_starting_wind_name": WIND_NAMES[(0 - self.initial_dealer_seat) % 4],
            "kyoku_index": self.kyoku_index,
            "max_kyoku": self._max_kyoku(),
            "round_label": round_label,
            "round_wind": self.round_wind,
            "dealer_seat": self.dealer_seat,
            "honba": self.honba,
            "riichi_sticks": self.riichi_sticks,
            "remaining_tiles": len(self.live_wall),
            "turn_count": self.turn_count,
            "dora_indicators": [tile136_to_dict(d) for d in self.dora_indicators],
            "dora_tiles": [tile34_to_dict(get_dora_tile34(d // 4)) for d in self.dora_indicators],
            "phase": self.phase,
            "match_ended": self.match_ended,
            "match_summary": self.match_summary,
            "recorded_rounds_count": len(self.match_rounds_paifu),
            "last_drawn_tile": tile136_to_dict(self.last_drawn_tile) if (self.last_drawn_tile is not None and self.current_turn_seat == 0) else None,
            "last_discard_seat": self.last_discard_seat,
            "players": players_state,
            "user_hand_str": tiles136_to_hand_string(self.hands[0]),
            "can_tsumo": can_tsumo,
            "can_riichi": can_riichi,
            "riichi_discard_ids": riichi_discard_ids,
            "self_kan_options": self_kan_options,
            "pending_call": self.pending_call_options,
            "coach_analysis": coach_analysis,
            "call_coach_analysis": call_coach_analysis,
            "ai_catalog": list(AI_CHARACTER_CATALOG.values()),
            "ai_engine": get_miai_status(),
            "seat_ai_styles": {str(k): v for k, v in self.seat_ai_styles.items()},
            "round_result": self.round_result,
            "ai_match_rate": ai_match_rate,
            "blind_mode": self.blind_mode,
            "yakuman_mode": self.yakuman_mode,
            "yakuman_target_label": self.yakuman_target_label,
            "rule_options": dict(self.rule_options),
            "action_logs": self.action_logs[-18:],
            "step_events": self.step_events,
        }
