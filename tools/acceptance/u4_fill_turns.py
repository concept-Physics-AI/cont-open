"""U4 인수 보조: 서버를 끈 상태에서 대화 파일에 시험용 일반 대화 턴을 이어 붙인다(실제 LLM으로 수백 턴을 보내지 않으려는 용도).
채운 턴은 reply가 '(시험용 채움 턴)'으로 표시되며 실제 모델 응답이 아니다. 사용: python u4_fill_turns.py <대화 폴더> <턴 수>"""
import json, os, sys

root, n = sys.argv[1], int(sys.argv[2])
p = os.path.join(root, "studio_chat.json")
body = json.load(open(p, encoding="utf-8"))
assert body.get("schema") == 2, "schema 2 파일만 채운다"
last = max((t["seq"] for t in body["turns"]), default=0)
head = body.get("head", last)
for i in range(n):
    last += 1
    body["turns"].append({"text": f"채움 말 {i}", "kind": "chat", "reply": "(시험용 채움 턴)", "seq": last, "prev": head})
    head = last
body["head"] = head
tmp = p + ".tmp"
json.dump(body, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
os.replace(tmp, p)
print("turns", len(body["turns"]), "head", head)
