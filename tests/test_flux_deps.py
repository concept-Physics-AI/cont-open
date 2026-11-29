"""FLUX 변경 의존 규칙 시험."""
import json

from cont.flux_deps import RECOMPUTE, REUSE, STALE_KEEP, decide

KINDS = ["geometry", "calc", "graph", "field_color", "residual", "video", "observation_compare", "image", "preview", "view", "thumbnail", "related_video"]


def _results(**extra):
    return [{"id": f"r-{k}", "kind": k, "input_fingerprint": f"fp-{k}", **extra} for k in KINDS]


def _act(res):
    return {d["kind"]: d["action"] for d in res["decisions"]}


def test_camera_change_recomputes_no_physics():
    for kind in ("camera", "selection", "display_scale"):
        a = _act(decide({"kind": kind, "before": 1, "after": 2}, _results()))
        for k in ("geometry", "calc", "graph", "field_color", "residual", "observation_compare", "video", "image", "preview"):
            if k != "video":
                assert a[k] == REUSE, (kind, k)
        assert a["calc"] == REUSE and a["residual"] == REUSE and a["geometry"] == REUSE
        assert a["view"] == a["thumbnail"] == a["related_video"] == RECOMPUTE


def test_camera_change_no_physics_recompute_count():
    res = decide({"kind": "camera", "before": [0, 0, 1], "after": [1, 0, 1]}, [r for r in _results() if r["kind"] in ("calc", "graph", "residual", "geometry")])
    assert res["counts"][RECOMPUTE] == 0 and res["counts"][REUSE] == 4


def test_load_change_recomputes_calc_graph_residual_video_keeps_geometry():
    a = _act(decide({"kind": "load_n", "before": 1000, "after": 500}, _results()))
    for k in ("calc", "graph", "field_color", "residual", "video"):
        assert a[k] == RECOMPUTE
    assert a["geometry"] == REUSE and a["image"] == REUSE


def test_length_and_section_recompute_geometry():
    for kind in ("length", "section"):
        a = _act(decide({"kind": kind, "before": 1, "after": 2}, _results()))
        assert a["geometry"] == a["calc"] == a["residual"] == RECOMPUTE and a["image"] == REUSE


def test_observation_change_keeps_physics_calc():
    for kind in ("observation_file", "time_alignment"):
        a = _act(decide({"kind": kind, "before": "a", "after": "b"}, _results()))
        assert a["observation_compare"] == a["residual"] == RECOMPUTE
        assert a["calc"] == a["geometry"] == a["field_color"] == REUSE


def test_appearance_vs_property():
    a = _act(decide({"kind": "material_appearance", "before": "red", "after": "blue"}, _results()))
    assert a["calc"] == a["residual"] == REUSE and a["image"] == RECOMPUTE
    p = _act(decide({"kind": "material_property", "before": 7800, "after": 2700}, _results()))
    assert p["calc"] == p["residual"] == RECOMPUTE and p["geometry"] == REUSE


def test_image_style_only_images():
    a = _act(decide({"kind": "image_style", "before": "a", "after": "b"}, _results()))
    assert {k for k, v in a.items() if v == RECOMPUTE} == {"image", "preview"}


def test_unknown_change_widens_with_reason():
    for diff in ({"kind": "something_new", "before": 1, "after": 2}, {"oops": 1}, None):
        res = decide(diff, _results())
        assert res["scope_widened"] is True and res["change_reason"]
        assert all(d["action"] == RECOMPUTE and d["reason"] for d in res["decisions"])


def test_unknown_result_kind_and_missing_fingerprint_recomputed():
    res = decide({"kind": "camera", "before": 1, "after": 2}, [{"id": "x", "kind": "mystery", "input_fingerprint": "f"}, {"id": "y", "kind": "calc"}])
    assert [d["action"] for d in res["decisions"]] == [RECOMPUTE, RECOMPUTE]
    assert "지문" in res["decisions"][1]["reason"]


def test_each_decision_records_fingerprint_versions_validity():
    res = decide({"kind": "load_n", "before": 1, "after": 2}, _results(), dependency_versions={"solver": "beam-1"})
    for d in res["decisions"]:
        assert d["input_fingerprint"] and d["dependency_versions"]["solver"] == "beam-1" and d["dependency_versions"]["rules"] and d["reason"] and d["validity"]


def test_previous_results_preserved_not_deleted():
    res = decide({"kind": "load_n", "before": 1000, "after": 500}, _results())
    d = next(x for x in res["decisions"] if x["kind"] == "calc")
    p = d["previous_conditions"]
    assert p["deleted"] is False and p["stale"] is True and p["stale_reason"] and p["input_fingerprint"] == "fp-calc"
    assert p["caused_by"] == {"kind": "load_n", "before": 1000, "after": 500}
    assert "previous_conditions" not in next(x for x in res["decisions"] if x["kind"] == "geometry")


def test_small_residual_does_not_clear_stale_or_skip_review():
    stale = [{"id": "r1", "kind": "residual", "input_fingerprint": "f", "stale": True, "stale_reason": "하중 변경", "max_abs_residual": 1e-12},
             {"id": "r2", "kind": "residual", "input_fingerprint": "f", "max_abs_residual": 1e-12}]
    res = decide({"kind": "load_n", "before": 1, "after": 2}, stale)
    assert [d["action"] for d in res["decisions"]] == [RECOMPUTE, RECOMPUTE]
    # 변경과 무관해도 stale은 자동으로 풀리지 않는다
    res = decide({"kind": "image_style", "before": "a", "after": "b"}, stale)
    assert res["decisions"][0]["action"] == STALE_KEEP and res["decisions"][0]["validity"] != "valid"
    assert res["decisions"][0]["previous_conditions"]["stale_reason"] == "하중 변경"
    assert res["decisions"][1]["action"] == REUSE


def test_pure_and_json_serializable():
    diff = {"kind": "load_n", "before": 1, "after": 2}
    results = _results()
    snap = json.dumps([diff, results], sort_keys=True)
    out = json.dumps(decide(diff, results))
    assert json.dumps([diff, results], sort_keys=True) == snap and out == json.dumps(decide(diff, results))


def test_no_change_value_reuses_all():
    res = decide({"kind": "load_n", "before": 5, "after": 5}, _results())
    assert res["counts"][RECOMPUTE] == 0
