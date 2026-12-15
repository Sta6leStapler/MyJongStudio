from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any

from backend.tiles import (
    tile136_to_dict,
    tile34_to_dict,
    get_dora_tile34,
    tiles136_to_hand_string,
)

WIND_NAMES_JA = ["東", "南", "西", "北"]
SUIT_KEYS = ("m", "p", "s")
SUIT_NAMES_JA = {"m": "萬子", "p": "筒子", "s": "索子"}
WAIT_CATEGORY_JA = {
    "ryanmen": "両面待ち",
    "kanchan": "カンチャン待ち",
    "penchan": "ペンチャン待ち",
    "shanpon": "シャンポン待ち",
}


@dataclass
class DiscardTile:
    tile136: int
    turn: int
    is_tsumogiri: bool = False
    is_riichi_declaration: bool = False

    @property
    def tile34(self) -> int:
        return self.tile136 // 4

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tile": tile136_to_dict(self.tile136),
            "turn": self.turn,
            "is_tsumogiri": self.is_tsumogiri,
            "is_riichi_declaration": self.is_riichi_declaration,
        }


@dataclass
class PlayerRiver:
    seat: int  # 0:自家, 1:下家, 2:対家, 3:上家
    name: str
    wind: int  # 0:東, 1:南, 2:西, 3:北
    score: int = 25000
    is_riichi: bool = False
    riichi_turn: Optional[int] = None
    discards: List[DiscardTile] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "seat": self.seat,
            "name": self.name,
            "wind": self.wind,
            "wind_name": WIND_NAMES_JA[self.wind % 4],
            "score": self.score,
            "is_riichi": self.is_riichi,
            "riichi_turn": self.riichi_turn,
            "discards": [d.to_dict() for d in self.discards],
        }


@dataclass(frozen=True)
class SujiInfo:
    suji_id: str      # 例: "p_14"
    label: str        # 例: "1-4p"
    suit: str         # "m" | "p" | "s"
    suit_idx: int     # 0 | 1 | 2
    low_num: int      # 1..6
    high_num: int     # 4..9
    low_tile34: int
    high_tile34: int
    taatsu_tiles34: tuple  # (low_tile34 + 1, high_tile34 - 1)


@dataclass
class SujiStepAnalysis:
    most_discarded_suit: str
    most_discarded_suit_ja: str
    riichi_suit_discard_counts: Dict[str, int]
    table_suit_discard_counts: Dict[str, int]
    eliminated_by_genbutsu: List[str]
    wall_tiles34: List[int]
    eliminated_by_wall: Dict[str, List[str]]
    early_discards: List[Dict[str, Any]]
    weakened_by_early_discard: List[str]
    strengthened_opposite_suji: List[str]
    honmei_suji: List[str]
    honmei_ryanmen_tiles34: List[int]
    summary_text: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "most_discarded_suit": self.most_discarded_suit,
            "most_discarded_suit_ja": self.most_discarded_suit_ja,
            "riichi_suit_discard_counts": self.riichi_suit_discard_counts,
            "table_suit_discard_counts": self.table_suit_discard_counts,
            "eliminated_by_genbutsu": self.eliminated_by_genbutsu,
            "wall_tiles": [tile34_to_dict(t) for t in self.wall_tiles34],
            "wall_tiles34": list(self.wall_tiles34),
            "eliminated_by_wall": self.eliminated_by_wall,
            "early_discards": self.early_discards,
            "weakened_by_early_discard": self.weakened_by_early_discard,
            "strengthened_opposite_suji": self.strengthened_opposite_suji,
            "honmei_suji": self.honmei_suji,
            "honmei_ryanmen_tiles34": list(self.honmei_ryanmen_tiles34),
            "honmei_ryanmen_tiles": [tile34_to_dict(t) for t in self.honmei_ryanmen_tiles34],
            "summary_text": self.summary_text,
        }


@dataclass
class GukeiAroundTile:
    tile34: int
    offset: int          # -2, -1, +1, +2
    visible_count: int
    status: str          # "genbutsu" | "filtered_2plus" | "wall_4" | "dangerous"
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tile": tile34_to_dict(self.tile34),
            "tile34": self.tile34,
            "offset": self.offset,
            "visible_count": self.visible_count,
            "status": self.status,
            "reason": self.reason,
        }


@dataclass
class GukeiStepAnalysis:
    declaration_tile34: int
    around_tiles: List[GukeiAroundTile]
    filtered_out_tiles34: List[int]
    dangerous_gukei_tiles34: List[int]
    summary_text: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "declaration_tile": tile34_to_dict(self.declaration_tile34),
            "declaration_tile34": self.declaration_tile34,
            "around_tiles": [a.to_dict() for a in self.around_tiles],
            "filtered_out_tiles34": list(self.filtered_out_tiles34),
            "filtered_out_tiles": [tile34_to_dict(t) for t in self.filtered_out_tiles34],
            "dangerous_gukei_tiles34": list(self.dangerous_gukei_tiles34),
            "dangerous_gukei_tiles": [tile34_to_dict(t) for t in self.dangerous_gukei_tiles34],
            "summary_text": self.summary_text,
        }


@dataclass
class ContradictionStepAnalysis:
    has_contradiction: bool
    wall_adjacent_tile34: Optional[int] = None
    related_past_discard34: Optional[int] = None
    seemingly_honmei_suji: List[str] = field(default_factory=list)
    negated_suji: List[str] = field(default_factory=list)
    negated_tiles34: List[int] = field(default_factory=list)
    summary_text: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "has_contradiction": self.has_contradiction,
            "wall_adjacent_tile": tile34_to_dict(self.wall_adjacent_tile34) if self.wall_adjacent_tile34 is not None else None,
            "wall_adjacent_tile34": self.wall_adjacent_tile34,
            "related_past_discard": tile34_to_dict(self.related_past_discard34) if self.related_past_discard34 is not None else None,
            "related_past_discard34": self.related_past_discard34,
            "seemingly_honmei_suji": self.seemingly_honmei_suji,
            "negated_suji": self.negated_suji,
            "negated_tiles34": list(self.negated_tiles34),
            "negated_tiles": [tile34_to_dict(t) for t in self.negated_tiles34],
            "summary_text": self.summary_text,
        }


@dataclass
class ReadingAnalysis:
    visible_counts34: List[int]
    riichi_genbutsu34: List[int]
    step1: SujiStepAnalysis
    step2: GukeiStepAnalysis
    step3: ContradictionStepAnalysis
    expected_target_tiles34: List[int]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "visible_counts34": list(self.visible_counts34),
            "riichi_genbutsu34": list(self.riichi_genbutsu34),
            "step1": self.step1.to_dict(),
            "step2": self.step2.to_dict(),
            "step3": self.step3.to_dict(),
            "expected_target_tiles34": list(self.expected_target_tiles34),
            "expected_target_tiles": [tile34_to_dict(t) for t in self.expected_target_tiles34],
        }


@dataclass
class RiichiReadingProblem:
    problem_id: str
    difficulty: str           # "standard" | "advanced"
    wait_category: str        # "ryanmen" | "kanchan" | "penchan" | "shanpon"
    round_wind: int
    seat_wind: int
    turn: int
    dora_indicator136: int
    user_hand136: List[int]
    riichi_seat: int
    players: List[PlayerRiver]
    riichi_hand136: List[int]
    declaration_tile136: int
    actual_waits34: List[int]
    analysis: ReadingAnalysis
    round_number: int = 1     # 1〜4局
    honba: int = 0            # 本場数
    riichi_sticks: int = 1    # 供託リーチ棒本数（リーチ者分を含む）

    def to_public_dict(self) -> Dict[str, Any]:
        dora_t34 = get_dora_tile34(self.dora_indicator136 // 4)
        round_wind_name = WIND_NAMES_JA[self.round_wind % 4]
        return {
            "problem_id": self.problem_id,
            "difficulty": self.difficulty,
            "round_wind": self.round_wind,
            "round_wind_name": round_wind_name,
            "round_number": self.round_number,
            "round_label": f"{round_wind_name}{self.round_number}局",
            "honba": self.honba,
            "riichi_sticks": self.riichi_sticks,
            "seat_wind": self.seat_wind,
            "seat_wind_name": WIND_NAMES_JA[self.seat_wind % 4],
            "turn": self.turn,
            "dora_indicators": [tile136_to_dict(self.dora_indicator136)],
            "dora_tiles": [tile34_to_dict(dora_t34)],
            "user_hand": [tile136_to_dict(t) for t in self.user_hand136],
            "user_hand_str": tiles136_to_hand_string(self.user_hand136),
            "riichi_seat": self.riichi_seat,
            "riichi_player_name": self.players[self.riichi_seat].name,
            "players": [p.to_dict() for p in self.players],
        }

    def to_solution_dict(self) -> Dict[str, Any]:
        return {
            "problem_id": self.problem_id,
            "difficulty": self.difficulty,
            "wait_category": self.wait_category,
            "wait_category_ja": WAIT_CATEGORY_JA.get(self.wait_category, self.wait_category),
            "riichi_hand": [tile136_to_dict(t) for t in sorted(self.riichi_hand136)],
            "riichi_hand_str": tiles136_to_hand_string(self.riichi_hand136),
            "declaration_tile": tile136_to_dict(self.declaration_tile136),
            "actual_waits34": list(self.actual_waits34),
            "actual_waits": [tile34_to_dict(t) for t in self.actual_waits34],
            "analysis": self.analysis.to_dict(),
        }


@dataclass
class EvaluationResult:
    score: int
    rank: str
    exact_match: bool
    hit_actual_wait: bool
    precision: float
    recall: float
    selected_tiles34: List[int]
    expected_tiles34: List[int]
    correct_hits34: List[int]
    missed_tiles34: List[int]
    false_positives34: List[int]
    elapsed_seconds: float
    feedback_headline: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "score": self.score,
            "rank": self.rank,
            "exact_match": self.exact_match,
            "hit_actual_wait": self.hit_actual_wait,
            "precision": round(self.precision * 100, 1),
            "recall": round(self.recall * 100, 1),
            "selected_tiles34": list(self.selected_tiles34),
            "selected_tiles": [tile34_to_dict(t) for t in self.selected_tiles34],
            "expected_tiles34": list(self.expected_tiles34),
            "expected_tiles": [tile34_to_dict(t) for t in self.expected_tiles34],
            "correct_hits34": list(self.correct_hits34),
            "correct_hits": [tile34_to_dict(t) for t in self.correct_hits34],
            "missed_tiles34": list(self.missed_tiles34),
            "missed_tiles": [tile34_to_dict(t) for t in self.missed_tiles34],
            "false_positives34": list(self.false_positives34),
            "false_positives": [tile34_to_dict(t) for t in self.false_positives34],
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "feedback_headline": self.feedback_headline,
        }
