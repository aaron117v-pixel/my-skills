#!/usr/bin/env python3
"""Validate a generated short-drama screenplay against the skill's format rules.

Usage:
    python validate_script.py SCRIPT.md [--episodes 60] [--min-words 500]
                              [--max-words 800] [--json report.json]

Exit code 0 means no errors; 1 means at least one error.
"""

import argparse
import json
import re
import sys
from pathlib import Path

EPISODE_RE = re.compile(r"^##\s*第(\d+)集(?:\s*[·:：]\s*(.+))?\s*$")
SCENE_RE = re.compile(
    r"^(\d+)-(\d+)\s+(内|外|内外)\s*·\s*(.+?)\s*·\s*(日|夜|黄昏|清晨|凌晨|傍晚|白天)\s*$"
)
CLIFF_RE = re.compile(r"^【卡点】\s*(.+)$")
DESIGN_RE = re.compile(r"^本集设计[：:]")
DURATION_RE = re.compile(r"^本集时长[：:]")
PAYWALL_RE = re.compile(r"付费点[：:]\s*卡")
PLACEHOLDER_RE = re.compile(
    r"(此处省略|省略不写|待补|TODO|TBD|^\s*同上[。.]?\s*$|（略）|\(略\)|^\s*略[。.]?\s*$)"
)
DIALOGUE_SPLIT_RE = re.compile(r"^([^：:\n]{1,20})[：:](.*)$")
LABELS = {"人物", "本集时长", "本集设计", "【卡点】"}
EMPTY_VALUES = {"", "无", "待定", "略", "—", "-"}

PAREN_RE = re.compile(r"[（(][^）)]*[）)]")

# 抽象情绪词：结论式写法，摄影机拍不到，出现即扣分
ABSTRACT_WORDS = [
    "眼神复杂", "意味深长", "气氛凝固", "空气安静", "空气凝固", "心中一凛",
    "闪过一丝", "若有所思", "不易察觉", "难以言说", "五味杂陈", "怒火中烧",
    "心如刀绞", "彻底崩溃", "瞬间明白", "仿佛时间静止", "意味深长地",
    "声音发紧", "眼眶泛红", "强忍泪水", "眼神一暗", "眼神一沉", "气场全开",
    "微微一笑", "冷笑一声", "淡淡地", "平静地说", "缓缓开口",
]

# 口语标记：真人说话的毛边
COLLOQUIAL_MARKERS = [
    "啊", "呢", "吧", "嘛", "呗", "哎", "哦", "嗯", "咋", "甭",
    "得亏", "可不", "啥", "行吧", "得了", "唉", "哟", "哼",
    "诶", "嗐", "敢情", "这话", "我说",
]

# 具体名词：摸得到、看得见、有重量的东西
CONCRETE_NOUNS = [
    "手", "手指", "指甲", "掌心", "虎口", "手腕", "胳膊", "肩", "背", "腰",
    "膝盖", "腿", "脚", "鞋", "鞋跟", "脚踝", "脖子", "喉结", "脸", "眼睛",
    "眼皮", "牙", "嘴", "唇", "舌头", "头发", "耳朵", "碗", "筷", "杯子",
    "茶", "水", "汤", "饭", "米", "盐", "糖", "油", "酒", "烟", "火柴",
    "火", "灯", "门", "窗", "锁", "钥匙", "钉子", "船", "车", "票", "钱",
    "纸", "笔", "布", "线", "针", "刀", "绳子", "桶", "刷子", "颜料", "灰",
    "泥", "血", "雨", "雪", "风", "汗", "药", "面", "菜", "肉", "鱼", "蛋",
    "包", "袋子", "伞", "表", "手机", "照片", "信", "章", "台阶", "门槛",
    "地板", "墙", "梁", "瓦", "砖", "木", "铁", "漆", "香", "蜡烛", "绸",
    "镜", "梳", "衣", "扣", "鞋带", "碗底", "袖子", "口袋",
]

# 拉满检测：情绪幅度、身体动作、见证者
EMOTION_RE = re.compile(r"情绪曲线[：:]\s*([^\n｜|]+)")
SIGNED_NUM_RE = re.compile(r"([+\-−]?)\s*(\d+)")
BODY_VERBS = [
    "扇", "打", "推", "跪", "泼", "砸", "撕", "踩", "拽", "掐", "抓", "按",
    "拖", "摔", "踢", "撞", "扔", "劈", "烧", "抽", "拧", "摁", "揪",
]
CROWD_IN_CAST = [
    "若干", "宾客", "众人", "人群", "下人", "佣人", "家丁", "围观",
    "董事", "股东", "同事", "同学", "客户", "群众", "员工", "来宾", "族亲",
    "记者", "游客", "乘客", "观众", "村民", "邻居",
]
CROWD_SPEAKER_RE = re.compile(
    r"^(宾客|下人|佣人|家丁|围观|众人|来宾|族亲|董事|股东|同事|同学|客户|"
    r"群众|员工|记者|游客|乘客|观众|村民|邻居)[甲乙丙丁戊]?$"
)
CROWD_MALICE_RE = re.compile(
    r"(笑|起哄|拍|指|骂|喊|哄|嘲|议论|叫好|后退|拍照|录像|落井下石)"
)
IRREVERSIBLE_RE = re.compile(r"(烧|砸碎|撕碎|劈|划掉|摔碎|扔进|泼在|踩碎|宣布|签字|骨灰|牌位)")


def intensity_report(number, duration_line, design_line, lines, dialogue):
    """开局拉满指标：情绪幅度、身体动作、见证者、不可逆。"""
    issues = []
    values = []
    if duration_line:
        m = EMOTION_RE.search(duration_line)
        if m:
            for sign, num in SIGNED_NUM_RE.findall(m.group(1)):
                values.append(-int(num) if sign in ("-", "−") else int(num))
    em_min = min(values) if values else None
    em_max = max(values) if values else None

    body = "\n".join(
        line for _, line in lines
        if not (DURATION_RE.match(line.strip()) or DESIGN_RE.match(line.strip()))
    )
    body_hits = {v: body.count(v) for v in BODY_VERBS if v in body}
    body_count = sum(body_hits.values())
    irreversible = sorted({w for w in IRREVERSIBLE_RE.findall(body)})

    cast_lines = [line.strip() for _, line in lines if line.strip().startswith("人物")]
    cast_joined = " ".join(cast_lines)
    has_crowd = any(w in cast_joined for w in CROWD_IN_CAST)
    witness_speakers = sorted({s for s, _ in dialogue if CROWD_SPEAKER_RE.match(s)})
    witness_tokens = tuple(CROWD_IN_CAST) + ("有人", "满堂", "全场")
    malice = sum(
        1 for _, line in lines
        if any(w in line for w in witness_tokens) and CROWD_MALICE_RE.search(line)
    )

    has_levers = "冲突杠杆" in (design_line or "")

    if em_min is None:
        issues.append("W-INT-EMOTION: 本集时长行未解析到情绪曲线数值")
    else:
        if number <= 10:
            if em_min > -4:
                issues.append(f"E-INT-MIN: 情绪最低 {em_min}，前 10 集虐点须 ≤ -4")
            if em_max < 4:
                issues.append(f"E-INT-MAX: 情绪最高 {em_max}，前 10 集爽点须 ≥ +4")
        else:
            if em_min > -3 or em_max < 3:
                issues.append(f"W-INT-FLAT: 情绪区间 {em_min}~{em_max}，偏平")
    if number <= 10 and body_count == 0:
        issues.append("W-INT-BODY: 未检出身体动作动词，施压未落到身体")
    if number == 1 and not has_crowd:
        issues.append("E-INT-CROWD: 第 1 集人物行无群演/见证者")
    if number == 1 and malice == 0:
        issues.append("W-INT-MALICE: 第 1 集未检出见证者加害动作（笑/起哄/拍/指/骂）")
    if number == 1 and not irreversible:
        issues.append("W-INT-IRREV: 第 1 集未检出不可逆损失（烧/砸/撕/划掉/宣布/牌位）")
    if not has_levers:
        issues.append("W-INT-LEVERS: 本集设计缺少「冲突杠杆」字段")

    return {
        "emotion_min": em_min,
        "emotion_max": em_max,
        "emotion_range": (em_max - em_min) if values else None,
        "body_actions": body_count,
        "body_verbs": body_hits,
        "irreversible": irreversible,
        "has_crowd_in_cast": has_crowd,
        "witness_speakers": witness_speakers,
        "crowd_malice_lines": malice,
        "has_levers_field": has_levers,
        "issues": issues,
    }


def clean_dialogue(content):
    """去掉括号里的表演提示，只留说出口的字。"""
    return PAREN_RE.sub("", content).strip()


def extract_dialogue(lines):
    out = []
    for _, raw in lines:
        line = raw.strip()
        if not line:
            continue
        dm = DIALOGUE_SPLIT_RE.match(line)
        if not dm:
            continue
        speaker = dm.group(1).strip()
        if speaker in LABELS or speaker.startswith("（") or speaker.startswith("("):
            continue
        if SCENE_RE.match(line) or DURATION_RE.match(line) or DESIGN_RE.match(line):
            continue
        if CLIFF_RE.match(line):
            continue
        text = clean_dialogue(dm.group(2))
        if text:
            out.append((speaker, text))
    return out


def ai_flavor_report(lines, dialogue):
    """给一集打 0-100 的「人味分」，越低越像 AI 稿。"""
    if not dialogue:
        return {"score": 0, "metrics": {}, "issues": ["E-AI-NO-DIALOGUE: 没有可分析的对白"]}

    texts = [t for _, t in dialogue]
    total_chars = sum(len(t) for t in texts)
    avg_len = round(total_chars / len(texts), 1)

    period_end = sum(1 for t in texts if t.endswith("。"))
    period_rate = round(period_end / len(texts), 2)

    joined = "".join(texts)
    colloquial = sum(joined.count(m) for m in COLLOQUIAL_MARKERS)

    raw_joined = "\n".join(
        line
        for _, line in lines
        if not (CLIFF_RE.match(line.strip()) or DURATION_RE.match(line.strip()) or DESIGN_RE.match(line.strip()))
    )
    interruptions = len(re.findall(r"—{2,}", raw_joined))
    interruptions += len(re.findall(r"(打断|抢白|话没说完|话未落|抢过话)", raw_joined))

    abstract_hits = []
    for word in ABSTRACT_WORDS:
        n = raw_joined.count(word)
        if n:
            abstract_hits.extend([word] * n)

    concrete = sorted({w for w in CONCRETE_NOUNS if w in raw_joined})

    per_char = {}
    for speaker, t in dialogue:
        per_char.setdefault(speaker, []).append(len(t))
    char_avg = {k: round(sum(v) / len(v), 1) for k, v in per_char.items() if len(v) >= 3}
    spread = round(max(char_avg.values()) - min(char_avg.values()), 1) if len(char_avg) >= 2 else 0.0

    score = 100
    issues = []

    if avg_len < 7:
        score -= 8
        issues.append(f"平均句长 {avg_len} 字，过短：人人都在甩狠话")
    elif avg_len > 18:
        score -= 10
        issues.append(f"平均句长 {avg_len} 字，过长：像在念说明文")
    if period_rate > 0.7:
        score -= min(15, round((period_rate - 0.7) * 100))
        issues.append(f"句号结尾率 {int(period_rate * 100)}%，缺少被打断、没说完的语气")
    if colloquial < 6:
        score -= min(18, (6 - colloquial) * 3)
        issues.append(f"口语标记仅 {colloquial} 处，台词太干净")
    if interruptions < 2:
        score -= (2 - interruptions) * 6
        issues.append(f"打断/抢话仅 {interruptions} 处，对白过于轮流")
    if abstract_hits:
        score -= min(24, len(abstract_hits) * 6)
        issues.append("抽象情绪词：" + "、".join(sorted(set(abstract_hits))))
    if len(concrete) < 8:
        score -= min(16, (8 - len(concrete)) * 2)
        issues.append(f"具体名词仅 {len(concrete)} 个，场面悬浮")
    if char_avg and spread < 4:
        score -= 8
        issues.append(f"各角色平均句长差仅 {spread} 字，共用一套嗓音")

    score = max(0, min(100, score))
    return {
        "score": score,
        "metrics": {
            "avg_dialogue_len": avg_len,
            "period_end_rate": period_rate,
            "colloquial_markers": colloquial,
            "interruptions": interruptions,
            "abstract_hits": len(abstract_hits),
            "concrete_nouns": len(concrete),
            "char_avg_len_spread": spread,
            "char_avg_len": char_avg,
        },
        "issues": issues,
    }



def split_episodes(text):
    lines = text.splitlines()
    episodes = []
    current = None
    for idx, line in enumerate(lines, start=1):
        match = EPISODE_RE.match(line.strip())
        if match:
            if current is not None:
                episodes.append(current)
            current = {
                "number": int(match.group(1)),
                "title": (match.group(2) or "").strip(),
                "start_line": idx,
                "lines": [],
            }
        elif current is not None:
            current["lines"].append((idx, line))
    if current is not None:
        episodes.append(current)
    return episodes


def parse_design_fields(design_line):
    body = DESIGN_RE.sub("", design_line.strip(), count=1)
    fields = {}
    for part in re.split(r"\s*[/／|｜]\s*", body):
        if "：" in part:
            key, value = part.split("：", 1)
        elif ":" in part:
            key, value = part.split(":", 1)
        else:
            continue
        key = key.strip()
        # 兼容模板里带中文说明的字段名，如「本集剧情点（改变了什么）」
        key = re.sub(r"[（(].*?[）)]", "", key).strip()
        fields[key] = value.strip()
    return fields


def validate_episode(ep, min_words, max_words):
    errors = []
    warnings = []
    number = ep["number"]
    lines = ep["lines"]

    duration_lines = [line.strip() for _, line in lines if DURATION_RE.match(line.strip())]
    design_lines = [line.strip() for _, line in lines if DESIGN_RE.match(line.strip())]

    if not duration_lines:
        errors.append("E-DURATION: 缺少本集时长行")
    elif "情绪曲线" not in duration_lines[0]:
        warnings.append("W-EMOTION-CURVE: 本集时长行缺少情绪曲线")

    if not design_lines:
        errors.append("E-DESIGN: 缺少本集设计行")
    else:
        fields = parse_design_fields(design_lines[0])
        plot_point = fields.get("本集剧情点", "")
        burst = fields.get("本集爆点", "")
        anticipation = fields.get("期待钩", "")
        if "本集剧情点" not in fields:
            errors.append("E-PLOT: 本集设计缺少「本集剧情点」字段")
        elif plot_point.strip() in EMPTY_VALUES:
            errors.append("E-PLOT-EMPTY: 「本集剧情点」为空或写「无」")
        if "本集爆点" not in fields:
            errors.append("E-BURST: 本集设计缺少「本集爆点」字段")
        elif burst.strip() in EMPTY_VALUES:
            errors.append("E-BURST-EMPTY: 「本集爆点」为空或写「无」")
        if "期待钩" not in fields:
            errors.append("E-ANTICIPATION: 本集设计缺少「期待钩」字段")
        elif anticipation.strip() in EMPTY_VALUES:
            errors.append("E-ANTICIPATION-EMPTY: 「期待钩」为空或写「无」")
        if "冲突层级" not in design_lines[0]:
            warnings.append("W-CONFLICT-LEVEL: 缺少冲突层级标注（建议 L1–L5）")

    cliff_indices = [i for i, (_, line) in enumerate(lines) if CLIFF_RE.match(line.strip())]
    if not cliff_indices:
        errors.append("E-CLIFF: 缺少【卡点】行")
    else:
        if len(cliff_indices) > 1:
            errors.append("E-CLIFF-MULTI: 出现多个【卡点】行")
        last_content = max(
            (i for i, (_, line) in enumerate(lines) if line.strip()), default=-1
        )
        if cliff_indices[-1] != last_content:
            errors.append("E-CLIFF-POS: 【卡点】不是本集最后一行")

    scene_count = 0
    dialogue_count = 0
    body_chars = 0
    for line_no, raw in lines:
        line = raw.strip()
        if not line:
            continue
        scene_match = SCENE_RE.match(line)
        if scene_match:
            scene_count += 1
            if int(scene_match.group(1)) != number:
                errors.append(
                    f"E-SCENE-NUM: 第{number}集出现场次号 "
                    f"{scene_match.group(1)}-{scene_match.group(2)}"
                )
            continue
        if DURATION_RE.match(line) or DESIGN_RE.match(line) or CLIFF_RE.match(line):
            continue
        if line.startswith("人物"):
            continue
        if line.startswith("第") and "集" in line:
            continue
        if PLACEHOLDER_RE.search(line):
            errors.append(f"E-PLACEHOLDER: 第{line_no}行疑似占位符：{line}")
        dm = DIALOGUE_SPLIT_RE.match(line)
        if dm and dm.group(1).strip() not in LABELS and not dm.group(1).startswith("（"):
            dialogue_count += 1
        body_chars += len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", line))

    if scene_count == 0:
        errors.append("E-SCENE: 没有任何合规场次标题")
    if scene_count < 2:
        warnings.append(f"W-SCENE-FEW: 仅 {scene_count} 场戏，建议至少 2 场")
    if dialogue_count == 0:
        errors.append("E-DIALOGUE: 没有可识别的对白行")
    if dialogue_count < 2:
        warnings.append(f"W-DIALOGUE-FEW: 仅 {dialogue_count} 句对白")

    if body_chars < min_words:
        warnings.append(f"W-WORDS-LOW: 正文约 {body_chars} 字，低于建议 {min_words} 字")
    elif body_chars > max_words:
        warnings.append(f"W-WORDS-HIGH: 正文约 {body_chars} 字，高于建议 {max_words} 字")

    dialogue = extract_dialogue(lines)
    ai = ai_flavor_report(lines, dialogue)
    if ai["score"] < 60:
        errors.append(
            f"E-AI: 人味分 {ai['score']}，明显 AI 稿（{'；'.join(ai['issues'])}）"
        )
    elif ai["score"] < 70:
        warnings.append(
            f"W-AI: 人味分 {ai['score']}，须回 Pass B 重写（{'；'.join(ai['issues'])}）"
        )
    elif ai["issues"]:
        warnings.append("W-AI-TIP: " + "；".join(ai["issues"]))

    inten = intensity_report(
        number,
        duration_lines[0] if duration_lines else "",
        design_lines[0] if design_lines else "",
        lines,
        dialogue,
    )
    for item in inten["issues"]:
        (errors if item.startswith("E-") else warnings).append(item)

    return {
        "episode": number,
        "title": ep["title"],
        "scenes": scene_count,
        "dialogue_lines": dialogue_count,
        "body_chars": body_chars,
        "ai_flavor": ai,
        "intensity": inten,
        "errors": errors,
        "warnings": warnings,
    }


def validate(text, expected_episodes, min_words, max_words):
    episodes = split_episodes(text)
    errors = []
    warnings = []

    if not episodes:
        errors.append("E-NO-EPISODE: 未找到任何 '## 第NN集' 标题")
        return {"ok": False, "errors": errors, "warnings": warnings, "episodes": []}

    numbers = [ep["number"] for ep in episodes]
    if expected_episodes and len(episodes) != expected_episodes:
        errors.append(
            f"E-EPISODE-COUNT: 实际 {len(episodes)} 集，期望 {expected_episodes} 集"
        )
    if numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        errors.append(f"E-EPISODE-GAP: 集号不连续：{numbers}")

    reports = []
    for ep in episodes:
        report = validate_episode(ep, min_words, max_words)
        reports.append(report)
        errors.extend(f"第{report['episode']}集: {item}" for item in report["errors"])
        warnings.extend(f"第{report['episode']}集: {item}" for item in report["warnings"])

    paywall_count = len(PAYWALL_RE.findall(text))
    if paywall_count == 0:
        warnings.append("W-PAYWALL: 未发现付费点标记，请确认是否不需要付费卡点")

    scores = [r["ai_flavor"]["score"] for r in reports if r["ai_flavor"].get("metrics")]
    overall_ai = round(sum(scores) / len(scores), 1) if scores else 0
    if scores and overall_ai < 60:
        errors.append(f"E-AI-OVERALL: 全剧人味均分 {overall_ai}，需整体重做 Pass B")

    return {
        "ok": not errors,
        "episode_count": len(episodes),
        "paywall_markers": paywall_count,
        "total_errors": len(errors),
        "total_warnings": len(warnings),
        "ai_flavor": {
            "score": overall_ai,
            "episodes_below_70": [r["episode"] for r in reports if r["ai_flavor"].get("score", 100) < 70],
        },
        "intensity": {
            "episode_1": next((r["intensity"] for r in reports if r["episode"] == 1), None),
            "min_emotion_overall": min(
                (r["intensity"]["emotion_min"] for r in reports if r["intensity"]["emotion_min"] is not None),
                default=None,
            ),
            "max_emotion_overall": max(
                (r["intensity"]["emotion_max"] for r in reports if r["intensity"]["emotion_max"] is not None),
                default=None,
            ),
        },
        "errors": errors,
        "warnings": warnings,
        "episodes": reports,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("script", type=Path, help="Path to the screenplay markdown file")
    parser.add_argument("--episodes", type=int, default=None, help="Expected episode count")
    parser.add_argument("--min-words", type=int, default=500, help="Suggested minimum body chars per episode")
    parser.add_argument("--max-words", type=int, default=800, help="Suggested maximum body chars per episode")
    parser.add_argument("--json", type=Path, default=None, help="Optional JSON report output path")
    args = parser.parse_args()

    try:
        text = args.script.read_text(encoding="utf-8")
    except OSError as exc:
        print(json.dumps({"ok": False, "errors": [f"E-READ: {exc}"]}, ensure_ascii=False, indent=2))
        return 1

    result = validate(text, args.episodes, args.min_words, args.max_words)
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(output, encoding="utf-8")
    print(output)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
