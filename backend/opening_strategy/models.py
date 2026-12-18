from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

from backend.tiles import (
    get_dora_tile34,
    tile136_to_dict,
    tile34_to_dict,
    tiles136_to_hand_string,
)

RouteId = Literal["menzen", "honitsu", "chiitoitsu", "tanyao_balance"]
ArchetypeId = Literal["A", "B", "C", "D"]

WIND_NAMES_JA = ["東", "南", "西", "北"]
SUIT_KEYS = ("m", "p", "s")
SUIT_NAMES_JA = {"m": "萬子", "p": "筒子", "s": "索子", "z": "字牌"}

ROUTE_OPTIONS: List[Dict[str, str]] = [
    {
        "id": "menzen",
        "label": "メンゼン（リーチ）",
        "short_label": "メンゼン",
        "icon": "⚡",
        "description": "良形・打点を活かして素直にメンゼン進行＆リーチを目指す",
    },
    {
        "id": "honitsu",
        "label": "ホンイツ（染め手）",
        "short_label": "ホンイツ",
        "icon": "🎨",
        "description": "字牌と最多色を軸に、他色の不要牌から払って高打点の染め手へ寄せる",
    },
    {
        "id": "chiitoitsu",
        "label": "チートイツ",
        "short_label": "チートイツ",
        "icon": "🃏",
        "description": "対子・孤立字牌を活かしてチートイツ本線（必要に応じホンイツ両天秤）で進める",
    },
    {
        "id": "tanyao_balance",
        "label": "タンヤオ・バランス",
        "short_label": "タンヤオ・柔軟",
        "icon": "⚖️",
        "description": "3〜7の強いくっつき牌を残し、タンヤオ仕掛け・メンゼン・染め変化を柔軟に見る",
    },
]

ROUTE_LABEL_MAP: Dict[str, str] = {opt["id"]: opt["label"] for opt in ROUTE_OPTIONS}

ARCHETYPE_LABELS: Dict[str, str] = {
    "A": "パターンA：良形・高打点（メンゼン・リーチ）",
    "B": "パターンB：悪形・リーチのみ（ホンイツ / チートイツ）",
    "C": "パターンC：一見きれいな罠役（ホンイツ寄せ）",
    "D": "パターンD：バランス・くっつき型（柔軟な構え）",
}


@dataclass
class EarlyRiverInfo:
    seat: int  # 1:下家, 2:対家, 3:上家
    name: str
    wind: int  # 0:東, 1:南, 2:西, 3:北
    discards: List[int] = field(default_factory=list)  # tile136 list (1〜2巡目)
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "seat": self.seat,
            "name": self.name,
            "wind": self.wind,
            "wind_name": WIND_NAMES_JA[self.wind % 4],
            "discards": [tile136_to_dict(t) for t in self.discards],
            "note": self.note,
        }


@dataclass
class TaatsuBreakdown:
    completed_mentsu: int
    ryanmen_count: int
    kanchan_count: int
    penchan_count: int
    pair_count: int
    isolated_count: int
    gukei_total: int
    suit_counts: Dict[str, int]
    dominant_suit: Optional[str]
    dominant_with_honors: int
    yakuhai_tiles34: List[int]
    shanten_standard: int
    shanten_chiitoitsu: int
    shanten_honitsu: int
    dora_count: int
    menzen_expected_yaku: List[str]
    menzen_expected_han: int
    menzen_score_label: str
    block_labels: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "completed_mentsu": self.completed_mentsu,
            "ryanmen_count": self.ryanmen_count,
            "kanchan_count": self.kanchan_count,
            "penchan_count": self.penchan_count,
            "pair_count": self.pair_count,
            "isolated_count": self.isolated_count,
            "gukei_total": self.gukei_total,
            "suit_counts": dict(self.suit_counts),
            "dominant_suit": self.dominant_suit,
            "dominant_suit_ja": SUIT_NAMES_JA.get(self.dominant_suit or "", ""),
            "dominant_with_honors": self.dominant_with_honors,
            "yakuhai_tiles34": list(self.yakuhai_tiles34),
            "yakuhai_tiles": [tile34_to_dict(t) for t in self.yakuhai_tiles34],
            "shanten_standard": self.shanten_standard,
            "shanten_chiitoitsu": self.shanten_chiitoitsu,
            "shanten_honitsu": self.shanten_honitsu,
            "dora_count": self.dora_count,
            "menzen_expected_yaku": list(self.menzen_expected_yaku),
            "menzen_expected_han": self.menzen_expected_han,
            "menzen_score_label": self.menzen_score_label,
            "block_labels": list(self.block_labels),
        }


@dataclass
class StructuredExplanation:
    headline: str
    shape_and_value_basis: str
    why_this_route: str
    why_this_discard: str
    rejected_routes: Dict[str, str]
    river_context_note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "headline": self.headline,
            "shape_and_value_basis": self.shape_and_value_basis,
            "why_this_route": self.why_this_route,
            "why_this_discard": self.why_this_discard,
            "rejected_routes": dict(self.rejected_routes),
            "river_context_note": self.river_context_note,
        }


@dataclass
class OpeningStrategyProblem:
    problem_id: str
    archetype: ArchetypeId
    archetype_label: str
    sub_pattern: str
    round_label: str
    round_wind: int  # 0:東, 1:南
    seat_wind: int   # 0:東, 1:南, 2:西, 3:北
    turn: int        # 0〜3巡目
    dora_indicator136: int
    hand136: List[int]
    opponent_rivers: List[EarlyRiverInfo]
    correct_route: RouteId
    acceptable_routes: List[RouteId]
    correct_discards34: List[int]
    acceptable_discards34: List[int]
    primary_discard136: int
    analysis: TaatsuBreakdown
    explanation: StructuredExplanation

    def to_public_dict(self) -> Dict[str, Any]:
        dora_ind_t34 = self.dora_indicator136 // 4
        dora_t34 = get_dora_tile34(dora_ind_t34)
        return {
            "problem_id": self.problem_id,
            "round_label": self.round_label,
            "round_wind": self.round_wind,
            "round_wind_name": WIND_NAMES_JA[self.round_wind % 4],
            "seat_wind": self.seat_wind,
            "seat_wind_name": WIND_NAMES_JA[self.seat_wind % 4],
            "turn": self.turn,
            "dora_indicator": tile136_to_dict(self.dora_indicator136),
            "dora_tile": tile34_to_dict(dora_t34),
            "hand": [tile136_to_dict(t) for t in self.hand136],
            "hand_str": tiles136_to_hand_string(self.hand136),
            "opponent_rivers": [r.to_dict() for r in self.opponent_rivers],
            "route_options": ROUTE_OPTIONS,
        }

    def to_solution_dict(self) -> Dict[str, Any]:
        return {
            "archetype": self.archetype,
            "archetype_label": self.archetype_label,
            "sub_pattern": self.sub_pattern,
            "correct_route": self.correct_route,
            "correct_route_label": ROUTE_LABEL_MAP.get(self.correct_route, self.correct_route),
            "acceptable_routes": list(self.acceptable_routes),
            "acceptable_route_labels": [ROUTE_LABEL_MAP.get(r, r) for r in self.acceptable_routes],
            "primary_discard": tile136_to_dict(self.primary_discard136),
            "correct_discards34": list(self.correct_discards34),
            "correct_discards": [tile34_to_dict(t) for t in self.correct_discards34],
            "acceptable_discards34": list(self.acceptable_discards34),
            "acceptable_discards": [tile34_to_dict(t) for t in self.acceptable_discards34],
            "analysis": self.analysis.to_dict(),
            "explanation": self.explanation.to_dict(),
        }


@dataclass
class OpeningStrategyEvaluation:
    score: int
    rank: str  # "S" | "A" | "B" | "C"
    route_correct: bool
    route_acceptable: bool
    discard_correct: bool
    discard_acceptable: bool
    selected_route: str
    selected_route_label: str
    selected_tile_id: int
    selected_tile34: int
    elapsed_seconds: float
    feedback_headline: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "score": self.score,
            "rank": self.rank,
            "route_correct": self.route_correct,
            "route_acceptable": self.route_acceptable,
            "discard_correct": self.discard_correct,
            "discard_acceptable": self.discard_acceptable,
            "selected_route": self.selected_route,
            "selected_route_label": self.selected_route_label,
            "selected_tile_id": self.selected_tile_id,
            "selected_tile": tile136_to_dict(self.selected_tile_id) if self.selected_tile_id >= 0 else None,
            "selected_tile34": self.selected_tile34,
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "feedback_headline": self.feedback_headline,
        }
