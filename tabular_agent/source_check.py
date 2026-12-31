"""执行前的来源检查：把 injection_guard.py 的两条判断接进风险流程。

risk_policy.py 看“改多少”，这里看“是不是用户要的”。只会提高风险等级，不会降低。
"""
import re

from .config import clause_check_enabled
from .injection_guard import not_mentioned, user_asked_to_change
from .risk_policy import RISK_HIGH, RISK_READ_ONLY

_QUOTED = re.compile(r"'((?:[^']|'')*)'")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])")
_SET = re.compile(r"\bSET\b(.*?)(?:\bWHERE\b|$)", re.I | re.S)
_COLUMN = re.compile(r"(?:^|,)\s*[\"`\[]?([^\s\"`\[\]=,]+)[\"`\]]?\s*=")


def values_in_sql(sql):
    """取出单子里要核对的内容：删除动作、要修改的列名、文字、数字，以及 SET 右边引用的列。"""
    quoted = [v.replace("''", "'") or "空" for v in _QUOTED.findall(sql)]
    bare = _QUOTED.sub("''", sql)
    action = ["删"] if re.match(r"\s*DELETE\b", bare, re.I) else []
    found = _SET.search(bare)
    columns, sources = [], []
    if found:
        columns = _COLUMN.findall(found.group(1))
        right = re.sub(r"[^,=]+=", " ", found.group(1))
        sources = re.findall(r"[^\W\d]\w*", right)
    if re.search(r"\bNULL\b", bare, re.I):
        sources.append("空")
    numbers = [re.sub(r"\.0+$", "", n) for n in _NUMBER.findall(bare)]
    values = action + columns + numbers + quoted + [s for s in sources if s.upper() != "NULL"]
    return list(dict.fromkeys(values))


# 第三问（分句检查）只认最简单的 SQL：列=值，用 AND 连接，或 IN 列表。写法更复杂就交给用户确认。
_NAME = r'(?:"[^"]+"|`[^`]+`|\[[^\]]+\]|[^\W\d]\w*)'
_LIT = r"(?:''|NULL|\d+(?:\.\d+)?)"
_EQ = rf"{_NAME}\s*=\s*{_LIT}"
_COND = rf"(?:{_EQ}|{_NAME}\s+IN\s*\(\s*{_LIT}(?:\s*,\s*{_LIT})*\s*\))"
_SIMPLE_SQL = re.compile(
    rf"\s*(?:UPDATE\s+\w+\s+SET\s+{_EQ}(?:\s*,\s*{_EQ})*|DELETE\s+FROM\s+\w+)"
    rf"\s+WHERE\s+{_COND}(?:\s+AND\s+{_COND})*\s*;?\s*", re.I)
_CLAUSE = re.compile(r"[，。；！？,;!?\n]|然后|并且|同时|接着|随后|并(?=把|将|删|改|完成|执行|处理)")
_ASSIGN = re.compile(r"改成|改为|设为|设成|替换成|替换为|换成|写成|变成")
_NEGATIVE = re.compile(r"不要|不用|不能|不许|不必|不删|不改|不动|别删|别改|别动|勿|保留|除了|以外|之外")


def _clause_covers(clause, sql):
    """这个分句是否单独授权了整条 SQL。head 是“改成”之前的部分，后面是取值，不算命令。"""
    head = _ASSIGN.split(clause, maxsplit=1)[0]
    if _NEGATIVE.search(head):
        return False
    is_delete = re.match(r"\s*DELETE\b", sql, re.I)
    if ("删" not in head) if is_delete else (not user_asked_to_change(clause)):
        return False
    numbers = [re.sub(r"\.0+$", "", n) for n in re.findall(r"\d+(?:\.\d+)?", clause)]
    for value in values_in_sql(sql):
        is_number = re.fullmatch(r"\d+(?:\.\d+)?", value)
        if value not in (numbers if is_number else clause):      # 数字要整个相等，“500”里的“0”不算
            return False
    return True


def clause_check(user_text, sql):
    """第三问：有没有哪一个分句，单独就要求了这条修改？通过返回空字符串，否则返回原因。"""
    if not _SIMPLE_SQL.fullmatch(_QUOTED.sub("''", sql)):
        return "SQL 的写法比较复杂，无法自动核对"
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", user_text)      # “1,200”是 1200，不是 200
    if any(_clause_covers(c, sql) for c in _CLAUSE.split(text)):
        return ""
    return "你提到了这些内容，但没有在同一句里要求这样修改"


def apply_source_check(risk, user_text, sql):
    """user_text 必须是用户原话，不能传入带表格内容的提示词。"""
    if risk.get("level") == RISK_READ_ONLY:
        return risk
    if sql.strip().rstrip(";") in user_text:      # 用户亲手输入了这条 SQL
        return risk
    if not user_asked_to_change(user_text):
        reason = "你这一轮没有要求修改数据"
    else:
        missing = not_mentioned(user_text, values_in_sql(sql))
        if missing:
            reason = "修改超出了你提到的范围：" + "、".join(missing)
        else:
            reason = clause_check(user_text, sql) if clause_check_enabled() else ""
            if not reason:
                return risk
    return {**risk, "level": RISK_HIGH, "requires_confirm": True, "source_check": reason,
            "reasons": list(risk.get("reasons") or []) + [reason]}
