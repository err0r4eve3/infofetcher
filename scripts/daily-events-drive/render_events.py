"""把 export_events.sql 的 JSONL 渲染成 Markdown。用法：render_events.py in.jsonl out.md；输出“总数 多来源 单来源”。"""
import json, re, sys, html, datetime as dt
CN = dt.timezone(dt.timedelta(hours=8))
def clean(t, title=''):
    t = html.unescape(re.sub(r'<[^>]+>', ' ', t or ''))
    t = re.sub(r'https?://\S+', ' ', t)
    t = re.sub(r'Download If you have Telegram.*?Send Message', ' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    if title and t.startswith(title): t = t[len(title):].strip(' -:：')
    return t
def cut(t, n): return t if len(t) <= n else t[:n].rstrip() + '…'
def ts(s): return dt.datetime.fromisoformat(s).astimezone(CN)
evs = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
for e in evs:
    arts = e['articles']
    e['n'] = len({a['family'] for a in arts}); e['last'] = max(ts(a['ts']) for a in arts)
evs.sort(key=lambda e: (-e['n'], -len(e['articles']), -e['last'].timestamp()))
now = dt.datetime.now(CN)
multi = [e for e in evs if e['n'] >= 2]; single = [e for e in evs if e['n'] < 2]
out = [f"# Infofetcher 事件全集 · {now:%Y-%m-%d}\n\n",
       f"时间窗：截至 {now:%Y-%m-%d %H:%M}（北京时间）前 24 小时。共 {len(evs)} 个事件，{sum(len(e['articles']) for e in evs)} 篇报道；"
       f"{len(multi)} 个事件有 2 个以上独立来源，{len(single)} 个只有 1 个来源。\n"
       "排序：独立来源数从多到少，同数按报道篇数和最新时间。每个事件列出摘要和最多 6 条报道链接。\n"]
def block(i, e):
    arts = e['articles']; a0 = arts[0]; asm = e.get('assessment') or {}
    title = asm.get('headline') or e['title']
    first = min(ts(a['ts']) for a in arts)
    txt = asm.get('summary') or a0.get('summary') or clean(a0.get('body'), a0['title'])
    s = [f"\n## {i}. {title}\n\n",
         f"- 来源：{e['n']} 个独立来源，{len(arts)} 篇报道；{first:%m-%d %H:%M} – {e['last']:%m-%d %H:%M}\n"]
    if txt: s.append(f"- 摘要：{cut(txt, 500)}\n")
    for a in arts[:6]:
        s.append(f"  - [{a['source']}] [{cut(clean(a['title']), 140)}]({a['url']})\n")
    if len(arts) > 6: s.append(f"  - 另有 {len(arts)-6} 篇\n")
    return ''.join(s)
out.append("\n# 一、多来源事件\n")
for i, e in enumerate(multi, 1): out.append(block(i, e))
out.append("\n# 二、单来源事件\n")
for i, e in enumerate(single, len(multi) + 1):
    a = e['articles'][0]; txt = a.get('summary') or clean(a.get('body'), a['title'])
    out.append(f"\n{i}. **{cut(clean(e['title']),160)}** · {a['source']} · {e['last']:%m-%d %H:%M} · [链接]({a['url']})" + (f"\n   {cut(txt, 220)}" if txt else '') + "\n")
open(sys.argv[2], 'w').write(''.join(out))
print(len(evs), len(multi), len(single))
