"""
単色・複数枚複合形（3〜10枚形＋）の厳密分解・ツモ変化・受け入れ・他構成相性解析エンジン。
純Pythonのみで動作し、FastAPI と GitHub Pages (Pyodide) の両方で完全に同一の結果を返す。
"""

from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from backend.tiles import code_to_tile34, tile34_to_dict

SUIT_CHARS = ("m", "p", "s")
SUIT_JA = {"m": "萬", "p": "筒", "s": "索"}
MAN_KANJI = ("一", "二", "三", "四", "五", "六", "七", "八", "九")

Counts9 = Tuple[int, int, int, int, int, int, int, int, int]
Mentsu = Tuple[str, int]  # ("seq", start_idx_0based) or ("tri", idx_0based)


def tile_label(num: int, suit: str) -> str:
    if suit == "m":
        return f"{MAN_KANJI[num - 1]}萬"
    return f"{num}{SUIT_JA[suit]}"


def make_tile_dict(num: int, suit: str) -> Dict[str, Any]:
    t34, aka = code_to_tile34(f"{num}{suit}")
    return tile34_to_dict(t34, aka=aka)


def parse_single_suit_shape(shape_str: str) -> Tuple[Counts9, str, List[int]]:
    """
    単色の数牌文字列（例: '344566m', '2345678p', '344566'）を解析し、
    (9要素カウントタプル, suit, ソート済み数字リスト) を返す。
    """
    raw = (shape_str or "").strip().lower().replace(" ", "").replace("　", "")
    # 全角数字を半角に変換
    raw = raw.translate(str.maketrans("０１２３４５６７８９ｍｐｓ", "0123456789mps"))
    if not raw:
        raise ValueError("牌姿を入力してください（例: 344566m）")

    suit = "m"
    if raw[-1] in SUIT_CHARS:
        suit = raw[-1]
        digits_part = raw[:-1]
    else:
        digits_part = raw

    if not digits_part or any(ch not in "0123456789" for ch in digits_part):
        raise ValueError("単色の数牌（1〜9 と末尾に m/p/s）で入力してください（例: 344566m）")

    nums = sorted(5 if ch == "0" else int(ch) for ch in digits_part)
    if len(nums) < 3 or len(nums) > 13:
        raise ValueError(f"枚数は3〜13枚の範囲で指定してください（現在: {len(nums)}枚）")

    cnt = [0] * 9
    for n in nums:
        cnt[n - 1] += 1
        if cnt[n - 1] > 4:
            raise ValueError(f"同じ牌（{n}{suit}）は最大4枚までです")

    return (tuple(cnt), suit, nums)  # type: ignore[return-value]


def counts_to_digits(counts: Counts9) -> str:
    return "".join(str(i + 1) * counts[i] for i in range(9))


def counts_to_nums(counts: Counts9) -> List[int]:
    out: List[int] = []
    for i in range(9):
        out.extend([i + 1] * counts[i])
    return out


def counts_to_tiles(counts: Counts9, suit: str) -> List[Dict[str, Any]]:
    return [make_tile_dict(n, suit) for n in counts_to_nums(counts)]


def add_tile(counts: Counts9, num: int) -> Counts9:
    lst = list(counts)
    lst[num - 1] += 1
    return tuple(lst)  # type: ignore[return-value]


def remove_tile(counts: Counts9, num: int) -> Counts9:
    lst = list(counts)
    lst[num - 1] -= 1
    return tuple(lst)  # type: ignore[return-value]


def format_mentsu(m: Mentsu) -> str:
    kind, idx = m
    if kind == "tri":
        n = idx + 1
        return f"{n}{n}{n}"
    n = idx + 1
    return f"{n}{n + 1}{n + 2}"


@lru_cache(maxsize=65536)
def find_mentsu_decompositions(counts: Counts9) -> Tuple[Tuple[Mentsu, ...], ...]:
    """
    枚数が3の倍数のカウント列を、すべての完成面子（順子・刻子）の組み合わせに厳密分解する。
    """
    total = sum(counts)
    if total == 0:
        return ((),)
    if total % 3 != 0:
        return ()

    first = next(i for i in range(9) if counts[i] > 0)
    results = set()

    # 刻子として抜く
    if counts[first] >= 3:
        lst = list(counts)
        lst[first] -= 3
        sub = find_mentsu_decompositions(tuple(lst))  # type: ignore[arg-type]
        for s in sub:
            results.add(tuple(sorted((("tri", first),) + s)))

    # 順子として抜く
    if first <= 6 and counts[first + 1] >= 1 and counts[first + 2] >= 1:
        lst = list(counts)
        lst[first] -= 1
        lst[first + 1] -= 1
        lst[first + 2] -= 1
        sub = find_mentsu_decompositions(tuple(lst))  # type: ignore[arg-type]
        for s in sub:
            results.add(tuple(sorted((("seq", first),) + s)))

    return tuple(sorted(results))


@lru_cache(maxsize=65536)
def find_mentsu_and_pair_decompositions(
    counts: Counts9,
) -> Tuple[Tuple[int, Tuple[Mentsu, ...]], ...]:
    """
    枚数が 3m+2 のカウント列を、すべての（雀頭インデックス0..8, 完成面子タプル）に厳密分解する。
    """
    total = sum(counts)
    if total < 2 or total % 3 != 2:
        return ()

    results = []
    for p in range(9):
        if counts[p] >= 2:
            lst = list(counts)
            lst[p] -= 2
            for ms in find_mentsu_decompositions(tuple(lst)):  # type: ignore[arg-type]
                results.append((p, ms))
    return tuple(results)


def detect_yaku_tags(mentsu_list: Tuple[Mentsu, ...], pair_idx: Optional[int], counts: Counts9) -> List[str]:
    """完成分解から成立する主な役・特徴タグを抽出する"""
    tags: List[str] = []
    seqs = [idx for kind, idx in mentsu_list if kind == "seq"]
    tris = [idx for kind, idx in mentsu_list if kind == "tri"]

    seq_counts: Dict[int, int] = {}
    for s in seqs:
        seq_counts[s] = seq_counts.get(s, 0) + 1
    dup_pairs = sum(v // 2 for v in seq_counts.values())
    if dup_pairs >= 2:
        tags.append("二盃口")
    elif dup_pairs == 1:
        tags.append("一盃口")

    if {0, 3, 6}.issubset(set(seqs)):
        tags.append("一気通貫")
    if len(tris) >= 3:
        tags.append("三暗刻")
    if counts[0] == 0 and counts[8] == 0:
        tags.append("タンヤオ可")
    if len(tris) == 0 and len(seqs) >= 1:
        tags.append("ピンフ可")
    return tags


def format_complete_decomp(mentsu_list: Tuple[Mentsu, ...], pair_idx: Optional[int]) -> str:
    parts = [format_mentsu(m) for m in sorted(mentsu_list, key=lambda x: (x[1], 0 if x[0] == "seq" else 1))]
    if pair_idx is not None:
        p = pair_idx + 1
        parts.append(f"{p}{p}")
    return " + ".join(parts)


def find_waits_with_pair(counts: Counts9) -> Dict[str, Any]:
    """
    3m+1 枚形（4枚・7枚・10枚・13枚）について、m面子＋1雀頭が完成する待ち牌を厳密算出する。
    """
    total = sum(counts)
    if total % 3 != 1:
        return {"waits": [], "total_tiles": 0, "details": [], "wait_class": "非テンパイ"}

    waits: List[int] = []
    total_tiles = 0
    details: List[Dict[str, Any]] = []

    for w in range(1, 10):
        rem = 4 - counts[w - 1]
        if rem <= 0:
            continue
        nxt = add_tile(counts, w)
        decomps = find_mentsu_and_pair_decompositions(nxt)
        if not decomps:
            continue

        waits.append(w)
        total_tiles += rem

        # 最も特徴的な分解（一盃口・一気通貫・順子優先）を選択
        best_decomp = None
        best_yaku: List[str] = []
        best_score = -1
        for p_idx, ms in decomps:
            yk = detect_yaku_tags(ms, p_idx, nxt)
            sc = (
                (20 if "二盃口" in yk else 0)
                + (12 if "一気通貫" in yk else 0)
                + (10 if "一盃口" in yk else 0)
                + (8 if "三暗刻" in yk else 0)
                + (3 if "ピンフ可" in yk else 0)
            )
            if sc > best_score:
                best_score = sc
                best_decomp = (p_idx, ms)
                best_yaku = yk

        assert best_decomp is not None
        p_idx, ms = best_decomp
        # 待ちの形（単騎・両面・カンチャン等）を簡易分類
        wait_kinds = set()
        for dp, dms in decomps:
            if dp == w - 1:
                wait_kinds.add("単騎")
            for kind, idx in dms:
                if kind == "tri" and idx == w - 1:
                    wait_kinds.add("シャボ")
                elif kind == "seq":
                    if w - 1 == idx + 1:
                        wait_kinds.add("カンチャン")
                    elif w - 1 == idx:
                        wait_kinds.add("ペンチャン" if idx == 6 else "両面")
                    elif w - 1 == idx + 2:
                        wait_kinds.add("ペンチャン" if idx == 0 else "両面")

        details.append({
            "wait": w,
            "remaining": rem,
            "decomp": format_complete_decomp(ms, p_idx),
            "yaku": best_yaku,
            "wait_kinds": sorted(wait_kinds),
        })

    if len(waits) >= 3:
        wait_class = f"{len(waits)}面張（多面張）"
    elif len(waits) == 2:
        if total_tiles >= 6:
            # 両面かノベタンか亜両面かを判定
            all_k = {k for d in details for k in d["wait_kinds"]}
            if "両面" in all_k:
                wait_class = "両面（良形）"
            elif "単騎" in all_k and abs(waits[1] - waits[0]) == 3:
                wait_class = "ノベタン（好形）"
            else:
                wait_class = "2面待ち"
        else:
            wait_class = "2面待ち（枚数やや少）"
    elif len(waits) == 1:
        k_list = details[0]["wait_kinds"]
        wait_class = f"{'/'.join(k_list)}（愚形）" if k_list else "単騎/愚形"
    else:
        wait_class = "非テンパイ"

    return {
        "waits": waits,
        "total_tiles": total_tiles,
        "details": details,
        "wait_class": wait_class,
        "is_good_wait": len(waits) >= 2 and total_tiles >= 6,
    }


def find_waits_mentsu_only(counts: Counts9) -> Dict[str, Any]:
    """
    3m+2 枚形（2枚・5枚・8枚・11枚）について、雀頭なしで m+1 面子が完成する待ち牌を厳密算出する。
    """
    total = sum(counts)
    if total % 3 != 2:
        return {"waits": [], "total_tiles": 0, "details": [], "wait_class": "非面子待ち"}

    waits: List[int] = []
    total_tiles = 0
    details: List[Dict[str, Any]] = []

    for w in range(1, 10):
        rem = 4 - counts[w - 1]
        if rem <= 0:
            continue
        nxt = add_tile(counts, w)
        decomps = find_mentsu_decompositions(nxt)
        if not decomps:
            continue

        waits.append(w)
        total_tiles += rem
        best_ms = decomps[0]
        best_yaku: List[str] = []
        best_score = -1
        for ms in decomps:
            yk = detect_yaku_tags(ms, None, nxt)
            sc = (
                (20 if "二盃口" in yk else 0)
                + (12 if "一気通貫" in yk else 0)
                + (10 if "一盃口" in yk else 0)
                + (8 if "三暗刻" in yk else 0)
                + (3 if "ピンフ可" in yk else 0)
            )
            if sc > best_score:
                best_score = sc
                best_ms = ms
                best_yaku = yk
        details.append({
            "wait": w,
            "remaining": rem,
            "decomp": format_complete_decomp(best_ms, None),
            "yaku": best_yaku,
        })

    if len(waits) >= 3:
        wait_class = f"{len(waits)}面張（面子完成）"
    elif len(waits) == 2 and total_tiles >= 6:
        wait_class = "両面（面子完成）"
    elif len(waits) == 2:
        wait_class = "2面待ち（面子完成）"
    elif len(waits) == 1:
        wait_class = "1種待ち（愚形）"
    else:
        wait_class = "非面子待ち"

    return {
        "waits": waits,
        "total_tiles": total_tiles,
        "details": details,
        "wait_class": wait_class,
        "is_good_wait": len(waits) >= 2 and total_tiles >= 6,
    }


def _extract_max_mentsu_decompositions(counts: Counts9) -> List[Dict[str, Any]]:
    """
    任意の枚数の形から「完成面子＋雀頭＋残りパーツ」への代表的な分解の見方を列挙する。
    """
    views: List[Dict[str, Any]] = []
    seen_sig = set()

    def add_view(label: str, expr: str, mentsu_cnt: int, has_pair: bool, rem_str: str, note: str) -> None:
        sig = (expr, has_pair)
        if sig in seen_sig:
            return
        seen_sig.add(sig)
        views.append({
            "label": label,
            "expr": expr,
            "mentsu_count": mentsu_cnt,
            "has_pair": has_pair,
            "remainder": rem_str,
            "note": note,
        })

    n = sum(counts)

    # 1. すでに完全形（3m枚 or 3m+2枚）か？
    if n % 3 == 0:
        ms_list = find_mentsu_decompositions(counts)
        for ms in ms_list[:2]:
            yk = detect_yaku_tags(ms, None, counts)
            yk_s = f"（{'・'.join(yk)}）" if yk else ""
            add_view(
                f"{n // 3}面子完成",
                format_complete_decomp(ms, None),
                n // 3,
                False,
                "",
                f"すでに完成している面子群{yk_s}",
            )
    elif n % 3 == 2:
        mp_list = find_mentsu_and_pair_decompositions(counts)
        for p_idx, ms in mp_list[:2]:
            yk = detect_yaku_tags(ms, p_idx, counts)
            yk_s = f"（{'・'.join(yk)}）" if yk else ""
            add_view(
                f"{len(ms)}面子＋1雀頭完成",
                format_complete_decomp(ms, p_idx),
                len(ms),
                True,
                "",
                f"雀頭込みで綺麗にまとまっている形{yk_s}",
            )

    # 2. 面子を抜き取る分解（1面子抜き / 2面子抜き）
    def enum_mentsu_removals(cur: Counts9, extracted: Tuple[Mentsu, ...], max_depth: int) -> None:
        if extracted:
            rem_digits = counts_to_digits(cur)
            rem_len = sum(cur)
            m_str = " + ".join(format_mentsu(m) for m in extracted)
            # 残りの中に雀頭（対子）を取れるかチェック
            pair_found = False
            for p in range(9):
                if cur[p] >= 2:
                    rest = list(cur)
                    rest[p] -= 2
                    rest_d = counts_to_digits(tuple(rest))  # type: ignore[arg-type]
                    if rest_d:
                        add_view(
                            f"{len(extracted)}面子＋1雀頭＋余り{len(rest_d)}枚",
                            f"{m_str} + {p + 1}{p + 1} + {rest_d}",
                            len(extracted),
                            True,
                            rest_d,
                            "他色に雀頭がない（ヘッドレス）時の基本の見方",
                        )
                    else:
                        add_view(
                            f"{len(extracted)}面子＋1雀頭",
                            f"{m_str} + {p + 1}{p + 1}",
                            len(extracted),
                            True,
                            "",
                            "面子と雀頭が完成",
                        )
                    pair_found = True

            if rem_len > 0:
                if rem_len in (4, 7):
                    w_info = find_waits_with_pair(cur)
                    if w_info["waits"]:
                        ws = "・".join(str(w) for w in w_info["waits"])
                        add_view(
                            f"{len(extracted)}面子抜き → 残り{rem_len}枚形（{w_info['wait_class']}）",
                            f"{m_str} + [{rem_digits}]",
                            len(extracted),
                            False,
                            rem_digits,
                            f"面子を外すと既知の{rem_len}枚形（待ち: {ws} / {w_info['total_tiles']}枚）に還元できます",
                        )
                elif rem_len in (2, 5):
                    wm = find_waits_mentsu_only(cur)
                    if wm["waits"]:
                        ws = "・".join(str(w) for w in wm["waits"])
                        add_view(
                            f"{len(extracted)}面子抜き → 残り{rem_len}枚（{wm['wait_class']}）",
                            f"{m_str} + [{rem_digits}]",
                            len(extracted),
                            False,
                            rem_digits,
                            f"面子を外すと {ws} 引きでさらに1面子完成（{wm['total_tiles']}枚）",
                        )
                elif not pair_found:
                    add_view(
                        f"{len(extracted)}面子＋余り{rem_len}枚",
                        f"{m_str} + {rem_digits}",
                        len(extracted),
                        False,
                        rem_digits,
                        "完成面子と残りのくっつきパーツに分けた見方",
                    )

        if len(extracted) >= max_depth:
            return

        # 端順子・刻子・通常順子の抜き出し候補
        for i in range(9):
            if cur[i] >= 3:
                lst = list(cur)
                lst[i] -= 3
                enum_mentsu_removals(tuple(lst), tuple(sorted(extracted + (("tri", i),))), max_depth)  # type: ignore[arg-type]
        for i in range(7):
            if cur[i] >= 1 and cur[i + 1] >= 1 and cur[i + 2] >= 1:
                lst = list(cur)
                lst[i] -= 1
                lst[i + 1] -= 1
                lst[i + 2] -= 1
                enum_mentsu_removals(tuple(lst), tuple(sorted(extracted + (("seq", i),))), max_depth)  # type: ignore[arg-type]

    max_d = 2 if n >= 7 else 1
    enum_mentsu_removals(counts, (), max_d)

    # 優先ソート：還元（4/7枚形や待ちあり）→ 面子＋雀頭 → 面子数多い順
    views.sort(
        key=lambda v: (
            0 if "還元" in v["note"] else (1 if "完成" in v["label"] else (2 if v["has_pair"] else 3)),
            -v["mentsu_count"],
            len(v["remainder"]),
        )
    )
    return views[:6]


def _evaluate_shape_state(counts: Counts9, suit: str) -> Dict[str, Any]:
    """
    ある牌姿（ツモ後そのまま、または1枚切り後）の到達ステータスを統一的に評価する。
    """
    n = sum(counts)
    digits = counts_to_digits(counts)
    code = f"{digits}{suit}"

    # 1. 完成面子群（3m枚）
    if n % 3 == 0:
        ms_list = find_mentsu_decompositions(counts)
        if ms_list:
            best_ms = ms_list[0]
            best_yaku: List[str] = []
            best_sc = -1
            for ms in ms_list:
                yk = detect_yaku_tags(ms, None, counts)
                sc = (20 if "二盃口" in yk else 0) + (12 if "一気通貫" in yk else 0) + (10 if "一盃口" in yk else 0) + (8 if "三暗刻" in yk else 0)
                if sc > best_sc:
                    best_sc = sc
                    best_ms = ms
                    best_yaku = yk
            return {
                "kind": "mentsu_complete",
                "rank_score": 1000 + (n // 3) * 100 + best_sc,
                "badge": f"🏆 {n // 3}面子完成",
                "summary": f"{format_complete_decomp(best_ms, None)}（{n // 3}面子完成）",
                "code": code,
                "digits": digits,
                "waits": [],
                "wait_tiles": 0,
                "yaku": [y for y in best_yaku if y in ("一盃口", "二盃口", "一気通貫", "三暗刻")],
                "for_has_head": True,
                "for_headless": False,
            }

    # 2. m面子＋1雀頭完成（3m+2枚）
    if n % 3 == 2:
        mp_list = find_mentsu_and_pair_decompositions(counts)
        wm = find_waits_mentsu_only(counts)
        if mp_list:
            best_mp = mp_list[0]
            best_yaku = []
            best_sc = -1
            for p_idx, ms in mp_list:
                yk = detect_yaku_tags(ms, p_idx, counts)
                sc = (20 if "二盃口" in yk else 0) + (12 if "一気通貫" in yk else 0) + (10 if "一盃口" in yk else 0) + (8 if "三暗刻" in yk else 0)
                if sc > best_sc:
                    best_sc = sc
                    best_mp = (p_idx, ms)
                    best_yaku = yk
            p_idx, ms = best_mp
            extra_m = ""
            if wm["waits"]:
                ws = "・".join(f"{w}{suit}" for w in wm["waits"])
                extra_m = f" ／ {ws}引きで{len(ms) + 1}面子化"
            return {
                "kind": "mentsu_pair_complete",
                "rank_score": 920 + len(ms) * 100 + best_sc + wm["total_tiles"] * 2,
                "badge": f"👑 {len(ms)}面子＋1雀頭完成",
                "summary": f"{format_complete_decomp(ms, p_idx)}（{len(ms)}面子＋雀頭）{extra_m}",
                "code": code,
                "digits": digits,
                "waits": wm["waits"],
                "wait_tiles": wm["total_tiles"],
                "yaku": [y for y in best_yaku if y in ("一盃口", "二盃口", "一気通貫", "三暗刻")],
                "for_has_head": bool(wm["waits"]),
                "for_headless": True,
            }
        if wm["waits"]:
            ws = "・".join(f"{w}{suit}" for w in wm["waits"])
            yaku_all = sorted({y for d in wm["details"] for y in d["yaku"] if y in ("一盃口", "二盃口", "一気通貫", "三暗刻")})
            return {
                "kind": "mentsu_tenpai",
                "rank_score": 760 + wm["total_tiles"] * 12 + len(wm["waits"]) * 15,
                "badge": f"✨ {wm['wait_class']}",
                "summary": f"{digits}{suit}（{ws} 待ち・{wm['total_tiles']}枚で{(n + 1) // 3}面子完成）",
                "code": code,
                "digits": digits,
                "waits": wm["waits"],
                "wait_tiles": wm["total_tiles"],
                "yaku": yaku_all,
                "for_has_head": True,
                "for_headless": False,
            }

    # 3. 雀頭込みテンパイ形（3m+1枚：4枚・7枚・10枚・13枚）
    if n % 3 == 1:
        wp = find_waits_with_pair(counts)
        if wp["waits"]:
            ws = "・".join(f"{w}{suit}" for w in wp["waits"])
            yaku_all = sorted({y for d in wp["details"] for y in d["yaku"] if y in ("一盃口", "二盃口", "一気通貫", "三暗刻")})
            m_cnt = (n - 1) // 3
            return {
                "kind": "pair_tenpai",
                "rank_score": 820 + wp["total_tiles"] * 12 + len(wp["waits"]) * 18 + (12 if yaku_all else 0),
                "badge": f"🎯 {wp['wait_class']}",
                "summary": f"{digits}{suit}（{ws} 待ち・{wp['total_tiles']}枚で{m_cnt}面子＋1雀頭）",
                "code": code,
                "digits": digits,
                "waits": wp["waits"],
                "wait_tiles": wp["total_tiles"],
                "yaku": yaku_all,
                "for_has_head": False,
                "for_headless": True,
            }

    # 4. まだ1シャンテン以下の場合は「次の1枚で完成・良形テンパイになる受け入れ広さ」を評価
    next_good_draws = 0
    for d in range(1, 10):
        rem = 4 - counts[d - 1]
        if rem <= 0:
            continue
        nxt = add_tile(counts, d)
        if (n + 1) % 3 == 0 and find_mentsu_decompositions(nxt):
            next_good_draws += rem
        elif (n + 1) % 3 == 2 and (find_mentsu_and_pair_decompositions(nxt) or find_waits_mentsu_only(nxt)["is_good_wait"]):
            next_good_draws += rem
        elif (n + 1) % 3 == 1 and find_waits_with_pair(nxt)["is_good_wait"]:
            next_good_draws += rem

    return {
        "kind": "developing",
        "rank_score": 200 + next_good_draws * 8,
        "badge": "📐 育成形",
        "summary": f"{digits}{suit}（次巡の良形・完成受け入れ {next_good_draws}枚）",
        "code": code,
        "digits": digits,
        "waits": [],
        "wait_tiles": next_good_draws,
        "yaku": [],
        "for_has_head": next_good_draws >= 6,
        "for_headless": next_good_draws >= 6,
    }


def analyze_compound_shape(shape_str: str) -> Dict[str, Any]:
    """
    任意の単色複数枚形（3〜13枚）を完全解析し、
    - 現在の分解見方（面子抜き・4/7枚形還元含む）
    - ツモ牌1〜9ごとの全変化（維持ルート＋1枚切りルート＋状況別推奨）
    - ゴール別受け入れ枚数サマリー
    - 1枚外し（6ブロック時のスリム化）比較
    - 他構成との相性診断（ヘッドレス / 雀頭あり / ブロック不足 / ブロック過多）
    を構造化辞書で返す。
    """
    counts, suit, nums = parse_single_suit_shape(shape_str)
    n = len(nums)
    digits = counts_to_digits(counts)
    shape_code = f"{digits}{suit}"

    current_state = _evaluate_shape_state(counts, suit)
    decompositions = _extract_max_mentsu_decompositions(counts)

    # 現在の直接待ち（テンパイ形の場合）
    current_waits_pair = find_waits_with_pair(counts) if n % 3 == 1 else None
    current_waits_mentsu = find_waits_mentsu_only(counts) if n % 3 == 2 else None

    # ツモ牌 1..9 ごとの全変化解析
    draw_rows: List[Dict[str, Any]] = []
    goal_mentsu_complete_draws: List[Dict[str, Any]] = []
    goal_pair_complete_draws: List[Dict[str, Any]] = []
    goal_good_tenpai_draws: List[Dict[str, Any]] = []
    goal_yaku_draws: List[Dict[str, Any]] = []

    for d in range(1, 10):
        rem = 4 - counts[d - 1]
        if rem <= 0:
            continue
        drawn_counts = add_tile(counts, d)
        keep_eval = _evaluate_shape_state(drawn_counts, suit)

        # 1枚切って元のN枚に戻す全候補（ツモ切り d は除外して意味ある変化を見る）
        discard_options: List[Dict[str, Any]] = []
        for x in range(1, 10):
            if drawn_counts[x - 1] <= 0 or x == d:
                continue
            after_c = remove_tile(drawn_counts, x)
            ev = _evaluate_shape_state(after_c, suit)
            is_concrete = ev["kind"] in ("mentsu_complete", "mentsu_pair_complete", "pair_tenpai", "mentsu_tenpai")
            is_meaningful_upgrade = (
                current_state["kind"] == "developing"
                and ev["kind"] == "developing"
                and ev["rank_score"] >= current_state["rank_score"] + 40
            )
            if is_concrete or is_meaningful_upgrade:
                discard_options.append({
                    "discard": x,
                    "discard_code": f"{x}{suit}",
                    "discard_name": tile_label(x, suit),
                    "after_digits": ev["digits"],
                    "after_code": ev["code"],
                    "kind": ev["kind"],
                    "badge": ev["badge"],
                    "summary": ev["summary"],
                    "waits": ev["waits"],
                    "wait_tiles": ev["wait_tiles"],
                    "yaku": ev["yaku"],
                    "rank_score": ev["rank_score"],
                    "for_has_head": ev["for_has_head"],
                    "for_headless": ev["for_headless"],
                })

        discard_options.sort(key=lambda o: (-o["rank_score"], o["discard"]))

        # 意味のある変化（完成・テンパイ・良形化）があるツモ牌だけを有効ツモとして詳細収録
        keep_useful = keep_eval["kind"] in ("mentsu_complete", "mentsu_pair_complete", "pair_tenpai", "mentsu_tenpai")
        concrete_discards = [
            o for o in discard_options
            if o["kind"] in ("mentsu_complete", "mentsu_pair_complete", "pair_tenpai", "mentsu_tenpai")
        ]
        if keep_useful or concrete_discards:
            best_discards = (concrete_discards or discard_options)[:3]
        elif discard_options:
            best_discards = discard_options[:2]
        else:
            continue

        # ゴール別集計
        achieved_mentsu = keep_eval["kind"] == "mentsu_complete" or any(o["kind"] == "mentsu_complete" for o in discard_options)
        achieved_pair = keep_eval["kind"] == "mentsu_pair_complete" or any(o["kind"] == "mentsu_pair_complete" for o in discard_options)
        achieved_good_tenpai = (
            (keep_eval["kind"] in ("pair_tenpai", "mentsu_tenpai") and len(keep_eval["waits"]) >= 2 and keep_eval["wait_tiles"] >= 5)
            or any(o["kind"] in ("pair_tenpai", "mentsu_tenpai") and len(o["waits"]) >= 2 and o["wait_tiles"] >= 5 for o in discard_options)
        )
        yaku_set = set(keep_eval["yaku"])
        for o in best_discards:
            yaku_set.update(o["yaku"])

        draw_meta = {"num": d, "code": f"{d}{suit}", "name": tile_label(d, suit), "remaining": rem}
        if achieved_mentsu:
            goal_mentsu_complete_draws.append(draw_meta)
        if achieved_pair:
            goal_pair_complete_draws.append(draw_meta)
        if achieved_good_tenpai:
            goal_good_tenpai_draws.append(draw_meta)
        if yaku_set:
            goal_yaku_draws.append({**draw_meta, "yaku": sorted(yaku_set)})

        # 状況別おすすめルート（雀頭あり vs ヘッドレス）
        all_routes = [
            {
                "action": "keep",
                "action_label": f"そのまま維持（{n + 1}枚）",
                "discard": None,
                "kind": keep_eval["kind"],
                "badge": keep_eval["badge"],
                "summary": keep_eval["summary"],
                "waits": keep_eval["waits"],
                "wait_tiles": keep_eval["wait_tiles"],
                "yaku": keep_eval["yaku"],
                "rank_score": keep_eval["rank_score"],
                "for_has_head": keep_eval["for_has_head"],
                "for_headless": keep_eval["for_headless"],
            }
        ]
        for o in discard_options:
            all_routes.append({
                "action": "discard",
                "action_label": f"打 {o['discard_name']}（{o['after_code']}）",
                "discard": o["discard"],
                "kind": o["kind"],
                "badge": o["badge"],
                "summary": o["summary"],
                "waits": o["waits"],
                "wait_tiles": o["wait_tiles"],
                "yaku": o["yaku"],
                "rank_score": o["rank_score"],
                "for_has_head": o["for_has_head"],
                "for_headless": o["for_headless"],
            })

        def pick_best(mode: str) -> Optional[Dict[str, Any]]:
            scored = []
            for r in all_routes:
                sc = r["rank_score"]
                if mode == "has_head":
                    if r["kind"] == "mentsu_complete":
                        sc += 350
                    elif r["kind"] == "mentsu_tenpai":
                        sc += 180
                    elif r["kind"] == "mentsu_pair_complete":
                        sc += 20
                else:  # headless
                    if r["kind"] == "mentsu_pair_complete":
                        sc += 420
                    elif r["kind"] == "pair_tenpai":
                        sc += 360 if (len(r["waits"]) >= 2 and r["wait_tiles"] >= 5) else 220
                    elif r["kind"] == "mentsu_complete":
                        sc += 30
                scored.append((sc, r))
            scored.sort(key=lambda x: -x[0])
            return scored[0][1] if scored else None

        best_has_head = pick_best("has_head")
        best_headless = pick_best("headless")

        draw_rows.append({
            "draw": d,
            "draw_code": f"{d}{suit}",
            "draw_name": tile_label(d, suit),
            "tile": make_tile_dict(d, suit),
            "remaining": rem,
            "keep": keep_eval if keep_useful else None,
            "discards": best_discards,
            "best_has_head": best_has_head,
            "best_headless": best_headless,
            "yaku": sorted(yaku_set),
        })

    # 1枚外し（6ブロック過多時のスリム化）解析
    slim_discards: List[Dict[str, Any]] = []
    if n >= 4:
        for x in range(1, 10):
            if counts[x - 1] <= 0:
                continue
            sub_c = remove_tile(counts, x)
            sub_ev = _evaluate_shape_state(sub_c, suit)
            # 1枚外した後の受け入れ（面子完成・雀頭完成・良形テンパイの合計枚数）
            sub_mentsu_u = 0
            sub_pair_u = 0
            for d in range(1, 10):
                rem = 4 - sub_c[d - 1]
                if rem <= 0:
                    continue
                nxt = add_tile(sub_c, d)
                if n % 3 == 0 and find_mentsu_decompositions(nxt):
                    sub_mentsu_u += rem
                elif n % 3 == 2 and find_mentsu_and_pair_decompositions(nxt):
                    sub_pair_u += rem
                elif n % 3 == 1 and find_waits_with_pair(nxt)["is_good_wait"]:
                    sub_pair_u += rem
            slim_discards.append({
                "discard": x,
                "discard_code": f"{x}{suit}",
                "discard_name": tile_label(x, suit),
                "tile": make_tile_dict(x, suit),
                "after_digits": sub_ev["digits"],
                "after_code": sub_ev["code"],
                "after_tiles": counts_to_tiles(sub_c, suit),
                "badge": sub_ev["badge"],
                "summary": sub_ev["summary"],
                "kind": sub_ev["kind"],
                "waits": sub_ev["waits"],
                "wait_tiles": sub_ev["wait_tiles"],
                "rank_score": sub_ev["rank_score"] + sub_mentsu_u * 4 + sub_pair_u * 4,
                "for_has_head": sub_ev["for_has_head"],
                "for_headless": sub_ev["for_headless"],
            })
        slim_discards.sort(key=lambda o: (-o["rank_score"], o["discard"]))

    # ゴール別受け入れサマリー
    ukeire_summary = {
        "mentsu_complete_draws": goal_mentsu_complete_draws,
        "mentsu_complete_tiles": sum(x["remaining"] for x in goal_mentsu_complete_draws),
        "pair_complete_draws": goal_pair_complete_draws,
        "pair_complete_tiles": sum(x["remaining"] for x in goal_pair_complete_draws),
        "good_tenpai_draws": goal_good_tenpai_draws,
        "good_tenpai_tiles": sum(x["remaining"] for x in goal_good_tenpai_draws),
        "yaku_draws": goal_yaku_draws,
        "all_useful_draws_count": len(draw_rows),
        "all_useful_tiles": sum(r["remaining"] for r in draw_rows),
    }

    # 他ブロック構成との相性診断
    compatibility = _build_compatibility_diagnostics(
        n=n,
        suit=suit,
        current_state=current_state,
        ukeire_summary=ukeire_summary,
        slim_discards=slim_discards,
        current_waits_pair=current_waits_pair,
        current_waits_mentsu=current_waits_mentsu,
    )

    return {
        "shape_code": shape_code,
        "digits": digits,
        "suit": suit,
        "tile_count": n,
        "tiles": counts_to_tiles(counts, suit),
        "current_state": current_state,
        "current_waits_pair": current_waits_pair,
        "current_waits_mentsu": current_waits_mentsu,
        "decompositions": decompositions,
        "draw_rows": draw_rows,
        "ukeire_summary": ukeire_summary,
        "slim_discards": slim_discards[:4],
        "compatibility": compatibility,
    }


def _build_compatibility_diagnostics(
    *,
    n: int,
    suit: str,
    current_state: Dict[str, Any],
    ukeire_summary: Dict[str, Any],
    slim_discards: List[Dict[str, Any]],
    current_waits_pair: Optional[Dict[str, Any]],
    current_waits_mentsu: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """他色の面子・ターツ・雀頭構成との相性（◎ / ○ / △）を自動診断する"""
    cards: List[Dict[str, Any]] = []

    # 1. ヘッドレス（他色に雀頭なし）
    has_internal_pair_slim = any(s["kind"] == "mentsu_pair_complete" for s in slim_discards)
    headless_power = (
        ukeire_summary["pair_complete_tiles"]
        + ukeire_summary["good_tenpai_tiles"]
        + (current_waits_pair["total_tiles"] if current_waits_pair and current_waits_pair["is_good_wait"] else 0)
        + (12 if current_state["kind"] == "mentsu_pair_complete" else 0)
        + (6 if has_internal_pair_slim else 0)
    )
    if headless_power >= 12:
        hl_grade, hl_cls = "◎ 相性抜群", "compat-s"
        hl_text = (
            f"雀頭確保＋良形変化の受けが極めて広く（関連受け {headless_power}枚相当）、"
            "他色に雀頭がないヘッドレス構成の『主軸ブロック』として最適です。"
        )
    elif headless_power >= 6:
        hl_grade, hl_cls = "○ 相性良好", "compat-a"
        hl_text = "ツモ次第で雀頭と良形ターツを同時に作れるため、ヘッドレス形でも柔軟に機能します。"
    else:
        hl_grade, hl_cls = "△ やや不向き", "compat-b"
        hl_text = "単独では雀頭を作りにくいため、他色に明確な雀頭候補を用意した方が安定します。"

    cards.append({
        "id": "headless",
        "title": "他色に雀頭がない（ヘッドレス）",
        "grade": hl_grade,
        "grade_class": hl_cls,
        "detail": hl_text,
    })

    # 2. 他色に確定雀頭あり
    head_power = (
        ukeire_summary["mentsu_complete_tiles"]
        + (current_waits_mentsu["total_tiles"] if current_waits_mentsu and current_waits_mentsu["is_good_wait"] else 0)
        + (12 if current_state["kind"] == "mentsu_complete" else 0)
    )
    if head_power >= 9:
        hh_grade, hh_cls = "◎ 相性抜群", "compat-s"
        hh_text = (
            f"雀頭不要の純粋な面子完成受けが豊富（{head_power}枚相当）。"
            "確定雀頭がある手牌では迷わず面子完成・一盃口確定ルートを狙えます。"
        )
    elif head_power >= 4:
        hh_grade, hh_cls = "○ 相性良好", "compat-a"
        hh_text = "面子完成ルートがありつつ、雀頭振り替え（他色トイツを面子化）の保険にもなります。"
    else:
        hh_grade, hh_cls = "△ 雀頭被りに注意", "compat-b"
        hh_text = "雀頭を作る性能が主体の形なので、他色に確定雀頭がある場合は1枚スリム化して面子効率を上げるのも有力です。"

    cards.append({
        "id": "has_head",
        "title": "他色に確定雀頭がある",
        "grade": hh_grade,
        "grade_class": hh_cls,
        "detail": hh_text,
    })

    # 3. ブロック不足（4ブロック以下）
    if n >= 5 and ukeire_summary["all_useful_tiles"] >= 10:
        sh_grade, sh_cls = "◎ 2ブロック源として最強", "compat-s"
        sh_text = f"{n}枚から自然に2面子（または1面子＋1雀頭＋良形）へ伸びるため、ブロック不足の序中盤は絶対に崩さず育てたい形です。"
    elif n >= 4 and ukeire_summary["all_useful_tiles"] >= 8:
        sh_grade, sh_cls = "○ 伸びしろ十分", "compat-a"
        sh_text = "良形ターツや2ブロック化へのタネが広く、他色の愚形ターツより優先して残す価値があります。"
    else:
        sh_grade, sh_cls = "△ 補助パーツ扱い", "compat-b"
        sh_text = "1ブロック＋フォロー程度の役割なので、他色のくっつき牌とバランスを見て育てます。"

    cards.append({
        "id": "block_shortage",
        "title": "他色がブロック不足（4ブロック以下）",
        "grade": sh_grade,
        "grade_class": sh_cls,
        "detail": sh_text,
    })

    # 4. ブロック過多（6ブロック・1枚外す判断）
    if slim_discards:
        best_slim = slim_discards[0]
        hh_slim = next((s for s in slim_discards if s["for_has_head"]), best_slim)
        hl_slim = next((s for s in slim_discards if s["for_headless"]), best_slim)
        if hh_slim["discard"] != hl_slim["discard"]:
            ov_grade, ov_cls = "○ 状況で切り分け", "compat-a"
            ov_text = (
                f"1枚外すなら、他色に雀頭あり時は『打 {hh_slim['discard_name']} → {hh_slim['after_code']}』、"
                f"ヘッドレス時は『打 {hl_slim['discard_name']} → {hl_slim['after_code']}』と切り分けるのが最善です。"
            )
        else:
            ov_grade, ov_cls = "○ スリム化しやすい", "compat-a"
            ov_text = f"6ブロック等で1枚削る必要がある場合、『打 {best_slim['discard_name']} → {best_slim['after_code']}（{best_slim['badge']}）』が最もロスが少ないです。"
    else:
        ov_grade, ov_cls = "△ 原則キープ", "compat-b"
        ov_text = "基本形のため、他色の不要牌・愚形ターツから先に整理します。"

    cards.append({
        "id": "block_overflow",
        "title": "6ブロック過多（1枚外す場合）",
        "grade": ov_grade,
        "grade_class": ov_cls,
        "detail": ov_text,
    })

    return cards
