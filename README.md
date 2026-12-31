> 本分支是去除部署地址的源码快照。可直接打开两张离线示例地图。在线讨论默认停用，如需自行部署，请在 calibration/mirror/client.py 的 ENDPOINTS 中设置获准使用的服务主机名元组。原版在线验收不覆盖此快照。

# Socratic Mirror · 本地运行包

先打开 `example-map.html` 看虚构示例，或打开 `knowledge-map.html` 看空白底图。示例不是个人结果。

## 用自己的主题开始

浏览器或终端入口需要 Python 3、`MIRROR_API_KEY` 和可访问项目内网 HTTP `default` 服务。服务及凭据并非所有下载者都能取得，通信不加密，请勿输入秘密。浏览器运行 `python browser_host.py`，终端运行 `python explore.py --profile personal`。同意传输说明后，从自己的实际疑问开始，给出理由后可以换题或停止。想保存时逐条核对原话、问题、依据来源和概念，再确认保存。先读 `references/explore.md`。

如果你有兼容本地 Skill 的宿主，可以加载 `SKILL.md`，由宿主提供模型能力。宿主对本机文件的访问能力和保存方式各不相同。没有模型能力时，包只支持离线阅读示例和空白地图，不能产生自己的探索结果。

## 地图和后续使用

保存的地图含本人选录原话和归纳，保存在本包目录的 `sessions/atlas/personal/`。不要公开该目录。查看、更正和撤回不调用模型：运行 `python browser_host.py --local --profile personal`；终端可用 `python explore.py --list --profile personal`、`python explore.py --correct 原话编号 --profile personal`、`python explore.py --withdraw 原话编号 --profile personal`。改正或撤回会使依赖旧依据的归纳、联系退出当前地图，但不会清理历史数据库、旧页面或另存副本。详情见 `references/atlas.md`。

运行包不包含私人记录、凭据和研究工件。合成回归不证明真人体验或地图预测效度。