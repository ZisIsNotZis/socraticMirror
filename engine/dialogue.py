import json
import re
from pathlib import Path
from engine import atlas, mapping
from engine.draft_json import normalize

D=Path(__file__).resolve().parent

MOVES={'区分':'把容易混在一起的两件事分开看','条件':'指出判断依赖的条件',
       '解释':'说明背后的机制','反例':'提出另一种可能的解释','边界':'指出证据还支持不了哪一步',
       '检验':'提出核对判断的办法','观察':'记录实际看到的结果','提及':'提到这个概念','提示':'沿用前文提示'}

# Paper exercises depend only on the confirmed reasoning step.
EXERCISES = {
    '区分': ('这两点能分开变化吗？', '把原话里的两点写成两列，举一个第一点相同、第二点不同的例子。', '只看第一列，会漏掉哪个差别？'),
    '条件': ('拿掉哪个前提，判断就可能改变？', '写下原话中的一个条件，再写一个不满足它的情形。', '标出原推理中需要重新核对的一步。'),
    '解释': ('同一现象还有别的解释吗？', '写出另一种也能产生相同现象的过程。', '找一条两种过程会留下不同记录的环节。'),
    '反例': ('怎样分辨两种解释？', '列出原解释和这条替代解释各自预期的记录。', '圈出两列第一次出现差异的位置。'),
    '边界': ('还缺哪条证据？', '写两个符合现有材料、结论却不同的例子。', '指出哪条新增记录能排除其中一个。'),
    '检验': ('这项检查能排除哪些错误？', '按原话写一份能通过检查的例子，再试着让它带着一个错误仍能通过。', '如果能通过，写下遗漏的检查项。'),
    '观察': ('这次观察能推广到哪里？', '把实际记录和你推测的原因分两栏写下。', '换一个解释，看哪些记录依然成立。'),
}


def host():
    return dict(role='system',content=(D/'host.md').read_text(encoding='utf8').strip())

def decode_reply(text):
    raw=normalize(text).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # Only the last reply string may contain unescaped pairs of prose quotes.
        # Structural delimiters, ambiguous escapes and additional keys fail closed.
        match=re.fullmatch(r'(?P<prefix>.*?"reply"\s*:\s*")(?P<body>[^{}\[\]\\\r\n]*)"\s*}',raw,re.S)
        if not match:
            raise
        parts=match['body'].split('"')
        if len(parts)<3 or len(parts)%2==0 or not all(parts[1::2]):
            raise
        if any(segment.lstrip().startswith((':',',')) for segment in parts[1:]):
            raise
        packet=json.loads(match['prefix']+'"}')
        if set(packet)!={'request','basis','limit','reply'} or not all(isinstance(v,str) for v in packet.values()):
            raise
        packet['reply']=match['body']
        return packet


def _looks_like_unparsed_internal_packet(text):
    """Detect malformed line-oriented internal packets while allowing code fences."""
    labels=[]
    lines=text.splitlines()
    fence_count=sum(bool(re.match(r'^\s*```',line)) for line in lines)
    balanced_fences=fence_count%2==0
    in_fence=False
    for line in lines:
        if balanced_fences and re.match(r'^\s*```',line):
            in_fence=not in_fence
            continue
        if (balanced_fences and in_fence) or not line.strip():
            continue
        match=re.match(r'^\s*(request|basis|limit|reply)\s*:',line)
        if match:
            labels.append(match.group(1))
    return len(set(labels))>=3


def _score_evidence(packet, history):
    """Give a bounded worked example from the host's own score hypothesis."""
    if (len(history)<3 or packet.get('request')!='示范'
            or not isinstance(packet.get('limit'),str)
            or not re.search('波动|随机|采样|脚本|归因|因果',packet['limit']+packet['reply'])):
        return
    now=history[-1]['content']
    if (not re.search('示范|演示',now) or re.search('只算|只求|计算|摘录|换算|含义|规则',now)):
        return
    # Restrict to a single, recent, explicitly hypothetical score comparison.
    turns=history[-5:-1]
    if any(m.get('role')!=('user' if i%2==0 else 'assistant') for i,m in enumerate(turns)):
        return
    context=' '.join(m['content'] for m in turns)
    participant=' '.join(m['content'] for m in turns if m['role']=='user')
    reason=history[-3]['content'].strip().rstrip('。')
    if (not 4<=len(reason)<=95 or re.search('[？?]',reason)
            or not re.search('固定|同一|相同|一样|变化|条件|不同|都变|脚本|评分|总数|两次|控制',participant)
            or not re.search('分数|评测|答对|正确率|错误率|准确率|分差|评分|得分',context)):
        return
    def figures(text):
        return re.findall(r'\d+(?:\.\d+)?',text)
    # Actual records supplied by the participant outrank the host's later hypothesis.
    supplied=(len(figures(reason))==2 and re.search('一次|一遍|未重复|没.{0,3}重复',participant)
              and re.search('分|题|得',reason) and not re.search('假设|如果|比如',reason))
    if supplied:
        example=reason
        lead='按你的记录，“'+example+'”。'
        link='固定条件能减少混淆。'
    else:
        examples=[]
        for m in turns:
            if m['role']!='assistant':
                continue
            for match in re.finditer(r'假设([^。！？\n]+)',m['content']):
                example=match[1].strip('，： ')
                if m['content'][match.end():match.end()+1]=='？':
                    example=example.rpartition('，')[0]
                if ((len(figures(example))>=2 or (figures(example) and re.search('高|低|差',example)))
                        and not re.search(r"\d+\s*(?:字|秒|毫秒|tokens?|个字符)",example,re.I)
                        and not re.search(r'[?？]|是否|会不会|能否',example)):
                    examples.append(example)
        if len(examples)!=1 or len(examples[0])>125:
            return
        example=examples[0]
        lead='按我举的例子，'+example+'。'
        link='你提到“'+reason+'”。能确认哪些条件没变，就能排除哪些条件变化带来的影响。'
    if not set(re.findall(r'\d+',now))<=set(re.findall(r'\d+',' '.join(m['content'] for m in turns))):
        return
    # Only use counts with one unambiguous, ordered denominator and two numerators.
    calculation=''
    counts=re.findall(r'对\s*(\d+)\s*题',example)
    totals=set(re.findall(r'(?:同一[组套批]|固定了?)\s*(\d+)\s*(?:道|条|个)?(?:冻结)?(?:问题|题)', participant if supplied else context))
    if (len(totals)==1 and len(counts)==2 and max(map(len,[*totals,*counts]))<=8
            and not re.search('另|其他|换|不同|错误|换算',example)):
        n,a,b=map(int,[*totals,*counts])
        if 0<n and max(a,b)<=n:
            calculation=f'按这个顺序，正确率约为 {100*a/n:.4g}% 和 {100*b/n:.4g}%，相差约 {100*abs(a-b)/n:.4g} 个百分点。'
    return ('刚才那题撤掉，不用答。'+lead+calculation+link+
            '但一次分差还定不了原因。设置不变，随机生成也可能有波动，波动多大得另测。'
            '可以先用同一套规则重评原答案，再让两边在同一批题上各跑几轮。')


def _comparison_example(packet, history):
    """Teach a negative control when the draft invents scores without any caveat."""
    if (len(history)<3 or packet.get('request')!='示范' or packet.get('limit')!=''
            or [m.get('role') for m in history[-3:]]!=['user','assistant','user']):
        return
    basis=packet.get('basis')
    reason,question,now=(m['content'] for m in history[-3:])
    if (not isinstance(basis,str) or not 4<=len(basis)<=120 or basis not in reason
            or not re.search('固定|控制变量|保持|只改|只动|只换',basis)
            or not re.search('假设|假如|如果',question) or not re.search('[?？]',question)
            or not re.search('示范|演示|例子',now)
            or re.search('指定|原文|照抄|计算|只用|不要示范|别举例|[0-9]',now)):
        return
    answer=packet['reply']
    if not re.search('正确率|准确率|错误率|成功率|答对|得分|分数',answer):
        return
    def numbers(text):
        return set(re.findall(r'\d+(?:\.\d+)?',text))
    if len(numbers(answer)-numbers(' '.join(m['content'] for m in history)))<2:
        return
    return ('刚才的问题撤掉，不用答。拿你这句“'+basis+'”做个反向检查。'
            '假设设置没变，同样的 10 道题随机生成两轮，一轮答对 8 道，另一轮答对 9 道。'
            '连设置不变都可能差一道，所以固定条件能排除那些条件的变化，却不能把一次分差全算给新设置。'
            '回到刚才的比较，评分规则也得一致。可以保留两边的原答案，用同一套规则重评，再看各自重复生成时的波动。')


def publish(raw,history=()):
    text=raw.strip()
    if not text:raise ValueError('空回复')
    if text.startswith(('{','[','```json','```\n{')):
        obj=decode_reply(text)
        if not isinstance(obj,dict) or not isinstance(obj.get('reply'),str) or not obj['reply'].strip():
            raise ValueError('回复不完整')
        # A narrowly explicit request to stop this question without further content
        # takes precedence over the model's drafted elaboration. Inspect only the
        # participant's latest turn, never quoted or earlier conversation text.
        if obj.get('request')=='收束' and history and history[-1].get('role')=='user':
            intent=history[-1].get('content','').strip()
            # Only accept a whole stop instruction or a final stop clause
            # after an assertion. A request to explain then stop still needs an answer.
            command=r'(?:现在|今天|我只想)?(?:先|就)?(?:停(?:一下)?(?:这道题|这题|在这[里儿]?)|撤(?:下这题|题)|到这[儿里](?:就行|为止)?)'
            quiet=r'(?:不用解释|不需要你?解释|不要解释|(?:别|不要)再(?:展开|补充|出题)(?:或补充|了)?)'
            match=re.search(r'(?:^|[，。！,])'+command+r'(?:[，,]'+quiet+r')?(?:[，,]也不用换个问题)?[。！!]*$',intent)
            if match and (not match.start() or not re.search(r'请|[?？]|帮我|告诉我|想知道|示范|举例|解释|说完|转述|[“”「」"]',intent[:match.start()])):
                return '好，这题先停在这里。'
        if (history and obj.get('request')=='示范'
                and not re.search('(?:不|别|无需|不用|不要)(?:再)?(?:示范|演示)|换个|换题|改用|原话|逐字|照抄|更正',history[-1]['content'])):
            example=_score_evidence(obj,history) or _comparison_example(obj,history)
            if example:
                return example
        quote=obj.get('basis')
        instruction=obj.get('quote_request')
        if (obj.get('request')=='摘录' and isinstance(instruction,str) and instruction.strip()
                and history and history[-1]['role']=='user' and instruction in history[-1]['content']
                and isinstance(quote,str) and quote.strip() and any(
                m['role']=='user' and quote in m['content'] for m in history[:-1])):
            return '用你的原话说，“'+quote+'”'
        return obj['reply'].strip()
    if _looks_like_unparsed_internal_packet(text):
        raise ValueError('回复格式不完整')
    if any(k in text for k in ('"basis":','"request":','"limit":','"reply":')):
        raise ValueError('回复格式不完整')
    return text


def request(history):
    lines=[dict(turn=i+1,context=history[i-1]['content'] if i and history[i-1]['role']=='assistant' else '',
                user=m['content']) for i,m in enumerate(history) if m['role']=='user']
    concepts={k:v['name'] for k,v in atlas.graph().items()}
    return [dict(role='system',content=(D/'guide.md').read_text(encoding='utf8').strip()),
            dict(role='user',content=json.dumps(dict(lines=lines,concepts=concepts),ensure_ascii=False))]

def compile_draft(history,text,prefix,scene,*,practice=False):
    data=mapping.decode(normalize(text))
    concepts=atlas.graph()
    stages={}
    branches={}
    for item in data['entries']:
        atlas.require(isinstance(item,dict),'无效条目')
        node=item.get('node')
        if isinstance(node,str) and node not in concepts:
            matches=[k for k,v in concepts.items() if v['name']==node]
            if len(matches)==1:
                item['node']=matches[0]
        i=item.get('turn')
        atlas.require(type(i) is int and 1<=i<=len(history) and history[i-1]['role']=='user','只能引用本人')
        atlas.require(isinstance(item.get('stage'),str) and item['stage'] in atlas.STAGES,'检验状态有误')
        stages[i]=item['stage']
        original=history[i-1]['content']
        move=item.get('move')
        atlas.require(isinstance(move,str) and move in MOVES,'无法识别这一步理由')
        # Only the user's own words can describe what happened. Never use the host's paraphrase.
        span=item.get('evidence')
        if not isinstance(span,str) or not span.strip() or span not in original:
            span=original
        item['quote']=original
        if item.get('kind')=='hint':move='提示'
        elif item.get('kind')=='mention':move='观察' if item['stage']=='observed' else '提及'
        elif move in ('提及','提示'):item['kind']='hint' if move=='提示' else 'mention'
        reasons=[dict(move=move,span=span)]
        extra=item.get('more')
        if isinstance(extra,list) and item.get('kind') not in ('hint','mention'):
            for part in extra[:2]:
                if not isinstance(part,dict):
                    continue
                label,quote=part.get('move'),part.get('evidence')
                if (isinstance(label,str) and label in EXERCISES and isinstance(quote,str)
                        and quote.strip() and quote in original
                        and not any(label==r['move'] and quote==r['span'] for r in reasons)):
                    reasons.append(dict(move=label,span=quote))
        branches[i]=reasons
        item['why']='\n'.join(MOVES[r['move']]+' · “'+r['span']+'”' for r in reasons)
    atlas.require(data.get('insight') is None,'建议应附在发言下')
    for item in sorted(data['entries'],key=lambda row: row['turn'],reverse=True):
        if not practice or not atlas.independent(item):
            continue
        question,action,test=EXERCISES[item['move']]
        data['insight']=dict(turns=[item['turn']],focus=item['node'],model=item['why'],
                             boundary=question,reason='核对这条判断的适用范围',
                             next='纸上练习 · 按上面的原话，把材料明说的、自己推断的、还缺的证据分三栏写下。'+action,test=test)
        break
    events=mapping.compile_draft(history,json.dumps(data),prefix,scene)
    for e in events:
        if e['type']=='turn':
            turn=int(e['id'].split('-')[-1])
            e['claims'][0].update(stage=stages[turn],branches=branches[turn])
    atlas.build(atlas.graph(),events)
    return events


def review_draft(history,text,prefix,scene,practice):
    """The user's local selection takes precedence over model preferences."""
    return compile_draft(history,text,prefix,scene,practice=practice is True)


def conversation(history):
    assert history[-1]['role']=='user'
    previous=[dict(本人=history[j]['content'],主持回应=history[j+1]['content'])
              for j in range(0,len(history)-1,2)]
    record={'以往对话':previous,'本人现在说':history[-1]['content']}
    return [host(),dict(role='user',content=json.dumps(record,ensure_ascii=False))]
