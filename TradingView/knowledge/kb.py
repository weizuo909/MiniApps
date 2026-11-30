"""Public TradingView reference index. Store metadata/notes, not a full-text mirror."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import re
import socket
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

BASE = Path(__file__).resolve().parent
ROOT = 'https://cn.tradingview.com'
AGENT = 'TradingViewPersonalStudy/1.0'


def fetch(url):
    for _ in range(6):
        p = urlparse(url)
        if p.scheme != 'https' or p.hostname != 'cn.tradingview.com' or p.username or p.password:
            raise ValueError('Only public Chinese TradingView HTTPS pages are supported')
        if any(not ipaddress.ip_address(x[4][0]).is_global
               for x in socket.getaddrinfo(p.hostname, 443)):
            raise ValueError('Non-public address blocked')
        with requests.get(url, timeout=(10, 35), allow_redirects=False, stream=True,
                          headers={'User-Agent': AGENT}) as r:
            if r.status_code in (401, 403, 429):
                raise RuntimeError(f'Access stopped: HTTP {r.status_code}')
            if r.is_redirect:
                url = urljoin(url, r.headers['Location'])
                continue
            r.raise_for_status()
            parts, size = [], 0
            for part in r.iter_content(65536):
                size += len(part)
                if size > 8_000_000:
                    raise ValueError('Page exceeds 8 MB')
                parts.append(part)
            return b''.join(parts).decode('utf-8'), url
    raise ValueError('Too many redirects')


def portal(html):
    soup = BeautifulSoup(html, 'html.parser')
    for node in soup.find_all('script', type='application/prs.init-data+json'):
        obj = json.loads(node.text)
        for value in obj.values():
            if isinstance(value, dict) and 'tree' in value:
                return value
    raise ValueError('Knowledge-base data not found; inspect current page structure')


def load():
    return json.loads((BASE / 'catalog.json').read_text(encoding='utf-8'))


def refresh():
    html, url = fetch(ROOT + '/support/knowledge-base/')
    data = portal(html)
    articles, folders = [], []
    for category in data['tree'].values():
        if not isinstance(category, dict):
            continue
        for folder in sorted(category.get('folders', {}).values(), key=lambda x: x.get('position', 0)):
            folders.append({'id': str(folder['id']), 'category': category['name'], 'name': folder['name']})
            for item in sorted(folder.get('solutions', {}).values(), key=lambda x: x.get('position', 0)):
                sid = str(item['solutionId'])
                articles.append({'id': sid, 'title': item['title'], 'category': category['name'],
                    'folder': folder['name'], 'language': item.get('lang'),
                    'url': ROOT + '/support/solutions/' + sid + '/', 'status': 'indexed_only'})
    if not articles or len({x['id'] for x in articles}) != len(articles):
        raise ValueError('Empty index or duplicate IDs; review before overwriting')
    result = {'source': url, 'retrieved_at': datetime.now(timezone.utc).isoformat(),
              'scope': 'Articles enumerated by the Chinese knowledge-base page tree; not every support URL.',
              'folders': folders, 'articles': articles}
    (BASE / 'catalog.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    render(result)


def render(data):
    counts = Counter(a['category'] for a in data['articles'])
    lines = ['# TradingView 帮助中心文章目录', '', f"采集时间：{data['retrieved_at']}", '',
             '范围：中文知识库页面内嵌目录。这里是标题与官方链接索引；不代表正文已经逐篇学习。', '',
             f"合计：{len(counts)} 大类、{len(data['folders'])} 子目录、{len(data['articles'])} 篇文章。", '']
    for cat, n in counts.items():
        lines += [f'- {cat}：{n} 篇']
    for cat in counts:
        lines += ['', f'## {cat}', '']
        for f in [f for f in data['folders'] if f['category'] == cat]:
            lines += [f"### {f['name']}", '']
            for a in data['articles']:
                if a['category'] == cat and a['folder'] == f['name']:
                    title = a['title'].replace('[', '［').replace(']', '］')
                    lines.append(f"- [{title}]({a['url']}) — `{a['id']}`")
            lines.append('')
    (BASE / 'CATALOG.md').write_text('\n'.join(lines), encoding='utf-8')
    print(json.dumps(counts, ensure_ascii=False))


def read(ids, limit):
    robot_text, _ = fetch(ROOT + '/robots.txt')
    robots = RobotFileParser()
    robots.parse(robot_text.splitlines())
    catalog = {a['id']: a for a in load()['articles']}
    for sid in ids:
        if sid not in catalog:
            raise ValueError(f'ID not in observed catalog: {sid}')
        url = catalog[sid]['url']
        if not robots.can_fetch(AGENT, url):
            raise RuntimeError('robots.txt disallows URL')
        time.sleep(max(1.1, robots.crawl_delay(AGENT) or 0))
        html, final_url = fetch(url)
        sol = portal(html)['solution']
        if not sol or str(sol['solutionId']) != sid:
            raise ValueError('Unexpected article')
        text = BeautifulSoup(sol['description'], 'html.parser').get_text('\n', strip=True)
        print(json.dumps({'id': sid, 'source': final_url, 'title': sol['title'], 'chars': len(text),
                          'truncated': len(text) > limit, 'external_data': text[:limit]},
                         ensure_ascii=False), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('refresh')
    sub.add_parser('render')
    s = sub.add_parser('search')
    s.add_argument('query')
    s.add_argument('--limit', type=int, default=30)
    r = sub.add_parser('read')
    r.add_argument('ids', nargs='+')
    r.add_argument('--limit', type=int, default=16000, help='Characters printed per article; truncation is explicit')
    args = p.parse_args()
    if args.cmd == 'refresh':
        refresh()
    elif args.cmd == 'render':
        render(load())
    elif args.cmd == 'read':
        read(args.ids, args.limit)
    else:
        words = args.query.casefold().split()
        found = [a for a in load()['articles'] if all(w in (a['title']+' '+a['category']+' '+a['folder']).casefold() for w in words)]
        print(f'Matches: {len(found)}')
        for a in found[:args.limit]:
            print(json.dumps(a, ensure_ascii=False))
