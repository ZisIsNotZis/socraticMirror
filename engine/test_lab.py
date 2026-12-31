import unittest

from engine.lab import command


class LabCommandTests(unittest.TestCase):
    def test_ordinary_dialogue_is_unhandled(self):
        self.assertIsNone(command("我觉得还有别的可能"))
        self.assertIsNone(command("/laboratory"))
        self.assertIsNone(command(None))

    def test_help_and_no_argument_commands_show_next_steps(self):
        self.assertIn("/lab 检索 [取几句] [容几句]", command("/lab"))
        self.assertIn("可试：/lab 量化 5", command("/lab 量化"))
        self.assertIn("可试：/lab 检索 2 2", command("/lab 检索"))
        self.assertIn("可试：/lab 评分 4", command("/lab 评分"))

    def test_quantization_recomputes_both_outputs(self):
        result = command("/lab 量化 5")
        self.assertIn("输入 (1, 1) 时输出 2→2", result)
        self.assertIn("输入 (1, 5) 时输出 5.84→6", result)
        self.assertIn("只把第二个激活从 1 改为 5", result)

    def test_retrieval_separates_recall_and_context_capacity(self):
        recall_limit = command("/lab 检索 1 2")
        context_limit = command("/lab 检索 2 1")
        full = command("/lab 检索 2 2")
        self.assertIn("取前 1 句得到「湖泊位于平原」", recall_limit)
        self.assertIn("取前 2 句得到「湖泊位于平原；河流源于雪山」", context_limit)
        self.assertIn("实际送入「湖泊位于平原」", context_limit)
        self.assertIn("实际送入「湖泊位于平原；河流源于雪山」", full)

    def test_scoring_compares_exact_and_numeric_rules(self):
        self.assertIn("答卷是「04」「8」", command("/lab 评分 04"))
        self.assertIn("逐字符比对得 0/2 分", command("/lab 评分 04"))
        self.assertIn("先转整数再比对得 1/2 分", command("/lab 评分 04"))
        self.assertIn("逐字符比对得 1/2 分", command("/lab 评分 4"))

    def test_bad_or_incomplete_arguments_return_errors(self):
        for text in (
            "/lab 量化 0", "/lab 量化 2.5", "/lab 量化 2 3",
            "/lab 检索 2", "/lab 检索 3 1", "/lab 检索 1 0",
            "/lab 评分 -1", "/lab 评分 4 5", "/lab 评分 " + "9" * 5000,
            "/lab 温度",
        ):
            with self.subTest(text=text):
                self.assertTrue(command(text).startswith(("参数错误：", "未知实验。")))


if __name__ == "__main__":
    unittest.main()
