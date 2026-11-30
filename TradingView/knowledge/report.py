"""Render study notes and coverage from reviewed IDs; no network calls."""
from collections import Counter
import json
from pathlib import Path

base = Path(__file__).resolve().parent
catalog = json.loads((base / 'catalog.json').read_text(encoding='utf-8'))
study = json.loads((base / 'study-notes.json').read_text(encoding='utf-8'))
by_id = {a['id']: a for a in catalog['articles']}
unknown = set(study['notes']) - set(by_id)
if unknown:
    raise ValueError(f'Notes refer to missing catalog entries: {unknown}')
totals = Counter(a['category'] for a in catalog['articles'])
reviewed = Counter(by_id[sid]['category'] for sid in study['notes'])
count = len(study['notes'])
status = {
    'updated_on': study['reviewed_on'],
    'scope': catalog['scope'],
    'catalog_categories': len(totals),
    'catalog_folders': len(catalog['folders']),
    'catalog_articles': len(by_id),
    'article_texts_reviewed_with_notes': count,
    'article_texts_pending': len(by_id) - count,
    'reviewed_percent': round(count / len(by_id) * 100, 2),
    'all_articles_studied': False,
    'images_videos_and_practical_ui_verification_complete': False,
    'categories': [{'name': cat, 'indexed': n, 'reviewed': reviewed[cat], 'pending': n-reviewed[cat]}
                   for cat, n in totals.items()],
    'additional_targeted_crosschecks': [
        'https://www.tradingview.com/pine-script-docs/concepts/repainting/',
        'https://www.tradingview.com/pine-script-docs/writing/limitations/',
        'https://www.tradingview.com/support/solutions/43000758123-tradingview-yield-curves-navigate-bond-rates-and-charts/'
    ]
}
(base / 'progress.json').write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding='utf-8')
lines = ['# TradingView 学习记录', '', f"更新：{study['reviewed_on']}", '',
         f'目录收录 {len(by_id):,} 篇；已阅读完整提取正文并写笔记 {count} 篇；待阅读 {len(by_id)-count:,} 篇。', '',
         '“已阅读”仅表示本轮助手读过文章的完整提取文字并写出要点，不表示掌握其全部细节，也不包括配图、视频、所有外链或界面实操。全量学习尚未完成。', '',
         '| 官方大类 | 索引篇数 | 已读并写笔记 | 待读 |', '|---|---:|---:|---:|']
for item in status['categories']:
    lines.append(f"| {item['name']} | {item['indexed']} | {item['reviewed']} | {item['pending']} |")
lines += ['', '## 逐篇学习笔记', '', '以下为助手整理的简要转述，原文属于外部参考资料。以文章 ID 关联目录，细节及变化回到官方链接核实。', '']
for cat in totals:
    entries = [(sid, note) for sid, note in study['notes'].items() if by_id[sid]['category'] == cat]
    if not entries:
        continue
    lines += [f'### {cat}', '']
    for sid, note in entries:
        a = by_id[sid]
        lines += [f"**[{a['title']}]({a['url']})** · `{sid}`", '', note, '']
(base / 'STUDY.md').write_text('\n'.join(lines), encoding='utf-8')
pending = [dict(a, priority=(0 if a['category'] in ['图表', '指标', '绘图', '警报', 'pine(语言编程）', '策略', '筛选器', '数据，交易所和数据相关问题', '交易'] else 1))
           for a in catalog['articles'] if a['id'] not in study['notes']]
pending.sort(key=lambda a: a['priority'])
(base / 'pending.json').write_text(json.dumps(pending, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({k: v for k, v in status.items() if k not in ['categories', 'additional_targeted_crosschecks']}, ensure_ascii=False))
