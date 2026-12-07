"""전용 진단 실행의 증거를 실제로 열어 확인한다(파일 크기만으로 합격시키지 않는다).
사용: python tools/check_trace_probe.py <trace 폴더> <junit.xml>
확인: (1) JUnit에 의도적 assertion 실패가 정확히 1건, (2) 컨텍스트별 trace zip이 2개(일찍 닫은 것 포함),
(3) 실패한 컨텍스트 trace에 입력 동작(fill)과 요청 URL(/ping)이 있고, (4) 같은 요청 식별값이 서버 로그에도 있다."""
import glob
import json
import sys
import xml.etree.ElementTree as ET
import zipfile

REQ_ID = "probe-req-7f3a"


def main(tdir, junit):
    errs = []
    root = ET.parse(junit).getroot()
    fails = [tc for tc in root.iter("testcase") if tc.find("failure") is not None]
    if len(fails) != 1 or "test_trace_probe_fails_on_purpose" not in fails[0].get("name", ""):
        errs.append(f"JUnit 실패가 예상한 한 건이 아니다: {[f.get('name') for f in fails]}")
    elif "의도적 실패" not in (fails[0].find("failure").get("message", "") + (fails[0].find("failure").text or "")):
        errs.append("JUnit 실패 메시지에 의도적 실패 문구가 없다")
    zips = sorted(glob.glob(f"{tdir}/trace-*trace_probe*.zip"))
    if len(zips) != 2:
        errs.append(f"컨텍스트별 trace가 2개여야 한다: {zips}")
    found_fill = found_net = False
    for z in zips:
        with zipfile.ZipFile(z) as zf:
            names = zf.namelist()
            tr = "".join(zf.read(n).decode("utf-8", "ignore") for n in names if n.endswith(".trace"))
            nt = "".join(zf.read(n).decode("utf-8", "ignore") for n in names if n.endswith(".network"))
        if '"method":"fill"' in tr or "fill" in tr and "#q" in tr:
            found_fill = True
        if "/ping" in nt and REQ_ID in nt:
            found_net = True
    if not found_fill:
        errs.append("trace에서 입력(fill) 동작을 찾지 못했다")
    if not found_net:
        errs.append("trace 네트워크 기록에서 /ping 요청과 요청 식별값을 찾지 못했다")
    log = open(f"{tdir}/server-probe.log", encoding="utf-8").read()
    if f"request_id={REQ_ID}" not in log or "path=/ping" not in log:
        errs.append("서버 로그에 같은 요청 식별값이 없다")
    print(json.dumps({"traces": [z.split("/")[-1] for z in zips], "fill": found_fill, "network": found_net, "errors": errs}, ensure_ascii=False))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
