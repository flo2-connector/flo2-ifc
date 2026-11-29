"""ifc_clash keeps to one call's time, and goes on from what it made (clashing.py).

flo2-ifc's design 1510fc3728665dbf,
fact:root-cause-ifc-clash-has-no-time-limit-so-the-gateway-ends-the-session-2026-11-29: ifcmcp's ifc_clash, served
unwrapped until 0.13.0, made the shape of every element on the checked element's storey in one go, with no time limit.
Its time grows with the storey (7.4 s for 2,100 synthetic elements, 14.8 s for the 5,178 beams of IfcOpenShell's
public great court roof, on one core of the test machine ajs77), and on flo2.io a call past 60 s ends the whole
session, with any unsaved edits. Every other flo2-ifc tool that makes shapes stops at FLO2_IFC_SECONDS and says so.

These are the class, not the instance: whatever the storey, a served ifc_clash answers within its time, says when it
is partial, makes progress on every call, and ends with exactly ifcquery's own answer. All but the last (a guard: it
still refuses as ifcmcp did) were seen failing on the unfixed code (eec23bf), where ifc_clash ignored the time and its
reply had no ``complete`` or ``checked``.
"""

from __future__ import annotations

import json

import anyio
import pytest
from ifcquery import clash as ifcquery_clash

from flo2_ifc import clashing, geometry, reading
from flo2_ifc.server import build_server
from tests import models


def _call(server, tool, arguments):
    from mcp.server.mcpserver.exceptions import ToolError

    async def run():
        try:
            result = await server.call_tool(tool, arguments)
        except ToolError as e:
            return {"refused": str(e)}
        text = "".join(b.text for b in result.content)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    return anyio.run(run)


@pytest.fixture()
def basement(tmp_path):
    f, wall = models.a_basement(walls=6, doors=2)
    path = tmp_path / "basement.ifc"
    f.write(str(path))
    clashing.forget()
    server = build_server()
    _call(server, "ifc_load", {"path": str(path)})
    return server, wall.id(), str(path)


def _storey_count(path: str, wall: int) -> int:
    import ifcopenshell

    m = ifcopenshell.open(path)
    return len(ifcquery_clash._get_scope_elements(m, m.by_id(wall), "storey")[0])


def test_a_served_clash_out_of_time_says_it_is_partial_and_how_far_it_got(basement, monkeypatch):
    server, wall, path = basement
    monkeypatch.setattr(reading, "SECONDS", 0.0)
    out = _call(server, "ifc_clash", {"element_id": wall})
    assert out["complete"] is False, out
    assert out["pass"] is None, "nothing clashed yet is not a pass"
    assert out["checked"]["of"] == _storey_count(path, wall)
    assert out["checked"]["elements"] < out["checked"]["of"]
    assert "call again with the same arguments" in out["note"]


def test_called_again_a_served_clash_goes_on_and_ends_with_ifcquerys_own_answer(basement, monkeypatch):
    import ifcopenshell

    server, wall, path = basement
    monkeypatch.setattr(reading, "SECONDS", 0.0)
    args = {"element_id": wall, "clearance": 0.5}
    checked, calls = [], 0
    while True:
        out = _call(server, "ifc_clash", args)
        calls += 1
        checked.append(out["checked"]["elements"])
        if out["complete"]:
            break
        assert calls < 200, "it never finished"
    assert calls > 1, "at no time at all it should have taken several calls"
    assert checked == sorted(checked) and len(set(checked)) == len(checked), f"every call goes on: {checked}"

    m = ifcopenshell.open(path)
    whole = ifcquery_clash.clash(m, m.by_id(wall), clearance=0.5)

    def clashes(reply, check):
        return sorted(json.dumps(c, sort_keys=True) for c in reply["checks"][check]["clashes"])

    assert whole["pass"] is False, whole
    assert out["pass"] is False, out
    assert out["scope"] == whole["scope"]
    for check in ("intersection", "clearance"):
        assert clashes(out, check) == clashes(whole, check), check
    assert sorted(e["id"] for e in out["elements"]) == sorted(e["id"] for e in whole["elements"])
    assert out["checked"]["of"] == out["checked"]["elements"] == _storey_count(path, wall)


def test_a_clash_found_before_time_runs_out_is_reported_and_the_partial_pass_is_false(basement, monkeypatch):
    server, wall, _ = basement
    monkeypatch.setattr(reading, "SECONDS", 0.0)
    # The post through the wall's near end is the element placed nearest it, so in batches of one it is made first
    # after the wall (within a batch the iterator keeps the model's order, and the post is the model's last element).
    monkeypatch.setattr(reading, "GEOMETRY_BATCH", 1)
    seen = []
    for _ in range(3):
        out = _call(server, "ifc_clash", {"element_id": wall})
        seen.append(out)
        if out["pass"] is False:
            break
    assert out["complete"] is False and out["pass"] is False, seen
    assert out["checks"]["intersection"]["clashes"], out


def test_an_edit_drops_what_the_clash_kept(basement, monkeypatch):
    server, wall, _ = basement
    monkeypatch.setattr(reading, "SECONDS", 0.0)
    _call(server, "ifc_clash", {"element_id": wall})
    second = _call(server, "ifc_clash", {"element_id": wall})
    assert second["checked"]["elements"] >= 1
    geometry.changed()
    assert clashing._kept is None
    again = _call(server, "ifc_clash", {"element_id": wall})
    assert again["checked"]["elements"] < second["checked"]["elements"], "an edited model's shapes are made again"


def test_in_time_a_served_clash_is_ifcquerys_in_one_call(basement):
    import ifcopenshell

    server, wall, path = basement
    out = _call(server, "ifc_clash", {"element_id": wall, "scope": "all"})
    m = ifcopenshell.open(path)
    whole = ifcquery_clash.clash(m, m.by_id(wall), scope="all")
    assert out["complete"] is True and out["pass"] == whole["pass"]
    assert out["checks"] == whole["checks"]


def test_a_served_clash_still_refuses_as_ifcmcp_did(basement):
    server, _, _ = basement
    assert _call(server, "ifc_clash", {"element_id": 999999}) == {"refused": "Error executing tool ifc_clash: Instance #999999 not found"}
