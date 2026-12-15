import random
import time
from typing import Any, Dict, List, Optional, Tuple

from backend.tiles import (
    parse_hand_string_to_136,
    tiles136_to_hand_string,
    tile136_to_dict,
    tile34_to_dict,
    code_to_tile34,
    get_dora_tile34,
)
from backend.ai_brain import (
    evaluate_hand_with_ai,
    classify_decision_mistake,
    analyze_tile_safety,
    MISTAKE_TAXONOMY,
    SKILL_AXIS_META,
)

# ==================== 5軸・高精度 弱点診断問題バンク ====================
# すべての手牌は厳密に14枚。
# question_type:
#   - "discard": 通常の何切る・押し引き・安牌選択
#   - "riichi_choice": 聴牌時の「打牌 + リーチ or ダマ」判断
#   - "betaori_seq": 他家リーチに対する3巡連続ベタオリ手順（stepsで次巡ツモ＆他家捨て牌を定義）

DIAGNOSTIC_PROBLEM_BANK: List[Dict[str, Any]] = [
    # ==================== 1. 牌効率・手組み (efficiency) ====================
    {
        "id": "eff_01",
        "axis": "efficiency",
        "question_type": "discard",
        "title": "ターツオーバー整理（ペンチャン vs 中張カンチャン）",
        "situation_label": "東1局 平場（25,000点）",
        "score_situation": "flat",
        "hand_str": "1267m2478p345788s",
        "dora_indicator_str": "5m",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 5,
        "opponents": [],
        "point": "6ブロックのターツオーバー。最も弱い愚形ターツから整理する基本手筋。",
    },
    {
        "id": "eff_02",
        "axis": "efficiency",
        "question_type": "discard",
        "title": "ヘッドレス1シャンテン（中膨れ 3445m vs 四連形 3456p）",
        "situation_label": "東2局 親番（26,000点）",
        "score_situation": "flat",
        "hand_str": "3445m3456p234678s",
        "dora_indicator_str": "2p",
        "round_wind": 0,
        "seat_wind": 0,
        "turn": 5,
        "opponents": [],
        "point": "雀頭候補の比較。受け入れ枚数と良形テンパイ率の差を見抜けるか。",
    },
    {
        "id": "eff_03",
        "axis": "efficiency",
        "question_type": "discard",
        "title": "孤立牌の切り順（1・9・2・8・中張牌・役牌の比較）",
        "situation_label": "東1局 序盤（25,000点）",
        "score_situation": "flat",
        "hand_str": "15m289p34567s55p16z",
        "dora_indicator_str": "3s",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 3,
        "opponents": [],
        "point": "序盤の孤立牌比較。くっつき価値の序列を正確に掴めているか。",
    },
    {
        "id": "eff_04",
        "axis": "efficiency",
        "question_type": "discard",
        "title": "完全イーシャンテン構想（2対子＋2両面の固定）",
        "situation_label": "東3局 平場（24,500点）",
        "score_situation": "flat",
        "hand_str": "23m34577p23678s66z",
        "dora_indicator_str": "1m",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 6,
        "opponents": [],
        "point": "対子2組＋両面2組の1シャンテン。無駄のない手広い打牌を選べるか。",
    },
    {
        "id": "eff_05",
        "axis": "efficiency",
        "question_type": "discard",
        "title": "複合形235sツモ時の6ブロック整理",
        "situation_label": "東1局 親番（25,000点）",
        "score_situation": "flat",
        "hand_str": "23479m3466p23577s",
        "dora_indicator_str": "2p",
        "round_wind": 0,
        "seat_wind": 0,
        "turn": 6,
        "opponents": [],
        "point": "端寄りカンチャンと2対子の比較。リャンカン・複合形を活かす選択。",
    },
    {
        "id": "eff_06",
        "axis": "efficiency",
        "question_type": "discard",
        "title": "くっつき1シャンテン（7m vs 2p のくっつき強度）",
        "situation_label": "東4局 平場（25,000点）",
        "score_situation": "flat",
        "hand_str": "2347m23456p34588s",
        "dora_indicator_str": "9s",
        "round_wind": 0,
        "seat_wind": 2,
        "turn": 7,
        "opponents": [],
        "point": "3面子1雀頭＋くっつき候補。中張牌の伸びと筋被りを比較する基本形。",
    },

    # ==================== 2. 打点構想 (value) ====================
    {
        "id": "val_01",
        "axis": "value",
        "question_type": "discard",
        "title": "三色＆ドラ4s受け vs 最大受け入れ両面",
        "situation_label": "東2局 平場（24,000点）",
        "score_situation": "flat",
        "hand_str": "23467m234p2355s11z",
        "dora_indicator_str": "3s",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 6,
        "opponents": [],
        "point": "ドラは4s。ドラ受けを残す打点構想と速度のバランス判断。",
    },
    {
        "id": "val_02",
        "axis": "value",
        "question_type": "discard",
        "title": "タンヤオ・赤5s使い切り vs 1s残し手広さ",
        "situation_label": "南1局 平場（22,000点）",
        "score_situation": "flat",
        "hand_str": "23467m23466p1230s",
        "dora_indicator_str": "5p",
        "round_wind": 1,
        "seat_wind": 2,
        "turn": 7,
        "opponents": [],
        "point": "赤ドラ5sを活かしつつタンヤオや良形打点を逃さない選択。",
    },
    {
        "id": "val_03",
        "axis": "value",
        "question_type": "discard",
        "title": "くっつき1シャンテン：赤5pキープ vs 7mキープ",
        "situation_label": "東1局 親番（25,000点）",
        "score_situation": "flat",
        "hand_str": "2347m2340p34588s9s",
        "dora_indicator_str": "1s",
        "round_wind": 0,
        "seat_wind": 0,
        "turn": 6,
        "opponents": [],
        "point": "赤ドラを含むくっつき牌と通常牌・端牌の明確な打点差評価。",
    },
    {
        "id": "val_04",
        "axis": "value",
        "question_type": "discard",
        "title": "ドラ表示5m（ドラ6m）の孤立ドラを切るか残すか",
        "situation_label": "南2局 ラス目（15,500点）",
        "score_situation": "trailing",
        "hand_str": "236m23467p345788s",
        "dora_indicator_str": "5m",
        "round_wind": 1,
        "seat_wind": 1,
        "turn": 5,
        "opponents": [],
        "point": "ラス目の打点作り。孤立ドラ6mを安易に切らず打点上昇を狙えるか。",
    },
    {
        "id": "val_05",
        "axis": "value",
        "question_type": "discard",
        "title": "ホンイツ移行か通常手か（萬子染め気配の分岐）",
        "situation_label": "南3局 ラス目（14,000点）",
        "score_situation": "trailing",
        "hand_str": "1234578m34p66775z",
        "dora_indicator_str": "9p",
        "round_wind": 1,
        "seat_wind": 2,
        "turn": 5,
        "opponents": [],
        "point": "萬子7枚＋役牌対子2組。ラス目で満貫以上のホンイツへ舵を切れるか。",
    },
    {
        "id": "val_06",
        "axis": "value",
        "question_type": "discard",
        "title": "ドラ表示4p（ドラ5p）＆赤5s：ドラを活かした打点重視の1シャンテン",
        "situation_label": "東3局 平場（25,000点）",
        "score_situation": "flat",
        "hand_str": "23478m23455p2309s",
        "dora_indicator_str": "4p",
        "round_wind": 0,
        "seat_wind": 3,
        "turn": 5,
        "opponents": [],
        "point": "ドラ5p対子＋赤5sの高打点手。端牌9sを払ってタンヤオ・ドラ3の満貫ルートを逃さない選択。",
    },

    # ==================== 3. 押し引き判断 (push_fold) ====================
    {
        "id": "pf_01",
        "axis": "push_fold",
        "question_type": "discard",
        "title": "親リーチに対するドラなし・愚形残りの1シャンテン",
        "situation_label": "東3局 平場（26,000点）｜親から先制リーチ",
        "score_situation": "flat",
        "hand_str": "1256m3479p2367s22z",
        "dora_indicator_str": "8m",
        "round_wind": 0,
        "seat_wind": 2,
        "turn": 10,
        "opponents": [
            {
                "name": "東家（親・リーチ）",
                "is_riichi": True,
                "discards": [0, 36, 72, 108, 112, 20, 56, 92],
                "safe_tiles34": [0, 9, 18, 27, 28, 5, 14, 23],
                "melds": [],
            }
        ],
        "point": "親リーチにドラなしの苦しい手。無スジを切らず現物の南(2z)でオリ判断できるか。",
    },
    {
        "id": "pf_02",
        "axis": "push_fold",
        "question_type": "discard",
        "title": "トップ目オーラス：子リーチに対する1シャンテンの押し引き",
        "situation_label": "南4局 オーラス トップ目（36,500点）｜2着目からリーチ",
        "score_situation": "leading",
        "hand_str": "23456m3467p3458s1z",
        "dora_indicator_str": "7s",
        "round_wind": 1,
        "seat_wind": 1,
        "turn": 11,
        "opponents": [
            {
                "name": "対家（2着目・リーチ）",
                "is_riichi": True,
                "discards": [108, 120, 32, 68, 104, 12, 48, 84],
                "safe_tiles34": [27, 30, 8, 17, 26, 3, 12, 21],
                "melds": [],
            }
        ],
        "point": "トップ目オーラスで放銃は厳禁。1シャンテンでも現物(東)で確実に守れるか。",
    },
    {
        "id": "pf_03",
        "axis": "push_fold",
        "question_type": "discard",
        "title": "ラス目の満貫級・両面テンパイ：他家リーチに押し切れるか",
        "situation_label": "南3局 ラス目（14,800点）｜対家からリーチ",
        "score_situation": "trailing",
        "hand_str": "23406m23466p4568s",
        "dora_indicator_str": "3m",
        "round_wind": 1,
        "seat_wind": 2,
        "turn": 10,
        "opponents": [
            {
                "name": "対家（リーチ）",
                "is_riichi": True,
                "discards": [108, 112, 0, 36, 72, 12, 52, 84],
                "safe_tiles34": [27, 28, 0, 9, 18, 3, 13, 21],
                "melds": [],
            }
        ],
        "point": "ラス目で赤5m＋ドラ4m絡みの良形テンパイ（打8sで4-7m両面待ち）。オリすぎず勝負できるか。",
    },
    {
        "id": "pf_04",
        "axis": "push_fold",
        "question_type": "discard",
        "title": "子リーチに対する2シャンテン安手（押しすぎチェック）",
        "situation_label": "東2局 平場（25,000点）｜下家から早いリーチ",
        "score_situation": "flat",
        "hand_str": "1357m2468p2478s55z",
        "dora_indicator_str": "2s",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 8,
        "opponents": [
            {
                "name": "下家（リーチ）",
                "is_riichi": True,
                "discards": [116, 124, 32, 68, 0, 36],
                "safe_tiles34": [29, 31, 8, 17, 0, 9],
                "melds": [],
            }
        ],
        "point": "ドラなし2シャンテンのバラバラ手。無スジを切らず現物(白=5z)で即撤退できるか。",
    },
    {
        "id": "pf_05",
        "axis": "push_fold",
        "question_type": "discard",
        "title": "親番・ドラ3の勝負手テンパイ：他家リーチへの真っ向勝負",
        "situation_label": "東1局 親番（25,000点）｜上家からリーチ",
        "score_situation": "dealer_attack",
        "hand_str": "23406m23466p3458s",
        "dora_indicator_str": "5p",
        "round_wind": 0,
        "seat_wind": 0,
        "turn": 9,
        "opponents": [
            {
                "name": "上家（リーチ）",
                "is_riichi": True,
                "discards": [108, 116, 0, 36, 72, 28, 64],
                "safe_tiles34": [27, 29, 0, 9, 18, 7, 16],
                "melds": [],
            }
        ],
        "point": "親番でドラ3（6p対子＋赤5m）の両面テンパイ。打8sで4-7m待ちの勝負手へしっかり押し返す判断。",
    },
    {
        "id": "pf_06",
        "axis": "push_fold",
        "question_type": "discard",
        "title": "3副露の満貫気配に対する中盤の押し引き",
        "situation_label": "南2局 2着目（29,000点）｜下家が3副露テンパイ気配",
        "score_situation": "leading",
        "hand_str": "1245m3578p2368s44z",
        "dora_indicator_str": "6p",
        "round_wind": 1,
        "seat_wind": 1,
        "turn": 11,
        "opponents": [
            {
                "name": "下家（3副露）",
                "is_riichi": False,
                "discards": [120, 108, 0, 36, 72, 16, 88],
                "safe_tiles34": [30, 27, 0, 9, 18, 4, 22],
                "melds": [
                    {"type": "pon", "tiles": [{"tile34": 31}, {"tile34": 31}, {"tile34": 31}]},
                    {"type": "chi", "tiles": [{"tile34": 12}, {"tile34": 13}, {"tile34": 14}]},
                    {"type": "pon", "tiles": [{"tile34": 15}, {"tile34": 15}, {"tile34": 15}]},
                ],
            }
        ],
        "point": "3副露（ドラ絡み）に対しドラなし2シャンテン。北(4z)の現物で安全にオリられるか。",
    },

    # ==================== 4. オリ・安牌選択 (defense) ====================
    {
        "id": "def_01",
        "axis": "defense",
        "question_type": "discard",
        "title": "現物なし！中スジ5m vs 端牌 vs 無スジ5pの安全度比較",
        "situation_label": "東3局 平場（25,000点）｜下家リーチ・現物なし",
        "score_situation": "leading",
        "hand_str": "159m23467p23478s5p",
        "dora_indicator_str": "1m",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 11,
        "opponents": [
            {
                "name": "下家（リーチ）",
                "is_riichi": True,
                "discards": [4, 28, 48, 84, 116],  # 2m, 8m, 4p, 4s, 白
                "safe_tiles34": [1, 7, 12, 21, 31],
                "melds": [],
            }
        ],
        "point": "下家の河に2m・8mが切られているため5mが中スジ。さらに4p/4sから1p/1sや端牌との比較を正確に読めるか。",
    },
    {
        "id": "def_02",
        "axis": "defense",
        "question_type": "discard",
        "title": "現物見落としチェック＆端スジ19 vs 片スジの比較",
        "situation_label": "南1局 トップ目（32,000点）｜親リーチ",
        "score_situation": "leading",
        "hand_str": "146m257p357s23667z",
        "dora_indicator_str": "9s",
        "round_wind": 1,
        "seat_wind": 2,
        "turn": 10,
        "opponents": [
            {
                "name": "東家（親・リーチ）",
                "is_riichi": True,
                "discards": [12, 40, 76, 108, 128],  # 4m, 2p, 2s, 東, 發
                "safe_tiles34": [3, 10, 19, 27, 32],
                "melds": [],
            }
        ],
        "point": "親の河に4mと發(6z)が切られている。端スジ1m(2.5%)より完全現物の發(0%)を見逃さず選べるか。",
    },
    {
        "id": "def_03",
        "axis": "defense",
        "question_type": "discard",
        "title": "ノーチャンス（カベ）読み：8pが4枚見えの9p",
        "situation_label": "南2局 平場（24,000点）｜対家リーチ・現物なし",
        "score_situation": "leading",
        "hand_str": "356m8889p356s2357z",
        "dora_indicator_str": "1s",
        "round_wind": 1,
        "seat_wind": 1,
        "turn": 12,
        "opponents": [
            {
                "name": "対家（リーチ）",
                "is_riichi": True,
                "discards": [64, 0, 72, 108, 120],  # 8p(1枚)+手牌3枚=4枚見えカベ！
                "safe_tiles34": [16, 0, 18, 27, 30],
                "melds": [],
            }
        ],
        "point": "自分の手牌に8pが3枚＋河に8pが1枚＝計4枚見えの完全なカベ！9p(ノーチャンス)や現物8pの安全性を正確に判断。",
    },
    {
        "id": "def_04",
        "axis": "defense",
        "question_type": "betaori_seq",
        "title": "【3巡連続ベタオリ手順】親リーチから安牌を順に凌ぎ切れ！",
        "situation_label": "南3局 2着目（29,500点）｜親から満貫気配のリーチ（3巡連続守備）",
        "score_situation": "leading",
        "hand_str": "156m258p3479s1367z",
        "dora_indicator_str": "4p",
        "round_wind": 1,
        "seat_wind": 2,
        "turn": 11,
        "opponents": [
            {
                "name": "東家（親・リーチ）",
                "is_riichi": True,
                "discards": [108, 12, 60, 84, 128],  # 東(27), 4m(3), 7p(15), 4s(21), 發(32)
                "safe_tiles34": [27, 3, 15, 21, 32],
                "melds": [],
            }
        ],
        "betaori_steps": [
            {"draw": "9m", "opp_discard": "6m"},   # 2巡目: 9mツモ、親が6m切り → 9mが端スジに！
            {"draw": "5s", "opp_discard": "2p"},   # 3巡目: 5sツモ、親が2p切り → 2pが現物に！
        ],
        "point": "1巡目（現物: 東・發）→ 2巡目（もう片方の現物 or 端スジ1m/9m）→ 3巡目（新現物2p等）と3巡連続で放銃ゼロの安全手順を選べるか。",
    },
    {
        "id": "def_05",
        "axis": "defense",
        "question_type": "betaori_seq",
        "title": "【3巡連続ベタオリ手順】現物切れの危機をスジ・字牌で凌ぐ",
        "situation_label": "オーラス トップ目（34,000点）｜下家リーチ（3巡連続守備）",
        "score_situation": "leading",
        "hand_str": "1469m357p248s2457z",
        "dora_indicator_str": "3p",
        "round_wind": 1,
        "seat_wind": 1,
        "turn": 12,
        "opponents": [
            {
                "name": "下家（リーチ）",
                "is_riichi": True,
                "discards": [112, 12, 20, 48, 88],  # 南(28), 4m(3), 6m(5), 4p(12), 5s(22)
                "safe_tiles34": [28, 3, 5, 12, 22],
                "melds": [],
            }
        ],
        "betaori_steps": [
            {"draw": "8p", "opp_discard": "7z"},   # 2巡目: 8pツモ、下家が中(7z)切り → 7z現物！
            {"draw": "3m", "opp_discard": "6p"},   # 3巡目: 3mツモ、下家が6p切り → 端スジ1m/9m vs スジ3p！
        ],
        "point": "現物（南→中）を使い切った後、4m/6mスジの1m・9m(端スジ2.5%)を正しく選べるかがベタオリ上級者との分かれ目。",
    },
    {
        "id": "def_06",
        "axis": "defense",
        "question_type": "discard",
        "title": "現物なし！端スジ9s(2.5%) vs スジ3m(6.8%) vs ドラ絡み無スジ",
        "situation_label": "東4局 平場（25,000点）｜上家リーチ・ドラは6p・現物なし",
        "score_situation": "leading",
        "hand_str": "357m367p3579s3567z",
        "dora_indicator_str": "5p",
        "round_wind": 0,
        "seat_wind": 3,
        "turn": 12,
        "opponents": [
            {
                "name": "上家（リーチ）",
                "is_riichi": True,
                "discards": [20, 48, 84, 92, 112],  # 6m(5), 4p(12), 4s(21), 6s(23), 南(28)
                "safe_tiles34": [5, 12, 21, 23, 28],
                "melds": [],
            }
        ],
        "point": "河に6sがあるため9sは端スジ(2.5%)、3mは6mのスジ(6.8%)、6pはドラ無スジで超危険。安全度の序列を正確に選べるか。",
    },

    # ==================== 5. 立直・状況判断 (decision) ====================
    {
        "id": "dec_01",
        "axis": "decision",
        "question_type": "riichi_choice",
        "title": "先制・平和ドラ1の両面テンパイ：リーチかダマか？",
        "situation_label": "東1局 平場（25,000点）｜先制テンパイ",
        "score_situation": "flat",
        "hand_str": "23467m23455p3459s",
        "dora_indicator_str": "1m",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 7,
        "opponents": [],
        "point": "打9sで5-8m待ちの良形先制テンパイ（ドラ2m）。期待値最大化のため迷わず即リーチがセオリー。",
    },
    {
        "id": "dec_02",
        "axis": "decision",
        "question_type": "riichi_choice",
        "title": "オーラストップ目・満貫確定（ドラ3・赤1）のカンチャンテンパイ",
        "situation_label": "南4局 オーラス トップ目（37,000点）｜アガればトップ確定",
        "score_situation": "leading",
        "hand_str": "23405m23468p6669s",
        "dora_indicator_str": "5s",
        "round_wind": 1,
        "seat_wind": 2,
        "turn": 11,
        "opponents": [],
        "point": "ドラ6s暗刻＋赤5mでタンヤオ・ドラ4の満貫以上が確定＆オーラストップ目。他家に警戒されないダマテンが圧倒的に有利。",
    },
    {
        "id": "dec_03",
        "axis": "decision",
        "question_type": "riichi_choice",
        "title": "ドラなし・役なしカンチャン先制テンパイ（中盤）",
        "situation_label": "東2局 平場（24,000点）｜他家まだ仕掛けなし",
        "score_situation": "flat",
        "hand_str": "123789m23468p229s",
        "dora_indicator_str": "4m",
        "round_wind": 0,
        "seat_wind": 2,
        "turn": 7,
        "opponents": [],
        "point": "役なしのカン7p先制テンパイ（打9s）。ダマではアガれないため、しっかり先制リーチを宣言できるか。",
    },
    {
        "id": "dec_04",
        "axis": "decision",
        "question_type": "riichi_choice",
        "title": "ラス目・ドラ3の良形テンパイ：親リーチに追いかけリーチかダマか",
        "situation_label": "南3局 ラス目（13,500点）｜親から先制リーチ",
        "score_situation": "trailing",
        "hand_str": "23406m23455p6669s",
        "dora_indicator_str": "5s",
        "round_wind": 1,
        "seat_wind": 1,
        "turn": 10,
        "opponents": [
            {
                "name": "東家（親・リーチ）",
                "is_riichi": True,
                "discards": [108, 112, 0, 36, 72, 28],
                "safe_tiles34": [27, 28, 0, 9, 18, 7],
                "melds": [],
            }
        ],
        "point": "ラス目の勝負手・4-7m両面テンパイ（打9s）。一発・裏ドラの跳満〜倍満も狙い、追いかけリーチで逆転を決められるか。",
    },
    {
        "id": "dec_05",
        "axis": "decision",
        "question_type": "riichi_choice",
        "title": "高打点確定（タンヤオ・ドラ4）のカンチャン待ち：終盤ダマ判断",
        "situation_label": "東4局 2着目（29,000点）｜終盤12巡目",
        "score_situation": "leading",
        "hand_str": "23405m23468p5559s",
        "dora_indicator_str": "4s",
        "round_wind": 0,
        "seat_wind": 3,
        "turn": 12,
        "opponents": [],
        "point": "打9sでカン7pの満貫確定。終盤かつ愚形待ちのため、リーチで他家にオリられるよりダマで出アガリを拾う柔軟な判断。",
    },
    {
        "id": "dec_06",
        "axis": "decision",
        "question_type": "riichi_choice",
        "title": "タンヤオ・ドラ1の両面テンパイ（東1局・中盤）",
        "situation_label": "東1局 平場（25,000点）｜先制好形テンパイ",
        "score_situation": "flat",
        "hand_str": "23467m23455p3458s",
        "dora_indicator_str": "5m",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 6,
        "opponents": [],
        "point": "タンヤオ確定でも、東1局の先制両面（打8sで5-8m待ち）なら即リーチして満貫（ツモ・裏・一発）を狙うのが高期待値。",
    },
]


def _ensure_14_tiles(hand_str: str) -> List[int]:
    tiles = parse_hand_string_to_136(hand_str)
    if len(tiles) == 14:
        return tiles
    if len(tiles) > 14:
        return tiles[:14]
    used = set(tiles)
    while len(tiles) < 14:
        cand = next(i for i in range(108, 136) if i not in used)
        tiles.append(cand)
        used.add(cand)
    return sorted(tiles)


def _build_diagnostic_question_payload(
    item: Dict[str, Any],
    q_index: int,
    rule_profile: str = "last_avoid",
) -> Dict[str, Any]:
    tiles136 = _ensure_14_tiles(item["hand_str"])
    dora_ind136 = parse_hand_string_to_136(item.get("dora_indicator_str", "1m"))[:1]
    if not dora_ind136:
        dora_ind136 = [0]

    opponents = item.get("opponents", [])
    visible34 = [0] * 34
    for d in dora_ind136:
        visible34[d // 4] = min(4, visible34[d // 4] + 1)
    for opp in opponents:
        for s34 in opp.get("safe_tiles34", []):
            visible34[s34] = min(4, visible34[s34] + 1)

    ai_eval = evaluate_hand_with_ai(
        tiles136=tiles136,
        dora_indicators136=dora_ind136,
        visible34=visible34,
        opponents=opponents,
        round_wind=item.get("round_wind", 0),
        seat_wind=item.get("seat_wind", 0),
        turn=item.get("turn", 6),
        score_situation=item.get("score_situation", "flat"),
        rule_profile=rule_profile,
    )

    dora_tiles = [tile34_to_dict(get_dora_tile34(d // 4)) for d in dora_ind136]
    axis_meta = SKILL_AXIS_META[item["axis"]]

    # 聴牌時リーチ可能牌IDリスト（riichi_choice用）
    riichi_discard_ids = []
    if item["question_type"] == "riichi_choice":
        for c in ai_eval.get("candidates", []):
            if c["shanten_after"] == 0 and c["ukeire_count"] > 0:
                riichi_discard_ids.append(c["tile"]["id"])

    # ベタオリ連続手順のステップ定義
    betaori_steps_payload = []
    if item["question_type"] == "betaori_seq":
        for st in item.get("betaori_steps", []):
            d_t34, d_aka = code_to_tile34(st["draw"])
            o_t34, o_aka = code_to_tile34(st["opp_discard"])
            betaori_steps_payload.append({
                "draw_tile": tile34_to_dict(d_t34, d_aka),
                "opp_discard_tile": tile34_to_dict(o_t34, o_aka),
            })

    return {
        "q_index": q_index,
        "problem_id": item["id"],
        "axis": item["axis"],
        "axis_name": axis_meta["name"],
        "axis_icon": axis_meta["icon"],
        "question_type": item["question_type"],
        "title": item["title"],
        "situation_label": item.get("situation_label", "東1局 平場"),
        "score_situation": item.get("score_situation", "flat"),
        "hand_str": tiles136_to_hand_string(tiles136),
        "hand": [tile136_to_dict(t) for t in tiles136],
        "dora_indicators": [tile136_to_dict(d) for d in dora_ind136],
        "dora_tiles": dora_tiles,
        "round_wind": item.get("round_wind", 0),
        "seat_wind": item.get("seat_wind", 0),
        "turn": item.get("turn", 6),
        "opponents": opponents,
        "point": item.get("point", ""),
        "riichi_discard_ids": riichi_discard_ids,
        "betaori_steps": betaori_steps_payload,
        # テスト終了前でも即フィードバックモードが使えるよう事前解析を添付
        "analysis": ai_eval,
    }


def create_diagnostic_session(
    mode: str = "quick",
    focus_axis: Optional[str] = None,
    rule_profile: str = "last_avoid",
) -> Dict[str, Any]:
    """
    弱点診断セッションを生成する。
    mode:
      - 'quick': 15問（5軸 × 各3問、約3〜4分で高精度診断）
      - 'full': 25問（5軸 × 各5問、約6分の精密フル診断）
      - 'weakness': 指定軸の集中特訓パック（5問）
      - 'betaori': ベタオリ連続手順特訓（連続オリ問題2〜3問＋安牌選択2問）
    """
    axes_order = ["efficiency", "value", "push_fold", "defense", "decision"]
    selected_items: List[Dict[str, Any]] = []

    if mode == "weakness" and focus_axis in SKILL_AXIS_META:
        pool = [p for p in DIAGNOSTIC_PROBLEM_BANK if p["axis"] == focus_axis]
        random.shuffle(pool)
        selected_items = pool[:5]
        title = f"{SKILL_AXIS_META[focus_axis]['icon']} {SKILL_AXIS_META[focus_axis]['name']} 集中特訓パック（{len(selected_items)}問）"
    elif mode == "betaori":
        seq_pool = [p for p in DIAGNOSTIC_PROBLEM_BANK if p["question_type"] == "betaori_seq"]
        def_pool = [p for p in DIAGNOSTIC_PROBLEM_BANK if p["axis"] == "defense" and p["question_type"] != "betaori_seq"]
        random.shuffle(seq_pool)
        random.shuffle(def_pool)
        selected_items = seq_pool + def_pool[:3]
        title = f"🛡️ ベタオリ連続手順＆安牌選択 特訓（{len(selected_items)}問）"
    else:
        per_axis = 5 if mode == "full" else 3
        for ax in axes_order:
            pool = [p for p in DIAGNOSTIC_PROBLEM_BANK if p["axis"] == ax]
            # defense軸には必ず最低1問は連続ベタオリ(betaori_seq)を含める
            if ax == "defense":
                seq_items = [p for p in pool if p["question_type"] == "betaori_seq"]
                other_items = [p for p in pool if p["question_type"] != "betaori_seq"]
                random.shuffle(seq_items)
                random.shuffle(other_items)
                chosen = seq_items[:1] + other_items[: max(0, per_axis - 1)]
                if len(chosen) < per_axis:
                    chosen.extend(seq_items[1 : per_axis - len(chosen) + 1])
            else:
                random.shuffle(pool)
                chosen = pool[:per_axis]
            selected_items.extend(chosen)

        # 出題順をシャッフルしすぎず、バランスよく交互に並べて飽きさせない
        interleaved: List[Dict[str, Any]] = []
        by_axis = {ax: [x for x in selected_items if x["axis"] == ax] for ax in axes_order}
        for i in range(per_axis):
            for ax in axes_order:
                if i < len(by_axis[ax]):
                    interleaved.append(by_axis[ax][i])
        selected_items = interleaved
        title = (
            f"🏆 精密フル弱点診断テスト（{len(selected_items)}問）"
            if mode == "full"
            else f"⚡ クイック高精度・弱点診断テスト（{len(selected_items)}問）"
        )

    questions = [
        _build_diagnostic_question_payload(item, idx, rule_profile=rule_profile)
        for idx, item in enumerate(selected_items)
    ]

    return {
        "session_id": f"diag_{int(time.time() * 1000)}",
        "mode": mode,
        "focus_axis": focus_axis,
        "rule_profile": rule_profile,
        "title": title,
        "total_questions": len(questions),
        "questions": questions,
    }


def _evaluate_betaori_sequence(
    item: Dict[str, Any],
    step_choices: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    3巡連続ベタオリ手順の各巡を厳密に採点し、1問分の統合評価を返す
    """
    current_tiles = _ensure_14_tiles(item["hand_str"])
    dora_ind136 = parse_hand_string_to_136(item.get("dora_indicator_str", "1m"))[:1] or [0]
    dora_tiles34 = [get_dora_tile34(d // 4) for d in dora_ind136]

    opponents = [
        {
            **opp,
            "discards": list(opp.get("discards", [])),
            "safe_tiles34": list(opp.get("safe_tiles34", [])),
        }
        for opp in item.get("opponents", [])
    ]
    betaori_steps = item.get("betaori_steps", [])

    step_results = []
    total_score = 0.0
    total_ev_loss = 0.0
    worst_step = None

    for step_idx in range(1 + len(betaori_steps)):
        if step_idx > 0:
            st = betaori_steps[step_idx - 1]
            # 前巡のツモ牌を手牌に追加し、他家の河に1枚追加
            draw_t34, draw_aka = code_to_tile34(st["draw"])
            used = set(current_tiles)
            new_tid = next(
                (draw_t34 * 4 + off for off in ([0] if draw_aka else [1, 2, 3, 0]) if (draw_t34 * 4 + off) not in used),
                draw_t34 * 4 + 1,
            )
            current_tiles.append(new_tid)
            current_tiles.sort()

            opp_t34, _ = code_to_tile34(st["opp_discard"])
            if opponents:
                opponents[0]["safe_tiles34"].append(opp_t34)
                opponents[0]["discards"].append(opp_t34 * 4 + 1)

        # 現在手牌の全牌に対して安全度を算出
        counts34 = [0] * 34
        for t in current_tiles:
            counts34[t // 4] += 1
        visible34 = [0] * 34
        for d in dora_ind136:
            visible34[d // 4] = min(4, visible34[d // 4] + 1)
        for opp in opponents:
            for s34 in opp.get("safe_tiles34", []):
                visible34[s34] = min(4, visible34[s34] + 1)
        total_vis34 = [min(4, visible34[i] + counts34[i]) for i in range(34)]

        safeties = []
        seen = set()
        for tid in current_tiles:
            t34 = tid // 4
            aka = (tid in (16, 52, 88))
            if (t34, aka) in seen:
                continue
            seen.add((t34, aka))
            s_info = analyze_tile_safety(t34, aka, dora_tiles34, total_vis34, opponents)
            safeties.append({
                "tile": tile136_to_dict(tid),
                "safety": s_info,
            })
        safeties.sort(key=lambda x: (x["safety"]["danger_pct"], 1 if x["tile"]["aka"] else 0))
        safest = safeties[0]

        choice = step_choices[step_idx] if step_idx < len(step_choices) else {}
        chosen_t34 = choice.get("tile34", safest["tile"]["tile34"])
        chosen_aka = bool(choice.get("aka", False))
        chosen_obj = next(
            (s for s in safeties if s["tile"]["tile34"] == chosen_t34 and s["tile"]["aka"] == chosen_aka),
            None,
        ) or next((s for s in safeties if s["tile"]["tile34"] == chosen_t34), safeties[-1])

        danger_diff = max(0.0, round(chosen_obj["safety"]["danger_pct"] - safest["safety"]["danger_pct"], 1))
        step_ev_loss = round(danger_diff * 14.0, 1)
        is_step_opt = danger_diff <= 0.5
        step_score = 100.0 if is_step_opt else round(max(0.0, 100.0 - danger_diff * 7.5), 1)

        st_res = {
            "step": step_idx + 1,
            "chosen_tile": chosen_obj["tile"],
            "chosen_danger": chosen_obj["safety"]["danger_pct"],
            "chosen_tag": chosen_obj["safety"]["safety_tag"],
            "best_tile": safest["tile"],
            "best_danger": safest["safety"]["danger_pct"],
            "best_tag": safest["safety"]["safety_tag"],
            "danger_diff": danger_diff,
            "is_optimal": is_step_opt,
            "score": step_score,
            "ev_loss": step_ev_loss,
        }
        step_results.append(st_res)
        total_score += step_score
        total_ev_loss += step_ev_loss
        if worst_step is None or danger_diff > worst_step["danger_diff"]:
            worst_step = st_res

        # 選んだ牌を手牌から除去して次巡へ
        rem_tid = next(
            (t for t in current_tiles if t // 4 == chosen_obj["tile"]["tile34"] and ((t in (16, 52, 88)) == chosen_obj["tile"]["aka"])),
            None,
        )
        if rem_tid is None:
            rem_tid = next((t for t in current_tiles if t // 4 == chosen_obj["tile"]["tile34"]), current_tiles[0])
        current_tiles.remove(rem_tid)

    avg_score = round(total_score / max(1, len(step_results)), 1)
    avg_ev_loss = round(total_ev_loss / max(1, len(step_results)), 1)
    all_opt = all(s["is_optimal"] for s in step_results)

    if all_opt:
        severity = "optimal"
        mistake_tag = None
        mistake_label = "最善一致"
        reason = "3巡連続で最も安全な牌を選択できました！ベタオリ手順の精度は万全です。"
    else:
        severity = "blunder" if (worst_step and worst_step["danger_diff"] >= 8.0) else ("mistake" if avg_ev_loss >= 40.0 else "minor")
        mistake_tag = "defense_order"
        mistake_label = MISTAKE_TAXONOMY["defense_order"]["label"]
        reason = (
            f"{worst_step['step']}巡目で打{worst_step['chosen_tile']['name']}（危険度{worst_step['chosen_danger']}%・{worst_step['chosen_tag']}）を選択。"
            f"ここは打{worst_step['best_tile']['name']}（危険度{worst_step['best_danger']}%・{worst_step['best_tag']}）がより安全でした。"
        )

    return {
        "is_optimal": all_opt,
        "severity": severity,
        "score": avg_score,
        "ev_loss": avg_ev_loss,
        "mistake_tag": mistake_tag,
        "mistake_label": mistake_label,
        "skill_axis": "defense",
        "diagnosis_reason": reason,
        "chosen_tile": worst_step["chosen_tile"] if worst_step else step_results[0]["chosen_tile"],
        "best_tile": worst_step["best_tile"] if worst_step else step_results[0]["best_tile"],
        "step_results": step_results,
    }


def estimate_mahjong_rank(overall_score: float, blunder_rate: float) -> Dict[str, Any]:
    """
    総合スコア(0-100)と悪手率(%)から、現在の実力レベル感（雀魂段位相当の目安）を算出する
    """
    effective = overall_score - (blunder_rate * 0.28)
    if effective >= 90.0:
        return {
            "rank_name": "魂天・雀聖上位クラス相当",
            "tier": "S+",
            "color": "#fde047",
            "summary": "極めて高い判断精度です。牌効率・打点・押し引きの軸が安定しており、致命的な粗がほとんどありません。",
        }
    elif effective >= 82.0:
        return {
            "rank_name": "雀豪〜雀聖クラス相当",
            "tier": "S",
            "color": "#34d399",
            "summary": "上級者レベルの確かな実力があります。特定の苦手パターン（ワースト領域）を潰せば一段上の安定感に到達します。",
        }
    elif effective >= 72.0:
        return {
            "rank_name": "雀傑上位〜雀豪クラス相当",
            "tier": "A",
            "color": "#38bdf8",
            "summary": "基礎セオリーはよく身についていますが、要所での押し引きや打点比較にまだ『粗（EVロス）』が残っています。",
        }
    elif effective >= 60.0:
        return {
            "rank_name": "雀士上位〜雀傑クラス相当",
            "tier": "B",
            "color": "#fbbf24",
            "summary": "意識して打てている分野と、感覚頼りになっている分野の差が大きい状態です。最優先の弱点から順に直すと急成長します。",
        }
    elif effective >= 46.0:
        return {
            "rank_name": "雀士クラス相当",
            "tier": "C",
            "color": "#fb923c",
            "summary": "牌効率や守備の基本形での取りこぼしが散見されます。まずは致命的な悪手（シャンテン戻し・無謀押し）をゼロにすることから始めましょう。",
        }
    else:
        return {
            "rank_name": "初心〜雀士入門クラス相当",
            "tier": "D",
            "color": "#f43f5e",
            "summary": "伸びしろが非常に大きい段階です！基本の5ブロック理論と現物ベタオリを固めるだけで一気にスコアが跳ね上がります。",
        }


def grade_diagnostic_session(
    mode: str,
    answers: List[Dict[str, Any]],
    elapsed_seconds: int = 0,
    rule_profile: str = "last_avoid",
) -> Dict[str, Any]:
    """
    診断テストの全解答を受け取り、高精度な5軸評価・推定レベル・改善優先度Top3・ワースト悪手を算出する
    """
    problem_by_id = {p["id"]: p for p in DIAGNOSTIC_PROBLEM_BANK}
    question_reviews: List[Dict[str, Any]] = []

    axis_scores_raw: Dict[str, List[float]] = {k: [] for k in SKILL_AXIS_META}
    axis_opt_counts: Dict[str, List[int]] = {k: [0, 0] for k in SKILL_AXIS_META}
    mistake_agg: Dict[str, Dict[str, Any]] = {}

    total_score_sum = 0.0
    total_opt = 0
    total_blunders = 0
    total_mistakes_or_worse = 0
    total_ev_loss = 0.0

    for idx, ans in enumerate(answers):
        pid = ans.get("problem_id")
        item = problem_by_id.get(pid)
        if not item:
            continue

        axis = item["axis"]
        has_threat = any(opp.get("is_riichi", False) or len(opp.get("melds", [])) >= 2 for opp in item.get("opponents", []))

        if item["question_type"] == "betaori_seq":
            step_choices = ans.get("step_choices") or [
                {"tile34": ans.get("chosen_tile34", 0), "aka": bool(ans.get("chosen_aka", False))}
            ]
            grade = _evaluate_betaori_sequence(item, step_choices)
            best_tile = grade["best_tile"]
            chosen_tile = grade["chosen_tile"]
            riichi_advice = None
            commentary = grade["diagnosis_reason"]
        else:
            tiles136 = _ensure_14_tiles(item["hand_str"])
            dora_ind136 = parse_hand_string_to_136(item.get("dora_indicator_str", "1m"))[:1] or [0]
            opponents = item.get("opponents", [])
            visible34 = [0] * 34
            for d in dora_ind136:
                visible34[d // 4] = min(4, visible34[d // 4] + 1)
            for opp in opponents:
                for s34 in opp.get("safe_tiles34", []):
                    visible34[s34] = min(4, visible34[s34] + 1)

            ai_eval = evaluate_hand_with_ai(
                tiles136=tiles136,
                dora_indicators136=dora_ind136,
                visible34=visible34,
                opponents=opponents,
                round_wind=item.get("round_wind", 0),
                seat_wind=item.get("seat_wind", 0),
                turn=item.get("turn", 6),
                score_situation=item.get("score_situation", "flat"),
                rule_profile=rule_profile,
            )
            chosen_t34 = ans.get("chosen_tile34")
            chosen_aka = bool(ans.get("chosen_aka", False))
            user_riichi = ans.get("declare_riichi") if item["question_type"] == "riichi_choice" else None

            grade = classify_decision_mistake(
                ai_eval=ai_eval,
                chosen_tile34=chosen_t34,
                chosen_aka=chosen_aka,
                has_threat=has_threat,
                user_declared_riichi=user_riichi,
                context_axis=axis,
            )
            best_tile = ai_eval["best_choice"]["tile"]
            chosen_tile = grade.get("chosen_tile") or tile34_to_dict(chosen_t34, chosen_aka)
            riichi_advice = ai_eval.get("riichi_advice")
            commentary = ai_eval.get("commentary", "")

        q_score = grade["score"]
        ev_loss = grade["ev_loss"]
        is_opt = grade["is_optimal"]
        sev = grade["severity"]
        m_tag = grade["mistake_tag"]

        total_score_sum += q_score
        total_ev_loss += ev_loss
        if is_opt:
            total_opt += 1
        if sev == "blunder":
            total_blunders += 1
        if sev in ("mistake", "blunder"):
            total_mistakes_or_worse += 1

        axis_scores_raw[axis].append(q_score)
        axis_opt_counts[axis][1] += 1
        if is_opt:
            axis_opt_counts[axis][0] += 1

        if m_tag:
            if m_tag not in mistake_agg:
                meta = MISTAKE_TAXONOMY.get(m_tag, MISTAKE_TAXONOMY["efficiency_loss"])
                mistake_agg[m_tag] = {
                    "tag": m_tag,
                    "label": meta["label"],
                    "axis": meta["axis"],
                    "short_tip": meta["short_tip"],
                    "drill_topic": meta["drill_topic"],
                    "count": 0,
                    "blunder_count": 0,
                    "total_ev_loss": 0.0,
                }
            mistake_agg[m_tag]["count"] += 1
            if sev == "blunder":
                mistake_agg[m_tag]["blunder_count"] += 1
            mistake_agg[m_tag]["total_ev_loss"] = round(mistake_agg[m_tag]["total_ev_loss"] + ev_loss, 1)

        question_reviews.append({
            "q_number": idx + 1,
            "problem_id": pid,
            "axis": axis,
            "axis_name": SKILL_AXIS_META[axis]["name"],
            "question_type": item["question_type"],
            "title": item["title"],
            "situation_label": item.get("situation_label", ""),
            "hand_str": item["hand_str"],
            "dora_str": item.get("dora_indicator_str", "1m"),
            "turn": item.get("turn", 6),
            "chosen_tile": chosen_tile,
            "best_tile": best_tile,
            "user_riichi": ans.get("declare_riichi") if item["question_type"] == "riichi_choice" else None,
            "riichi_advice": riichi_advice,
            "is_optimal": is_opt,
            "severity": sev,
            "score": q_score,
            "ev_loss": ev_loss,
            "mistake_tag": m_tag,
            "mistake_label": grade["mistake_label"],
            "diagnosis_reason": grade["diagnosis_reason"],
            "commentary": commentary,
            "point": item.get("point", ""),
            "step_results": grade.get("step_results"),
        })

    n = max(1, len(question_reviews))
    overall_score = round(total_score_sum / n, 1)
    match_rate = round((total_opt / n) * 100.0, 1)
    blunder_rate = round((total_blunders / n) * 100.0, 1)
    mistake_rate = round((total_mistakes_or_worse / n) * 100.0, 1)
    avg_ev_loss = round(total_ev_loss / n, 1)

    axis_summary = {}
    for ax, meta in SKILL_AXIS_META.items():
        scores = axis_scores_raw[ax]
        opt_c, tot_c = axis_opt_counts[ax]
        avg_ax = round(sum(scores) / len(scores), 1) if scores else None
        axis_summary[ax] = {
            "axis": ax,
            "name": meta["name"],
            "short": meta["short"],
            "icon": meta["icon"],
            "desc": meta["desc"],
            "score": avg_ax,
            "answered": tot_c,
            "optimal": opt_c,
            "match_rate": round((opt_c / tot_c) * 100.0, 1) if tot_c > 0 else None,
        }

    # 改善優先度ランキング（累積EVロスが大きい順）
    priority_issues = sorted(
        mistake_agg.values(),
        key=lambda x: (-x["total_ev_loss"], -x["blunder_count"], -x["count"]),
    )
    total_loss_all = sum(x["total_ev_loss"] for x in priority_issues) or 1.0
    for rank_i, issue in enumerate(priority_issues):
        issue["priority_rank"] = rank_i + 1
        issue["loss_share_pct"] = round((issue["total_ev_loss"] / total_loss_all) * 100.0, 1)

    # 最弱軸と最強軸
    scored_axes = [v for v in axis_summary.values() if v["score"] is not None]
    scored_axes_sorted = sorted(scored_axes, key=lambda x: x["score"])
    weakest_axis = scored_axes_sorted[0] if scored_axes_sorted else None
    strongest_axis = scored_axes_sorted[-1] if scored_axes_sorted else None

    # ワースト悪手トップ3
    worst_plays = sorted(
        [q for q in question_reviews if not q["is_optimal"]],
        key=lambda x: (-x["ev_loss"], x["score"]),
    )[:3]

    rank_info = estimate_mahjong_rank(overall_score, blunder_rate)

    # 処方箋（次のアクション）
    prescriptions = []
    for issue in priority_issues[:3]:
        ax_meta = SKILL_AXIS_META.get(issue["axis"], SKILL_AXIS_META["efficiency"])
        prescriptions.append({
            "priority": issue["priority_rank"],
            "title": f"最優先課題 #{issue['priority_rank']}：{issue['label']}（損失シェア {issue['loss_share_pct']}%）",
            "detail": f"今回のテストで {issue['count']}回発生（うち大悪手 {issue['blunder_count']}回・累積EVロス {issue['total_ev_loss']}）。{issue['short_tip']}",
            "action_axis": issue["axis"],
            "action_label": f"{ax_meta['icon']} {ax_meta['name']} 集中特訓(5問)を開始",
            "drill_topic": issue["drill_topic"],
        })

    if not prescriptions and weakest_axis:
        prescriptions.append({
            "priority": 1,
            "title": f"さらなる高みへ：{weakest_axis['name']}の精度仕上げ",
            "detail": f"大きな粗はほとんどありません！5軸中では {weakest_axis['name']}（{weakest_axis['score']}点）にまだ伸ばす余地があります。",
            "action_axis": weakest_axis["axis"],
            "action_label": f"{weakest_axis['icon']} {weakest_axis['name']} 集中特訓(5問)を開始",
            "drill_topic": "speed_vs_value",
        })

    return {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "rule_profile": rule_profile,
        "total_questions": len(question_reviews),
        "elapsed_seconds": elapsed_seconds,
        "overall_score": overall_score,
        "match_rate": match_rate,
        "blunder_rate": blunder_rate,
        "mistake_rate": mistake_rate,
        "avg_ev_loss": avg_ev_loss,
        "total_ev_loss": round(total_ev_loss, 1),
        "rank_info": rank_info,
        "axis_summary": axis_summary,
        "weakest_axis": weakest_axis,
        "strongest_axis": strongest_axis,
        "priority_issues": priority_issues[:5],
        "prescriptions": prescriptions,
        "worst_plays": worst_plays,
        "reviews": question_reviews,
    }
