import json, os

base = os.path.dirname(os.path.abspath(__file__))
json_path = os.path.join(base, 'static', 'data.json')
js_path = os.path.join(base, 'static', 'data.js')

with open(json_path, 'r', encoding='utf-8') as f:
    data = json.load(f)

with open(js_path, 'w', encoding='utf-8') as f:
    f.write('var APP_DATA=' + json.dumps(data, ensure_ascii=False) + ';')

print(f'DONE: JS={os.path.getsize(js_path)/1024/1024:.1f}MB')
