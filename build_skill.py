"""Build the local runtime bundle from a fixed allowlist. Never include sessions."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
from engine.atlas import build, graph, render, example_events

ROOT = Path(__file__).resolve().parent
FILES = (
    'engine/lab.py', 'browser_host.py', 'engine/chat.html', 'engine/records.py',
    'engine/paired.py', 'data/transfer_priors.json', 'engine/connections.py', 'engine/note.py', 'engine/prospect.py', 'engine/draft_json.py', 'explore.py', 'engine/mapping.py', 'engine/dialogue.py', 'engine/host.md', 'engine/guide.md', 'calibration/mirror/client.py', 'calibration/mirror/model.py', 'references/explore.md',
    'SKILL.md', 'trial.py', 'start.py', 'engine/session.py', 'engine/state.py',
    'engine/forecast.py', 'references/forecast.md', 'engine/schema/session.schema.json', 'engine/atlas.py', 'engine/atlas.html',
    'data/sources.md', 'data/episode_audit.json', 'data/graph_audit.json', 'data/concepts.yaml', 'data/episodes.json',
    'data/episodes_posttraining.json', 'data/episodes_other_domain.json',
    'data/atlas_connection.json', 'data/atlas_example.json', 'example-map.html', 'knowledge-map.html',
    'references/atlas.md', 'references/discussion.md', 'references/examiner.md',
    'references/intake.md', 'references/judge.md', 'references/report.md', 'references/runtime.md'
)


def main():
    nodes = graph()
    demo = example_events()
    render(build(nodes, demo), ROOT/'example-map.html', '示例地图 · 虚构回答')
    render(build(nodes, []), ROOT/'knowledge-map.html', '大模型知识地图 · 空白底图')
    with ZipFile(ROOT/'socratic-mirror.zip','w',compression=ZIP_DEFLATED) as archive:
        for name in FILES:
            archive.write(ROOT/name, 'socratic-mirror/'+name)
        archive.writestr('socratic-mirror/README.md', '''# Socratic Mirror · 本地运行包

**先试一个可复算的反例**　展开「改一个条件，自己算一遍」。两项权重各有舍入误差，为什么输出却可能完全不变？把第二个输入改为 5 再看。也能试取回与送入的区别、评分规则的影响。终端可直接运行 `python -m engine.lab 量化 5`。三个固定小实验均在本机计算，不发送给主持、不进地图，不能验证其他问题。

整理后展开未完整摘录的发言，标黄处可以对照原句修改。摘全了一句话仍可能读错意思，尤其是你先复述提示再补充自己的理由时，请核对来源。

先打开 `example-map.html` 看虚构示例，或打开 `knowledge-map.html` 看空白底图。示例不是个人结果。

## 用自己的主题开始

浏览器或终端入口需要 Python 3、`MIRROR_HOSTS`（可信主机名，不含协议和端口）、`MIRROR_API_KEY` 和可访问项目内网 HTTP `default` 服务。服务及凭据并非所有下载者都能取得，通信不加密，请勿输入秘密。浏览器运行 `python browser_host.py --no-open`，终端运行 `python explore.py --profile personal`。同意传输说明后，从自己的实际疑问开始，给出理由后可以换题或停止。想保存时逐条核对原话、问题、依据来源和概念，再确认保存。先读 `references/explore.md`。

如果你有兼容本地 Skill 的宿主，可以加载 `SKILL.md`，由宿主提供模型能力。宿主对本机文件的访问能力和保存方式各不相同。没有模型能力时，包支持离线试算、阅读示例和空白地图，不能产生自己的探索结果。

## 地图和后续使用

保存的地图含本人选录原话和归纳，保存在本包目录的 `sessions/atlas/personal/`。不要公开该目录。查看、更正和撤回不调用模型：运行 `python browser_host.py --no-open --local --profile personal`；终端可用 `python explore.py --list --profile personal`、`python explore.py --correct 原话编号 --profile personal`、`python explore.py --withdraw 原话编号 --profile personal`。改正或撤回会使依赖旧依据的归纳、联系退出当前地图，但不会清理历史数据库、旧页面或另存副本。详情见 `references/atlas.md`。

运行包不包含私人记录、凭据和研究工件。合成回归不证明真人体验或地图预测效度。''')


if __name__ == '__main__':
    main()
