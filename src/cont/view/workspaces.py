"""Physics·FAB 목표 화면 시안 (UX-1). 상단 전환 틀로 Studio·Physics·FAB을 오가며 각 작업 공간이 무엇을 하는 곳인지 클릭해 확인한다.

이 화면들은 **시안**이다: 버튼·입력은 아직 동작하지 않고, 모든 기능에 "연결 전" 상태를 적는다. 연결되면 `FEATURES`의 상태만 고친다.
실제로 동작하는 것은 Studio의 대화뿐이다(`serve_studio`). 시안을 동작하는 기능처럼 보이게 하지 않는다.
Physics는 대상·조건·계산 방법을 직접 조절하는 곳, FAB은 필요한 결과와 도구를 골라 내 작업 화면을 꾸미는 곳이다(ARCHITECTURE.md "Studio·Physics 작업 공간 관계").
"""
from __future__ import annotations

import html

# (이름, 상태, 설명). 상태는 연결됨 | 연결 전. 코드가 정한다.
FEATURES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "physics": (
        ("대상·프로젝트 열기", "연결 전", "새 프로젝트를 만들거나 저장한 대상을 연다"),
        ("재료·치수·경계조건 설정", "연결 전", "조건을 바꾸면 새 조건 버전이 만들어지고 기존 결과는 보존된다"),
        ("계산 방법·시간 설정", "연결 전", "정적 계산과 시간 변화 계산을 고른다"),
        ("계산 실행·결과 그래프", "연결 전", "계산이 연결되기 전에는 어떤 수치도 보여 주지 않는다"),
        ("조건 비교", "연결 전", "이전 조건의 결과와 나란히 본다"),
        ("AI에게 질문", "연결 전", "Studio와 같은 대화 기능에 현재 대상·조건을 넘긴다"),
    ),
    "fab": (
        ("결과 미리보기(이미지·그래프·3D·4D·신호·계산값)", "연결 전", "같은 프로젝트의 결과를 가져와 미리 본다"),
        ("검색·선택", "연결 전", "필요한 표현과 도구를 고른다"),
        ("작업 공간에 배치·크기 조절", "연결 전", "고른 결과를 화면에 놓는다. 기본은 선택한 결과 버전을 고정한다"),
        ("내 FAB 저장·다시 열기", "연결 전", "구성한 화면을 저장한다"),
    ),
}

CSS = """:root{--bg:#F5F7FA;--panel:#fff;--ink:#18385E;--sub:#5B6B7F;--line:#C9D3E0;--sig:#008E94;--warn:#8A5A00;--warnbg:#FFF4D6}
@media(prefers-color-scheme:dark){:root{--bg:#10151C;--panel:#171E27;--ink:#E6ECF4;--sub:#9AA9BC;--line:#2B3644;--sig:#38B6BC;--warn:#FFD479;--warnbg:#3A2F10}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,sans-serif}
.mock{margin:0;padding:10px 16px;background:var(--warnbg);color:var(--warn);border-bottom:1px solid var(--line);font-size:13.5px}
main{display:grid;gap:14px;padding:14px;min-height:calc(100dvh - 90px)}
.p3{grid-template-columns:300px minmax(0,1fr) 320px}.fabg{grid-template-columns:320px minmax(0,1fr)}
@media(max-width:900px){.p3,.fabg{grid-template-columns:1fr}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:14px;min-width:0}
h1{font-size:17px;margin:0 0 4px}h2{font-size:14px;margin:0 0 8px}p.sub{margin:0 0 10px;color:var(--sub);font-size:13.5px}
.st{display:inline-block;font-size:12px;padding:0 8px;border-radius:9px;border:1px solid var(--line);margin-left:6px;color:var(--sub);white-space:nowrap}
.feat{padding:8px 0;border-top:1px solid var(--line);font-size:13.5px}.feat:first-of-type{border-top:0}.feat small{display:block;color:var(--sub)}
.ph{display:flex;align-items:center;justify-content:center;text-align:center;color:var(--sub);border:1px dashed var(--line);border-radius:8px;min-height:220px;padding:16px}
label{display:block;font-size:13px;color:var(--sub);margin:8px 0 2px}input,select,button,textarea{font:inherit;color:inherit;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:6px 8px;width:100%}
button{width:auto;cursor:not-allowed}[disabled]{opacity:.55}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}.slot{border:1px dashed var(--line);border-radius:8px;min-height:96px;padding:10px;color:var(--sub);font-size:13px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}.chips button{border-radius:14px;padding:2px 12px;font-size:13px}
.back{display:inline-block;margin-top:10px;font-size:13.5px;color:var(--sig)}
</style>"""


def _e(s: str) -> str:
    return html.escape(s)


def _features(key: str) -> str:
    return "".join(f'<div class="feat"><b>{_e(n)}</b><span class="st">{_e(s)}</span><small>{_e(d)}</small></div>' for n, s, d in FEATURES[key])


def _shell(title: str, body: str) -> str:
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{_e(title)}</title><style>{CSS}</head><body>"
            f'<p class="mock" role="note">화면 시안입니다. 버튼과 입력은 아직 동작하지 않으며, 연결되면 각 기능의 상태가 바뀝니다. 지금 실제로 동작하는 것은 Studio의 대화입니다.</p>{body}</body></html>')


def physics_page() -> str:
    body = f"""<main class="p3">
<section class="card" aria-label="대상과 조건"><h1>Physics</h1><p class="sub">대상·조건·계산 방법을 직접 조절하는 작업 공간</p>
<h2>대상과 조건</h2>
<label for="o">대상</label><select id="o" disabled><option>대상을 열어 주세요</option></select>
<label for="m">재료</label><select id="m" disabled><option>—</option></select>
<label for="t">두께</label><input id="t" disabled placeholder="—">
<label for="b">경계조건</label><select id="b" disabled><option>—</option></select>
<label for="w">계산 방법</label><select id="w" disabled><option>—</option></select>
<p style="margin:12px 0 0"><button disabled aria-disabled="true">계산 실행</button><span class="st">연결 전</span></p></section>
<section class="card" aria-label="대상 미리보기"><h2>대상 미리보기</h2><div class="ph">열린 대상이 없습니다. 대상을 열면 여기에 3D·단면이 표시됩니다.</div>
<h2 style="margin-top:14px">결과·그래프·비교</h2><div class="ph" style="min-height:140px">계산을 실행하면 온도장·그래프·이전 조건과의 비교가 표시됩니다. 계산이 연결되기 전에는 어떤 수치도 보여 주지 않습니다.</div></section>
<aside class="card" aria-label="연결 상태"><h2>이 작업 공간의 기능</h2>{_features("physics")}</aside></main>"""
    return _shell("ConT Physics 시안", body)


def fab_page() -> str:
    chips = "".join(f'<button disabled aria-disabled="true">{_e(n)}</button>' for n in ("이미지", "그래프", "3D", "4D", "신호", "계산값"))
    body = f"""<main class="fabg">
<section class="card" aria-label="결과 고르기"><h1>FAB</h1><p class="sub">필요한 표현을 골라 내 작업 화면을 꾸미는 작업 공간</p>
<label for="q">검색</label><input id="q" disabled placeholder="결과·도구 검색">
<div class="chips" role="group" aria-label="표현 종류">{chips}</div>
<div class="ph" style="min-height:140px">가져올 프로젝트 결과가 없습니다. 프로젝트를 열면 이미지·그래프·3D·4D·신호·계산값의 미리보기가 여기에 보입니다.</div>
<h2 style="margin-top:14px">이 작업 공간의 기능</h2>{_features("fab")}</section>
<section class="card" aria-label="내 작업 화면"><h2>내 작업 화면</h2>
<div class="grid"><div class="slot">빈 자리 — 고른 결과를 놓고 크기를 조절합니다</div><div class="slot">빈 자리</div><div class="slot">빈 자리</div><div class="slot">빈 자리</div></div>
<p style="margin:14px 0 0"><button disabled aria-disabled="true">내 FAB 저장</button><span class="st">연결 전</span></p></section></main>"""
    return _shell("ConT FAB 시안", body)
