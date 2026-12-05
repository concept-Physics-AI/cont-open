"""Physics 화면의 보조 패널(조건·대화·근거)은 한 번에 하나만 보인다. 시험이 다른 패널의 요소를 쓰기 전에 사용자처럼 탭을 눌러 연다."""
TABS = {"cond": "#railtoggle", "chat": "#aitoggle", "evid": "#evtoggle"}


def show(pg, which):
    sel = TABS[which]
    if pg.get_attribute(sel, "aria-pressed") != "true":
        pg.click(sel)
