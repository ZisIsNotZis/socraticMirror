"""Local, reproducible experiments for the terminal and service chat."""


_RANKED = ("湖泊位于平原", "河流源于雪山")


def _format_cents(value: int) -> str:
    whole, fraction = divmod(value, 100)
    if fraction == 0:
        return str(whole)
    return f"{whole}.{fraction:02d}".rstrip("0")


def _quantization(second_activation: int = 3) -> str:
    # Weights are stored as hundredths. Rounding to a tenth maps 104 and 96
    # hundredths to 100 hundredths each.
    weights = (104, 96)
    quantized = (100, 100)

    def output(pair: tuple[int, int], inputs: tuple[int, int]) -> str:
        return _format_cents(sum(w * x for w, x in zip(pair, inputs)))

    first = (1, 1)
    second = (1, second_activation)
    return (
        "线性层是逐项相乘再相加；权重 (1.04,0.96) 按 0.1 就近舍入成 (1,1)。"
        f"输入 {first} 时输出 {output(weights, first)}→{output(quantized, first)}；"
        f"输入 {second} 时输出 {output(weights, second)}→{output(quantized, second)}。"
        f"只把第二个激活从 1 改为 {second_activation}。限制：仅此线性层，无偏置或其他运算。"
    )


def _retrieval(take: int = 2, capacity: int = 1) -> str:
    retrieved = _RANKED[:take]
    passed = retrieved[:capacity]
    return (
        "问题是河流源头在哪里，固定库顺序为「湖泊位于平原」「河流源于雪山」。"
        f"取前 {take} 句得到「{'；'.join(retrieved)}」，上下文容 {capacity} 句，"
        f"实际送入「{'；'.join(passed) if passed else '空'}」。"
        "只改取句数或容量。限制：库仅两句，按顺序截取，不模拟相关性排序。"
    )


def _scoring(first_answer: str = "04") -> str:
    gold = ("4", "7")
    answers = (first_answer, "8")
    exact = sum(answer == expected for answer, expected in zip(answers, gold))
    numeric = sum(int(answer) == int(expected) for answer, expected in zip(answers, gold))
    return (
        f"答卷是「{answers[0]}」「{answers[1]}」，标准答案是「4」「7」，每题一分。"
        f"逐字符比对得 {exact}/2 分，先转整数再比对得 {numeric}/2 分。"
        "只改第一题答卷字符串。限制：第二题固定为 8，且仅比较这两题。"
    )


def _help() -> str:
    return (
        "本地小实验，不读取或保存外部内容。用法：/lab 量化 [第二个激活整数]；"
        "/lab 检索 [取几句] [容几句]；/lab 评分 [第一题答案数字字符串]。\n"
        "例：权重舍入后，输入 (1,1) 与 (1,3) 的线性层输出各是多少？试 /lab 量化 5。\n"
        "检索库只有两句，取回与上下文容量可分开限制。试 /lab 检索 2 2。\n"
        "同一答卷用逐字符或整数规则会怎样？试 /lab 评分 4。"
    )


def _integer(text: str, label: str, low: int, high: int) -> int:
    if len(text) > 9 or not text.isascii() or not text.isdecimal():
        raise ValueError(f"{label}须为 {low} 到 {high} 的整数")
    value = int(text)
    if not low <= value <= high:
        raise ValueError(f"{label}须为 {low} 到 {high} 的整数")
    return value


def command(line: str) -> str | None:
    """Handle a /lab command, returning None for ordinary conversation."""
    if not isinstance(line, str):
        return None
    parts = line.strip().split()
    if not parts or parts[0] != "/lab":
        return None
    if parts == ["/lab"]:
        return _help()

    if len(parts) < 2:
        return _help()
    topic = parts[1]
    args = parts[2:]
    try:
        if topic == "量化":
            if len(args) > 1:
                raise ValueError("用法：/lab 量化 [第二个激活整数]")
            if not args:
                return _quantization() + " 可试：/lab 量化 5。"
            return _quantization(_integer(args[0], "激活值", 1, 1000))
        if topic == "检索":
            if len(args) > 2:
                raise ValueError("用法：/lab 检索 [取几句] [容几句]")
            if not args:
                return _retrieval() + " 可试：/lab 检索 2 2。"
            if len(args) != 2:
                raise ValueError("请同时填写取句数和容量，例如 /lab 检索 2 1")
            take = _integer(args[0], "取句数", 1, len(_RANKED))
            capacity = _integer(args[1], "上下文容量", 1, len(_RANKED))
            return _retrieval(take, capacity)
        if topic == "评分":
            if len(args) > 1:
                raise ValueError("用法：/lab 评分 [第一题答案数字字符串]")
            if not args:
                return _scoring() + " 可试：/lab 评分 4。"
            if len(args[0]) > 18 or not args[0].isascii() or not args[0].isdecimal():
                raise ValueError("答案须为不超过 18 位的非负整数数字字符串，例如 04")
            return _scoring(args[0])
        return "未知实验。" + _help()
    except ValueError as error:
        return f"参数错误：{error}"


if __name__ == "__main__":
    import sys
    print(command("/lab " + " ".join(sys.argv[1:])))
