"""AI 辨证助手适配层。

两条路径：
- llm  ：配置了 LLM_BASE_URL / LLM_API_KEY 时，走 OpenAI 兼容接口
- rule ：未配置或调用失败时，降级为关键词规则引擎，保证离线可用

无论哪条路径，输出都必须附带免责声明，且措辞限定为「参考方向」而非「诊断结论」。
这是产品红线：不做诊断，只做知识提示。
"""

from __future__ import annotations

import json
import os

import httpx

DISCLAIMER = (
    "本建议由程序基于有限信息生成，仅供中医学习与临床思路参考，"
    "不构成诊断结论或用药医嘱。实际诊疗须由具备资质的执业中医师四诊合参后决定；"
    "如有急症或不适加重，请立即就医。"
)

SYSTEM_PROMPT = """你是一位中医临床教学助手。你的任务是根据用户提供的四诊信息，
给出可能的辨证方向与经典方剂线索，用于教学讨论。

硬性要求：
1. 只输出「可能的方向」，绝不下确定性诊断，不使用「确诊」「一定是」等表述。
2. 必须指出信息不足之处，说明还需补充哪些四诊内容。
3. 每个方向都必须标注对应的古籍依据或方剂出处。
4. 不得给出具体用药剂量，不得建议自行服药。
5. 若描述中出现急危重症线索（如剧烈胸痛、意识改变、大出血、高热抽搐），
   必须最先提示立即就医。

输出 JSON，格式：
{"candidates":[{"syndrome":"证型","basis":"判断依据","formula":"经典方剂及出处","confidence":"低/中"}],
 "reasoning":"需要补充的四诊信息与鉴别要点"}
只输出 JSON，不要任何额外文字。"""


# ------------------------------------------------------------------ 规则引擎
# (证型, 关键词, 治法, 经典方剂, 出处)
RULE_TABLE: list[tuple[str, tuple[str, ...], str, str, str]] = [
    ("风寒表实证", ("恶寒", "无汗", "身痛", "头身疼痛", "脉浮紧", "鼻塞"),
     "辛温解表，宣肺散寒", "麻黄汤", "《伤寒论》"),
    ("风寒表虚证", ("汗出", "恶风", "脉浮缓", "头痛发热", "鼻鸣"),
     "解肌发表，调和营卫", "桂枝汤", "《伤寒论》"),
    ("少阳证", ("往来寒热", "口苦", "咽干", "目眩", "胸胁苦满", "喜呕"),
     "和解少阳", "小柴胡汤", "《伤寒论》"),
    ("脾胃气虚证", ("气短", "乏力", "食少", "便溏", "舌淡", "语声低微"),
     "益气健脾", "四君子汤", "《太平惠民和剂局方》"),
    ("湿痰证", ("痰多", "色白", "易咯", "苔白腻", "脉滑", "胸膈痞闷", "恶心"),
     "燥湿化痰，理气和中", "二陈汤", "《太平惠民和剂局方》"),
    ("肝郁脾虚证", ("胁痛", "两胁", "情绪", "脉弦", "太息", "月经不调", "神疲"),
     "疏肝解郁，养血健脾", "逍遥散", "《太平惠民和剂局方》"),
    ("肝肾阴虚证", ("盗汗", "舌红少苔", "五心烦热", "腰膝酸软", "耳鸣", "脉沉细"),
     "滋补肝肾", "六味地黄丸", "《小儿药证直诀》"),
    ("血瘀证", ("刺痛", "定处", "舌暗", "瘀斑", "脉涩", "痛有定处"),
     "活血化瘀，行气止痛", "血府逐瘀汤", "《医林改错》"),
    ("脾胃虚寒证", ("脘腹冷痛", "喜温", "喜按", "便溏", "畏寒", "肢冷", "舌淡苔白"),
     "温中祛寒，补气健脾", "理中丸", "《伤寒论》"),
    ("肝血不足虚热内扰", ("虚烦", "不眠", "失眠", "心悸", "盗汗", "脉弦细", "咽干"),
     "养血安神，清热除烦", "酸枣仁汤", "《金匮要略》"),
]

RED_FLAGS = ("剧烈胸痛", "意识不清", "昏迷", "大出血", "抽搐", "呼吸困难", "高热不退", "休克")


def _collect_text(payload: dict) -> str:
    four = payload.get("four_dx") or {}
    parts = [
        payload.get("chief") or "",
        four.get("wang") or "", four.get("wen") or "",
        four.get("ask") or "", four.get("qie") or "",
    ]
    return " ".join(parts)


def rule_advice(payload: dict) -> dict:
    text = _collect_text(payload)
    hits: list[tuple[int, dict]] = []
    for syndrome, keys, principle, formula, source in RULE_TABLE:
        matched = [k for k in keys if k in text]
        if matched:
            score = len(matched)
            hits.append((score, {
                "syndrome": syndrome,
                "basis": "命中四诊要素：" + "、".join(matched),
                "formula": f"{formula}（{source}）",
                "principle": principle,
                "confidence": "中" if score >= 3 else "低",
                "_score": score,
            }))
    hits.sort(key=lambda x: -x[0])
    candidates = [h[1] for h in hits[:3]]
    for c in candidates:
        c.pop("_score", None)

    missing = [label for label, val in (
        ("望诊（舌象、面色）", (payload.get("four_dx") or {}).get("wang")),
        ("闻诊（声息气味）", (payload.get("four_dx") or {}).get("wen")),
        ("问诊细节", (payload.get("four_dx") or {}).get("ask")),
        ("切诊（脉象）", (payload.get("four_dx") or {}).get("qie")),
    ) if not val]

    reasoning = "四诊信息不完整，建议补充：" + "、".join(missing) if missing else \
        "四诊要素已录入，仍建议结合腹诊、舌下络脉等进一步鉴别。"

    if not candidates:
        reasoning = "未匹配到明确的证型线索。" + reasoning

    flag = next((f for f in RED_FLAGS if f in text), None)
    if flag:
        reasoning = f"⚠️ 出现「{flag}」等急症线索，应优先排查危急重症并立即就医。\n" + reasoning

    return {"mode": "rule", "candidates": candidates,
            "reasoning": reasoning, "disclaimer": DISCLAIMER}


async def llm_advice(payload: dict) -> dict:
    base = os.getenv("LLM_BASE_URL", "").rstrip("/")
    key = os.getenv("LLM_API_KEY", "")
    model = os.getenv("LLM_MODEL", "deepseek-chat")
    if not base or not key:
        return rule_advice(payload)

    four = payload.get("four_dx") or {}
    user_msg = (
        f"主诉：{payload.get('chief') or '未提供'}\n"
        f"望：{four.get('wang') or '未提供'}\n"
        f"闻：{four.get('wen') or '未提供'}\n"
        f"问：{four.get('ask') or '未提供'}\n"
        f"切：{four.get('qie') or '未提供'}\n"
        f"年龄：{payload.get('age') or '未提供'}　性别：{payload.get('gender') or '未提供'}"
    )
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            r = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_msg},
                    ],
                    "temperature": 0.3,
                },
            )
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"].strip()
        content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        data = json.loads(content)
        return {
            "mode": "llm",
            "candidates": data.get("candidates", [])[:3],
            "reasoning": data.get("reasoning", ""),
            "disclaimer": DISCLAIMER,
        }
    except Exception as exc:  # 网络/解析失败一律降级，不阻断临床使用
        fallback = rule_advice(payload)
        fallback["reasoning"] = f"（大模型调用失败，已降级为规则引擎：{type(exc).__name__}）\n" \
                                + fallback["reasoning"]
        return fallback
