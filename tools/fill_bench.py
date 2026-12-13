# 只灌不查
import sys
sys.path.insert(0, r'F:\AI-WORK\记忆库\题库-外挂\bench')
import run_bench as rb
port = sys.argv[1]
c = rb.load_jsonl(rb.CORPUS)
rb.http_backend('http://127.0.0.1:%s' % port, 'bench-local-2026', c, [], 5, quiet=True)
print('已灌 %d 条' % len(c))
