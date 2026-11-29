"""ifc_clash within one call's time: IfcOpenShell's own clash check, made a batch at a time and kept.

ifcmcp's ``ifc_clash`` (ifcquery.clash) puts every element in its scope, the checked element's storey by default,
through one geometry iterator into one clash tree, then asks the tree. It has no time limit, so its time grows with
the storey: measured on one core of ajs77 (2026-11-29), 7.4 s for a synthetic storey of 2,100 elements, 14.8 s for
the 5,178 beams of IfcOpenShell's public great court roof, 14.5 s for the 1,251 elements of a public Revit parking
garage checked against the whole model; almost all of it making the shapes (the tree's own query took under 0.01 s
in each). On flo2.io a call has 60 s, and a call past it ends the whole session
(fact:ifc-clash-meshes-the-whole-storey-with-the-slow-geometry-library-and-no-time-budget-2026-10-26 and
fact:root-cause-ifc-clash-has-no-time-limit-so-the-gateway-ends-the-session-2026-11-29 in flo2-ifc's design).

So flo2-ifc serves ``ifc_clash`` with the time discipline of its own readers, and IfcOpenShell's check unchanged:

- the same scope (``ifcquery.clash._get_scope_elements``), the same tree (``opencascade.trianglebvh``) and the same
  query (``clash_intersection_many`` and ``clash_clearance_many``, ``check_all``), each clash reported by ifcquery's
  own ``_format_clash``: a complete reply is ifcquery's, plus ``complete`` and ``checked``;
- the shapes are made ``reading.GEOMETRY_BATCH`` at a time, one thread (flo2 runs the helper on one CPU), the
  checked element first and then the rest a batch at a time nearest first, by where each is placed, and only until
  ``reading.SECONDS``; every call makes at least one shape, so calling again always goes on;
- when time runs out, the elements already made are checked, and the reply says ``complete: false``, how many of the
  scope were ``checked``, and that calling again with the same arguments goes on: the tree is KEPT for the session
  (one tree, for the model as it stands: any edit, shape or reload drops it, ``geometry.changed()``), so the next
  call makes only the rest. ``pass`` is true only when the check is complete; a partial reply's ``pass`` is false
  when a clash was already found and null otherwise.

THE GEOMETRY LIBRARY IS IfcOpenShell's DEFAULT, as ifcquery's clash uses, unless ``FLO2_IFC_CLASH_GEOMETRY_LIBRARY``
names another. flo2-ifc's measures use ``hybrid-cgal-simple-opencascade`` (reading.GEOMETRY_LIBRARY), which made the
same shapes 4.7 times faster on the parking garage's storey and 7.4 times faster on the court roof (ajs77, one core),
but its clashes are not the default library's: on the court roof two of the nine clashes of one beam differ (other
beams, touching at nodes within the tolerance). Which is right was not established, so the clash keeps
IfcOpenShell's own answer, and the faster library is a setting, not a default.
"""

from __future__ import annotations

import os
import time
import weakref
from dataclasses import dataclass, field
from typing import Any

import ifcopenshell
import ifcopenshell.util.placement

from flo2_ifc import geometry, reading

#: The geometry library the clash's shapes are made with: "" is IfcOpenShell's default, which ifcquery's clash uses.
LIBRARY = os.environ.get("FLO2_IFC_CLASH_GEOMETRY_LIBRARY", "")


@dataclass
class _Kept:
    """The session's one clash tree: the shapes made so far for the model as it stands."""

    model: weakref.ref
    generation: int
    library: str
    tree: Any
    #: Elements in the tree.
    made: set[int] = field(default_factory=set)
    #: Elements the geometry iterator was asked for and gave no shape.
    shapeless: set[int] = field(default_factory=set)


_kept: _Kept | None = None


def forget() -> None:
    """Drop the kept tree (geometry.changed(): the model may have changed)."""
    global _kept
    _kept = None


geometry.on_change(forget)


def _tree_for(model: ifcopenshell.file) -> _Kept:
    global _kept
    import ifcopenshell.geom

    k = _kept
    if k is None or k.model() is not model or k.generation != geometry.generation() or k.library != LIBRARY:
        k = _kept = _Kept(weakref.ref(model), geometry.generation(), LIBRARY, ifcopenshell.geom.tree(backend="opencascade.trianglebvh"))
    return k


def _settings():
    import ifcopenshell.geom

    # As ifcquery.clash._build_tree makes them: world coordinates, IfcOpenShell's defaults otherwise (openings cut).
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    return s


def _where(element: ifcopenshell.entity_instance) -> tuple[float, float, float] | None:
    placement = getattr(element, "ObjectPlacement", None)
    if placement is None:
        return None
    try:
        m = ifcopenshell.util.placement.get_local_placement(placement)
    except Exception:
        return None
    return (float(m[0][3]), float(m[1][3]), float(m[2][3]))


def _nearest_first(element: ifcopenshell.entity_instance, others: list[ifcopenshell.entity_instance]) -> list[ifcopenshell.entity_instance]:
    """`others` by how far each is placed from `element`, nearest first; those with no placement last. Only the order
    the shapes are made in, a batch at a time (within a batch the iterator keeps the model's order): what is checked
    in the end is the whole scope."""
    here = _where(element)
    if here is None:
        return sorted(others, key=lambda e: e.id())

    def key(e):
        there = _where(e)
        if there is None:
            return (1, 0.0, e.id())
        return (0, sum((a - b) ** 2 for a, b in zip(here, there)), e.id())

    return sorted(others, key=key)


def _make(model: ifcopenshell.file, kept: _Kept, todo: list[ifcopenshell.entity_instance], deadline: float) -> bool:
    """Add `todo`'s shapes to the kept tree, a batch at a time, until `deadline`. True when time ran out first. At
    least one shape is made, so calling again always goes on, whatever the time."""
    import ifcopenshell.geom

    settings = _settings()
    kwargs = {"geometry_library": kept.library} if kept.library else {}
    for first in range(0, len(todo), reading.GEOMETRY_BATCH):
        if first and time.monotonic() > deadline:
            return True
        batch = todo[first : first + reading.GEOMETRY_BATCH]
        it = ifcopenshell.geom.iterator(settings, model, 1, include=batch, **kwargs)
        given: set[int] = set()
        if it.initialize():
            while True:
                shape = it.get()
                kept.tree.add_element(shape)
                kept.made.add(shape.id)
                given.add(shape.id)
                more = it.next()
                if more and time.monotonic() > deadline:
                    del it
                    return True
                if not more:
                    break
        del it
        kept.shapeless.update(e.id() for e in batch if e.id() not in given)
    return False


def clash(
    model: ifcopenshell.file,
    element: ifcopenshell.entity_instance,
    clearance: float | None = None,
    tolerance: float = 0.002,
    scope: str = "storey",
    seconds: float | None = None,
) -> dict[str, Any]:
    """ifcquery.clash.clash's check and reply, within ``seconds`` (default reading.SECONDS), going on from the kept
    tree; with ``complete`` and ``checked``, and a ``note`` when it is partial."""
    from ifcquery import clash as clash_mod

    budget = reading.SECONDS if seconds is None else seconds
    deadline = time.monotonic() + budget
    result: dict[str, Any] = {"element": clash_mod._ref(element)}
    scope_elements, effective_scope = clash_mod._get_scope_elements(model, element, scope)
    result["scope"] = effective_scope
    if not scope_elements:
        result["pass"] = True
        result["checks"] = {"intersection": {"pass": True, "tolerance": tolerance, "clashes": []}}
        if clearance is not None:
            result["checks"]["clearance"] = {"pass": True, "clearance": clearance, "clashes": []}
        result["complete"] = True
        result["checked"] = {"elements": 0, "of": 0}
        return result

    kept = _tree_for(model)
    if element.id() not in kept.made | kept.shapeless:
        # On its own: the iterator makes a batch's shapes in the model's order, not the order it is given them.
        _make(model, kept, [element], deadline)
    ran_out = False
    if element.id() in kept.made:
        done = kept.made | kept.shapeless
        ran_out = _make(model, kept, [e for e in _nearest_first(element, list(scope_elements)) if e.id() not in done], deadline)

    if element.id() not in kept.made:
        result["pass"] = None
        result["error"] = f"No geometry for element #{element.id()}"
        return result

    against = [e for e in scope_elements if e.id() in kept.made]
    checks: dict[str, Any] = {}
    found = 0
    for name, run, key, value in (
        ("intersection", kept.tree.clash_intersection_many, "tolerance", tolerance),
        ("clearance", kept.tree.clash_clearance_many, "clearance", clearance),
    ):
        if value is None:
            continue
        hits = run([element], against, **{key: value}, check_all=True) if against else []
        clashes = [clash_mod._format_clash(c, kept.tree, model) for c in hits]
        found += len(clashes)
        checks[name] = {"pass": not clashes if not ran_out else (False if clashes else None), key: value, "clashes": clashes}

    result["pass"] = (found == 0) if not ran_out else (False if found else None)
    result["checks"] = checks
    seen = {element.id()}
    involved = [clash_mod._ref(element)]
    for check in checks.values():
        for item in check["clashes"]:
            if item["element"]["id"] not in seen:
                seen.add(item["element"]["id"])
                involved.append(item["element"])
    result["elements"] = involved
    result["complete"] = not ran_out
    result["checked"] = {"elements": len(against), "of": len(scope_elements)}
    shapeless = sum(1 for e in scope_elements if e.id() in kept.shapeless)
    if shapeless:
        result["checked"]["no_shape"] = shapeless
    if ran_out:
        result["note"] = _note(budget, len(against), len(scope_elements))
    return result


def _note(budget: float, checked: int, of: int) -> str:
    return (
        f"Time ran out ({budget:g} s) with {checked} of the {of} elements in scope checked, nearest first, so `pass` is"
        " not known yet (false if a clash was already found). The shapes made are kept: call again with the same"
        " arguments and it goes on from there."
    )
