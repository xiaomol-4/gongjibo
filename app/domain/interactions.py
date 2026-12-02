"""中医配伍禁忌规则引擎。

覆盖三类临床最常被系统忽略的红线：
1. 十八反（配伍绝对禁忌）
2. 十九畏（配伍相畏）
3. 妊娠禁忌（含毒性药与破血逐瘀药）

设计原则：宁可多报不可漏报。命中即阻断，由医师显式确认后才可放行。
"""

from __future__ import annotations

from typing import Iterable

# ---------------------------------------------------------------- 十八反
# 歌诀：本草明言十八反，半蒌贝蔹及攻乌，
#       藻戟遂芫俱战草，诸参辛芍叛藜芦。
SHIBA_FAN: list[tuple[tuple[str, ...], tuple[str, ...], str]] = [
    (
        ("甘草", "炙甘草", "生甘草", "甘草梢"),
        ("甘遂", "醋甘遂", "大戟", "京大戟", "海藻", "芫花", "醋芫花"),
        "十八反 · 藻戟遂芫俱战草：甘草与甘遂、大戟、海藻、芫花相反",
    ),
    (
        ("乌头", "川乌", "制川乌", "草乌", "制草乌", "附子", "制附子", "黑顺片", "白附片"),
        ("贝母", "川贝母", "浙贝母", "瓜蒌", "全瓜蒌", "瓜蒌皮", "瓜蒌仁",
         "半夏", "法半夏", "姜半夏", "清半夏", "白蔹", "白及"),
        "十八反 · 半蒌贝蔹及攻乌：乌头（含附子）与半夏、瓜蒌、贝母、白蔹、白及相反",
    ),
    (
        ("藜芦",),
        ("人参", "红参", "党参", "沙参", "南沙参", "北沙参", "丹参",
         "玄参", "细辛", "芍药", "白芍", "赤芍"),
        "十八反 · 诸参辛芍叛藜芦：藜芦与诸参、细辛、芍药相反",
    ),
]

# ---------------------------------------------------------------- 十九畏
# 歌诀：硫黄原是火中精，朴硝一见便相争；水银莫与砒霜见，狼毒最怕密陀僧；
#       巴豆性烈最为上，偏与牵牛不顺情；丁香莫与郁金见，牙硝难合京三棱；
#       川乌草乌不顺犀，人参最怕五灵脂；官桂善能调冷气，若逢石脂便相欺。
SHIJIU_WEI: list[tuple[tuple[str, ...], tuple[str, ...], str]] = [
    (("硫黄", "硫磺"), ("朴硝", "芒硝", "玄明粉"), "十九畏：硫黄畏朴硝"),
    (("水银", "汞"), ("砒霜", "砒石", "信石"), "十九畏：水银畏砒霜"),
    (("狼毒",), ("密陀僧",), "十九畏：狼毒畏密陀僧"),
    (("巴豆", "巴豆霜", "炒巴豆"), ("牵牛", "牵牛子", "黑丑", "白丑", "二丑"), "十九畏：巴豆畏牵牛"),
    (("丁香", "公丁香", "母丁香"), ("郁金", "川郁金", "广郁金"), "十九畏：丁香畏郁金"),
    (("川乌", "制川乌", "草乌", "制草乌"), ("犀角", "水牛角"), "十九畏：川乌草乌畏犀角"),
    (("牙硝", "马牙硝"), ("三棱", "京三棱", "醋三棱"), "十九畏：牙硝畏三棱"),
    (("官桂", "肉桂", "桂皮"), ("石脂", "赤石脂", "白石脂"), "十九畏：官桂畏石脂"),
    (("人参", "红参", "生晒参"), ("五灵脂", "醋五灵脂"), "十九畏：人参畏五灵脂"),
]

# ---------------------------------------------------------------- 妊娠禁忌
PREGNANCY_FORBIDDEN: dict[str, str] = {
    "巴豆": "峻下逐水，妊娠禁用",
    "牵牛子": "峻下逐水，妊娠禁用",
    "大戟": "峻下逐水，妊娠禁用",
    "甘遂": "峻下逐水，妊娠禁用",
    "芫花": "峻下逐水，妊娠禁用",
    "商陆": "峻下逐水，妊娠禁用",
    "斑蝥": "破血攻毒，妊娠禁用",
    "麝香": "开窍走窜，妊娠禁用",
    "水蛭": "破血逐瘀，妊娠禁用",
    "虻虫": "破血逐瘀，妊娠禁用",
    "三棱": "破血行气，妊娠禁用",
    "莪术": "破血行气，妊娠禁用",
    "桃仁": "活血祛瘀，妊娠慎用",
    "红花": "活血通经，妊娠慎用",
    "附子": "大辛大热有毒，妊娠慎用",
    "半夏": "辛温有毒，妊娠慎用",
    "肉桂": "辛热动血，妊娠慎用",
    "大黄": "攻下导滞，妊娠慎用",
    "芒硝": "泻下软坚，妊娠慎用",
}

# 炮制前缀，用于归一化药名（法半夏 → 半夏）
_PROCESSING_PREFIXES = ("制", "法", "姜", "清", "醋", "炒", "炙", "生", "煅", "酒", "盐", "蜜")


def normalize(name: str) -> str:
    """去掉炮制前缀与空白，便于匹配。"""
    n = (name or "").strip().replace(" ", "")
    for p in _PROCESSING_PREFIXES:
        if n.startswith(p) and len(n) > len(p) + 1:
            return n[len(p):]
    return n


def _matches(herb: str, aliases: Iterable[str]) -> bool:
    """药名是否命中别名集合（双向包含，覆盖“半夏曲”“瓜蒌根”等衍生名）。"""
    n = normalize(herb)
    for a in aliases:
        na = normalize(a)
        if n == na or na in n or n in na:
            return True
    return False


def check_prescription(herbs: Iterable[str], pregnant: bool = False) -> list[dict]:
    """检查一张处方的配伍禁忌。

    返回告警列表，每项含 level(block/warn) / kind / message / herbs。
    level=block 表示绝对禁忌，必须修改处方；warn 表示需医师确认。
    """
    names = [h.strip() for h in herbs if h and h.strip()]
    warnings: list[dict] = []

    for group_a, group_b, msg in SHIBA_FAN:
        hit_a = [h for h in names if _matches(h, group_a)]
        hit_b = [h for h in names if _matches(h, group_b)]
        if hit_a and hit_b:
            warnings.append({
                "level": "block", "kind": "十八反", "message": msg,
                "herbs": sorted(set(hit_a + hit_b)),
            })

    for group_a, group_b, msg in SHIJIU_WEI:
        hit_a = [h for h in names if _matches(h, group_a)]
        hit_b = [h for h in names if _matches(h, group_b)]
        if hit_a and hit_b:
            warnings.append({
                "level": "warn", "kind": "十九畏", "message": msg,
                "herbs": sorted(set(hit_a + hit_b)),
            })

    if pregnant:
        for h in names:
            for forbidden, reason in PREGNANCY_FORBIDDEN.items():
                if _matches(h, (forbidden,)):
                    warnings.append({
                        "level": "block" if "禁用" in reason else "warn",
                        "kind": "妊娠禁忌",
                        "message": f"{forbidden}：{reason}",
                        "herbs": [h],
                    })
                    break

    # 同一味药重复开具（常见于不同别名混用，如“甘草”与“炙甘草”）
    seen: dict[str, list[str]] = {}
    for h in names:
        seen.setdefault(normalize(h), []).append(h)
    for base, originals in seen.items():
        if len(set(originals)) > 1:
            warnings.append({
                "level": "warn", "kind": "重复用药",
                "message": f"同一药物以多种名称/炮制品重复出现：{'、'.join(sorted(set(originals)))}",
                "herbs": sorted(set(originals)),
            })

    return warnings
