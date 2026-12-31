# Socratic Mirror

通过中文对话探索自己对大模型的理解。先看一个具体判断在哪些条件下成立，再把自己的理由画成可核对和更正的地图。

[查看示例地图源码](example-map.html) · [下载本地运行包](socratic-mirror.zip) · [使用指南](references/explore.md) · [Skill](SKILL.md) · [接管与验证](HANDOFF.md)

## 先试一个反例

两项权重的舍入误差大小相同、方向相反。输出会始终不变吗？下载解压后，在包含 engine 的目录运行以下命令。无需模型或密钥。

```sh
python -m engine.lab 量化 5
python -m engine.lab 检索 2 1
python -m engine.lab 评分 04
```

输入从 (1,1) 改为 (1,5)，同一组误差从刚好抵消变成输出相差 0.16。也可直接打开 example-map.html 查看虚构回答和推理依据。

## 讨论并核对地图

使用 Python 3.11+。模型对话另需自行提供可信内网服务，设置环境变量 MIRROR_HOSTS（主机名，不含协议或端口）和 MIRROR_API_KEY。运行 `python browser_host.py --no-open` 后在本机访问终端给出的私密链接，或用 `python explore.py --profile personal`。对话和制图请求经明文 HTTP 发送至该主机的 8080 端口。避免输入秘密，不要分享链接、会话目录或导出地图。

整理后可以查看未摘录的发言，逐项核对、修改或撤回。主持可能推断错误，真实学习效果及地图预测新任务表现的能力仍未证实。旧设计与校准文档保留作历史参考。当前目标见 [AGENTS.md](AGENTS.md)。
