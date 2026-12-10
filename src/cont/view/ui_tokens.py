"""ConT UI v2 공통 디자인 토큰(UI-01). `.cont-ui` 아래에서만 적용하고 전역 CSS를 덮어쓰지 않는다.

- 값의 출처: ConT_UI_v2_Spec.md §3(대표 검토용 제안). 이 상수가 제품 쪽 정본이며 UI 토큰 버전을 릴리스 기록에 남긴다.
- 기존 화면이 쓰는 변수(--bg·--panel·--ink·--sub·--line·--sig·--bad·--me)를 v2 값으로 다시 이어 주어, 화면 CSS를 한 번에 바꾸지 않고도 색·글자 체계를 맞춘다.
- 물리장 색상표(온도·응력·잔차)는 이 토큰과 분리된 별도 범례이며 여기서 바꾸지 않는다.
- 폰트 파일은 배포하지 않는다(Pretendard 우선, 없으면 Noto Sans KR·맑은 고딕). 외부 CDN을 쓰지 않는다.
"""
TOKENS_VERSION = "ui-tokens-2.0"

TOKENS_CSS = """
.cont-ui{--bg:#F7F8FA;--surface:#FFFFFF;--surface-muted:#F2F5F6;--text:#172F3E;--text-secondary:#52616C;--text-muted:#64717B;--border:#E1E6E9;
--accent:#126F73;--accent-hover:#0C5A5E;--accent-soft:#E8F3F2;--warning:#895A15;--warning-soft:#FFF5E3;--error:#AA3541;--focus:#126F73;
--radius-sm:6px;--radius:10px;--radius-lg:14px;--space-1:4px;--space-2:8px;--space-3:12px;--space-4:16px;--space-6:24px;--space-8:32px;
--font-ui:"Pretendard Variable","Pretendard","Noto Sans KR","Noto Sans CJK KR","Malgun Gothic",sans-serif;
--panel:var(--surface);--ink:var(--text);--sub:var(--text-secondary);--line:var(--border);--sig:var(--accent);--bad:var(--error);--me:var(--accent-soft);
font-family:var(--font-ui);font-size:16px;line-height:1.6;color:var(--text);background:var(--bg);font-synthesis:none;text-rendering:optimizeLegibility}
.cont-ui :where(button,input,textarea,select){font:inherit}
.cont-ui :where(button,a,input,textarea,select):focus-visible{outline:2px solid var(--focus);outline-offset:3px}
.cont-ui :where(h1,h2,h3){line-height:1.35;letter-spacing:-.025em}
.cont-ui .digest,.cont-ui td,.cont-ui th{overflow-wrap:anywhere;min-width:0}
@media(prefers-reduced-motion:reduce){.cont-ui *{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
"""
