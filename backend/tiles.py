from typing import List, Dict, Tuple, Optional

# 34種牌の名称・コード定義
# 0..8: 1m..9m, 9..17: 1p..9p, 18..26: 1s..9s, 27..33: 1z..7z (東南西北白發中)
HONOR_NAMES = ["東", "南", "西", "北", "白", "發", "中"]
MAN_KANJI = ["一", "二", "三", "四", "五", "六", "七", "八", "九"]

# 136枚牌における赤5のID (天鳳・雀魂・python-mahjong準拠)
AKA_MAN_ID = 16   # 5m (16..19のうち16を赤5mとする)
AKA_PIN_ID = 52   # 5p (52..55のうち52を赤5pとする)
AKA_SOU_ID = 88   # 5s (88..91のうち88を赤5sとする)
AKA_IDS = {AKA_MAN_ID, AKA_PIN_ID, AKA_SOU_ID}


def tile136_to_34(tile136: int) -> int:
    return tile136 // 4


def is_aka(tile136: int) -> bool:
    return tile136 in AKA_IDS


def tile34_to_code(tile34: int, aka: bool = False) -> str:
    if tile34 < 9:
        num = 0 if (aka and tile34 == 4) else (tile34 + 1)
        return f"{num}m"
    elif tile34 < 18:
        num = 0 if (aka and tile34 == 13) else (tile34 - 9 + 1)
        return f"{num}p"
    elif tile34 < 27:
        num = 0 if (aka and tile34 == 22) else (tile34 - 18 + 1)
        return f"{num}s"
    else:
        return f"{tile34 - 27 + 1}z"


def tile136_to_code(tile136: int) -> str:
    return tile34_to_code(tile136 // 4, is_aka(tile136))


def tile34_to_ja(tile34: int, aka: bool = False) -> str:
    prefix = "赤" if aka else ""
    if tile34 < 9:
        return f"{prefix}{MAN_KANJI[tile34]}萬"
    elif tile34 < 18:
        return f"{prefix}{tile34 - 9 + 1}筒"
    elif tile34 < 27:
        return f"{prefix}{tile34 - 18 + 1}索"
    else:
        return HONOR_NAMES[tile34 - 27]


def tile136_to_dict(tile136: int) -> Dict:
    t34 = tile136 // 4
    aka = is_aka(tile136)
    suit = "m" if t34 < 9 else ("p" if t34 < 18 else ("s" if t34 < 27 else "z"))
    num = (t34 % 9) + 1 if t34 < 27 else (t34 - 27 + 1)
    return {
        "id": tile136,
        "tile34": t34,
        "code": tile136_to_code(tile136),
        "code34": tile34_to_code(t34, False),
        "name": tile34_to_ja(t34, aka),
        "suit": suit,
        "num": num,
        "aka": aka,
    }


def tile34_to_dict(tile34: int, aka: bool = False) -> Dict:
    suit = "m" if tile34 < 9 else ("p" if tile34 < 18 else ("s" if tile34 < 27 else "z"))
    num = (tile34 % 9) + 1 if tile34 < 27 else (tile34 - 27 + 1)
    rep_id = tile34 * 4 + (0 if aka else 1)
    return {
        "id": rep_id,
        "tile34": tile34,
        "code": tile34_to_code(tile34, aka),
        "code34": tile34_to_code(tile34, False),
        "name": tile34_to_ja(tile34, aka),
        "suit": suit,
        "num": num,
        "aka": aka,
    }


def code_to_tile34(code: str) -> Tuple[int, bool]:
    """'5m', '0p', '3z' 等を (tile34, is_aka) に変換"""
    code = code.strip()
    if len(code) != 2:
        raise ValueError(f"Invalid tile code: {code}")
    n_char, suit = code[0], code[1].lower()
    n = int(n_char)
    aka = (n == 0)
    if aka:
        n = 5
    if suit == "m":
        return n - 1, aka
    elif suit == "p":
        return 9 + n - 1, aka
    elif suit == "s":
        return 18 + n - 1, aka
    elif suit == "z":
        if not (1 <= n <= 7):
            raise ValueError(f"Invalid honor tile: {code}")
        return 27 + n - 1, False
    else:
        raise ValueError(f"Unknown suit in code: {code}")


def parse_hand_string_to_136(hand_str: str) -> List[int]:
    """
    例: '123m406p789s1122z' -> 136形式の牌IDリストに変換
    同じ牌が複数ある場合は重複しないID(0..3)を順に割り当てる
    """
    hand_str = hand_str.replace(" ", "")
    used_counts = [0] * 34
    used_aka = {4: False, 13: False, 22: False}
    result: List[int] = []
    buffer: List[int] = []

    for ch in hand_str:
        if ch.isdigit():
            buffer.append(int(ch))
        elif ch.lower() in ("m", "p", "s", "z"):
            suit = ch.lower()
            base = 0 if suit == "m" else (9 if suit == "p" else (18 if suit == "s" else 27))
            for d in buffer:
                is_red = (d == 0 and suit in ("m", "p", "s"))
                num = 5 if is_red else d
                if suit == "z" and not (1 <= num <= 7):
                    continue
                if suit != "z" and not (1 <= num <= 9):
                    continue
                t34 = base + (num - 1)
                if is_red and not used_aka.get(t34, True):
                    used_aka[t34] = True
                    result.append(t34 * 4)  # 0番目が赤5
                else:
                    # 通常牌は4枚のうち赤以外のオフセットを優先利用
                    offset = used_counts[t34]
                    if t34 in (4, 13, 22) and offset == 0:
                        offset = 1
                        used_counts[t34] = 1
                    if offset > 3:
                        offset = 3
                    tile_id = t34 * 4 + offset
                    used_counts[t34] = offset + 1
                    result.append(tile_id)
            buffer = []
    return sorted(result)


def tiles136_to_hand_string(tiles136: List[int]) -> str:
    suits = {"m": [], "p": [], "s": [], "z": []}
    for tid in sorted(tiles136):
        t34 = tid // 4
        aka = is_aka(tid)
        if t34 < 9:
            suits["m"].append("0" if aka else str(t34 + 1))
        elif t34 < 18:
            suits["p"].append("0" if aka else str(t34 - 9 + 1))
        elif t34 < 27:
            suits["s"].append("0" if aka else str(t34 - 18 + 1))
        else:
            suits["z"].append(str(t34 - 27 + 1))
    out = ""
    for s in ("m", "p", "s", "z"):
        if suits[s]:
            out += "".join(suits[s]) + s
    return out


def tiles136_to_counts34(tiles136: List[int]) -> List[int]:
    counts = [0] * 34
    for tid in tiles136:
        counts[tid // 4] += 1
    return counts


def get_dora_tile34(indicator_tile34: int) -> int:
    """ドラ表示牌(34形式)から実際のドラ牌(34形式)を返す"""
    if indicator_tile34 < 9:
        return (indicator_tile34 + 1) % 9
    elif indicator_tile34 < 18:
        return 9 + ((indicator_tile34 - 9 + 1) % 9)
    elif indicator_tile34 < 27:
        return 18 + ((indicator_tile34 - 18 + 1) % 9)
    elif indicator_tile34 < 31:  # 東南西北 (27..30)
        return 27 + ((indicator_tile34 - 27 + 1) % 4)
    else:  # 白發中 (31..33)
        return 31 + ((indicator_tile34 - 31 + 1) % 3)

