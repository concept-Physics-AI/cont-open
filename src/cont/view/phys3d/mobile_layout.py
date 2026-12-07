"""Physics 좁은 화면(≤700px) 배치: 장면을 화면 위쪽에 크게 두고, 조건·대화·근거 보조창은 아래 탭으로 하나만 연다.

PC의 한 줄 도구줄이 세 줄로 접혀 장면을 화면 밖으로 밀던 것을 한 줄(가로 이동)로 줄이고, 보조창 탭(#auxSeg)을 화면 아래에 고정한다.
요소를 지우거나 계산·저장을 바꾸지 않는다. 보이는 위치와 크기만 바꾼다. 보조창이 하나만 열리는 규칙은 기존 data-aux 그대로다.
"""

MOBILE_CSS = """
@media(max-width:700px){
html{scroll-padding-bottom:76px}body{padding-bottom:72px}
header{flex-wrap:nowrap;overflow-x:auto;gap:8px;padding:6px 10px;scrollbar-width:none}header>*{flex:none;white-space:nowrap}header h1{font-size:15px}header .sp{display:none}
.stagebar{flex-wrap:nowrap;overflow-x:auto;gap:6px;scrollbar-width:none}.stagebar>*{flex:none;white-space:nowrap}
#vp{height:clamp(260px,44vh,420px)}
#auxSeg{position:fixed;left:0;right:0;bottom:0;z-index:30;display:flex;gap:6px;padding:6px 8px;background:#fff;border-top:1px solid #E2E7E7;box-shadow:0 -2px 8px rgba(24,44,64,.08)}
#auxSeg button,#auxSeg button:first-child,#auxSeg button:last-child{flex:1;min-height:48px;margin:0;border-radius:12px;font-size:14px}
body:has(#pdlg.pdb:not([hidden])) #auxSeg{display:none}
body:has(#pdlg.pdb:not([hidden])) .main[data-aux=chat] .side{display:none}   /* 부위 대화상자가 아래에 열리면 보조창(대화)은 닫아 입력칸이 겹치지 않게 한다 */
}
"""
