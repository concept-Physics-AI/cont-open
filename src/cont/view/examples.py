"""상황별 예시 질문 (Studio·Physics 공용 규칙).

- 상태 이름 → 문장 목록은 이 파일 하나에 둔다. 두 화면은 같은 표와 같은 동작을 쓴다.
- 예시는 화면이 이미 가진 상태(선택한 결과, 빠진 필수값, 계산 결과 유무)로 고른다. 예시를 보이려고 모델·서버를 부르지 않는다.
- 예시를 누르면 입력칸에 문장이 들어가고 초점이 옮겨질 뿐이다. 전송·계산·저장은 사용자가 보내기를 눌러야 일어난다.
- 쓰던 문장이 있으면 지우지 않는다: 한 번 더 눌러야 바꾼다.
- 지원하지 않는 계산이나 없는 형상을 할 수 있는 것처럼 제안하지 않는다(보 한 흐름부터 적용. 다른 대상은 표에 상태를 더해 넓힌다).
"""
from __future__ import annotations

import json

EXAMPLES: dict[str, list[str]] = {
    # Studio
    "studio.empty": ["양 끝에 받침이 있는 보를 만들어줘. 길이 500 mm, 하중 1500 N", "뜨거운 컵이 식는 이유를 쉽게 설명해줘"],
    "studio.materials": ["이 표에서 계산에 필요한 값을 찾아줘", "단위가 빠진 값이 있어?"],
    "studio.beam": ["이 보는 왜 휘어?", "같은 조건에서 하중을 두 배로 바꾸면 어떻게 돼?"],
    "studio.structure": ["이 구조에서 중요한 치수가 뭐야?", "이 단면이 무엇을 보여 주는지 설명해줘"],
    "studio.image": ["이 그림이 설명하는 구조가 뭐야?"],
    "studio.blocked": ["어떤 정보가 더 필요해?", "지금 만들 수 있는 것이 뭐야?"],
    # Physics (보)
    "physics.beam.missing": ["재료가 바뀌면 결과가 왜 달라져?", "양 끝을 어떻게 받치는지 설명해줘"],
    "physics.beam.ready": ["계산에 쓸 조건을 쉽게 설명해줘", "하중을 두 배로 바꿔줘"],
    "physics.beam.done": ["가장 많이 휘는 위치는 어디야?", "하중을 반으로 줄이면 어떻게 돼?"],
    "physics.beam.pinned": ["이 결과는 어떤 조건으로 계산했어?", "가장 많이 휘는 위치는 어디야?"],
    "physics.blocked": ["어떤 정보가 더 필요해?", "이 대상에서 할 수 있는 계산은 뭐야?"],
}

EXAMPLES_CSS = (".exq{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:4px 0}.exq[hidden]{display:none}.exq .exql{font-size:12px;color:#596674}"
                ".exq button{font:inherit;font-size:13px;padding:5px 12px;min-height:36px;border:1px solid #0F766E;border-radius:999px;background:#fff;color:#0F766E;cursor:pointer;text-align:left}"
                ".exq button:hover,.exq button:focus-visible{background:#e6f4f1}.exq .exqn{flex-basis:100%;font-size:12px;color:#7a5a00;min-height:0}")

# ContExamples.mount(box, input) → set(stateKey). 같은 상태로 다시 부르면 아무것도 바꾸지 않는다(카메라·패널 조작에서는 예시가 그대로다).
EXAMPLES_JS = r"""
window.ContExamples=(function(){const T=__TABLE__;
 function mount(box,input){let cur=null,armed=null,filled=null;box.classList.add('exq');box.setAttribute('role','group');box.setAttribute('aria-label','예시 질문');
  function set(key){if(!T[key])key=null;if(key===cur)return;cur=key;armed=null;box.textContent='';box.dataset.state=key||'';if(!key){box.hidden=true;return}box.hidden=false;
   const l=document.createElement('span');l.className='exql';l.textContent='예시 질문';box.appendChild(l);
   const note=document.createElement('div');note.className='exqn';note.setAttribute('role','status');
   for(const t of T[key]){const b=document.createElement('button');b.type='button';b.textContent=t;
    b.onclick=()=>{const v=input.value;                 /* 누르기만으로는 보내지 않는다: 입력칸을 채우고 초점만 옮긴다 */
     if(v.trim()&&v!==filled&&armed!==t){armed=t;note.textContent='입력 중인 문장이 있어 바꾸지 않았습니다. 같은 예시를 한 번 더 누르면 바꿉니다.';return}
     armed=null;note.textContent='';input.value=t;filled=t;input.dispatchEvent(new Event('input',{bubbles:true}));input.focus()};
    box.appendChild(b)}
   box.appendChild(note)}
  return {set:set,state:()=>cur}}
 return {mount:mount,table:T}})();
""".replace("__TABLE__", json.dumps(EXAMPLES, ensure_ascii=False))
