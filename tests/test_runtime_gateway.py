import http.client
import threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import pytest
from cont.runtime_gateway import route,make_gateway
from cont.fab.workspace_ui import load_assets


def test_assets_metadata_without_files(tmp_path):
    d=load_assets(tmp_path,connected=[])
    assert len(d['assets'])==30
    assert all(a['title'] and a['desc'] and not a['img'] for a in d['assets'])
    assert next(a for a in d['assets'] if a['oid']=='B10')['title']=='보의 굽힘'


def test_route_separates_chat_and_preserves_queries():
    assert route('/physics-api/api/chat')==('physics','/api/chat')
    assert route('/api/chat')==('studio','/api/chat')
    assert route('/fab-api/make')==('fab','/make')
    assert route('/physics-api/api/session?id=a')==('physics','/api/session?id=a')
    for bad in ['https://elsewhere/api','//elsewhere/path']:
        with pytest.raises(ValueError):route(bad)


def test_proxy_post_and_origin_protection():
    seen=[]
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            b=self.rfile.read(int(self.headers['Content-Length']));seen.append((self.path,b))
            self.send_response(202);self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
        def log_message(self,*a):pass
    backend=ThreadingHTTPServer(('127.0.0.1',0),H)
    threading.Thread(target=backend.serve_forever,daemon=True).start()
    gate=make_gateway(0,{'studio':backend.server_port,'physics':backend.server_port,'fab':backend.server_port},{'/fab':b'FAB'},'https://cont.test')
    threading.Thread(target=gate.serve_forever,daemon=True).start()
    def req(method,path,origin=None):
        c=http.client.HTTPConnection('127.0.0.1',gate.server_port)
        h={'Host':'cont.test','Content-Type':'application/json'}
        if origin:h['Origin']=origin
        c.request(method,path,b'{}' if method=='POST' else None,h);r=c.getresponse();v=(r.status,r.read());c.close();return v
    try:
        assert req('GET','/fab')==(200,b'FAB')
        assert req('POST','/physics-api/api/chat','https://cont.test')==(202,b'{}')
        assert seen==[('/api/chat',b'{}')]
        assert req('POST','/api/chat','https://attacker.invalid')[0]==403
        assert len(seen)==1
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=16) as pool:
            results=list(pool.map(lambda _:req('POST','/physics-api/api/chat','https://cont.test'),range(48)))
        assert all(v==(202,b'{}') for v in results)
        assert len(seen)==49
    finally:
        gate.shutdown();gate.server_close();backend.shutdown();backend.server_close()
