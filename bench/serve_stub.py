#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""参考实现：一个「能被这套尺子量」的最小服务，只用标准库。

它的作用不是给你用，是告诉你**接入只要两个接口**：

    POST /v1/memories  {"title","content","kind"}  -> {"id": "..."}
    POST /v1/search    {"query","k"}               -> {"results": [{"id": "..."}, ...]}

有这俩，`python run_bench.py --backend http --base-url ...` 就能给你打分。
你自己的系统已经有 REST 接口的话，多半只要加一层字段映射，不用改检索。

跑起来：
    python serve_stub.py            # 监听 127.0.0.1:7799
    python run_bench.py --backend http --base-url http://127.0.0.1:7799
"""
from __future__ import annotations

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

import run_bench as B

DOCS = []


class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.rstrip('/') in ('/health', ''):
            return self._send({'ok': True, 'docs': len(DOCS)})
        self._send({'error': 'not found'}, 404)

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(n) if n else b'{}'
        try:
            body = json.loads(raw or b'{}')
        except json.JSONDecodeError:
            return self._send({'error': 'bad json'}, 400)

        if self.path.rstrip('/').endswith('/v1/memories'):
            mid = 's%03d' % (len(DOCS) + 1)
            DOCS.append({'id': mid,
                         'title': str(body.get('title') or ''),
                         'content': str(body.get('content') or '')})
            return self._send({'id': mid})

        if self.path.rstrip('/').endswith('/v1/search'):
            k = int(body.get('k') or 5)
            q = str(body.get('query') or '')
            if not DOCS:
                return self._send({'results': []})
            idx = B.BM25(DOCS).rank(q)
            order = sorted(range(len(DOCS)), key=lambda i: -idx[i])[:k]
            return self._send({'results': [{'id': DOCS[i]['id'], 'title': DOCS[i]['title']}
                                           for i in order]})

        self._send({'error': 'not found'}, 404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=7799)
    ap.add_argument('--host', default='127.0.0.1')
    a = ap.parse_args()
    srv = HTTPServer((a.host, a.port), H)
    print('参考服务已起：http://%s:%d  （Ctrl+C 停）' % (a.host, a.port))
    print('另一窗口跑：python run_bench.py --backend http --base-url http://%s:%d' % (a.host, a.port))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\n停了。')


if __name__ == '__main__':
    main()
