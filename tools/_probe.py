import io
import json
import re
import urllib.request

src = io.open(r'F:\AI-WORK\记忆库\题库-外挂\tools\一键复现.py', encoding='utf-8').read()
tok = re.search(r"DEFAULT_TOKEN = '(.+?)'", src).group(1)
base = 'http://192.168.1.5:7843'
for qs in ['/v1/memories?scope=bench&limit=3', '/v1/memories?limit=3', '/v1/memories?scope=bench&n=3']:
    try:
        req = urllib.request.Request(base + qs, headers={'Authorization': 'Bearer ' + tok,
                                                        'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.loads(r.read().decode('utf-8', 'replace'))
        print(qs, '=>', json.dumps(d, ensure_ascii=False)[:400])
    except Exception as e:
        print(qs, 'x', e)