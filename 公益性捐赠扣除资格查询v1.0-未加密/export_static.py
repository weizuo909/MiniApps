import sqlite3, json, os

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'donation.db')
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row

rows = [dict(r) for r in conn.execute('SELECT * FROM records_dedup ORDER BY year DESC, region, org_name').fetchall()]
sources = [dict(r) for r in conn.execute('SELECT * FROM source_links ORDER BY region, title').fetchall()]
regions = sorted(set(r['region'] for r in rows if r.get('region')))
years = sorted(set(str(r['year']) for r in rows if r.get('year')), reverse=True)
conn.close()

info = {'record_count': len(rows), 'dedup_count': len(rows), 'source_count': len(sources)}
os.makedirs(OUT_DIR, exist_ok=True)

out_path = os.path.join(OUT_DIR, 'data.json')
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump({'records': rows, 'sources': sources, 'regions': regions, 'years': years, 'info': info}, f, ensure_ascii=False)

sz = os.path.getsize(out_path)
print(f'DONE: {len(rows)} records, {len(sources)} sources, size={sz/1024/1024:.1f}MB')
