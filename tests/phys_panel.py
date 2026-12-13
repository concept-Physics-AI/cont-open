"""Physics 화면의 보조 패널(조건·대화·근거)은 한 번에 하나만 보인다. 시험이 다른 패널의 요소를 쓰기 전에 사용자처럼 탭을 눌러 연다."""
TABS = {"cond": "#railtoggle", "chat": "#aitoggle", "evid": "#evtoggle"}


def show(pg, which):
    sel = TABS[which]
    if pg.get_attribute(sel, "aria-pressed") != "true":
        pg.click(sel)


def edit_beam(pg, v, key="c_load_n", calc=True):
    """보 조건 칸 값을 바꾼다. 입력은 초안이라(바꾼 것만으로는 저장·계산 없음) 사용자처럼 '조건 적용'을 누르고, calc면 '적용한 조건으로 계산'까지 누른다.
    예전에는 값을 바꾸면 0.2초 뒤 저절로 저장·계산됐다. 지금은 두 버튼이 따로다."""
    pg.evaluate(f"const e=document.getElementById('{key}');e.value={v};e.dispatchEvent(new Event('change'))")
    pg.wait_for_function("document.getElementById('condapply')", timeout=10000)
    pg.evaluate("document.getElementById('condapply').click()")
    if calc:
        pg.wait_for_function("document.getElementById('condcalc')", timeout=10000)
        pg.evaluate("document.getElementById('condcalc').click()")


def open_more(pg):
    """작업 헤더의 '더보기'(＋ 물리·관측 연결·비교·화면 저장)를 연다. 이미 열려 있으면 그대로 둔다."""
    if not pg.evaluate("document.getElementById('whmore').open"):
        pg.click("#whmore > summary")
