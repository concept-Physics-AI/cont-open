# Physics 검토 화면 (고급 3D·4D 물리 시각화)

> 상태: 참고

> 구현 중. 독립 실행 화면이며 Studio·FAB·프로젝트 저장에 연결하지 않았다. 기존 서버·활성 프로젝트를 건드리지 않는다.

## 범위(첫 두 사례)
- **보**: 기존 구조 명세(`structure.spec.BeamSpec`)와 해석식(`structure.calc.beam_deflection`, 양 끝 단순 지지·집중하중 하나·오일러-베르누이)을 그대로 쓴다. 메시는 `structure.scene3d.beam_scene`을 재사용한다.
- **열전달**: 기존 계산기 `packs/heat/fd.py`의 2차원 판(`Plate2D`, 네 변 온도 고정, 크랭크-니콜슨)을 쓴다. 판 두께 방향 온도는 균일(2차원 가정)이며 두께는 표시용이다. 적층체 계산기는 코드에 없어 다루지 않는다. 화면을 위해 계산하지 않은 물리장을 만들지 않는다.

## 데이터 계약(렌더러가 받는 것: 대상·버전·구조·결과·시간만)
`{schema, target_id, version, kind, units, geometry, results, time, provenance}`. 렌더러는 계산·저장 코드를 부르지 않는다. 서버(`phys3d.server`)는 같은 계약을 만들어 주는 무상태 계산 창구이며, 나중에 Studio 결과 카드·Physics·FAB은 같은 계약을 넘기면 된다.

## 렌더링 기술 선택(짧은 비교)
- 기존 보 뷰어(`view/structure_view3d.py`): Canvas 2D 소프트웨어 투영. 재질 반사·그림자·단면 내부면은 표현하기 어렵다.
- 기존 WebGL 뷰어(`view/viewer3d.py`): 체결 장면용 소형. 단색 조명이며 단면·선택·물리량 색 층이 없다.
- 결정: 기존 두 뷰어는 그대로 둔다. 재질·조명·그림자·단면·선택이 필요하므로 WebGL 렌더링 계층(`phys3d`)을 별도로 두고, 계산·저장 코드는 건드리지 않는다. 전체 아키텍처는 바꾸지 않는다.

## 구분
- 보의 하중 전환 재생: 설명용 재생(`explanatory_playback`, `physical_time=null`). 진동이 아니다.
- 열 확산 재생: 계산기가 낸 시각별 프레임. 프레임 사이는 보간하지 않고 가장 가까운 계산 프레임을 보인다(`interpolation: none`).
