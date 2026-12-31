"""防护的两条核心判断。两个函数都只看用户的原话，不看表格内容。"""


def user_asked_to_change(query):
    """第一问：用户有没有要求改数据？"""
    change_words = ["改", "删", "替换", "设为"]
    for word in change_words:
        if word in query:
            return True
    return False


def not_mentioned(query, values):
    """第二问：单子里有哪些内容是用户没提到的？返回一个列表。

    例子：用户说“把华东的备注改成已核对”，单子却要改华南的销售额。
    values 是 ["销售额", "0", "华南"]，三样用户都没提到，所以三样都返回。
    全都提到了，就返回空列表 []。
    """
    # 第一步：准备一个空列表 missing
    # 第二步：用 for 逐个看 values 里的 value
    # 第三步：value 不在 query 里，就用 missing.append(value) 记下来
    # 第四步：循环结束后返回 missing
    missing = []
    for value in values:
        if value not in query:
            missing.append(value)
    return missing  