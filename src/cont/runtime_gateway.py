"""인증망 뒤의 ConT 단일 출처 실행 게이트웨이. 외부 공개 인증 서버가 아니다."""
from __future__ import annotations
import argparse
import http.client
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

MAX_BODY = 8_000_000
HOP = {'connection','keep-alive','transfer-encoding','proxy-authenticate','proxy-authorization','te','trailer','upgrade'}


def route(path: str) -> tuple[str,str]:
    u=urlsplit(path)
    if u.scheme or u.netloc or not path.startswith('/') or path.startswith('//'):
        raise ValueError('absolute request target is not allowed')
    if u.path.startswith('/physics-api/'):
        return 'physics',path[len('/physics-api'):]
    if u.path.startswith('/fab-api/'):
        return 'fab',path[len('/fab-api'):]
    if u.path == '/assets':
        return 'studio','/fab'+(('?'+u.query) if u.query else '')
    if u.path in ('/index.html','/studio'):
        return 'studio','/'+(('?'+u.query) if u.query else '')
    return 'studio',path


def make_gateway(port: int, backends: dict[str,int], pages: dict[str,bytes], public_base: str):
    limits={k:threading.BoundedSemaphore(4) for k in backends}
    allowed={urlsplit(public_base).netloc,f'127.0.0.1:{port}',f'localhost:{port}'}
    route_targets={'/studio'} if '/' in pages and '/studio' not in pages else set()   # 새 시작 화면(U0)을 쓰는 실행일 때만 옛 링크를 /studio로 보낸다
    class Handler(BaseHTTPRequestHandler):
        def send(self,code,body,ctype='application/json; charset=utf-8'):
            self.send_response(code);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(body)
        def handle_request(self):
            host=self.headers.get('Host','')
            if host not in allowed:return self.send(421,b'{"error":"unexpected host"}')
            origin=self.headers.get('Origin')
            if self.command=='POST' and origin and (urlsplit(origin).netloc!=host or urlsplit(origin).scheme not in ('http','https')):
                return self.send(403,b'{"error":"cross-origin request refused"}')
            if self.headers.get('Transfer-Encoding'):return self.send(400,b'{"error":"transfer encoding unsupported"}')
            try:
                size=int(self.headers.get('Content-Length','0'))
                if size<0 or size>MAX_BODY:return self.send(413,b'{"error":"request too large"}')
                name,target=route(self.path)
            except (ValueError,TypeError):return self.send(400,b'{"error":"invalid request"}')
            path=urlsplit(self.path).path
            if self.command=='GET' and path=='/' and '/studio' in route_targets and 'project=' in urlsplit(self.path).query:   # 예전 Studio 링크(/?project=…, /?draft=…)는 새 시작 화면이 아니라 Studio에서 그 프로젝트를 연다
                self.send_response(302);self.send_header('Location','/studio?'+urlsplit(self.path).query);self.send_header('Content-Length','0');self.send_header('Cache-Control','no-store');self.end_headers();return
            if self.command=='GET' and path in pages:return self.send(200,pages[path],'text/html; charset=utf-8')
            if self.command=='GET' and path=='/__scope':   # 브라우저 임시 보관의 사용자 범위. 로그인 앞단 뒤에서 뜬 작업 프로세스는 답하지 않는다(앞단이 사용자별 값을 준다). 로그인 없이 직접 띄운 실행만 'local'
                return self.send(404,b'{"error":"not here"}') if os.environ.get('CONT_BEHIND_FRONT') else self.send(200,b'{"scope":"local"}')
            if self.command=='GET' and path=='/healthz':return self.send(200,b'{"gateway":"ready","authentication":"tailnet","scope":"UI routing; not full roundtrip acceptance"}')
            body=self.rfile.read(size) if size else None
            headers={k:v for k,v in self.headers.items() if k.lower() not in HOP and not k.lower().startswith('x-forwarded-')}
            c=http.client.HTTPConnection('127.0.0.1',backends[name],timeout=300)
            with limits[name]:
                try:
                    c.request(self.command,target,body,headers);res=c.getresponse();data=res.read()
                    self.send_response(res.status)
                    for k,v in res.getheaders():
                        if k.lower() not in HOP|{'content-length','server','date'}:self.send_header(k,v)
                    self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
                except (OSError,http.client.HTTPException):
                    self.send(502,b'{"error":"backend unavailable"}')
                finally:c.close()
        do_GET=handle_request
        do_POST=handle_request
        def log_message(self,*args):pass
    class GatewayServer(ThreadingHTTPServer):
        request_queue_size=128
    return GatewayServer(('127.0.0.1',port),Handler)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root',required=True);ap.add_argument('--assets',required=True);ap.add_argument('--public-base',required=True)
    ap.add_argument('--physics-data',required=True);ap.add_argument('--generator',default='',help='이미지 생성 모델 이름(config/models/generation). 비우면 생성기 없음(이미지 만들기 연결 안 됨)');ap.add_argument('--s8-url',default='',help='엔진(S8) 서비스 주소. 비우면 CONT_S8_URL 환경 변수를 따른다');ap.add_argument('--port',type=int,default=8831);ap.add_argument('--llm',default='ollama_local')
    a=ap.parse_args();base=a.public_base.rstrip('/')
    u=urlsplit(base)
    if u.scheme not in ('http','https') or not u.netloc or u.username or u.password or u.query or u.fragment or u.path:
        ap.error('--public-base must be an origin without path or credentials')
    if a.s8_url:os.environ['CONT_S8_URL']=a.s8_url
    os.environ.update(CONT_STUDIO_ROOT=a.root,CONT_ASSETS_DIR=a.assets,CONT_PHYS3D_DATA=a.physics_data,CONT_HOME_URL='/' if os.environ.get('CONT_START_UI','new')!='legacy' else '',CONT_STUDIO_URL='/studio' if os.environ.get('CONT_START_UI','new')!='legacy' else '/',CONT_PHYSICS_URL='/physics',CONT_FAB_URL='/fab',CONT_STUDIO_SERVER_URL=base,CONT_PHYS3D_URL=base+'/physics')
    from cont.assets import AssetRegistry
    from cont.dialogue.serve_studio import make_server as studio_server,StudioSession
    from cont.view.phys3d.server import make_server as physics_server
    from cont.view.phys3d.page import page
    from cont.view.switcher import with_switcher
    from cont.fab.store import make_server as fab_server,render_store,catalog
    from cont_models.llm import get_provider
    from cont.buildinfo import git_sha
    provider=get_provider(a.llm) if a.llm else None
    from cont_models.generation import get_generator
    gen=get_generator(a.generator) if a.generator else None       # 이름을 줘야만 연결한다. 실패하면 예외로 멈춰 조용히 다른 생성기로 바꾸지 않는다
    if provider is not None:
        from cont_models.llm.logged import LoggedProvider
        provider=LoggedProvider(provider,Path(a.root)/'llm_calls.jsonl')
    reg=AssetRegistry(Path(a.assets)/'registry.json',Path(a.assets)).load()
    sha=git_sha();new_start=os.environ.get('CONT_START_UI','new')!='legacy'   # new: '/'는 새 시작 화면, Studio는 /studio. legacy: 옛 진입('/'이 Studio를 바로 연다)
    nav={'studio':'/studio' if new_start else '/','physics':'/physics','fab':'/fab','home':'/' if new_start else ''}
    studio=studio_server(StudioSession(provider,root=a.root,generator=gen),0,sha,assets=reg,identity_config={'llm':getattr(provider,'name',None),'root':a.root,'scope':'integrated-runtime'},nav=nav)
    phys=physics_server(0,sha,provider);fab=fab_server(0)
    servers={'studio':studio,'physics':phys,'fab':fab}
    pages={'/physics':with_switcher(page('/physics-api',sha),'physics',nav,'server').encode(),'/fab':render_store(catalog(),make_url='/fab-api/make',analyze_url='/fab-api/analyze').encode()}
    pages['/fab']=pages['/fab'].replace(b'</body>', '<a href="/assets" style="display:block;margin:24px;color:#397f83">등록된 참조 이미지 전체 보기</a></body>'.encode())
    if new_start:
        from cont.view.shell import start_html
        pages['/']=with_switcher(start_html(),'studio',nav,'server').encode()
    pages['/physics/']=pages['/physics'];pages['/physics.html']=pages['/physics'];pages['/fab.html']=pages['/fab']
    gate=make_gateway(a.port,{k:s.server_port for k,s in servers.items()},pages,base)
    for s in servers.values():threading.Thread(target=s.serve_forever,daemon=True).start()
    print(json.dumps({'gateway':base,'code_sha':sha,'images':len(reg.assets),'llm':getattr(provider,'name',None),'port':a.port}),flush=True)
    try:gate.serve_forever()
    finally:
        for s in servers.values():s.shutdown();s.server_close()
        gate.server_close()
if __name__=='__main__':main()
