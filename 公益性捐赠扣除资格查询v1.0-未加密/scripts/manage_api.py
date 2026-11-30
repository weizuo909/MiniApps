# -*- coding: utf-8 -*-
"""
数据管理 API - 轻量级 REST 接口
提供公益捐赠资格数据的增删改查功能
端口: 5679 (避免和查询系统 5678 冲突)

启动: python scripts/manage_api.py
访问: http://127.0.0.1:5679
"""

import os, sys, json, re, sqlite3, threading, time
from datetime import datetime
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory

# ====== 配置 ======
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, 'data', 'donation.db')
STATIC_DIR = os.path.join(BASE_DIR, 'static')
TEMPLATE_DIR = os.path.join(BASE_DIR, 'templates')
PORT = 5679


def _parse_year_range(raw):
    """解析年度范围: '2024-2026' -> [2024,2025,2026]"""
    if isinstance(raw, int): return [raw]
    raw = str(raw).strip()
    if not raw: return [datetime.now().year]
    m = re.match(r'^(\d{4})\s*[-—–~～]+\s*(\d{4})$', raw)
    if m:
        return list(range(int(m.group(1)), int(m.group(2))+1))
    m2 = re.search(r'(\d{4})年度\s*[-—–~～]+\s*(\d{4})年度', raw)
    if m2:
        return list(range(int(m2.group(1)), int(m2.group(2))+1))
    if ',' in raw or '\uff0c' in raw:
        years = []
        for p in re.split(r'[,，]', raw):
            p = p.strip()
            if re.match(r'^\d{4}$', p): years.append(int(p))
        return years or [datetime.now().year]
    m3 = re.search(r'(\d{4})', raw)
    return [int(m3.group(1))] if m3 else [datetime.now().year]

app = Flask(__name__, template_folder=TEMPLATE_DIR, static_folder=None)


def get_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    schema = Path(__file__).with_name("schema.sql")
    conn.executescript(schema.read_text(encoding="utf-8"))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    # 自动创建来源网站表（如不存在）
    conn.execute("""
        CREATE TABLE IF NOT EXISTS source_websites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            domain TEXT UNIQUE NOT NULL,
            name TEXT DEFAULT '',
            homepage TEXT DEFAULT '',
            note TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    return conn


def _export_static():
    """变更后重新导出静态数据文件"""
    try:
        export_script = os.path.join(BASE_DIR, 'export_static.py')
        to_js_script = os.path.join(BASE_DIR, 'to_js.py')
        if os.path.exists(export_script):
            import subprocess
            subprocess.run([sys.executable, export_script], capture_output=True, timeout=30)
            if os.path.exists(to_js_script):
                subprocess.run([sys.executable, to_js_script], capture_output=True, timeout=30)
    except Exception as e:
        print(f'[WARN] 静态导出失败: {e}')


def _log(action, detail):
    """记录操作日志"""
    try:
        db = get_db()
        db.execute("INSERT INTO update_log (action, detail) VALUES (?, ?)", (action, str(detail)[:500]))
        db.commit(); db.close()
    except:
        pass


# ============================================================
#  API - 源链接管理 (Source Links CRUD)
# ============================================================

@app.route('/api/sources', methods=['GET'])
def api_sources_list():
    """获取所有源链接"""
    db = get_db()
    rows = [dict(r) for r in db.execute(
        "SELECT * FROM source_links ORDER BY region, id"
    ).fetchall()]
    db.close()
    return jsonify({'ok': True, 'data': rows})


@app.route('/api/sources', methods=['POST'])
def api_source_add():
    """添加新源链接"""
    data = request.get_json(force=True)
    region = (data.get('region') or '').strip()
    title = (data.get('title') or '').strip()
    url = (data.get('url') or '').strip()

    if not region:
        return jsonify({'ok': False, 'error': '地区不能为空'})
    if not title:
        return jsonify({'ok': False, 'error': '标题不能为空'})

    # URL 可选，没有就留空
    if not url:
        url = ''

    db = get_db()
    try:
        cur = db.execute(
            "INSERT INTO source_links (region, title, url) VALUES (?, ?, ?)",
            (region, title, url)
        )
        db.commit()
        sid = cur.lastrowid
        _log('ADD_SOURCE', f'region={region}, title={title[:50]}')
        db.close()
        _export_static()
        return jsonify({'ok': True, 'id': sid})
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/sources/<int:sid>', methods=['PUT'])
def api_source_update(sid):
    """更新源链接"""
    data = request.get_json(force=True)
    region = (data.get('region') or '').strip()
    title = (data.get('title') or '').strip()
    url = (data.get('url') or '').strip()

    if not region:
        return jsonify({'ok': False, 'error': '地区不能为空'})
    if not title:
        return jsonify({'ok': False, 'error': '标题不能为空'})

    db = get_db()
    try:
        db.execute(
            "UPDATE source_links SET region=?, title=?, url=? WHERE id=?",
            (region, title, url, sid)
        )
        db.commit()
        _log('UPDATE_SOURCE', f'id={sid}, title={title[:50]}')
        db.close()
        _export_static()
        return jsonify({'ok': True})
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/sources/<int:sid>', methods=['DELETE'])
def api_source_delete(sid):
    """删除源链接"""
    db = get_db()
    try:
        # 先获取信息用于日志
        row = db.execute("SELECT title FROM source_links WHERE id=?", (sid,)).fetchone()
        db.execute("DELETE FROM source_links WHERE id=?", (sid,))
        db.commit()
        _log('DELETE_SOURCE', f'id={sid}, title={row["title"] if row else "?"}')
        db.close()
        _export_static()
        return jsonify({'ok': True})
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})


# ============================================================
#  API - 来源网站管理 (Websites CRUD)
# ============================================================

from urllib.parse import urlparse
import re as _re

def _extract_domain(url):
    """从URL提取域名（不含协议和路径）"""
    if not url: return None
    try:
        parsed = urlparse(url.strip())
        host = parsed.hostname or ''
        # 去掉端口号
        host = host.split(':')[0]
        if host and _re.match(r'^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', host):
            return host.lower()
    except:
        pass
    return None

@app.route('/api/websites', methods=['GET'])
def api_websites_list():
    """获取来源网站列表（含统计）"""
    db = get_db()
    try:
        # 获取所有已标注的网站
        websites = db.execute("SELECT * FROM source_websites ORDER BY domain").fetchall()
        result = []
        for w in websites:
            wd = dict(w)
            # 统计该域名下的源文件数和地区数
            src_count = db.execute(
                "SELECT COUNT(*) FROM source_links WHERE url LIKE ?",
                ('%' + w['domain'] + '%',)
            ).fetchone()[0]
            regions = db.execute("""
                SELECT COUNT(DISTINCT region) FROM source_links WHERE url LIKE ?
            """, ('%' + w['domain'] + '%',)).fetchone()[0]
            wd['source_count'] = src_count
            wd['region_count'] = regions
            result.append(wd)
        db.close()
        return jsonify({'ok': True, 'data': result})
    except Exception as e:
        db.close(); return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/websites', methods=['POST'])
def api_website_add():
    """添加来源网站"""
    data = request.get_json(force=True) or {}
    domain = (data.get('domain') or '').strip().lower()
    name = (data.get('name') or '').strip()
    homepage = (data.get('homepage') or '').strip()
    note = (data.get('note') or '').strip()
    if not domain:
        return jsonify({'ok': False, 'error': '域名不能为空'})
    db = get_db()
    try:
        existing = db.execute("SELECT id FROM source_websites WHERE domain=?", (domain,)).fetchone()
        if existing:
            db.close()
            return jsonify({'ok': False, 'error': f'域名 {domain} 已存在'})
        cur = db.execute(
            "INSERT INTO source_websites (domain, name, homepage, note) VALUES (?, ?, ?, ?)",
            (domain, name, homepage, note)
        )
        db.commit()
        wid = cur.lastrowid
        _log('ADD_WEBSITE', f'id={wid}, domain={domain}, name={name}')
        db.close()
        return jsonify({'ok': True, 'id': wid})
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/websites/<int:wid>', methods=['PUT'])
def api_website_update(wid):
    """编辑来源网站"""
    data = request.get_json(force=True) or {}
    domain = (data.get('domain') or '').strip().lower()
    name = (data.get('name') or '').strip()
    homepage = (data.get('homepage') or '').strip()
    note = (data.get('note') or '').strip()
    if not domain:
        return jsonify({'ok': False, 'error': '域名不能为空'})
    db = get_db()
    try:
        # 检查域名是否被其他记录占用
        dup = db.execute("SELECT id FROM source_websites WHERE domain=? AND id!=?", (domain, wid)).fetchone()
        if dup:
            db.close()
            return jsonify({'ok': False, 'error': f'域名 {domain} 已被其他条目使用'})
        db.execute(
            "UPDATE source_websites SET domain=?, name=?, homepage=?, note=? WHERE id=?",
            (domain, name, homepage, note, wid)
        )
        db.commit()
        _log('UPDATE_WEBSITE', f'id={wid}, domain={domain}')
        db.close()
        return jsonify({'ok': True})
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/websites/<int:wid>', methods=['DELETE'])
def api_website_delete(wid):
    """删除来源网站"""
    db = get_db()
    try:
        row = db.execute("SELECT domain FROM source_websites WHERE id=?", (wid,)).fetchone()
        if not row:
            db.close()
            return jsonify({'ok': False, 'error': '记录不存在'})
        db.execute("DELETE FROM source_websites WHERE id=?", (wid,))
        db.commit()
        _log('DELETE_WEBSITE', f'id={wid}, domain={row["domain"]}')
        db.close()
        return jsonify({'ok': True})
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/api/websites/extract', methods=['POST'])
def api_websites_extract():
    """从源文件的 URL 中自动提取并归集域名"""
    db = get_db()
    try:
        sources = db.execute("SELECT DISTINCT url FROM source_links WHERE url IS NOT NULL AND url != ''").fetchall()
        domains_seen = set()
        new_count = 0
        for s in sources:
            domain = _extract_domain(s['url'])
            if not domain or domain in domains_seen:
                continue
            domains_seen.add(domain)
            # 检查是否已存在
            existing = db.execute("SELECT id FROM source_websites WHERE domain=?", (domain,)).fetchone()
            if not existing:
                db.execute(
                    "INSERT INTO source_websites (domain, name, homepage, note) VALUES (?, '', '', '')",
                    (domain,)
                )
                new_count += 1
        db.commit()
        total = len(domains_seen)
        _log('EXTRACT_WEBSITES', f'found={total}, new={new_count}')
        db.close()
        return jsonify({'ok': True, 'total': total, 'extracted': new_count})
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})


# ============================================================
#  API - 资格记录管理 (Records CRUD)
# ============================================================

@app.route('/api/records', methods=['GET'])
def api_records_list():
    """获取资格记录（支持分页和筛选）"""
    page = max(1, int(request.args.get('page', 1)))
    size = min(200, int(request.args.get('size', 50)))
    keyword = request.args.get('keyword', '')
    region = request.args.get('region', '')

    where = []
    params = []
    if keyword:
        # 使用 instr() 替代 LIKE，解决中文多字节字符搜索问题
        where.append("(instr(org_name, ?) > 0 OR instr(document_basis, ?) > 0 OR instr(list_name, ?) > 0)")
        params.extend([keyword, keyword, keyword])
    if region:
        where.append("region=?")
        params.append(region)

    where_sql = (" WHERE " + " AND ".join(where)) if where else ""

    db = get_db()
    total = db.execute(f"SELECT COUNT(*) FROM records_dedup{where_sql}", params).fetchone()[0]
    rows = [dict(r) for r in db.execute(
        f"SELECT * FROM records_dedup{where_sql} ORDER BY year DESC, region, org_name LIMIT ? OFFSET ?",
        params + [size, (page - 1) * size]
    ).fetchall()]
    db.close()
    return jsonify({
        'ok': True,
        'data': rows,
        'total': total,
        'page': page,
        'size': size,
        'pages': (total + size - 1) // size
    })


@app.route('/api/records/batch-add', methods=['POST'])
def api_records_batch_add():
    """
    批量添加资格记录
    支持两种模式：
      1. 带源链接的批量添加：source_id + 组织列表
      2. 独立添加：每条完整记录

    年度范围自动展开：如 year_range="2024-2026" → 生成3条(2024/2025/2026)
    """
    data = request.get_json(force=True)
    records = data.get('records', [])
    source_id = data.get('source_id')  # 可选：关联的源链接ID

    if not records:
        return jsonify({'ok': False, 'error': '没有要添加的数据'})

    db = get_db()
    added = 0
    skipped = 0
    errors = []

    try:
        # 如果有 source_id，获取其信息用于填充默认值
        src_info = None
        if source_id:
            src_info = db.execute("SELECT region, title, url FROM source_links WHERE id=?", (source_id,)).fetchone()

        for rec in records:
            org_name = (rec.get('org_name') or '').strip()
            if not org_name:
                skipped += 1; continue

            region = (rec.get('region') or '').strip() or (src_info['region'] if src_info else '')
            doc_basis = rec.get('document_basis', '') or (src_info['title'] if src_info else '')
            source_url = rec.get('source_url', '') or (src_info['url'] if src_info else '')
            list_name = rec.get('list_name', '') or ''
            serial_no = rec.get('serial_no')

            # 解析年度范围（内联，避免作用域问题）
            years_raw = rec.get('year_range', '') or rec.get('year', '')
            if years_raw:
                years_raw = str(years_raw).strip()
                m = re.match(r'^(\d{4})\s*[-—–~～]+\s*(\d{4})$', years_raw)
                if m:
                    years = list(range(int(m.group(1)), int(m.group(2))+1))
                else:
                    m2 = re.search(r'(\d{4})年度\s*[-—–~～]+\s*(\d{4})年度', years_raw)
                    if m2:
                        years = list(range(int(m2.group(1)), int(m2.group(2))+1))
                    elif ',' in years_raw or '\uff0c' in years_raw:
                        years = [int(p.strip()) for p in re.split(r'[,，]', years_raw) if re.match(r'^\d{4}$', p.strip())]
                        years = years or [datetime.now().year]
                    else:
                        m3 = re.search(r'(\d{4})', years_raw)
                        years = [int(m3.group(1))] if m3 else [datetime.now().year]
            else:
                years = [datetime.now().year]

            for yr in years:
                try:
                    db.execute("""
                        INSERT INTO records_dedup (org_name, region, year, serial_no, list_name, document_basis, source_url)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (org_name, region, yr, serial_no, list_name, doc_basis, source_url))
                    added += 1
                except sqlite3.IntegrityError:
                    skipped += 1  # 已存在则跳过

        db.commit()
        _log('BATCH_ADD_RECORDS', f'added={added}, skipped={skipped}, source={source_id}')
        db.close()
        _export_static()
        return jsonify({
            'ok': True,
            'added': added,
            'skipped': skipped,
            'errors': errors
        })
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/records/<int:rid>', methods=['PUT'])
def api_record_update(rid):
    """更新单条记录"""
    data = request.get_json(force=True)
    db = get_db()
    try:
        fields = ['org_name', 'region', 'year', 'serial_no', 'list_name', 'document_basis', 'source_url']
        sets = []
        params = []
        for f in fields:
            if f in data:
                sets.append(f"{f}=?")
                params.append(data[f])
        if not sets:
            return jsonify({'ok': False, 'error': '没有可更新的字段'})
        params.append(rid)
        db.execute(f"UPDATE records_dedup SET {', '.join(sets)} WHERE id=?", params)
        db.commit()
        _log('UPDATE_RECORD', f'id={rid}')
        db.close()
        _export_static()
        return jsonify({'ok': True})
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/records/<int:rid>', methods=['DELETE'])
def api_record_delete(rid):
    """删除单条记录"""
    db = get_db()
    try:
        db.execute("DELETE FROM records_dedup WHERE id=?", (rid,))
        db.commit()
        _log('DELETE_RECORD', f'id={rid}')
        db.close()
        _export_static()
        return jsonify({'ok': True})
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})


@app.route('/api/records/batch-delete', methods=['POST'])
def api_records_batch_delete():
    """批量删除记录"""
    data = request.get_json(force=True)
    ids = data.get('ids', [])
    if not ids:
        return jsonify({'ok': False, 'error': '没有选择要删除的记录'})

    db = get_db()
    try:
        placeholders = ','.join(['?'] * len(ids))
        db.execute(f"DELETE FROM records_dedup WHERE id IN ({placeholders})", ids)
        db.commit()
        _log('BATCH_DELETE', f'count={len(ids)}')
        db.close()
        _export_static()
        return jsonify({'ok': True, 'deleted': len(ids)})
    except Exception as e:
        db.rollback(); db.close()
        return jsonify({'ok': False, 'error': str(e)})


# ============================================================
#  API - 统计与工具
# ============================================================

@app.route('/api/stats')
def api_stats():
    """数据库统计概览"""
    db = get_db()
    stats = {
        'total_records': db.execute("SELECT COUNT(*) FROM records_dedup").fetchone()[0],
        'total_sources': db.execute("SELECT COUNT(*) FROM source_links").fetchone()[0],
        'regions': sorted(set(r[0] for r in db.execute("SELECT DISTINCT region FROM records_dedup").fetchall() if r[0])),
        'years': sorted(set(str(r[0]) for r in db.execute("SELECT DISTINCT year FROM records_dedup").fetchall() if r[0]), reverse=True),
        'recent_logs': [dict(r) for r in db.execute("SELECT * FROM update_log ORDER BY id DESC LIMIT 10").fetchall()],
        'db_updated_at': db.execute("SELECT MAX(updated_at) FROM records_dedup").fetchone()[0] or '',
    }
    db.close()
    return jsonify({'ok': True, 'data': stats})


@app.route('/api/parse-text', methods=['POST'])
def api_parse_text():
    """
    智能解析粘贴文本，提取组织名称列表
    支持格式：
      - 每行一个组织名
      - 序号+名称 (如 "1. xxx基金会" 或 "1、xxx基金会")
      - 制表符分隔
      - 从网页复制的表格文本
    """
    data = request.get_json(force=True)
    raw_text = data.get('text', '')
    if not raw_text.strip():
        return jsonify({'ok': False, 'error': '文本为空'})

    names = []
    for line in raw_text.strip().split('\n'):
        line = line.strip()
        if not line or line.startswith('#') or line.startswith('//'):
            continue
        # 去掉行号前缀: "1." "1、" "1）" "(1)" "1、" 等
        cleaned = re.sub(r'^[\s\d\.\、\)\）\(（]+', '', line).strip()
        # 去掉尾部序号
        cleaned = re.sub(r'[\s\d\.\、\)\）]+$', '', cleaned).strip()
        if len(cleaned) > 2:  # 至少2个字符才认为是组织名
            names.append(cleaned)

    # 去重但保持顺序
    seen = set()
    unique = []
    for n in names:
        if n not in seen:
            seen.add(n); unique.append(n)

    return jsonify({'ok': True, 'data': unique, 'count': len(unique)})


# ============================================================
#  API - 系统控制
# ============================================================

@app.route('/api/shutdown', methods=['POST'])
def api_shutdown():
    """关闭服务（仅允许本地访问）"""
    if request.remote_addr not in ('127.0.0.1', '::1', 'localhost'):
        return jsonify({'ok': False, 'error': '仅允许本地关闭'})
    # 延迟关闭，确保响应能返回给客户端
    def shutdown_later():
        time.sleep(0.5)
        os._exit(0)
    t = threading.Thread(target=shutdown_later)
    t.daemon = True
    t.start()
    return jsonify({'ok': True, 'message': '服务正在关闭...'})


# ============================================================
#  页面路由
# ============================================================

@app.route('/')
def index():
    return send_from_directory(BASE_DIR, '查询系统.html')


# ============================================================
#  静态文件服务
# ============================================================

STATIC_DIR = os.path.join(BASE_DIR, 'static')

@app.route('/static/<path:filename>')
def serve_static(filename):
    if filename == 'data.js' and not os.path.isfile(os.path.join(STATIC_DIR, filename)):
        return app.response_class(
            'var APP_DATA = {"records":[],"sources":[],"regions":[],"years":[],"info":{}};',
            mimetype='application/javascript',
        )
    return send_from_directory(STATIC_DIR, filename)

if __name__ == '__main__':
    print("=" * 60)
    print("  数据管理系统 v1.0")
    print(f"  http://127.0.0.1:{PORT}")
    print("=" * 60)
    app.run(host='127.0.0.1', port=PORT, debug=False)


# (工具函数 _parse_year_range 已在文件头部定义)
