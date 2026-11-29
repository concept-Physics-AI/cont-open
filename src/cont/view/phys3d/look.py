"""화면 표현(외형·조명·표시 방식). 계산에 쓰는 물리 재질(탄성계수·열확산계수 등)과는 별개이며, 바꿔도 다시 계산하지 않는다.

외형 값은 화면용 설정이다(실측 반사율이 아님). 유리는 반투명 합성이 아니라 반사 중심 표현이다(알려진 한계).
"""
from __future__ import annotations

LOOKS: dict[str, dict[str, object]] = {
    "default": {"label": "기본(파랑 금속)", "base": [0.16, 0.27, 0.43], "metal": 0.85, "rough": 0.32, "pattern": 0, "words": ("기본",)},
    "brushed_metal": {"label": "브러시드 금속", "base": [0.62, 0.64, 0.67], "metal": 0.9, "rough": 0.38, "pattern": 1, "words": ("브러시", "브러쉬", "헤어라인", "결 있는 금속")},
    "machined_metal": {"label": "가공면 금속", "base": [0.70, 0.72, 0.75], "metal": 0.92, "rough": 0.26, "pattern": 2, "words": ("가공면", "절삭", "가공한 금속", "밀링")},
    "painted_metal": {"label": "도장 금속", "base": [0.76, 0.20, 0.16], "metal": 0.25, "rough": 0.16, "pattern": 3, "words": ("도장", "페인트", "칠한", "코팅")},
    "plastic": {"label": "플라스틱", "base": [0.58, 0.58, 0.55], "metal": 0.0, "rough": 0.5, "pattern": 0, "words": ("플라스틱", "수지")},
    "rubber": {"label": "고무", "base": [0.10, 0.10, 0.11], "metal": 0.0, "rough": 0.95, "pattern": 3, "words": ("고무",)},
    "glass": {"label": "유리(반사 표현)", "base": [0.45, 0.60, 0.66], "metal": 0.05, "rough": 0.04, "pattern": 0, "words": ("유리",)},
    "ceramic": {"label": "세라믹", "base": [0.68, 0.68, 0.65], "metal": 0.0, "rough": 0.2, "pattern": 0, "words": ("세라믹", "도자기")},
}
LIGHTS: dict[str, dict[str, object]] = {
    "studio": {"label": "스튜디오", "dir": [-0.5, 0.85, 0.55], "tint": [1.0, 1.0, 1.0], "exposure": 1.0, "words": ("스튜디오", "기본 조명")},
    "workshop": {"label": "작업장(위에서 차갑게)", "dir": [0.1, 1.0, 0.25], "tint": [0.92, 0.97, 1.05], "exposure": 1.05, "words": ("작업장", "공장", "형광등")},
    "soft": {"label": "부드러운 낮 조명", "dir": [-0.3, 0.7, 0.8], "tint": [1.04, 1.0, 0.94], "exposure": 1.12, "words": ("부드러운", "은은한", "낮 조명")},
}
DISPLAYS: dict[str, dict[str, object]] = {
    "real": {"label": "실물 보기", "words": ("실물",)},
    "analysis": {"label": "해석 보기(계산 값 색)", "words": ("해석 보기", "해석으로", "결과 색", "해석 색")},
    "overlay": {"label": "겹쳐 보기(실물+해석)", "words": ("겹쳐",)},
}


def public() -> dict[str, object]:
    strip = lambda d: {k: {kk: vv for kk, vv in v.items() if kk != "words"} for k, v in d.items()}
    return {"looks": strip(LOOKS), "lights": strip(LIGHTS), "displays": strip(DISPLAYS)}


def find(table: dict[str, dict[str, object]], text: str) -> str | None:
    for k, v in table.items():
        if k in text or any(w in text for w in v["words"]):          # type: ignore[union-attr]
            return k
    return None
