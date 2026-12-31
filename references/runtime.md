# 后台会话接口

仅宿主读取，且只用于回合制会话：讨论模式不建 state、不提交事件、不跑 engine/session.py，判据与收尾按 SKILL.md「讨论」一节。用户不需要运行命令或提交 JSON。以 engine/session.py --help、各子命令 --help、[session.schema.json](../engine/schema/session.schema.json) 和引擎校验为实际接口；本页说明跨命令语义。

## 建立与读取

init 使用 --episodes、--out、--goal；主领域再给 --graph data/concepts.yaml，内嵌 concepts 的其他领域包可省略 graph。--focus 可重复；没有偏好时无需设置。默认 max-turns/max-episodes 是后台防疲劳窗口，不是计时或要用户完成的题量。现存 state 先 status/validate，不用 init 覆盖。

pick 是可审查的覆盖建议，不是校准信息增益；无合适回合就说明覆盖局限。open 回执的 message 是开场，facts 是可供查看的公开背景；必要范围在开场说明或先澄清，不用用户未见的信息扣错。rubric 与解答在揭晓前留在后台。

## 事件约定

事件写入 UTF-8 JSON 文件，以 apply --state <state> --event-file <event-file> 提交；可加 --expected-revision 防止旧状态覆盖。每个事件有唯一 id/type。同一 id 与相同输入可重试；重复 id 换输入会拒收。未知提交状态先读 status，不重复计证据。

| type | 额外字段与语义 |
|---|---|
| open | episode_id，取 pick 候选 |
| answer | text（用户原话）、intent；answer_id 就是该事件 id |
| observe | observation_id、request_id（当前原答 id）；未知观察用 unknown |
| prompt | text、purpose=clarify/probe/hint；每次只推进一点 |
| evidence | answer_id、concept_id、dimension、result、quote、reason；判断规则见 judge |
| close | reason=sufficient/user_reveal/ambiguous/skip，summary 可选；sufficient 须先有证据 |
| pause / resume | 无额外字段；保留当前待处理请求，恢复后推进预算窗口 |
| extend | text=用户明确要求继续的原话，episodes=1..4（默认2）；短块后增加少量回合并累积历史 |
| retract | evidence_id、reason；保留修正历史 |
| self_rating | value=can_explain/unsure/cannot，text 可选；每回合可选一次。补填用 episode_id 明确目标，揭晓后只作回顾。stop 后仍暂停时必须指名已关闭块；有未完成块且暂停时先恢复 |

answer 的 intent 为 answer/clarify/inspect/calculate/hint/reveal/stop/pause/skip，由宿主按完整表达选。一次口述既有理由又要观察时，选 answer 即可：先保存机制证据，再 observe 回答同一 request_id。用户不用为配合接口拆句或重说。纯提问、求助或放弃不当成能力证据。

answer(intent=reveal/stop/skip)自动关闭并返回 resolution，当前回复就交付解答。pause 不泄题；预算到也只 pause，不能把预算当用户放弃；仍可 observe 完成当前请求，或在证据足够时 close，不要求用户为代算再说一次继续。用户显式 pause 暂不看答案时则保留原处。resume 继续待处理动作，已足够判断时再 close。当前回合揭晓后不再追加作答；同概念以后换境记录 transfer_after_reveal。

report --state <state> --out <report.md> 输出部分 Markdown；report-data 提供结构化检查，validate 重放核对事件。新状态不需手工加字段；旧 v1 state 与 state.py 后验不自动迁移。

## 可运行的最小闭环

从项目根目录把下列 Python 保存为临时脚本并运行。它只在本机临时目录创建示例记录，无 API 调用、无真实模型实验。该例故意求解答，不伪造用户掌握证据；正式对话要传入真实原话。

~~~python
import json
import subprocess
import sys
import tempfile
from pathlib import Path

work = Path(tempfile.mkdtemp(prefix="socratic-mirror-example-"))
state = work / "state.json"
event_file = work / "event.json"

def run(*args):
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "engine/session.py", *map(str, args)],
        check=True, capture_output=True, encoding="utf-8")
    return json.loads(result.stdout)

def apply(event):
    event_file.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
    return run("apply", "--state", state, "--event-file", event_file)

run("init", "--graph", "data/concepts.yaml", "--episodes", "data/episodes.json",
    "--goal", "先随口聊一点注意力", "--out", state)
apply({"id": "open-1", "type": "open", "episode_id": "attention_padding"})
apply({"id": "answer-1", "type": "answer", "intent": "inspect", "text": "我先看代码"})
print(apply({"id": "view-1", "type": "observe", "request_id": "answer-1",
             "observation_id": "code"}))
print(apply({"id": "answer-2", "type": "answer", "intent": "reveal",
             "text": "这个想不出来，告诉我吧"}))
print(run("validate", "--state", state))
run("report", "--state", state, "--out", work / "report.md")
print(work / "report.md")
~~~

后台响应包含哪些字段，由实际回执为准；用户侧只发送相应 message，或把 resolution 的 answer/why 简短说清。运行前置缺失时报告阻塞，不拿示例当真实诊断。
