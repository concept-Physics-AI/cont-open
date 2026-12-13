"""FAB 화면 틀: 기본 물리 탐색(F01) · 내 작업(F02) · 고급 설정(F03).

대표 시안(F01~F03)의 구성을 따르되, 시안의 문구·수치·'완료' 표시는 실제 상태로 쓰지 않는다.
- 탐색 카드는 등록된 UI 참조 이미지(자산 폴더, 환경 변수 CONT_ASSETS_DIR)에서 온다. 이미지는 GPT가 만든 참조 이미지이며 ConT가 계산·생성한 결과가 아니다.
- 카드 상태는 세 가지로 갈라 보인다: 미리보기(이미지만) · 3D·4D(연결된 구조 도구가 있음) · 계산 가능(연결된 계산기가 있음). 도구 연결 목록에서만 정해진다.
- 내 작업의 저장 형식(cont-fab-workspace@1)은 기존 보드 저장 형식(cont-fab-selection@2)을 바꾸지 않는다. 기존 형식 파일은 읽어서 블록으로 놓을 수 있다.
- 아직 연결되지 않은 것(CSV 구조·단위 인식, AI 질문 전달, 공통 시간 재생, Physics 결과 배치)은 연결된 것처럼 보이지 않고 상태 문구로 밝힌다.
"""
from __future__ import annotations

import base64
import html
import json
import os
from pathlib import Path
from typing import Any, Iterable

from ..assets.files import asset_file
from ..assets.registry import AssetError, AssetRegistry
from .scene_js import SCENE_CSS, SCENE_HTML, SCENE_JS

WORKSPACE_FORMAT = "cont-fab-workspace"
WORKSPACE_VERSION = 1
# 탐색에 쓰는 분야 순서(시안 F01: 열·유동·힘과 변형·진동·파동). 운동·접촉은 시안에 없어 뒤에 따로 둔다
FIELD_ORDER = ("열전달", "유동·압력", "힘·변형", "진동", "파동", "운동·접촉")
FIELD_LABEL = {"열전달": "열", "유동·압력": "유동", "힘·변형": "힘과 변형", "진동": "진동", "파동": "파동", "운동·접촉": "운동·접촉"}
STATUS_LABEL = {"preview": "미리보기", "3d4d": "3D·4D", "calc": "계산 가능"}
STATUS_NOTE = {"preview": "참조 이미지만 있습니다. 회전·계산은 되지 않습니다.",
               "3d4d": "연결된 구조 도구로 3D·4D 구조를 볼 수 있습니다(이미지 자체는 아닙니다).",
               "calc": "연결된 계산기로 값을 구할 수 있습니다(이미지 자체가 계산하지는 않습니다)."}
DEFAULT_CONNECTED = ("structure.pipe", "structure.cup", "structure.beam", "calc.beam_deflection")


def connected_tools(env: dict[str, str] | None = None) -> frozenset[str]:
    """연결된 도구 목록. CONT_CONNECTED_TOOLS(쉼표 구분)가 있으면 그것, 없으면 Studio 서버와 같은 기본값."""
    env = os.environ if env is None else env
    raw = env.get("CONT_CONNECTED_TOOLS")
    if raw is not None:
        return frozenset(t.strip() for t in raw.split(",") if t.strip())
    try:
        from ..dialogue.serve_studio import CONNECTED_TOOLS
        return frozenset(CONNECTED_TOOLS)
    except Exception:                                                      # 서버 모듈이 없으면 같은 기본값
        return frozenset(DEFAULT_CONNECTED)


def card_status(tool_links: Iterable[str], connected: Iterable[str]) -> dict[str, Any]:
    """카드 상태 하나. 연결된 도구가 있을 때만 '3D·4D'/'계산 가능', 아니면 '미리보기'. 연결 안 된 도구는 따로 적는다."""
    conn = set(connected)
    live = [t for t in tool_links if t in conn]
    miss = [t for t in tool_links if t not in conn]
    level = "calc" if any(t.startswith("calc.") for t in live) else ("3d4d" if any(t.startswith("structure.") for t in live) else "preview")
    return {"level": level, "label": STATUS_LABEL[level], "note": STATUS_NOTE[level], "tools": live, "tools_not_connected": miss}


def _data_uri(path: Path, ctype: str) -> str:
    return f"data:{ctype};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _metadata_cards(conn: frozenset[str]) -> list[dict[str, Any]]:
    """등록부(이미지·제목·설명)가 없어도 탐색 목록은 남긴다. 저장소 설정(config/assets/ui42_v02.yaml)의 분야·현상 ID와 도구 연결만으로 만든다.
    제목·설명은 이미지 파일과 독립적인 설정 metadata에서 읽는다. 원본 패키지의 문구를 보존한다."""
    import yaml
    from ..assets.importer import CONFIG
    try:
        cfg = yaml.safe_load(Path(CONFIG).read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError):
        return []
    kinds = {k: v for k, v in (cfg.get("kinds") or {}).items() if v in ("explore_field", "phenomenon")}
    links = cfg.get("tool_links") or {}
    out: list[dict[str, Any]] = []
    for field, ids in (cfg.get("fields") or {}).items():
        for oid in ids or []:
            kind = kinds.get(str(oid)[:1])
            if not kind:
                continue
            md = (cfg.get("metadata") or {}).get(oid) or {}
            tl = [str(t) for t in (links.get(oid) or [])]
            out.append({"id": f"meta-{str(oid).lower()}", "oid": oid, "kind": kind, "field": field,
                        "title": md.get("title") or (field if kind == "explore_field" else f"{field} 현상 {oid}"),
                        "desc": md.get("description") or "설명 등록 전", "usage": md.get("usage") or "", "origin": "gpt_made", "from_gpt": True,
                        "counts_as_cont_generation": False, "tool_links": tl, "status": card_status(tl, conn), "img": "", "file": "none"})
    return sorted(out, key=lambda d: d["oid"])


def load_assets(assets_dir: str | os.PathLike[str] | None = None, connected: Iterable[str] | None = None) -> dict[str, Any]:
    """탐색 화면에 넣을 자산(분야 카드·현상 카드). 카드 정보(분야·현상·상태)와 이미지는 따로 다룬다.
    - 등록부가 없거나 못 읽으면 state='metadata': 이미지 없이 설정의 분야·현상 목록과 도구 상태만 보인다(목록을 비우지 않는다).
    - 등록부는 있는데 파일이 없거나 해시가 다르면 그 카드만 이미지 없이 상태(missing/changed)를 적는다. 다른 이미지로 대체하지 않는다.
    'status'는 도구가 이 코드에 연결되어 있는지(기능 지원)이다. 지금 서버가 살아 있는지는 화면이 따로 확인해 보인다."""
    root = assets_dir if assets_dir is not None else os.environ.get("CONT_ASSETS_DIR", "")
    conn = frozenset(connected) if connected is not None else connected_tools()

    def meta(note: str) -> dict[str, Any]:
        cards = _metadata_cards(conn)
        return {"state": "metadata" if cards else "none", "note": note, "assets": cards, "connected": sorted(conn)}

    if not root or not (Path(root) / "registry.json").is_file():
        return meta("참조 이미지 폴더가 지정되지 않았습니다(CONT_ASSETS_DIR). 참조 이미지 없이 분야·현상 목록과 상태만 보입니다.")
    try:
        reg = AssetRegistry(Path(root) / "registry.json", Path(root)).load()
    except (AssetError, ValueError, OSError) as ex:
        return meta(f"등록부를 읽지 못했습니다({ex}). 참조 이미지 없이 분야·현상 목록과 상태만 보입니다.")
    out: list[dict[str, Any]] = []
    bad = 0
    for a in sorted(reg.assets.values(), key=lambda x: x.asset_id):
        if a.kind not in ("explore_field", "phenomenon"):
            continue
        d: dict[str, Any] = {"id": a.asset_id, "oid": a.original_id, "kind": a.kind, "field": a.field, "title": a.title,
                             "desc": a.description, "usage": a.usage, "origin": a.origin, "from_gpt": a.origin == "gpt_made",
                             "counts_as_cont_generation": a.counts_as_cont_generation, "tool_links": list(a.tool_links),
                             "status": card_status(a.tool_links, conn), "img": "", "file": "ok"}
        try:
            p, ct = asset_file(reg, a.asset_id, "card")
            d["img"] = _data_uri(p, ct)
        except AssetError as ex:
            d["file"] = "changed" if str(ex).startswith("changed") else "missing"
            bad += 1
        out.append(d)
    return {"state": "ok" if not bad else "partial", "note": "" if not bad else f"{bad}장은 파일이 없거나 등록 때와 달라 이미지 없이 보입니다.",
            "assets": out, "connected": sorted(conn)}


def migrate_board_doc(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """기존 보드 저장 파일(cont-fab-selection@2, kind 없음)을 작업 블록 목록으로 바꾼다. 원본은 고치지 않는다.
    저장 당시의 지문을 '고정 버전'으로 적는다. 기존 보드 파일에는 저장 당시 본문이 없어 stored=None이다(화면은 '고정 본문 없음'으로 밝히고
    지금 카탈로그 결과로 대체하지 않는다). 최신 따라가기는 사용자가 켠다."""
    if not isinstance(doc, dict) or doc.get("format") != "cont-fab-selection" or not isinstance(doc.get("items"), list):
        raise ValueError("ConT FAB 구성 파일이 아닙니다")
    items = sorted(doc["items"], key=lambda x: ((x.get("layout") or {}).get("order") or 0))
    blocks = []
    for i, it in enumerate(items):
        prov = it.get("provenance") or {}
        blocks.append({"id": f"b{i + 1}", "kind": "item", "ref": it.get("key", ""), "label": (it.get("condition") or {}).get("label", ""),
                       "title": it.get("name", it.get("key", "")), "size": (it.get("layout") or {}).get("size", "M"), "order": i, "tab": "change",
                       "pin": {"fp": prov.get("fingerprint", ""), "run_id": it.get("run_id", ""), "stored": None}, "follow_latest": False})
    return blocks


def resolve_pin(block: dict[str, Any], current_fp: str) -> dict[str, Any]:
    """고정 버전 규칙. 기본: 저장한 지문을 유지하고 지금 지문과 다르면 '이전 결과'. 최신 따라가기를 켠 블록만 지문을 지금 것으로 옮긴다."""
    pin = dict(block.get("pin") or {})
    saved = pin.get("fp", "")
    if block.get("follow_latest"):
        return {"fp": current_fp, "stale": False, "followed": bool(saved and saved != current_fp)}
    return {"fp": saved, "stale": bool(saved and current_fp and saved != current_fp), "followed": False}


WS_CSS = SCENE_CSS + """
.wsn{position:sticky;top:40px;z-index:14;display:flex;align-items:center;gap:12px;min-height:56px;padding:6px 24px;background:#FAFAF7;border-bottom:1px solid #E2E7E7;flex-wrap:wrap}
.wsn .nm{font-size:18px;font-weight:600;color:#182C40;margin-right:8px}.wsn .nm small{font-weight:400;color:#596674;margin-left:8px;font-size:13px}
.wsn [role=tablist]{display:flex;gap:6px;flex-wrap:wrap}.wsn [role=tab]{height:44px;padding:0 18px;border-radius:22px;border:1px solid #E2E7E7;background:#fff;color:#182C40;font:inherit;font-size:15px;cursor:pointer}
.wsn [role=tab][aria-selected=true]{background:#397F83;border-color:#397F83;color:#fff;font-weight:600}
.wsn .st{margin-left:auto;font-size:13px;color:#596674}
.bdg.lv{border-style:dashed;margin-left:6px}.bdg.lv[data-live=ok]{border-color:#397F83;color:#2F6F73}.bdg.lv[data-live=fail]{border-color:#B3261E;color:#B3261E}.lost{margin:0;padding:10px 12px;border:1px dashed #A96F4F;border-radius:8px;color:#7a4a30;background:#FBF4EF;font-size:14px}
.ws,.ws *{box-sizing:border-box}body[data-tab=fx],body[data-tab=work]{background:#FAFAF7}.ws{max-width:none;margin:0;background:#FAFAF7;color:#182C40;font-size:15px;line-height:1.55;padding:20px 24px 96px}.ws[hidden]{display:none}
.ws button,.ws select,.ws input,.ws textarea{font:inherit}.ws button{min-height:40px;cursor:pointer}.ws button[disabled]{opacity:.5;cursor:not-allowed}
.ws button:focus-visible,.ws input:focus-visible,.ws select:focus-visible,.ws textarea:focus-visible,.ws summary:focus-visible,.wsn button:focus-visible{outline:2px solid #397F83;outline-offset:2px}
.ws h1{font-size:24px;font-weight:600;margin:0 0 4px}.ws .lead{color:#596674;margin:0 0 14px;max-width:70ch}
.ws .note{border:1px solid #E2E7E7;border-left:4px solid #A96F4F;background:#fff;border-radius:10px;padding:8px 12px;font-size:13.5px;color:#596674;margin:0 0 14px}
.fxbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:0 0 14px}.fxbar input[type=search]{flex:1;min-width:200px;height:44px;padding:0 14px;border:1px solid #E2E7E7;border-radius:12px;background:#fff}
.chips{display:flex;gap:6px;flex-wrap:wrap}.chips button{height:40px;padding:0 14px;border-radius:20px;border:1px solid #E2E7E7;background:#fff;color:#182C40}.chips button[aria-pressed=true]{border-color:#397F83;background:#E4F0F0;color:#1F5C60;font-weight:600}
.fgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}
.fcard{display:flex;flex-direction:column;border:1px solid #E2E7E7;border-radius:16px;background:#fff;overflow:hidden}.fcard.on{border-color:#397F83;box-shadow:0 0 0 1px #397F83}
.fcard .im{aspect-ratio:3/2;background:#EEF2F2;display:flex;align-items:center;justify-content:center;color:#596674;font-size:13px;padding:8px;text-align:center;border:0;width:100%;padding:0}.fcard .im img{width:100%;height:100%;object-fit:cover;display:block}
.fcard .im .ph{padding:12px}
.fcard .tx{padding:10px 12px 12px;display:flex;flex-direction:column;gap:4px;flex:1}.fcard h3{font-size:16px;font-weight:600;margin:0}.fcard p{font-size:13px;color:#596674;margin:0}
.bdg{display:inline-block;align-self:flex-start;font-size:12px;font-weight:600;border-radius:10px;padding:1px 9px;border:1px solid #E2E7E7;color:#596674;background:#F3F5F5}
.bdg.l-3d4d{border-color:#397F83;color:#1F5C60;background:#E4F0F0}.bdg.l-calc{border-color:#397F83;background:#397F83;color:#fff}
.fcard .ac{display:flex;gap:6px;margin-top:auto;padding-top:8px}.fcard .ac button{flex:1;height:44px;border-radius:10px;border:1px solid #182C40;background:#fff;color:#182C40;padding:0 8px}
.fcard .ac button.pri{background:#397F83;border-color:#397F83;color:#fff;font-weight:600}.fcard .ac button.in{background:#E4F0F0;color:#1F5C60;border-color:#397F83}
.ws h2{font-size:17px;font-weight:600;margin:20px 0 8px}.ws h2 small{font-weight:400;color:#596674;margin-left:8px;font-size:13px}
.tray{position:fixed;left:0;right:0;bottom:0;z-index:13;background:#182C40;color:#fff;display:flex;gap:12px;align-items:center;padding:10px 24px;min-height:64px;flex-wrap:wrap}
.tray[hidden]{display:none}.tray .tl{display:flex;gap:6px;flex:1;overflow-x:auto;min-width:0}.tray .tl span{flex:none;padding:4px 10px;border:1px solid #4A5D70;border-radius:16px;font-size:13px}
.tray button{height:44px;padding:0 18px;border-radius:10px;border:0;background:#fff;color:#182C40;font-weight:600}
.wk{display:grid;grid-template-columns:260px minmax(0,1fr) 300px;gap:16px;align-items:start}
.wk>section,.wk>aside{background:#fff;border:1px solid #E2E7E7;border-radius:16px;padding:14px}.wk h2{margin-top:0}
#fx-h{font-size:20px;margin:6px 0}#fx-note{font-size:12.5px;margin:0 0 8px;padding:4px 10px}.fcard .ac .add{width:auto;align-self:flex-start;min-width:0;min-height:36px;padding:0 12px;border:1px solid #126F73;color:#126F73;background:#fff;border-radius:999px;font-size:13px;cursor:pointer}.fcard .ac .add.in{background:#E8F3F2}main.ws{padding-bottom:96px}#wkp-l .mi{margin-bottom:6px;justify-content:space-between}.wk .mi em{flex:1;min-width:0}.wk .mi .sm{flex:none;font-size:12px}#wkp-l .mi em{font-style:normal;display:flex;flex-direction:column}#imp-d{margin:8px 0}#imp-d summary{cursor:pointer;font-size:13px;color:#52616C}
.wkh{display:flex;align-items:center;justify-content:space-between;gap:12px}#wk-edit{height:40px;padding:0 16px;border:1px solid #E2E7E7;border-radius:10px;background:#fff;font:inherit;cursor:pointer}
.rcard{border:1px solid #E2E7E7;border-radius:12px;background:#fff;padding:16px 20px;margin:8px 0;max-width:760px}.rcard .rt{display:flex;justify-content:space-between;align-items:center;gap:12px}.rcard h3{margin:0;font-size:16px}
.rcard .ropen{display:inline-flex;align-items:center;height:40px;padding:0 16px;border-radius:10px;background:#126F6F;color:#fff;text-decoration:none}.rcard .rlab{font-size:13px;color:#5a6b6b;margin-top:8px}.rcard .rval{font-size:30px;font-weight:700}.rcard .runit{font-size:16px;font-weight:600}.rcard .rm{font-size:13px;color:#5a6b6b;margin-top:4px}.rcard .rp{font-size:13px;font-weight:600;color:#126F6F;margin-top:10px;border-top:1px solid #E2E7E7;padding-top:8px}
.wsn .st{display:none}.wk .mat{display:flex;flex-direction:column;gap:8px}.wk .mi .ps{display:block;font-size:13px;color:#182C40;margin-top:2px}.wk .mi .pval{font-size:15px}.wk .mi{display:flex;gap:8px;align-items:center;border:1px solid #E2E7E7;border-radius:12px;padding:6px 8px;background:#FAFAF7}
.wk .mi img{width:44px;height:44px;border-radius:8px;object-fit:cover;flex:none;background:#EEF2F2}.wk .mi em{font-style:normal;font-size:13.5px;flex:1;min-width:0;overflow-wrap:anywhere}.wk .mi em small{display:block;color:#596674;font-size:12px}
.wk .mi button{height:40px;min-width:40px;border-radius:10px;border:1px solid #397F83;background:#fff;color:#1F5C60;padding:0 10px;font-size:13px}
.wk .sm{font-size:13px;color:#596674}.wk .stat{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;font-size:13px;margin:6px 0}.wk .stat dt{color:#596674}.wk .stat dd{margin:0}
.wk .ok{color:#1F5C60;font-weight:600}.wk .no{color:#A96F4F;font-weight:600}
.wtabs{display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap}.wtabs button{height:40px;padding:0 16px;border-radius:20px;border:1px solid #E2E7E7;background:#fff}.wtabs button[aria-selected=true]{background:#182C40;border-color:#182C40;color:#fff}
.cv{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:12px;min-height:240px;border:1px dashed #C9D2D2;border-radius:14px;padding:12px;background:#FAFAF7}
.cv .empty{grid-column:1/-1;color:#596674;align-self:center;text-align:center;padding:30px 10px}
.blk{border:1px solid #E2E7E7;border-radius:14px;background:#fff;display:flex;flex-direction:column;overflow:hidden;min-width:0}.blk.s-S{grid-column:span 4}.blk.s-M{grid-column:span 6}.blk.s-L{grid-column:span 12}
.blk.drag{outline:2px dashed #397F83}.blk .bh{display:flex;align-items:center;gap:6px;padding:6px 8px;border-bottom:1px solid #E2E7E7;flex-wrap:wrap}.blk .bh b{font-size:14px;flex:1;min-width:80px;overflow-wrap:anywhere}
.blk .bh button{height:36px;min-width:36px;padding:0 8px;border-radius:8px;border:1px solid #E2E7E7;background:#fff;font-size:12.5px}.blk .bh button[aria-pressed=true]{background:#E4F0F0;border-color:#397F83;color:#1F5C60}
.blk .bb{padding:8px;min-height:120px;display:flex;align-items:center;justify-content:center;background:#F3F5F5}.blk .bb img{width:100%;height:auto;display:block;border-radius:8px}.blk .bb svg{max-width:100%;height:auto}
.blk .bf{padding:6px 10px 8px;font-size:12.5px;color:#596674;display:flex;flex-direction:column;gap:3px}.blk .bf .stale{color:#A96F4F;font-weight:600}
.blk .bf label{display:flex;gap:6px;align-items:center;min-height:32px}.blk.fail{border-color:#A96F4F}.blk.fail .bb{color:#A96F4F;font-size:13px;text-align:center}
.wk textarea{width:100%;min-height:96px;border:1px solid #E2E7E7;border-radius:10px;padding:8px;resize:vertical;background:#fff}
.wk .acts{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}.wk .acts button,.wk .acts a{height:44px;padding:0 14px;border-radius:10px;border:1px solid #182C40;background:#fff;color:#182C40;display:inline-flex;align-items:center;text-decoration:none;font-size:14px}
.wk .acts .pri{background:#397F83;border-color:#397F83;color:#fff;font-weight:600}
.wk .ctxl{margin:6px 0 0;padding-left:18px;font-size:13px;color:#182C40}
.adv{margin-top:14px;border:1px solid #E2E7E7;border-radius:14px;background:#fff;padding:0}.adv>summary{cursor:pointer;padding:12px 16px;font-weight:600;min-height:44px;display:flex;align-items:center}
.adv .ab{padding:4px 16px 16px;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}.adv label{display:flex;flex-direction:column;font-size:13px;color:#596674;gap:2px}
.adv input,.adv select{height:44px;border:1px solid #E2E7E7;border-radius:10px;padding:0 10px;background:#fff;color:#182C40}.adv .fn{grid-column:1/-1;font-size:13px;color:#A96F4F}
.wsb{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:10px}.wsb button{height:44px;padding:0 16px;border-radius:10px;border:1px solid #182C40;background:#fff;color:#182C40}.wsb .pri{background:#397F83;border-color:#397F83;color:#fff;font-weight:600}
.wsb .msg{font-size:13px;color:#596674}.wsb input[type=file]{max-width:220px}
.ws dialog{border:0;border-radius:18px;padding:0;max-width:min(900px,96vw);width:96vw;box-shadow:0 20px 60px rgba(24,44,64,.35)}.ws dialog::backdrop{background:rgba(24,44,64,.5)}
.ws dialog .dh{display:flex;align-items:center;padding:10px 16px;border-bottom:1px solid #E2E7E7;gap:8px}.ws dialog .dh h3{margin:0;flex:1;font-size:17px}.ws dialog img{display:block;width:100%;max-height:70vh;object-fit:contain;background:#EEF2F2}
.ws dialog .di{padding:10px 16px 14px;font-size:14px;color:#596674}
body[data-tab=fx] .myfab,body[data-tab=work] .myfab{display:none}body[data-tab=fx],body[data-tab=work]{padding-bottom:0}
@media (max-width:1100px){.wk{grid-template-columns:1fr}.blk.s-S,.blk.s-M{grid-column:span 12}}
@media (max-width:600px){.ws{padding:14px 12px 96px}.wsn{padding:6px 12px}.fgrid{grid-template-columns:repeat(auto-fill,minmax(150px,1fr))}.cv{grid-template-columns:1fr}.blk.s-S,.blk.s-M,.blk.s-L{grid-column:auto}}
@media (prefers-reduced-motion:reduce){*{transition-duration:.01s!important;animation-duration:.01s!important}}
"""

WS_NAV = """<nav class="wsn" aria-label="FAB 화면"><span class="nm" hidden>ConT FAB</span>
<div role="tablist" aria-label="화면 고르기"><button type="button" role="tab" id="t-work" aria-controls="p-work" aria-selected="false" data-go="work">내 작업<span id="wn"></span></button>
<button type="button" role="tab" id="t-fx" aria-controls="p-fx" aria-selected="true" data-go="fx">탐색</button>
<button type="button" role="tab" id="t-cat" aria-controls="p-cat" aria-selected="false" data-go="cat">산업 카탈로그</button></div>
<span class="st" id="wst" role="status"></span></nav>"""

WS_HTML = """<main class="ws" id="p-fx" aria-labelledby="fx-h"><h1 id="fx-h">기본 물리 탐색</h1>
<p class="note" id="fx-note"></p>
<div class="fxbar"><input type="search" id="fx-q" aria-label="현상 찾기" placeholder="찾기: 대류, 보, 공진" autocomplete="off"><div class="chips" id="fx-chips" role="group" aria-label="분야"></div></div>
<h2>분야<small id="fx-fn"></small></h2><div class="fgrid" id="fx-fields"></div>
<h2 id="fx-ph">현상<small id="fx-pn"></small></h2><div class="fgrid" id="fx-list"></div><p class="sm" id="fx-none" hidden>맞는 현상이 없습니다. 찾는 말이나 분야를 바꿔 보세요.</p>
<dialog id="fx-zoom" aria-labelledby="zm-h"><div class="dh"><h3 id="zm-h"></h3><button type="button" id="zm-x">닫기</button></div><img id="zm-i" alt=""><div class="di" id="zm-t"></div></dialog>
</main>
<div class="tray" id="tray" hidden aria-label="담은 것"><b>담은 것 <span id="tray-n">0</span></b><div class="tl" id="tray-l"></div><button type="button" id="tray-go">내 작업으로 가기</button></div>
<main class="ws" id="p-work" aria-labelledby="wk-h" hidden><div class="wkh"><h1 id="wk-h">내 작업</h1><button type="button" id="wk-edit" aria-expanded="false" aria-controls="fscene">배치 편집</button></div>
<section id="wk-pj" aria-labelledby="wkp-h"><h2 id="wkp-h">프로젝트에 저장된 결과 <small id="wkp-n"></small></h2><div id="wkp-l" class="sm" role="status"></div><p class="sm" id="wk-proj" role="note">배치는 이 브라우저에, 고정한 결과는 프로젝트에 저장됩니다. <a id="wk-board" href="/fab/board">전체 관리 ›</a></p>
<details id="imp-d"><summary>이 브라우저 배치를 프로젝트로 가져오기</summary><div class="sm" id="imp"><button type="button" id="imp-go">이 브라우저 배치를 프로젝트 내 작업으로 가져오기</button><span id="imp-pv" role="status" aria-live="polite"></span></div></details></section>
<div id="scene-wrap">"""+SCENE_HTML+"""</div></main>"""

WS_JS = r"""
(function(){
var WD=JSON.parse(document.getElementById('ws-data').textContent),KEY='cont-fab-work',BOARD='cont-fab-mine';function impPj(){try{return new URLSearchParams(location.search).get('project')||sessionStorage.getItem('cont.project')||''}catch(e){return ''}}
function impLayout(){var t={};S.tray.forEach(function(i){if(A[i])t[i]=A[i].title});S.blocks.forEach(function(b){if(b.kind==='asset')t[b.ref]=b.title||b.ref});return {layout:{tray:S.tray.slice(),blocks:S.blocks.map(function(b){return {kind:b.kind,ref:b.ref,title:b.title,label:b.label,size:b.size}})},titles:t}}
function impPost(body){var pj=impPj();return fetch('/api/fab/board',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.assign({project:pj},body))}).then(function(r){return r.json().then(function(j){return {ok:r.ok,j:j}})})}
var impState=null;
function impStart(){var out=$('#imp-pv'),go=$('#imp-go');if(!impPj()){out.textContent=' 프로젝트가 열려 있지 않습니다. Studio에서 프로젝트를 연 뒤 다시 시도하세요.';return}
 if(impState){go.disabled=true;out.textContent=' 가져오는 중…';var L=impLayout();impPost({op:'import_local',confirm:true,layout:L.layout,titles:L.titles,expected_revision:impState.rev}).then(function(r){impState=null;go.disabled=false;go.textContent='이 브라우저 배치를 프로젝트 내 작업으로 가져오기';
  if(r.ok)pjList();if(r.ok)out.innerHTML=' 가져왔습니다(참조 이미지 '+r.j.added+'개 추가, 이미 있던 '+r.j.already_on_board+'개). 이 브라우저의 배치는 그대로 남아 있습니다. <a href="/fab/board?project='+encodeURIComponent(impPj())+'">프로젝트의 내 작업 보기</a>'+(r.j.catalog_items_kept_only_in_record?' · 산업 카탈로그 블록 '+r.j.catalog_items_kept_only_in_record+'개는 보존 기록에만 저장했습니다':'');
  else out.textContent=' 가져오지 못했습니다: '+(r.j.error||'오류')+' (완료로 표시하지 않습니다)'});return}
 var L0=impLayout();impPost({op:'import_preview',layout:L0.layout}).then(function(r){if(!r.ok){out.textContent=' '+(r.j.error||'미리보기를 만들지 못했습니다');return}
  fetch('/api/fab/board?project='+encodeURIComponent(impPj())).then(function(g){return g.json()}).then(function(g){impState={rev:g.revision};
   out.textContent=' 미리보기: 참조 이미지 '+r.j.assets+'개, 산업 카탈로그 블록 '+r.j.catalog_items+'개 · 확인하면 프로젝트에 저장합니다(원본은 지우지 않음). 한 번 더 누르면 가져옵니다.';go.textContent='확인하고 가져오기'})})}
function pjList(){var pj=impPj(),L=$('#wkp-l'),N=$('#wkp-n');if(!L)return;if(!pj){L.textContent='열린 프로젝트가 없습니다. Studio에서 프로젝트를 연 뒤 이곳에서 고정한 결과를 봅니다.';N.textContent='';return}
 fetch('/api/fab/board?project='+encodeURIComponent(pj),{cache:'no-store'}).then(function(r){return r.ok?r.json():Promise.reject()}).then(function(g){var its=g.items||[];N.textContent=its.length?'('+its.length+')':'';
  var card=function(it){var s=it.pin_summary;if(!s)return null;var val=(typeof s.value==='number')?'<div class="rlab">'+esc(s.label||'')+'</div><div class="rval">'+esc(String(Number(s.value.toPrecision(6))))+' <span class="runit">'+esc(s.unit||'')+'</span></div>':(s.label?'<div class="rval2">'+esc(s.label)+'</div>':'');return '<article class="rcard"><div class="rt"><h3>'+esc(it.pin_title||it.title)+'</h3>'+(it.open_url?'<a class="ropen" href="'+esc(it.open_url)+'">결과 열기</a>':'')+'</div>'+val+'<div class="rm">'+(typeof s.at_mm==='number'?'위치 '+esc(String(s.at_mm))+' mm · ':'')+'개정 '+esc(String(s.revision==null?'?':s.revision))+' · '+esc(s.kind||'')+'</div><div class="rp">고정됨</div></article>'};
  var psum=function(it){var s=it.pin_summary;if(!s)return '';var v=(typeof s.value==='number')?'<b class="pval">'+esc(s.label||'')+' '+esc(String(Number(s.value.toPrecision(6))))+' '+esc(s.unit||'')+'</b>'+(typeof s.at_mm==='number'?' <span class="pat">@ '+esc(String(s.at_mm))+' mm</span>':''):(s.label?'<b class="pval">'+esc(s.label)+'</b>':'');return '<span class="ps">'+v+' · 개정 '+esc(String(s.revision==null?'?':s.revision))+' · '+esc(s.kind||'')+'</span>'};
  if(its.some(function(x){return x.pin})&&!window.__initHash&&!window.__tabTouched&&document.body.dataset.tab==='fx')setTab('work');
  var hasPin=its.some(function(x){return x.pin});document.body.dataset.pins=hasPin?'1':'0';sceneShow(!hasPin||!!window.__editOn);
  L.innerHTML=its.length?its.map(function(it){var c=card(it);if(c)return c;return '<div class="mi"><em>'+esc(it.title)+'<small>'+(it.pin?'고정 참조':(it.kind==='asset'?'참조 이미지':'결과'))+'</small>'+psum(it)+'</em>'+(it.open_url?'<a href="'+esc(it.open_url)+'">'+(it.pin?'고정 내용 보기':'열기')+'</a>':'')+'</div>'}).join(''):'아직 프로젝트에 저장된 결과가 없습니다. Studio 계산 결과의 “FAB에 고정”으로 담을 수 있습니다.'}).catch(function(){L.textContent='프로젝트 결과를 불러오지 못했습니다(서버 연결 필요).';N.textContent=''})}
function sceneShow(on){var w=document.getElementById('scene-wrap'),b=document.getElementById('wk-edit');if(w)w.hidden=!on;if(b){b.setAttribute('aria-expanded',String(on));b.textContent=on?'배치 편집 닫기':'배치 편집'}}
document.addEventListener('click',function(e){if(e.target&&e.target.id==='wk-edit'){var w0=document.getElementById('scene-wrap');window.__editOn=!!(w0&&w0.hidden);sceneShow(window.__editOn)}if(e.target&&e.target.id==='imp-go')impStart();if(e.target&&e.target.closest&&e.target.closest('[data-go]'))window.__tabTouched=true});setTimeout(pjList,0);
try{var pj0=new URLSearchParams(location.search).get('project')||sessionStorage.getItem('cont.project');if(pj0){var a0=document.getElementById('wk-board');if(a0)a0.href='/fab/board?project='+encodeURIComponent(pj0)}}catch(e){}
var $=function(s,r){return (r||document).querySelector(s);},all=function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s));};
function esc(t){return String(t==null?'':t).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
var A={};WD.assets.forEach(function(a){A[a.id]=a;});
var S={tray:[],blocks:[],seq:0,vt:'structure',field:'',q:'',csv:null,adv:{material:'',thickness:'',tool:'',note:''},ai:'',drag:null};
function storeItems(){try{return JSON.parse(document.getElementById('store-data').textContent).items||[];}catch(e){return [];}}
function itemByKey(k){return storeItems().filter(function(x){return x.key===k;})[0];}
function sampleOf(it,l){var s=(it&&it.samples)||[],i=s.map(function(x){return x.label;}).indexOf(l);return s[i<0?0:i];}
function exactSample(it,l){var s=(it&&it.samples)||[];for(var i=0;i<s.length;i++){if(s[i].label===l)return s[i];}return null;}
function curFp(it,l){var s=exactSample(it,l);return (s&&s.prov&&s.prov.fp)||'';}
/* 고정 본문: 놓는 순간의 결과(본문·값·산출물 정보)를 블록에 함께 저장한다. 해시는 저장 뒤 내용이 달라졌는지 보는 무결성 확인용이며 보안 해시가 아니다. */
function h53(s){var a=0xdeadbeef,b=0x41c6ce57,c;for(var i=0;i<s.length;i++){c=s.charCodeAt(i);a=Math.imul(a^c,2654435761);b=Math.imul(b^c,1597334677);}a=Math.imul(a^(a>>>16),2246822507)^Math.imul(b^(b>>>13),3266489909);b=Math.imul(b^(b>>>16),2246822507)^Math.imul(a^(a>>>13),3266489909);return (4294967296*(2097151&b)+(a>>>0)).toString(16);}
function snap(it,l){var s=exactSample(it,l);if(!s)return null;return {sample:JSON.parse(JSON.stringify(s)),sha:h53(JSON.stringify(s)),at:new Date().toISOString()};}
function storedState(b){var st=(b.pin||{}).stored;if(!st||!st.sample)return 'none';var fp=((st.sample.prov||{}).fp)||'';if(st.sha!==h53(JSON.stringify(st.sample))||((b.pin||{}).fp&&fp!==b.pin.fp))return 'bad';return 'ok';}
function pinFor(x,lab){var prov=x.provenance||{},fp=prov.fingerprint||'',it=itemByKey(x.key),sn=(it&&fp&&curFp(it,lab)===fp)?snap(it,lab):null;return {fp:fp,run_id:x.run_id||'',stored:sn};}
function resolvePin(b,fp){var saved=(b.pin||{}).fp||'';if(b.follow_latest)return {fp:fp,stale:false,followed:!!(saved&&saved!==fp)};return {fp:saved,stale:!!(saved&&fp&&saved!==fp),followed:false};}
function say(t){$('#w-msg').textContent=t;}
function doc(){return {format:'cont-fab-workspace',version:1,saved_at:new Date().toISOString(),tray:S.tray.slice(),blocks:S.blocks.map(function(b){return JSON.parse(JSON.stringify(b));}),advanced:S.adv,csv:S.csv,ai_draft:S.ai};}
function load(d){if(!d||d.format!=='cont-fab-workspace'||!Array.isArray(d.blocks))return false;S.tray=(d.tray||[]).filter(function(i){return A[i];});S.blocks=d.blocks.filter(function(b){return b&&b.id&&b.kind;});S.seq=S.blocks.length+1;
S.blocks.forEach(function(b){var n=Number(String(b.id).replace(/\D/g,''));if(n>=S.seq)S.seq=n+1;});S.adv=Object.assign({material:'',thickness:'',tool:'',note:''},d.advanced||{});S.csv=d.csv||null;S.ai=d.ai_draft||'';return true;}
function persist(){try{localStorage.setItem(KEY,JSON.stringify(doc()));return true;}catch(e){return false;}}
function restore(){try{var t=localStorage.getItem(KEY);if(t)return load(JSON.parse(t));}catch(e){}return false;}
/* ---- 탐색 ---- */
var LIVE={s:'none'},LT={none:'서버 연결 필요',checking:'서버 확인 중',ok:'서버 연결됨',fail:'서버 응답 없음'};
function liveBadge(st){return st.level==='preview'?'':'<span class="bdg lv" data-live="'+LIVE.s+'" title="기능이 연결되어 있어도 지금 서버가 살아 있어야 계산할 수 있습니다">'+LT[LIVE.s]+'</span>';}
function probe(){var m=document.querySelector('.psw'),same=!!(m&&m.dataset.conn==='server'),base=String((WD.server&&WD.server.base)||'').replace(/\/+$/,'');if(!same&&!base){LIVE.s='none';return;}LIVE.s='checking';
fetch((same?'':base)+'/api/identity',{cache:'no-store'}).then(function(r){if(!r.ok)throw 0;return r.json();}).then(function(j){LIVE.s=(j&&typeof j==='object')?'ok':'fail';}).catch(function(){LIVE.s='fail';}).then(function(){if(window.__contMenu)window.__contMenu.set({conn:LIVE.s==='ok'?'server':(LIVE.s==='fail'?'fail':'static')});drawFx();drawWork();});}
function badge(st){return '<span class="bdg l-'+esc(st.level)+'" title="'+esc(st.note)+'">'+esc(st.label)+'</span>';}
function cardHtml(a,field){var im=a.img?'<img src="'+a.img+'" alt="'+esc(a.title)+' 참조 이미지" loading="lazy">':'<span class="ph">'+esc(a.file==='ok'||a.file==='none'?'참조 이미지 없음':'이미지 '+(a.file==='changed'?'파일이 등록 때와 다름':'파일 없음'))+'</span>';
var inT=S.tray.indexOf(a.id)>=0;
return '<article class="fcard'+(field&&S.field===a.field?' on':'')+'" data-id="'+esc(a.id)+'"><button type="button" class="im" data-zoom="'+esc(a.id)+'" aria-label="'+esc(a.title)+' 크게 보기">'+im+'</button><div class="tx"><h3>'+esc(FL(a.field,a.kind,a.title))+'</h3>'+badge(a.status)+liveBadge(a.status)+'<p>'+esc(a.desc||'')+'</p>'
+'<div class="ac">'+(field?'<button type="button" class="pri" data-field="'+esc(a.field)+'" aria-pressed="'+(S.field===a.field)+'">현상 보기</button>':'<button type="button" class="add'+(inT?' in':'')+'" data-tray="'+esc(a.id)+'" aria-label="'+esc(a.title)+(inT?' 담기 취소':' 내 작업에 담기')+'">'+(inT?'담음 ✓':'＋ 담기')+'</button>')+'</div></div></article>';}
var FLBL=WD.field_label||{};function FL(f,k,t){return k==='explore_field'?(FLBL[f]||t):t;}
function hit(a){var q=S.q.replace(/\s+/g,'').toLowerCase();if(!q)return true;return (a.title+a.field+(a.desc||'')+(FLBL[a.field]||'')).replace(/\s+/g,'').toLowerCase().indexOf(q)>=0;}
function drawFx(){var fields=WD.assets.filter(function(a){return a.kind==='explore_field';}),ph=WD.assets.filter(function(a){return a.kind==='phenomenon'&&hit(a)&&(!S.field||a.field===S.field);});
$('#fx-chips').innerHTML='<button type="button" data-field="" aria-pressed="'+(!S.field)+'">전체</button>'+WD.field_order.map(function(f){return '<button type="button" data-field="'+esc(f)+'" aria-pressed="'+(S.field===f)+'">'+esc(FLBL[f]||f)+'</button>';}).join('');
var ordered=WD.field_order.map(function(f){return fields.filter(function(a){return a.field===f;})[0];}).filter(Boolean);
$('#fx-fields').innerHTML=ordered.length?ordered.map(function(a){return cardHtml(a,true);}).join(''):'<p class="sm">분야 카드가 없습니다.</p>';
$('#fx-fn').textContent=ordered.length?'':'';
$('#fx-list').innerHTML=ph.map(function(a){return cardHtml(a,false);}).join('');$('#fx-none').hidden=!!ph.length||!WD.assets.length;$('#fx-pn').textContent=ph.length?ph.length+'개'+(S.field?' · '+(FLBL[S.field]||S.field):''):'';
var n=$('#fx-note');n.textContent=(WD.state!=='ok'?WD.note+' ':'')+'카드 이미지는 GPT가 만든 참조 이미지이며 ConT 계산·생성 결과가 아닙니다.';
drawTray();}
function drawTray(){var t=$('#tray');t.hidden=!S.tray.length||document.body.dataset.tab!=='fx';$('#tray-n').textContent=S.tray.length;$('#tray-l').innerHTML=S.tray.map(function(i){return '<span>'+esc(A[i].title)+'</span>';}).join('');$('#wn').textContent=S.blocks.length?' '+S.blocks.length:'';}
function toggleTray(id){var i=S.tray.indexOf(id);if(i<0){S.tray.push(id);var a=A[id];if(a&&!S.blocks.some(function(b){return b.kind==='asset'&&b.ref===id&&!(b.label||'');}))addBlock({kind:'asset',ref:a.id,title:a.title,label:''});}else S.tray.splice(i,1);persist();drawFx();drawWork();}   // 담으면 작업 화면에 바로 놓는다(별도 '놓기' 단계 없음)
/* ---- 내 작업 ---- */
function boardDoc(){try{var t=localStorage.getItem(BOARD);return t?JSON.parse(t):null;}catch(e){return null;}}
function drawMat(){var h='',inBlk=function(k,ref,label){return S.blocks.some(function(b){return b.kind===k&&b.ref===ref&&(b.label||'')===(label||'');});};
h+='<p class="sm">탐색에서 담은 이미지</p>';
h+=S.tray.length?S.tray.map(function(i){var a=A[i];return '<div class="mi">'+(a.img?'<img src="'+a.img+'" alt="">':'<img alt="">')+'<em>'+esc(a.title)+'<small>'+esc(a.status.label)+' · 참조 이미지</small></em><span class="sm">'+(S.blocks.some(function(b){return b.kind==='asset'&&b.ref===i;})?'작업 화면에 있음':'')+'</span>'+(S.blocks.some(function(b){return b.kind==='asset'&&b.ref===i;})?'':'<button type="button" data-place="asset:'+esc(i)+'" aria-label="'+esc(a.title)+' 작업 화면에 놓기">작업 화면에 추가</button>')+'</div>';}).join(''):'<p class="sm">없음. “기본 물리 탐색”에서 담아 오세요.</p>';
var bd=boardDoc(),its=[];try{if(bd)its=(bd.items||[]);}catch(e){}
h+='<p class="sm" style="margin-top:8px">저장해 둔 FAB 결과(산업 카탈로그 보드, 이 브라우저)</p>';
h+=its.length?its.map(function(x,i){var lab=(x.condition||{}).label||'';return '<div class="mi"><img alt=""><em>'+esc(x.name||x.key)+'<small>'+esc(lab)+'</small></em><button type="button" data-place="item:'+i+'" aria-label="'+esc(x.name||x.key)+' 작업 화면에 놓기">놓기</button></div>';}).join(''):'<p class="sm">저장된 보드가 없습니다. “산업 카탈로그”의 구성 화면에서 저장하면 여기에 보입니다.</p>';
$('#mat').innerHTML=h;}
function addBlock(spec){var b=Object.assign({id:'b'+(S.seq++),size:'M',order:S.blocks.length,tab:S.vt,follow_latest:false},spec);S.blocks.push(b);S.vt=b.tab;persist();drawWork();}
function place(ref){var p=ref.split(':');if(p[0]==='asset'){var a=A[p[1]];if(!a)return;addBlock({kind:'asset',ref:a.id,title:a.title,label:''});}
else if(p[0]==='item'){var bd=boardDoc(),x=bd&&bd.items&&bd.items[Number(p[1])];if(!x)return;var prov=x.provenance||{};addBlock({kind:'item',ref:x.key,label:(x.condition||{}).label||'',title:x.name||x.key,size:(x.layout||{}).size||'M',tab:'change',pin:pinFor(x,(x.condition||{}).label||'')});}}
function blockInner(b){
if(b.kind==='asset'){var a=A[b.ref];if(!a)throw new Error('자산 없음');return {body:a.img?'<img src="'+a.img+'" alt="'+esc(a.title)+' 참조 이미지">':'이미지 없음('+esc(a.file)+')',foot:'<span>'+esc(a.status.label)+' · GPT가 만든 참조 이미지(계산 결과 아님)</span>'};}
if(b.kind==='item'){var it=itemByKey(b.ref),pin=b.pin||{},cur=exactSample(it,b.label),cfp=(cur&&cur.prov&&cur.prov.fp)||'',ck='<label><input type="checkbox" data-follow="'+esc(b.id)+'"'+(b.follow_latest?' checked':'')+'> 최신 결과 따라가기(기본은 고정)</label>',lab='<span>'+esc(b.label||'')+'</span>';
if(b.follow_latest){if(!it)throw new Error('이 화면의 카탈로그에 없는 항목: '+b.ref);
return {body:cur?cur.html:'<p class="lost" role="status">지금 카탈로그에 이 조건('+esc(b.label||'')+')의 결과가 없습니다. 다른 조건으로 대체하지 않습니다.</p>',foot:lab+'<span class="stale" data-pin="follow">고정 아님 · 최신 결과를 따라가는 중'+(cfp?' '+esc(cfp):'')+'</span>'+ck};}
var so=storedState(b);
if(so==='ok'){var sm=pin.stored.sample;return {body:sm.html||'미리보기 없음',foot:lab+'<span data-pin="stored">고정 버전 '+esc(pin.fp)+' · 저장 당시 본문'+(cfp&&cfp!==pin.fp?' · 지금 카탈로그 결과('+esc(cfp)+')와 다릅니다(이 블록은 저장 당시 본문을 보여 줍니다)':'')+'</span>'+ck};}
if(so==='bad')return {body:'<p class="lost" role="alert" data-pin="bad">저장 결과를 불러올 수 없음 — 보존된 본문이 저장 때와 다릅니다. 지금 카탈로그 결과로 바꿔 보여 주지 않습니다.</p>',foot:lab+'<span class="stale" data-pin="bad">고정 버전 '+esc(pin.fp)+' · 본문 확인 실패</span>'+ck};
return {body:'<p class="lost" role="status" data-pin="none">고정 본문 없음 — 저장 당시 본문이 함께 보존되어 있지 않습니다(지문 '+esc(pin.fp||'없음')+'만 남아 있음). 결과를 복원했다고 볼 수 없고, 지금 카탈로그 결과로 대체하지 않습니다.</p>',foot:lab+'<span class="stale" data-pin="none">고정 본문 없음</span>'+(cur?'<button type="button" data-repin="'+esc(b.id)+'">지금 결과로 새로 고정</button>':'')+ck};}
throw new Error('알 수 없는 블록 종류: '+b.kind);}
function blockHtml(b){var inner;try{inner=blockInner(b);}catch(e){return '<article class="blk fail s-'+esc(b.size)+'" role="listitem" data-id="'+esc(b.id)+'"><div class="bh"><b>'+esc(b.title||b.ref)+'</b>'+ctl(b)+'</div><div class="bb" role="alert">이 블록을 표시하지 못했습니다: '+esc(e.message)+'<br>다른 블록은 그대로 보입니다.</div></article>';}
return '<article class="blk s-'+esc(b.size)+'" role="listitem" draggable="true" data-id="'+esc(b.id)+'"><div class="bh"><b>'+esc(b.title||b.ref)+'</b>'+ctl(b)+'</div><div class="bb">'+inner.body+'</div><div class="bf">'+inner.foot+'</div></article>';}
function ctl(b){return '<button type="button" data-mv="-1:'+esc(b.id)+'" aria-label="앞으로">◀</button><button type="button" data-mv="1:'+esc(b.id)+'" aria-label="뒤로">▶</button>'+['S','M','L'].map(function(z){return '<button type="button" data-sz="'+z+':'+esc(b.id)+'" aria-pressed="'+(b.size===z)+'" aria-label="크기 '+z+'">'+z+'</button>';}).join('')+'<button type="button" data-rm="'+esc(b.id)+'" aria-label="블록 빼기">×</button>';}
function visible(){return S.blocks.filter(function(b){return (b.tab||'structure')===S.vt;}).sort(function(a,b){return a.order-b.order;});}
function drawWork(){drawMat();var v=visible(),cv=$('#cv');cv.innerHTML=v.length?v.map(blockHtml).join(''):'<p class="empty">이 보기(“'+({structure:'구조',change:'변화',compare:'비교'}[S.vt])+'”)에는 아직 블록이 없습니다. 왼쪽 자료에서 “놓기”를 누르세요.</p>';
all('.wtabs [role=tab]').forEach(function(x){x.setAttribute('aria-selected',String(x.dataset.vt===S.vt));});
$('#ai-ctx').innerHTML=S.blocks.length?S.blocks.map(function(b){return '<li>'+esc(b.title||b.ref)+(b.kind==='asset'?' (참조 이미지)':' (FAB 결과)')+'</li>';}).join(''):'<li>블록 없음 — 질문만 보냅니다</li>';
$('#ai-q').value=S.ai;$('#ai-st').textContent=WD.studio_url?'질문과 선택한 자료가 서버에 초안으로 저장되고 Studio 입력칸에 채워집니다. 보내기는 Studio에서 직접 누릅니다(여기서는 모델을 호출하지 않습니다).':'Studio 주소가 설정되지 않아 보낼 수 없습니다. 질문 초안을 복사해 붙여 넣을 수 있습니다.';
var st=$('#csv-st'),c=S.csv;st.innerHTML=c?'<dt>올림</dt><dd class="ok">완료 · '+esc(c.name)+' (머리글 '+c.columns.length+'개)</dd><dt>구조 인식</dt><dd class="no">미연결</dd><dt>단위 인식</dt><dd class="no">미확인</dd>':'<dt>올림</dt><dd>없음</dd><dt>구조·단위 인식</dt><dd class="no">미연결</dd>';
if(window.__wsDraw)try{window.__wsDraw()}catch(e){}$('#adv-mat').value=S.adv.material;$('#adv-th').value=S.adv.thickness;$('#adv-tool').value=S.adv.tool;$('#adv-note').value=S.adv.note;drawTray();}
function move(id,d){var v=visible(),i=v.map(function(b){return b.id;}).indexOf(id),j=i+d;if(i<0||j<0||j>=v.length)return;var t=v[i].order;v[i].order=v[j].order;v[j].order=t;if(v[i].order===v[j].order){v[i].order=j;v[j].order=i;}persist();drawWork();}
function setTab(t){var tabs=['fx','work','cat'];document.body.dataset.tab=t;tabs.forEach(function(x){var p=$(x==='cat'?'#p-cat':'#p-'+x);if(p)p.hidden=x!==t;var b=$('#t-'+x);if(b)b.setAttribute('aria-selected',String(x===t));});
if(t==='work'){drawWork();}if(t==='fx')drawFx();drawTray();window.scrollTo(0,0);try{history.replaceState(null,'','#'+t);}catch(e){}}
document.addEventListener('click',function(e){var t=e.target.closest('button,[data-go]');if(!t)return;
if(t.dataset.go){setTab(t.dataset.go);return;}
if(t.id==='tray-go'){setTab('work');return;}
if(t.dataset.field!==undefined&&t.closest('#p-fx')){S.field=(S.field===t.dataset.field&&t.closest('#fx-fields'))?'':t.dataset.field;drawFx();return;}
if(t.dataset.tray){toggleTray(t.dataset.tray);return;}
if(t.dataset.zoom){var a=A[t.dataset.zoom];$('#zm-h').textContent=a.title+' · '+a.status.label;var im=$('#zm-i');if(a.img){im.src=a.img;im.alt=a.title+' 참조 이미지';im.hidden=false;}else{im.removeAttribute('src');im.hidden=true;}$('#zm-t').textContent=(a.desc||'')+' '+a.status.note+' (GPT가 만든 참조 이미지, ConT 생성·계산 결과 아님)';$('#fx-zoom').showModal();return;}
if(t.id==='zm-x'){$('#fx-zoom').close();return;}
if(t.dataset.vt){S.vt=t.dataset.vt;drawWork();return;}
if(t.dataset.place){place(t.dataset.place);return;}
if(t.dataset.mv){var p=t.dataset.mv.split(':');move(p[1],Number(p[0]));return;}
if(t.dataset.sz){var q=t.dataset.sz.split(':');S.blocks.forEach(function(b){if(b.id===q[1])b.size=q[0];});persist();drawWork();return;}
if(t.dataset.repin){S.blocks.forEach(function(b){if(b.id===t.dataset.repin){var it=itemByKey(b.ref),sn=it&&snap(it,b.label);if(sn){b.pin={fp:(sn.sample.prov||{}).fp||'',run_id:(b.pin||{}).run_id||'',stored:sn};b.follow_latest=false;}}});persist();drawWork();return;}
if(t.dataset.rm){S.blocks=S.blocks.filter(function(b){return b.id!==t.dataset.rm;});persist();drawWork();return;}
if(t.id==='w-save'){say(persist()?'저장했습니다. 이 브라우저에서 다시 열면 그대로 이어집니다.':'이 화면에서는 브라우저에 저장할 수 없습니다. 내려받기를 쓰세요.');return;}
if(t.id==='w-dl'){var o=doc(),a2=document.createElement('a');a2.href=URL.createObjectURL(new Blob([JSON.stringify(o,null,2)],{type:'application/json'}));a2.download='my-work.json';document.body.appendChild(a2);a2.click();a2.remove();window.__lastWorkspace=o;say('파일로 내려받았습니다.');return;}
if(t.id==='ai-send'){if(!WD.studio_url){say('Studio 주소가 설정되지 않았습니다.');return;}var q=$('#ai-q').value.trim();if(!q){say('질문을 입력하세요.');return;}var pj=impPj(),refs=S.blocks.filter(function(b){return b.kind==='asset';}).map(function(b){return {kind:'asset',id:b.ref};}),body={text:q.slice(0,600),refs:refs};if(pj)body.project=pj;
fetch('/api/draft',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(r){return r.json().then(function(j){return {ok:r.ok,j:j};});}).then(function(x){if(!x.ok){say(x.j.error||'질문 초안을 만들지 못했습니다.');return;}var u=WD.studio_url+(WD.studio_url.indexOf('?')<0?'?':'&')+'draft='+encodeURIComponent(x.j.draft_id);if(pj)u+='&project='+encodeURIComponent(pj);location.href=u;}).catch(function(){say('서버에 연결하지 못했습니다. 질문은 그대로 남아 있습니다.');});return;}
if(t.id==='ai-copy'){var txt=$('#ai-q').value+'\n\n[함께 보낼 블록]\n'+S.blocks.map(function(b){return '- '+(b.title||b.ref);}).join('\n');try{navigator.clipboard.writeText(txt);say('질문 초안을 복사했습니다.');}catch(x){say('복사하지 못했습니다. 직접 선택해 복사하세요.');}return;}});
document.addEventListener('change',function(e){var t=e.target;
if(t.dataset&&t.dataset.follow){S.blocks.forEach(function(b){if(b.id===t.dataset.follow){b.follow_latest=t.checked;}});persist();drawWork();return;}
if(t.id==='csv-f'&&t.files&&t.files[0]){var f=t.files[0],r=new FileReader();r.onload=function(){var line=String(r.result).split(/\r?\n/)[0]||'',cols=line.split(/[,\t]/).map(function(x){return x.trim();}).filter(Boolean);S.csv={name:f.name,columns:cols};persist();drawWork();};r.onerror=function(){say('파일을 읽지 못했습니다.');};r.readAsText(f.slice(0,4096));return;}
if(t.id==='w-file'&&t.files&&t.files[0]){var r2=new FileReader();r2.onload=function(){try{var d=JSON.parse(r2.result);if(d&&d.format==='cont-fab-selection'&&d.items){var base=S.blocks.length;(d.items||[]).sort(function(a,b){return ((a.layout||{}).order||0)-((b.layout||{}).order||0);}).forEach(function(x){var pv=x.provenance||{};addBlock({kind:'item',ref:x.key,label:(x.condition||{}).label||'',title:x.name||x.key,size:(x.layout||{}).size||'M',tab:'change',pin:pinFor(x,(x.condition||{}).label||'')});});say('기존 FAB 구성 파일을 블록 '+(S.blocks.length-base)+'개로 놓았습니다(원본 파일은 그대로).');}
else if(load(d)){persist();drawWork();drawFx();say('작업 파일을 열었습니다.');}else say('ConT FAB 작업 파일이 아닙니다.');}catch(x){say('파일을 읽지 못했습니다: JSON이 아닙니다.');}};r2.readAsText(t.files[0]);return;}
if(t.id==='adv-tool'){S.adv.tool=t.value;persist();}});
document.addEventListener('input',function(e){var t=e.target;if(t.id==='fx-q'){S.q=t.value;drawFx();return;}if(t.id==='ai-q'){S.ai=t.value;persist();return;}
var m={'adv-mat':'material','adv-th':'thickness','adv-note':'note'};if(m[t.id]){S.adv[m[t.id]]=t.value;persist();}});
document.addEventListener('dragstart',function(e){var b=e.target.closest&&e.target.closest('.blk[draggable]');if(b){S.drag=b.dataset.id;b.classList.add('drag');}});
document.addEventListener('dragend',function(e){all('.blk.drag').forEach(function(x){x.classList.remove('drag');});S.drag=null;});
document.addEventListener('dragover',function(e){if(S.drag&&e.target.closest&&e.target.closest('.blk'))e.preventDefault();});
document.addEventListener('drop',function(e){var b=e.target.closest&&e.target.closest('.blk');if(!S.drag||!b||b.dataset.id===S.drag)return;e.preventDefault();var a=S.blocks.filter(function(x){return x.id===S.drag;})[0],c=S.blocks.filter(function(x){return x.id===b.dataset.id;})[0];if(a&&c){var t=a.order;a.order=c.order;c.order=t;persist();drawWork();}});
restore();$('#wst').textContent=(WD.state==='none'||WD.state==='metadata')?'참조 이미지 없음 · 카드 '+WD.assets.length+'장':(WD.assets.length+'장의 참조 이미지');probe();
window.__initHash=location.hash||'';var h=(location.hash||'').replace('#','');setTab(h==='work'||h==='cat'?h:'fx');
window.__ws={state:function(){return JSON.parse(JSON.stringify(S));},doc:doc,load:load,resolvePin:resolvePin,place:place,assets:function(){return WD.assets.slice();},mutate:function(fn){fn(S);persist();drawWork();},onDraw:function(f){window.__wsDraw=f;}};
})();
"""


def workspace_blob(assets: dict[str, Any], studio_url: str = "") -> str:
    data = {"state": assets["state"], "note": assets["note"], "assets": assets["assets"], "connected": assets["connected"], "server": {"base": os.environ.get("CONT_STUDIO_SERVER_URL", "").strip().rstrip("/")},
            "field_order": list(FIELD_ORDER), "field_label": FIELD_LABEL, "studio_url": studio_url, "physics_api": os.environ.get("CONT_PHYSICS_API", "/physics-api").rstrip("/"), "physics_ui": os.environ.get("CONT_PHYSICS_UI", "/physics").rstrip("/")}
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def wrap_page(body: str, assets: dict[str, Any] | None = None) -> str:
    """고르기 화면(body) 앞뒤에 새 틀을 단다. 기존 진열대·구성 창은 '산업 카탈로그' 탭 안에 그대로 들어간다."""
    assets = assets if assets is not None else load_assets()
    studio = os.environ.get("CONT_STUDIO_URL", "")
    if '<header class="top">' not in body or '</div>\n<dialog id="detail"' not in body:
        raise ValueError("unexpected FAB page layout")
    body = body.replace('<header class="top">', WS_NAV + WS_HTML + '<div id="p-cat" hidden><header class="top">', 1)
    body = body.replace('</div>\n<dialog id="detail"', '</div></div>\n<dialog id="detail"', 1)
    return body + f'\n<script type="application/json" id="ws-data">{workspace_blob(assets, studio)}</script><script>{WS_JS}</script><script>{SCENE_JS}</script>'
