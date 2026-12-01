"""분류(taxonomy)·능력(capabilities)·현재 능력표의 정합성 시험.

정의(taxonomy)와 선언(capabilities)에 설치·검증 상태가 섞이지 않는지, 참조가 끊어지지 않는지, 문서가 낡은 역할 문구를 현재 결정처럼 쓰지 않는지,
적층 열 능력의 '제품 미연결' 표기가 src 안의 실제 import 현황과 같은지를 본다. 이 시험은 계산·화면 동작을 바꾸지 않는다.
"""
from __future__ import annotations

import ast
import csv
import glob
import importlib.util
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
COUNTS = {"PHY": 33, "MATH": 26, "GEN": 12, "NUM": 8, "OBS": 8}
STATUS_KEY = re.compile(r"(?i)(install|valid|verif|avail|ready|status|state|설치|가용|검증|인수)")
STATUS_KEY_EXACT = re.compile(r"(?i)^(installed|installation|install_state|available|validated|validation|verified|ready|enabled|real|weights_present|runtime_state)$")
TAX_KEYS = {"id", "axis", "name", "scope", "aliases", "refs", "note", "origin"}
CAP_KEYS = {"id", "title", "taxonomy", "code", "inputs", "outputs", "supported_range", "provider_modes_source", "not_supported", "scope_ref",
            "provider_config_refs", "connection_note", "src_callers", "src_callers_sample"}
HISTORY_MARK = ("이력", "2026-11-25", "당시", "과거", "이전")


def _yaml(rel):
    return yaml.safe_load((ROOT / rel).read_text(encoding="utf-8"))


def taxonomy():
    return _yaml("config/models/taxonomy.yaml")


def capabilities():
    caps = []
    for f in sorted(glob.glob(str(ROOT / "config/models/capabilities/*.yaml"))):
        caps += yaml.safe_load(Path(f).read_text(encoding="utf-8"))["capabilities"]
    return caps


def _all_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _all_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _all_keys(v)


# ---- src import 현황(AST) -----------------------------------------------------------------------------------------
def src_callers(module: str, symbols: list[str]) -> list[str]:
    """src 안에서 module(또는 그 symbols)을 직접 import해 쓰는 파일. 자기 자신은 제외한다."""
    parent, last = module.rsplit(".", 1)
    own = SRC.joinpath(*module.split(".")).with_suffix(".py")
    out = []
    for p in sorted(SRC.rglob("*.py")):
        if p == own:
            continue
        rel = p.relative_to(SRC).with_suffix("")
        parts = list(rel.parts)
        is_pkg = parts[-1] == "__init__"
        base = parts[:-1] if is_pkg else parts[:-1]
        tree = ast.parse(p.read_text(encoding="utf-8"))
        aliases: set[str] = set()
        used = False
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    if a.name == module:
                        aliases.add(a.asname or a.name)
                        used = used or not symbols
            elif isinstance(n, ast.ImportFrom):
                mod = n.module or ""
                if n.level:
                    b = base[:len(base) - (n.level - 1)] if n.level > 1 else base
                    mod = ".".join(list(b) + ([mod] if mod else []))
                names = [a.name for a in n.names]
                if mod == module:
                    if not symbols or "*" in names or set(names) & set(symbols):
                        used = True
                elif mod == parent:
                    for a in n.names:
                        if a.name == last:
                            aliases.add(a.asname or last)
                            used = used or not symbols
                        elif a.name in symbols:
                            used = True
        if aliases and symbols and not used:
            used = any(isinstance(n, ast.Attribute) and n.attr in symbols and isinstance(n.value, ast.Name) and n.value.id in aliases
                       for n in ast.walk(tree))
        if used:
            out.append(p.relative_to(ROOT).as_posix())
    return out


def _module_symbols(module: str) -> set[str]:
    path = SRC.joinpath(*module.split(".")).with_suffix(".py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, ast.Assign):
            names.update(t.id for t in n.targets if isinstance(t, ast.Name))
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            names.add(n.target.id)
        elif isinstance(n, ast.ImportFrom):
            names.update(a.asname or a.name for a in n.names)
    return names


# ---- taxonomy --------------------------------------------------------------------------------------------------
def test_taxonomy_has_87_items_by_axis_and_unique_ids():
    t = taxonomy()
    items = t["items"]
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids)), "분류 ID 중복"
    assert len(ids) == 87
    by_axis = {ax: [i for i in items if i["axis"] == ax] for ax in COUNTS}
    assert {ax: len(v) for ax, v in by_axis.items()} == COUNTS
    assert t["counts_not_model_counts"] == COUNTS
    for ax, rows in by_axis.items():
        assert [i["id"] for i in rows] == [f"{ax}-{n:02d}" for n in range(1, COUNTS[ax] + 1)], f"{ax} 번호가 순서대로 비어 있지 않아야 합니다"


def test_taxonomy_header_states_formula_and_not_a_model_count():
    head = (ROOT / "config/models/taxonomy.yaml").read_text(encoding="utf-8").split("schema_version:")[0]
    assert "71" in head and "79" in head and "87" in head and "독립 모형 87개" in head and "구현 87개" in head
    assert "오기로 단정하지 않는다" in head, "79를 오기로 단정하지 않습니다(산식: 71+수치 8=79, +관측·검증 8=87)"
    assert COUNTS["PHY"] + COUNTS["MATH"] + COUNTS["GEN"] == 71 and 71 + COUNTS["NUM"] == 79 and 79 + COUNTS["OBS"] == 87


def test_taxonomy_refs_exist_symmetric_and_no_self_reference():
    items = {i["id"]: i for i in taxonomy()["items"]}
    for i in items.values():
        for r in i["refs"]:
            assert r in items, f"{i['id']}: 없는 분류 참조 {r}"
            assert r != i["id"], f"{i['id']}: 자기 참조"
            assert i["id"] in items[r]["refs"], f"{i['id']}→{r}: 참조가 대칭이 아닙니다"
        assert len(i["refs"]) == len(set(i["refs"]))


def test_taxonomy_has_definitions_only_no_status_keys():
    items = taxonomy()["items"]
    for i in items:
        assert set(i) <= TAX_KEYS, f"{i['id']}: 허용되지 않은 키 {sorted(set(i) - TAX_KEYS)}"
        assert {"id", "axis", "name", "scope", "aliases", "refs"} <= set(i)
    top = taxonomy()
    bad = [k for k in _all_keys({k: v for k, v in top.items() if k != "items"}) if STATUS_KEY.search(k)]
    assert not bad, f"taxonomy 최상위에 상태 키 금지: {bad}"
    assert not [k for it in items for k in it if STATUS_KEY.search(k)]


def test_hyperelastic_is_primary_phy03_with_phy04_reference():
    items = {i["id"]: i for i in taxonomy()["items"]}
    assert "PHY-04" in items["PHY-03"]["refs"] and "PHY-03" in items["PHY-04"]["refs"]
    assert "초탄성" in items["PHY-03"]["note"] and "PHY-03" in items["PHY-04"]["note"]


def crosswalk():
    text = (ROOT / "docs/model_taxonomy_crosswalk.md").read_text(encoding="utf-8")
    lines = [l for l in text.splitlines() if l.startswith("| ")]
    cols = [c.strip() for c in lines[0].strip("|").split("|")]
    rows = [dict(zip(cols, [c.strip() for c in l.strip("|").split("|")])) for l in lines[1:]]
    return text, cols, rows


def test_aliases_keep_original_numbers_and_match_crosswalk():
    items = {i["id"]: i for i in taxonomy()["items"]}
    assert items["PHY-10"]["aliases"] == ["P10"] and items["MATH-03"]["aliases"] == ["M03"] and items["GEN-06"]["aliases"] == ["G06"]
    assert items["NUM-01"]["aliases"] == ["수치해법 표 1"] and items["OBS-01"]["aliases"] == []
    _, _, rows = crosswalk()
    assert [r["분류ID"] for r in rows] == [i["id"] for i in taxonomy()["items"]]
    for r in rows:
        a = items[r["분류ID"]]["aliases"]
        assert (r["첨부ID"] in a) or (r["분류축"] == "OBS" and not a)


# ---- crosswalk 참고 자료 ----------------------------------------------------------------------------------------
def test_crosswalk_two_axes_sha_types_and_no_private_paths():
    text, cols, rows = crosswalk()
    assert not (ROOT / "docs/model_taxonomy_crosswalk.csv").exists(), "참고 자료는 하나만 둡니다"
    for c in ("근거 상태", "근거 유형", "근거 SHA", "대조한 SHA(자료 기준)", "확인 범위", "실행 상태"):
        assert c in cols, c
    assert "코드검토기준" not in cols and "이번실행" not in cols
    assert "이 표는 실행 통과 증거가 아니다" in text and "실행 원장" in text
    assert len(rows) == 87
    es_ok = {"확인된 근거 있음", "이번에 확인하지 않음", "명시한 조사 범위에서 없음 확인"}
    ex_words = ("지원·가용", "구현 있으나 미연결", "환경 미가용", "요청 조건 미지원", "확인 불가")
    base = "b3d03c54b7a4"
    for r in rows:
        assert r["근거 상태"] in es_ok, r["분류ID"]
        assert any(w in r["실행 상태"] for w in ex_words), r["분류ID"]
        if r["근거 상태"] == "이번에 확인하지 않음":
            assert "미지원" not in r["실행 상태"] and r["실행 상태"].startswith("확인 불가"), f"{r['분류ID']}: 확인하지 않음을 미지원으로 쓰지 않습니다"
            assert "없음을 확인한 것이 아님" in r["확인 범위"]
        if r["근거 상태"] == "명시한 조사 범위에서 없음 확인":
            assert "501762cc9b14" in r["근거 SHA"] and "검색" in r["확인 범위"], f"{r['분류ID']}: 없음 확인에는 저장소·SHA·검색 범위를 적습니다"
        if r["근거 상태"] == "확인된 근거 있음":
            assert r["근거 유형"] != "—" and re.search(r"`[0-9a-f]{12}`", r["근거 SHA"])
            if "자료 기재" in r["근거 유형"]:
                assert base in r["근거 SHA"], f"{r['분류ID']}: 자료 기준 근거를 다른 SHA로 재표기하지 않습니다"
        for p in re.findall(r"`([^`]+)`", r["근거 경로(자료 기재)"]):
            assert (ROOT / p).exists(), f"{r['분류ID']}: 근거 경로가 없습니다 {p}"
    # 이번에 직접 재확인한 행만 501762c
    direct = {r["분류ID"] for r in rows if "501762cc9b14" in r["근거 SHA"]}
    assert {"PHY-10", "PHY-11", "PHY-07"} <= direct and len(direct) < 15
    ph10 = next(r for r in rows if r["분류ID"] == "PHY-10")
    assert "구현 있으나 미연결" in ph10["실행 상태"]
    assert not re.search(r"[A-Za-z]:\\|[A-Za-z]:/|/home/|/Users/|/mnt/", text), "PC 경로 금지"
    assert "71" in text and "79" in text and "87" in text


def test_ledger_does_not_copy_crosswalk_evidence_columns():
    ledger = (ROOT / "docs/execution_ledger.yaml").read_text(encoding="utf-8")
    _, _, rows = crosswalk()
    for v in {r["자료의 현재근거수준"] for r in rows if len(r["자료의 현재근거수준"]) > 12}:
        assert v not in ledger, f"원장에 대응표의 현재근거수준 문구를 복사하지 않습니다: {v}"


# ---- capabilities ----------------------------------------------------------------------------------------------
def test_capability_ids_unique_and_taxonomy_refs_valid():
    caps = capabilities()
    ids = [c["id"] for c in caps]
    assert len(ids) == len(set(ids)), "능력 ID 중복"
    tax = {i["id"] for i in taxonomy()["items"]}
    for c in caps:
        assert c["taxonomy"], f"{c['id']}: 분류 참조 필요"
        assert len(c["taxonomy"]) == len(set(c["taxonomy"]))
        for t in c["taxonomy"]:
            assert t in tax, f"{c['id']}: taxonomy에 없는 참조 {t}"


def test_capability_requires_each_listed_id_namespace_and_keys():
    for c in capabilities():
        assert re.fullmatch(r"[a-z]+(_[a-z]+)*\.[a-z0-9_]+", c["id"]), c["id"]
        assert set(c) <= CAP_KEYS, f"{c['id']}: 허용되지 않은 키 {sorted(set(c) - CAP_KEYS)}"
        for k in ("title", "inputs", "outputs", "supported_range", "not_supported", "code", "connection_note" if "src_callers" in c else "code"):
            assert c.get(k), f"{c['id']}: {k} 누락"
        assert ("src_callers" in c) != ("src_callers_sample" in c), f"{c['id']}: src_callers와 src_callers_sample 중 하나만"


def test_capabilities_and_taxonomy_have_no_installation_or_validation_keys():
    for c in capabilities():
        bad = [k for k in _all_keys(c) if STATUS_KEY.search(k)]
        assert not bad, f"{c['id']}: 설치·검증 상태로 읽히는 키 금지 {bad}"
    for f in glob.glob(str(ROOT / "config/models/capabilities/*.yaml")):
        d = yaml.safe_load(Path(f).read_text(encoding="utf-8"))
        assert not [k for k in d if STATUS_KEY.search(k)], f
        text = Path(f).read_text(encoding="utf-8")
        assert not re.search(r"(?m)^\s*(installed|validated|ready|available)\s*:", text)


def test_model_readiness_has_no_installation_state_keys_or_true_flags():
    d = _yaml("docs/model_readiness.yaml")
    bad = [k for k in _all_keys(d) if STATUS_KEY_EXACT.match(k)]
    assert not bad, f"model_readiness에 설치·검증 상태 키를 쓰지 않습니다: {bad}"
    text = (ROOT / "docs/model_readiness.yaml").read_text(encoding="utf-8")
    assert not re.search(r"(?m)^\s*(real|installed|available|ready|validated)\s*:\s*(true|True)\s*$", text)
    assert any("문서의 값만으로 설치·가용·검증이 되지 않는다" in n for n in d["notes"])


def test_capability_code_paths_and_symbols_exist():
    for c in capabilities():
        mod = c["code"]["module"]
        path = SRC.joinpath(*mod.split(".")).with_suffix(".py")
        assert path.exists(), f"{c['id']}: 모듈 파일 없음 {mod}"
        missing = set(c["code"].get("symbols", [])) - _module_symbols(mod)
        assert not missing, f"{c['id']}: {mod}에 없는 심볼 {sorted(missing)}"


def test_provider_config_refs_point_to_existing_keys_and_do_not_copy_settings():
    secrets_or_models = set()
    for rel in ("config/models/llm/providers.yaml", "config/models/generation/models.yaml"):
        for obj in _walk_values(_yaml(rel), "model"):
            secrets_or_models.add(str(obj))
    assert secrets_or_models
    caps_text = "".join(Path(f).read_text(encoding="utf-8") for f in glob.glob(str(ROOT / "config/models/capabilities/*.yaml")))
    for m in secrets_or_models:
        if len(m) > 4 and m not in ("fake",):
            assert m not in caps_text, f"공급자 설정의 모델 이름을 능력 선언에 복사하지 않습니다: {m}"
    assert not re.search(r"(?m)^\s*(base_url|api_key_env|dtype|variant|steps|guidance)\s*:", caps_text)
    seen = 0
    for c in capabilities():
        for ref in c.get("provider_config_refs", []):
            assert set(ref) == {"path", "key"}
            data = _yaml(ref["path"])
            node = data
            for part in ref["key"].split("."):
                assert isinstance(node, dict) and part in node, f"{c['id']}: {ref['path']}에 키 {ref['key']}가 없습니다"
                node = node[part]
            seen += 1
    assert seen >= 5


def _walk_values(obj, key):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and not isinstance(v, (dict, list)):
                yield v
            yield from _walk_values(v, key)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_values(v, key)


def test_generation_image_declared_modes_match_provider_classes():
    cap = next(c for c in capabilities() if c["id"] == "generation.image")
    found = []
    for rel in ("src/cont_models/generation/providers.py", "src/cont_models/generation/diffusers_gen.py"):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "capabilities" for t in node.targets):
                found.append(sorted(ast.literal_eval(node.value.args[0])))
    assert found, "공급자 클래스의 capabilities를 찾지 못했습니다"
    for modes in found:
        assert modes == ["create"], f"공급자 선언 {modes}: 편집·참조 지원이 생겼습니다. 능력 선언의 not_supported·docs/model_function_map 생성기 문구를 함께 고치세요"
    assert "supported_modes" not in cap and cap["provider_modes_source"], "mode 목록을 선언에 복제하지 않고 코드를 가리킵니다"


def test_declared_src_callers_match_actual_imports():
    for c in capabilities():
        actual = src_callers(c["code"]["module"], c["code"].get("symbols", []))
        if "src_callers" in c:
            assert c["src_callers"] == [], c["id"]
            assert actual == [], (f"{c['id']}: src 안에서 쓰는 파일이 생겼습니다 {actual}. 제품 연결 여부를 확인하고 능력 선언의 src_callers·connection_note와 "
                                  "docs/model_readiness.yaml, config/physics/engines.yaml, docs/model_function_map.md(생성기)를 함께 고치세요")
        else:
            assert c["src_callers_sample"]
            for f in c["src_callers_sample"]:
                assert (ROOT / f).exists(), f"{c['id']}: 없는 파일 {f}"
                assert f in actual, f"{c['id']}: {f}는 이 능력을 쓰지 않습니다(실제 호출 파일: {actual})"


def test_heat_stack_is_declared_unconnected_and_wording_follows_imports():
    cap = next(c for c in capabilities() if c["id"] == "heat.stack_1d")
    actual = src_callers("cont.packs.heat.stack", [])
    assert actual == [] and cap.get("src_callers") == []
    assert "연결되어 있지 않다" in cap["connection_note"]
    assert {"PHY-10", "MATH-03", "NUM-01", "NUM-03", "NUM-04"} <= set(cap["taxonomy"])
    # 범위(config/physics/heat_stack.yaml)와 선언이 어긋나지 않는다
    scope = _yaml("config/physics/heat_stack.yaml")
    assert cap["scope_ref"]["path"] == "config/physics/heat_stack.yaml"
    blob = yaml.safe_dump(cap, allow_unicode=True)
    for k, v in scope["bounds"].items():
        assert str(v[0]) not in blob and str(v[1]) not in blob, f"설정 값 {k}={v}을 능력 선언에 복제하지 않습니다"
    assert f"{scope['max_layers']}층" not in blob and f"최대 {scope['max_layers']}" not in blob, "층 수 한계를 복제하지 않습니다"
    assert f"최대 {scope['max_layers']}층" in _gen().build(), "표는 설정 파일에서 읽어 만듭니다"
    readiness = (ROOT / "docs/model_readiness.yaml").read_text(encoding="utf-8")
    engines = (ROOT / "config/physics/engines.yaml").read_text(encoding="utf-8")
    assert "연결되어 있지 않다" in readiness and "연결되지 않았습니다" in engines
    assert (ROOT / "tests/test_heat_stack.py").exists()


def test_signal_and_world_phenomena_are_not_presented_as_solvers():
    sig = next(c for c in capabilities() if c["id"] == "signal.analysis")
    assert any("진동 해석기가 아니다" in s for s in sig["not_supported"])
    spec = (SRC / "cont/world/spec.py").read_text(encoding="utf-8")
    assert 'PHENOMENA = ("heat_transfer", "fluid_flow", "bending")' in spec
    ready = (ROOT / "docs/model_readiness.yaml").read_text(encoding="utf-8")
    assert "fluid_flow가 있다는 사실은 유동 해석기의 설치·실행 증거가 아니다" in ready
    assert not [c for c in capabilities() if c["id"].startswith(("fluid.", "vibration."))], "유동·진동 해석 능력은 코드가 생기기 전에 선언하지 않습니다"
    assert "uncertainty: str" in (SRC / "cont/answer.py").read_text(encoding="utf-8")


def test_readiness_refs_exist():
    tax = {i["id"] for i in taxonomy()["items"]}
    caps = {c["id"] for c in capabilities()}
    for m in _yaml("docs/model_readiness.yaml")["models"]:
        for t in m.get("taxonomy_refs", []):
            assert t in tax, (m["id"], t)
        for c in m.get("capability_refs", []):
            assert c in caps, (m["id"], c)
        assert "taxonomy_refs" in m and "capability_refs" in m


# ---- 생성기와 표 -----------------------------------------------------------------------------------------------
def _gen():
    spec = importlib.util.spec_from_file_location("gen_model_map", ROOT / "tools/gen_model_map.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_model_function_map_matches_generator_output():
    gen = _gen()
    assert (ROOT / "docs/model_function_map.md").read_text(encoding="utf-8") == gen.build(), "docs/model_function_map.md는 python tools/gen_model_map.py로 다시 만드세요(손으로 고치지 않습니다)"


def test_generated_file_is_marked_do_not_edit():
    text = (ROOT / "docs/model_function_map.md").read_text(encoding="utf-8")
    assert "생성 파일: 직접 수정 금지" in text and "python tools/gen_model_map.py" in text and "docs/model_readiness.yaml" in text
    assert "실행 통과 증거가 아니다" in text


def test_generated_table_counts_each_capability_once():
    text = _gen().build()
    caps = capabilities()
    n = len({c["id"] for c in caps})
    assert f"고유 능력 {n}개" in text
    rows = [l for l in text.splitlines() if l.startswith("| ") and l.split("|")[1].strip() in {c["id"] for c in caps}]
    assert len(rows) == n, "능력 표에 같은 능력이 두 번 이상 나오면 안 됩니다"
    assert "모형 개수도 구현 개수도 아니다" in text and "79" in text and "87" in text


# ---- 역할 문구 ----------------------------------------------------------------------------------------------
ROLE_DOCS = ["README.md", "docs/physics_models.md", "docs/models.md", "docs/hidden_physics.md", "docs/roadmap.md", "CLAUDE.md", "ARCHITECTURE.md"]


@pytest.mark.parametrize("rel", ROLE_DOCS)
def test_current_role_decision_present_and_pinn_parallel_only_as_history(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    assert "2026-12-01" in text and "인텔리전스" in text, f"{rel}: 현재 역할 결정(2026-12-01, 인텔리전스 담당) 문구가 있어야 합니다"
    for n, line in enumerate(text.splitlines(), 1):
        if "PINN" in line and "병행" in line:
            assert any(m in line for m in HISTORY_MARK), f"{rel}:{n}: 낡은 'PINN 병행' 문구가 이력 표시 없이 현재 결정처럼 쓰였습니다"


def test_integration_jobs_decision_is_current_and_history_is_dated():
    d = _yaml("docs/integration_jobs.yaml")
    assert "2026-12-01" in d["decision"] and "인텔리전스" in d["decision"]
    assert "병행 구현" not in d["decision"]
    assert str(d["decision_history"][0]["date"]) == "2026-11-25" and "병행" in d["decision_history"][0]["note"]
    pf = [j for j in d["jobs"] if j["id"].startswith("PF")]
    assert [j["id"] for j in pf] == [f"PF0{n}" for n in range(1, 9)], "PF 작업 ID는 유지합니다"
    for j in pf:
        assert "role_20261201" in j and "인텔리전스" in j["role_20261201"] or j["id"] in ("PF03", "PF04", "PF08") and j["role_20261201"]
        assert j["new_training_required"] is False
    for j in pf:
        if "title_history_20261125" in j:
            assert j["title"] != j["title_history_20261125"]


def test_bonding_is_application_case_not_precondition():
    for rel in ("README.md", "docs/physics_models.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "적용 사례" in text and "선행조건이 아니다" in text, rel
    assert "선행조건이 아님" in _yaml("docs/integration_jobs.yaml")["decision"]


# ---- 원장 연결 -------------------------------------------------------------------------------------------------
def test_ledger_handoff_links_change_map_to_existing_job_ids():
    ledger = _yaml("docs/execution_ledger.yaml")
    block = ledger["taxonomy_capabilities_handoff"]
    jobs = {j["id"] for j in _yaml("docs/integration_jobs.yaml")["jobs"]}
    links = block["change_map_links"]
    assert sorted(links) == ["A01", "A02", "A03", "A04", "A14"]
    for a, v in links.items():
        assert v["job_ids"], a
        assert set(v["job_ids"]) <= jobs, f"{a}: 없는 작업 ID {set(v['job_ids']) - jobs}"
    assert block["not_in_scope"] and all(x in block["not_in_scope"] for x in ["A05", "A13"])
    assert "병렬 정본" in block["single_source_rule"]
    assert "79" in block["count_formula"] and "87" in block["count_formula"] and "오기" not in block["count_formula"].replace("오기로 단정하지 않는다", "")
    cd = block["contract_decisions"]
    assert "ProblemSpec" in cd["problem"] and "WorldSpec" in cd["problem"] and "cont.run/1" in cd["run_record"] and "PhysicsAnswer" in cd["result"]
    assert cd["contract_code_added"] is False
    assert "생성 후 등록 예정" in block["preserved_bundle_compat"]["501762c"] and "존재" not in block["preserved_bundle_compat"]["501762c"].replace("존재/검증됨으로 기록하지 않음", "")
    assert "heat.stack_1d" in "".join(block["facts_checked"])


# ---- 정본·생성 범위 서술과 건수 문구 (문서 문구 점검) -----------------------------------------------------------
def test_source_of_truth_and_generated_scope_wording_is_consistent():
    gen_src = (ROOT / "tools/gen_model_map.py").read_text(encoding="utf-8")
    readme = (ROOT / "config/models/capabilities/README.md").read_text(encoding="utf-8")
    md = (ROOT / "docs/model_function_map.md").read_text(encoding="utf-8")
    ry = (ROOT / "docs/model_readiness.yaml").read_text(encoding="utf-8")
    for text in (gen_src, readme, md):
        assert "통째로 덮어" in text or "전체를 덮어" in text
    assert "model_function_map.md" in readme and "생성물이 아니" in ry
    assert "손으로 쓰는 정본" in readme and "읽기만 하고 쓰지 않는다" in readme
    assert "정본 데이터는 [model_readiness.yaml]" not in md, "readiness를 생성원본 '정본 데이터'로만 쓰는 옛 서술"


def test_no_current_problemspec_connection_wording():
    for rel in ("docs/model_function_map.md", "tools/gen_model_map.py"):
        assert "ProblemSpec 연결" not in (ROOT / rel).read_text(encoding="utf-8"), rel
    assert "WorldSpec 버전 확장과 읽기 어댑터" in (ROOT / "docs/model_function_map.md").read_text(encoding="utf-8")


def test_taxonomy_and_capability_counts_are_not_worded_as_implementation_counts():
    text = _gen().build()
    assert "분류 건수(구현 실적 아님)" in text and "능력 선언 건수(구현·실행 실적 아님)" in text
    assert "구현됨·지원됨·실행 확인 건수가 아니다" in text
    readme = (ROOT / "config/models/capabilities/README.md").read_text(encoding="utf-8")
    assert "분류·선언 건수" in readme and "구현됨·지원됨·실행 확인 건수가 아니다" in readme
    import re
    for rel in ("docs/model_function_map.md", "docs/model_taxonomy_crosswalk.md", "config/models/capabilities/README.md", "docs/model_readiness.yaml"):
        for line in (ROOT / rel).read_text(encoding="utf-8").splitlines():
            for m in re.finditer(r"(?<![\d/])(87|19)\s*(개|건)(?!\s*(?:의|를)?\s*(?:분류|선언))", line):
                tail = line[m.start():m.start() + 120]
                assert any(w in line for w in ("아니", "실적 아님", "분류", "선언", "항목 수")), (rel, line[:160])
                assert not re.search(r"(87|19)\s*(개|건)[^.]{0,6}(구현됨|지원됨|실행 확인)(?!건수)", tail), (rel, line[:160])
