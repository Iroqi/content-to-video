#!/usr/bin/env python3
"""中文数字读数识别：把「三百毫升 / 一点五升 / 六成 / 二十多亿 / 37.5%」折成同一套读数。

第一性原理：口播稿是念给人听的中文，数字常写成中文数字（「三百毫升」「六成」
「二十多亿」）；而质检层——Auto-Viz 大数字卡、爆款体检的证据计数、
`--reference` 事实回查——此前只认阿拉伯数字。于是同一句话：
  - Auto-Viz 找不到量纲读数，该上墙的数字不上墙，落回通用观点卡；
  - 爆款体检把「四百毫克 / 三成人」当成没有具体锚点，给出假建议；
  - 资料写「四百毫克」、稿里写「400 毫克」时，事实回查误判为无出处。
三处各自维护一套正则只会继续漂移，这里收成一份读数扫描器，三处共用。

收敛规则（只收无歧义写法，宁可不认也不替作者猜）：
  1. 中文数字只有紧跟可识别量纲（含 % /％/ 成 / 倍）时才算一个读数：
     「一起」「千万别」「一点」这类词不会命中。
  2. 「多 / 余」标 approximate：事实回查跳过近似读数，Auto-Viz 也不把
     「二十多亿」按精确的「20 亿」上墙。
  3. 不解析「三五天」「一百五」这类口语省略（歧义写法不猜）。
  4. 百分号 / 成 / 百分之 统一折成分数（0.6）：六成 = 60% = 0.6，与资料里
     任何一种写法都能对上；显示值另存 digits / suffix（「60」+「%」）。

只用标准库，Python 3.9 兼容。
"""
import re

_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
          "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_SMALL = {"十": 10, "百": 100, "千": 1000}
_BIG = {"万": 10 ** 4, "亿": 10 ** 8, "万亿": 10 ** 12}

# 可作量纲后缀的单位（长词优先，匹配用最长优先顺序）。
# 只收真实度量/时间/货币/计数单位；「个 / 条 / 步 / 层」这类泛量词只用于证据计数，
# 不进事实回查与 Auto-Viz（「三个要点」不是需要出处的数字）。
_MEASURE_UNITS = (
    "%", "％", "成",
    "平方公里", "平方米", "立方米", "摄氏度",
    "毫升", "毫克", "微克", "千克", "公斤", "公里", "千米",
    "厘米", "毫米", "微米", "小时", "分钟", "个月",
    "万元", "亿元", "万亿", "亿", "万",
    "元", "块", "升", "克", "斤", "吨", "米", "度", "秒", "天", "周", "月", "年",
    "人", "名", "位", "岁", "次", "倍",
    "杯", "碗", "份", "件", "本", "张", "台", "辆", "条", "个", "步", "层",
    "篇", "页", "种", "句", "字",
)

# 只有这些单位值得进事实回查（与旧 _FACT_NUM_RE 的量纲集一致并补上度量/百分）。
FACT_UNITS = frozenset((
    "%", "％", "倍", "成", "元", "块", "万", "亿", "万亿", "人", "次", "天", "年",
    "个月", "小时", "分钟", "秒", "毫升", "升", "毫克", "微克", "克", "千克",
    "公斤", "斤", "吨", "公里", "千米", "厘米", "毫米", "米", "平方米",
    "立方米", "摄氏度", "度", "岁", "周",
))

# Auto-Viz 大数字卡认的量纲（沿用旧阿拉伯正则的集合 + 成 + 度量单位）。
STAT_UNITS = frozenset((
    "%", "％", "倍", "成", "元", "块", "万", "亿", "万亿", "毫升", "升", "毫克",
    "微克", "克", "千克", "公斤", "斤", "吨", "公里", "千米", "厘米", "毫米",
    "米", "平方米", "立方米", "摄氏度", "度", "秒", "分钟", "小时", "个月",
    "月", "年", "天", "周", "次", "人", "岁",
))

# 百分类量纲：折成分数并统一显示为「数字 + %」。
_PERCENT_UNITS = ("%", "％")

_ZH = "零〇一二两三四五六七八九十百千万亿点半"
_ZH_NUM = f"[{_ZH}]+"

_UNIT_ALT = "|".join(re.escape(u) for u in sorted(_MEASURE_UNITS, key=len, reverse=True))
# 中文数字扫描里，倍率字（万/亿/万亿）由数词本体吸收，不作终止量纲——
# 否则「千万别」会被拆成「千」+ 量纲「万」。
_ZH_UNITS = tuple(u for u in _MEASURE_UNITS if u not in ("万", "亿", "万亿"))
_ZH_UNIT_ALT = "|".join(re.escape(u) for u in sorted(_ZH_UNITS, key=len, reverse=True))

# 「百分之三十五」：先于普通中文数字匹配。
_ZH_PERCENT_RE = re.compile(
    r"百分之\s*(?P<num>" + _ZH_NUM + r")(?P<approx>[多余])?")
# 中文数字 +（近似）+ 可选倍率字 + 量纲。量纲必须存在。
_ZH_QTY_RE = re.compile(
    r"(?<!" + _ZH + r")(?P<num>" + _ZH_NUM + r")"
    r"(?P<approx>[多余])?"
    r"(?P<mag>万亿|亿|万)?"
    r"(?P<unit>" + _ZH_UNIT_ALT + r")")
# 阿拉伯数字：千分位 + 小数，可选倍率字与量纲（数字与量纲间允许空白）。
_AR_QTY_RE = re.compile(
    r"(?<![\d.Ａ-Ｚａ-ｚ])(?P<num>\d+(?:,\d{3})*(?:\.\d+)?)"
    r"[ \t]*(?P<mag>万亿|亿|万)?"
    r"(?P<unit>" + _UNIT_ALT + r")?")


def _parse_zh_int(text):
    """标准中文整数（三百五十 / 一百零五 / 一万二 不支持省略）→ int；不合法返回 None。"""
    if not text:
        return None
    total = 0
    section = 0
    number = 0
    seen = False
    for ch in text:
        if ch in _DIGIT:
            if number:
                return None  # 连续数字（「三五」）不猜
            number = _DIGIT[ch]
            seen = True
        elif ch in _SMALL:
            unit = _SMALL[ch]
            if number == 0:
                number = 1  # 「十五」「百万」「千米」的前导量级字
            section += number * unit
            number = 0
            seen = True
        elif ch in _BIG:
            unit = _BIG[ch]
            if section == 0 and number == 0:
                if total == 0:
                    return None
                total *= unit  # 「万亿」连用：三万亿 = 3 * 1e12
                seen = True
                continue
            section += number
            number = 0
            total += section * unit
            section = 0
            seen = True
        elif ch == "点":
            break
        else:
            return None
    if not seen:
        return None
    section += number
    return total + section


def _parse_zh_number(text):
    """中文数字（含「点」小数与单独的「半」）→ float；不合法返回 None。"""
    if text == "半":
        return 0.5
    if "点" in text:
        left, _sep, right = text.partition("点")
        if not right or any(c not in _DIGIT for c in right):
            return None
        base = _parse_zh_int(left) if left else None
        if base is None:
            return None
        frac = int("".join(str(_DIGIT[c]) for c in right)) / (10 ** len(right))
        return base + frac
    val = _parse_zh_int(text)
    return float(val) if val is not None else None


def _fmt(num):
    """数值 → 紧凑十进制字符串（去尾零）：300.0 → '300'，1.50 → '1.5'。"""
    if abs(num - round(num)) < 1e-9:
        return str(int(round(num)))
    s = f"{num:.6f}".rstrip("0").rstrip(".")
    return s or "0"


def _unit_split(suffix):
    """后缀（如 '万元' / '亿杯' / '毫升' / '%'）→ (量纲名词, 倍率字)。"""
    if suffix in ("%", "％"):
        return "%", ""
    mag = ""
    rest = suffix
    for m in ("万亿", "亿", "万"):
        if rest.startswith(m):
            mag, rest = m, rest[len(m):]
            break
    return rest, mag


def find_quantities(text):
    """扫描文本里的全部读数，返回 dict 列表（按出现顺序，互不重叠）。

    dict 字段：
      raw      原文片段（含量纲）
      start/end 在原文中的下标
      num      未乘倍率/未折百分的尾数（float）
      value    规范化标量：百分折成分数（六成 / 60% = 0.6），倍率已乘（300万 = 3e6）
      digits   用于显示的阿拉伯数字串（百分已换算成 60 这类数）
      suffix   显示用后缀（「毫升」「万元」「%」「亿杯」）
      unit     量纲名词（百分统一为 '%'；无数纲为 ''）
      mag      倍率字（'万' / '亿' / '万亿' / ''）
      percent  bool，是否百分类
      approx   bool，是否「多 / 余」近似读数
      strong   bool，是否强量纲（% / ％ / 成 / 倍）
      kind     'zh' | 'ar'
    """
    text = text or ""
    out = []
    taken = []

    def _free(a, b):
        return all(b <= x or a >= y for x, y in taken)

    # 1) 「百分之X」先扫（它的后缀由前缀承担，不吃后面的字）。
    for m in _ZH_PERCENT_RE.finditer(text):
        num = _parse_zh_number(m.group("num"))
        if num is None or not _free(m.start(), m.end()):
            continue
        taken.append((m.start(), m.end()))
        out.append({
            "raw": m.group(0), "start": m.start(), "end": m.end(),
            "num": round(num, 6), "value": round(num / 100.0, 6),
            "digits": _fmt(num), "suffix": "%", "unit": "%",
            "mag": "", "percent": True, "strong": True,
            "approx": bool(m.group("approx")), "kind": "zh",
        })

    # 2) 中文数字 + 量纲。
    for m in _ZH_QTY_RE.finditer(text):
        if not _free(m.start(), m.end()):
            continue
        num = _parse_zh_number(m.group("num"))
        if num is None or num == 0:
            continue
        approx = bool(m.group("approx"))
        mag = m.group("mag") or ""
        unit = m.group("unit")
        # 已经以倍率字收尾的中文数字（二十亿）：把尾部的倍率挪进 mag/后缀显示，
        # 否则「二十亿」会以 2000000000 上墙。
        if not mag:
            mag_try = _absorb_trailing_mag(m.group("num"))
            if mag_try:
                mant, scale_word = mag_try
                base = _parse_zh_number(mant)
                if base is not None and abs(base * _BIG[scale_word] - num) < 1e-6:
                    num, mag = base, scale_word
        # 倍率字折进 mag 后，百分单位不受影响（成不会出现在尾随倍率里）
        scale = _BIG.get(mag, 1.0)
        unit_norm = unit
        percent = unit in ("成",) or unit in _PERCENT_UNITS
        if percent:
            value = num / 10.0 if unit == "成" else num / 100.0
            digits = _fmt(round(num * 10, 6)) if unit == "成" else _fmt(num)
            suffix = "%"
            unit_norm = "%"
            mag_display = ""
        else:
            value = num * scale
            digits = _fmt(num)
            suffix = (mag or "") + unit
            mag_display = mag
        out.append({
            "raw": m.group(0), "start": m.start(), "end": m.end(),
            "num": round(num, 6), "value": round(value, 6),
            "digits": digits, "suffix": suffix, "unit": unit_norm,
            "mag": mag_display, "percent": percent,
            "strong": percent or unit == "倍",
            "approx": approx, "kind": "zh",
        })
        taken.append((m.start(), m.end()))

    # 3) 阿拉伯数字（含可选的倍率字与量纲）。
    for m in _AR_QTY_RE.finditer(text):
        if not _free(m.start(), m.end()):
            continue
        # 前面紧挨中文数字时（如「三3」）跳过
        try:
            num = float(m.group("num").replace(",", ""))
        except ValueError:
            continue
        mag = m.group("mag") or ""
        unit = m.group("unit") or ""
        scale = _BIG.get(mag, 1.0)
        # 无单位的裸数字把倍率当量纲（与旧行为一致：3万 → 量纲「万」）
        if not unit and mag:
            unit_raw = mag
            suffix = mag
            unit_norm = mag
            mag_display = ""
        else:
            unit_raw = unit
            suffix = (mag or "") + unit
            unit_norm = unit
            mag_display = mag
        percent = unit_raw in _PERCENT_UNITS or unit_raw == "成"
        if percent:
            value = num / 10.0 if unit_raw == "成" else num / 100.0
            digits = _fmt(num * 10) if unit_raw == "成" else m.group("num")
            suffix = "%"
            unit_norm = "%"
        else:
            value = num * scale
            digits = m.group("num")
        out.append({
            "raw": m.group(0), "start": m.start(), "end": m.end(),
            "num": round(num, 6), "value": round(value, 6),
            "digits": digits, "suffix": suffix, "unit": unit_norm,
            "mag": mag_display, "percent": percent,
            "strong": percent or unit == "倍",
            "approx": False, "kind": "ar",
        })
        taken.append((m.start(), m.end()))

    out.sort(key=lambda q: q["start"])
    return out


def _absorb_trailing_mag(num_text):
    """把中文数字尾部的倍率字剥出来：'二十亿' → ('二十', '亿')。"""
    for m in ("万亿", "亿", "万"):
        if num_text.endswith(m) and len(num_text) > len(m):
            return num_text[:-len(m)], m
    return None


def count_evidence_numbers(text):
    """爆款体检「具体锚点」计数：阿拉伯数字与带量纲中文读数都算。"""
    return len(find_quantities(text))
