# 接手这个版本

先读 [目标与判据](AGENTS.md) 和 [体验说明](references/explore.md)。开发已暂停。没有随包运行的服务。原型能讨论、制图和纠正，开放主持仍可能基于错误前提展开，真人是否从中获得发现和陌生任务预测收益均未验证。

1. 用 Python 3.11+ 在仓库根运行 `python -B -m engine.lab 量化 5`，应看到 5.84→6。运行 `python -B -m unittest discover -s engine` 检查离线回归。未分发的旧实验语料测试会跳过。重建运行包用 `python -B build_skill.py`。
2. 主持入口见 [browser_host.py](browser_host.py) 和 [explore.py](explore.py)，引导与草稿在 [engine/dialogue.py](engine/dialogue.py)，地图在 [engine/atlas.py](engine/atlas.py)。设置可信内网主机 MIRROR_HOSTS 和凭据 MIRROR_API_KEY，服务以 HTTP 在端口 8080 提供兼容的 /v1/chat/completions 和 default 模型。浏览器服务用 `python browser_host.py --no-open`，仅在受信设备打开私密链接。
3. 下一次验收先看一个人在对话前后能否说清具体改变了哪一步判断，再让本人核对地图是否曲解了理由。只有另获授权才按 [预登记协议](references/forecast.md) 做真实同题预测。不要把界面能用或合成题得分当作成效。历史设计文档保留原阶段的判断，以当前入口和验收为准。
