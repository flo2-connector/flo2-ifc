"""Synthetic building models for the tests, made with IfcOpenShell's API.

No real person's model is ever a fixture here. These are built from nothing,
in memory, with sizes the tests know, in millimetres like a Revit export:

- a project, a site, a building and two storeys (0 and 3000 mm), each storey
  with a room (IfcSpace) that is PART of it, as Revit places rooms;
- `walls` walls on the ground floor, each 4000 x 200 x 3000 mm, contained in it;
- a door on the first floor, and a roof slab whose top is at 6500 mm.
"""

from __future__ import annotations

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.util.placement
import numpy as np


def _place(model, product, x=0.0, y=0.0, z=0.0):
    """Place `product` at (x, y, z) given in METRES: ifcopenshell.api converts
    an SI matrix to the model's own unit (is_si defaults to True)."""
    m = np.eye(4)
    m[:3, 3] = (x, y, z)
    ifcopenshell.api.run("geometry.edit_object_placement", model, product=product, matrix=m)


def _inside(f: ifcopenshell.file, space) -> None:
    """IFC2X3 requires a room's InteriorOrExteriorSpace (IFC4 made it the optional PredefinedType)."""
    if f.schema == "IFC2X3":
        space.InteriorOrExteriorSpace = "INTERNAL"


def _owner(f: ifcopenshell.file) -> None:
    """IFC2X3 requires every rooted element to carry an owner history, and IfcOpenShell writes one from the file's
    first IfcPersonAndOrganization and IfcApplication, which a new file does not have yet: give it a test owner."""
    run = ifcopenshell.api.run
    person = run("owner.add_person", f, identification="tests", family_name="Tests", given_name="flo2-ifc")
    org = run("owner.add_organisation", f, identification="flo2-ifc", name="flo2-ifc tests")
    run("owner.add_person_and_organisation", f, person=person, organisation=org)
    run("owner.add_application", f, application_developer=org, version="tests", application_full_name="flo2-ifc tests", application_identifier="flo2-ifc-tests")


def building(walls: int = 3, schema: str = "IFC4") -> ifcopenshell.file:
    run = ifcopenshell.api.run
    f = run("project.create_file", version=schema)
    if schema == "IFC2X3":
        _owner(f)
    project = run("root.create_entity", f, ifc_class="IfcProject", name="Test house")
    mm = run("unit.add_si_unit", f, unit_type="LENGTHUNIT", prefix="MILLI")
    m2 = run("unit.add_si_unit", f, unit_type="AREAUNIT")
    m3 = run("unit.add_si_unit", f, unit_type="VOLUMEUNIT")
    run("unit.assign_unit", f, units=[mm, m2, m3])
    model3d = run("context.add_context", f, context_type="Model")
    body = run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model3d)

    site = run("root.create_entity", f, ifc_class="IfcSite", name="Site")
    bldg = run("root.create_entity", f, ifc_class="IfcBuilding", name="House")
    ground = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="GROUND")
    first = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="FIRST")
    ground.Elevation = 0.0
    first.Elevation = 3000.0
    run("aggregate.assign_object", f, relating_object=project, products=[site])
    run("aggregate.assign_object", f, relating_object=site, products=[bldg])
    run("aggregate.assign_object", f, relating_object=bldg, products=[ground, first])
    for p in (site, bldg, ground):
        _place(f, p)
    _place(f, first, z=3.0)

    for storey, name in ((ground, "Kitchen"), (first, "Bedroom")):
        space = run("root.create_entity", f, ifc_class="IfcSpace", name=name)
        _inside(f, space)
        run("aggregate.assign_object", f, relating_object=storey, products=[space])
        _place(f, space, z=storey.Elevation / 1000)
        qto = run("pset.add_qto", f, product=space, name="Qto_SpaceBaseQuantities")
        run("pset.edit_qto", f, qto=qto, properties={"Height": 2700.0, "NetFloorArea": 12.5})

    for i in range(walls):
        wall = run("root.create_entity", f, ifc_class="IfcWall", name=f"Wall {i:03d}")
        rep = run("geometry.add_wall_representation", f, context=body, length=4.0, height=3.0, thickness=0.2)
        run("geometry.assign_representation", f, product=wall, representation=rep)
        _place(f, wall, x=0.0, y=i * 1.0, z=0.0)
        run("spatial.assign_container", f, relating_structure=ground, products=[wall])

    door = run("root.create_entity", f, ifc_class="IfcDoor", name="Front door")
    rep = run("geometry.add_wall_representation", f, context=body, length=0.9, height=2.1, thickness=0.05)
    run("geometry.assign_representation", f, product=door, representation=rep)
    _place(f, door, x=1.0, y=0.0, z=3.0)
    run("spatial.assign_container", f, relating_structure=first, products=[door])

    roof = run("root.create_entity", f, ifc_class="IfcRoof", name="Flat roof")
    rep = run("geometry.add_slab_representation", f, context=body, depth=0.5)
    run("geometry.assign_representation", f, product=roof, representation=rep)
    _place(f, roof, x=0.0, y=0.0, z=6.0)
    run("spatial.assign_container", f, relating_structure=first, products=[roof])
    return f


def with_materials(walls: int = 3, schema: str = "IFC4") -> ifcopenshell.file:
    """building(walls), each wall given a layered build-up as Revit exports one: an IfcMaterialLayerSetUsage of one
    200 mm brick layer, associated by its own IfcRelAssociatesMaterial. A usage must be associated with something
    (its inverse AssociatedTo is SET [1:?]), so removing an association makes the usage, which no edit touched, fail
    ifc_validate."""
    run = ifcopenshell.api.run
    f = building(walls=walls, schema=schema)
    layers = run("material.add_material_set", f, name="Brick wall", set_type="IfcMaterialLayerSet")
    brick = run("material.add_material", f, name="Brick")
    layer = run("material.add_layer", f, layer_set=layers, material=brick)
    layer.LayerThickness = 200.0
    for wall in f.by_type("IfcWall"):
        run("material.assign_material", f, products=[wall], type="IfcMaterialLayerSetUsage", material=layers)
    return f


#: The known numbers of measured_site(), in metres.
SITE = {
    "footing": (0.0, 0.0, -0.5, 4.0, 4.0, 0.5),  # x, y, z, size x, size y, height
    "slab": (0.0, 0.0, 0.0, 6.0, 4.0, 0.2),
    "wall_a_y": 0.0,  # wall A runs along x from y 0 to 0.2
    "wall_b_y": 2.0,  # wall B from y 2.0 to 2.2: a clear gap of 1.8 m
    "closed_box": (1.0, 2.0, 3.0),  # a closed 1 x 2 x 3 m box: 6 m3
}


def _box(x0, y0, z0, sx, sy, sz, top=True):
    """A box's corners and its faces as triangles, wound outward; without its top when `top` is false."""
    v = [(x0 + dx * sx, y0 + dy * sy, z0 + dz * sz) for dz in (0, 1) for dy in (0, 1) for dx in (0, 1)]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    if not top:
        quads = [q for q in quads if q != (4, 5, 7, 6)]
    tris = [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]
    return v, tris


def measured_site(schema: str = "IFC4") -> ifcopenshell.file:
    """A model with sizes the measures and drawings are checked against (SITE), in millimetres:

    - GROUND (0) and FIRST (3000 mm) storeys, and a grid with lines "A" (x = 1 m) and "1" (y = 1 m);
    - a footing (4 x 4 x 0.5 m, top at 0) under a slab (6 x 4 x 0.2 m): stacked over 16 m2;
    - two parallel walls 4 x 0.2 x 3 m, 1.8 m apart (A at y 0, B at y 2.0);
    - a closed meshed box 1 x 2 x 3 m (6 m3) and the same box OPEN (no top), at x 8;
    - a room (IfcSpace) 4 x 4 m with a shape, named "Room 1";
    all on GROUND."""
    run = ifcopenshell.api.run
    f = run("project.create_file", version=schema)
    project = run("root.create_entity", f, ifc_class="IfcProject", name="Measured site")
    mm = run("unit.add_si_unit", f, unit_type="LENGTHUNIT", prefix="MILLI")
    m2 = run("unit.add_si_unit", f, unit_type="AREAUNIT")
    m3 = run("unit.add_si_unit", f, unit_type="VOLUMEUNIT")
    run("unit.assign_unit", f, units=[mm, m2, m3])
    model3d = run("context.add_context", f, context_type="Model")
    body = run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model3d)
    site = run("root.create_entity", f, ifc_class="IfcSite", name="Site")
    bldg = run("root.create_entity", f, ifc_class="IfcBuilding", name="Shop")
    ground = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="GROUND")
    first = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="FIRST")
    ground.Elevation, first.Elevation = 0.0, 3000.0
    run("aggregate.assign_object", f, relating_object=project, products=[site])
    run("aggregate.assign_object", f, relating_object=site, products=[bldg])
    run("aggregate.assign_object", f, relating_object=bldg, products=[ground, first])
    for p in (site, bldg, ground):
        _place(f, p)
    _place(f, first, z=3.0)

    def element(cls, name, rep, x=0.0, y=0.0, z=0.0, storey=ground):
        e = run("root.create_entity", f, ifc_class=cls, name=name)
        run("geometry.assign_representation", f, product=e, representation=rep)
        _place(f, e, x=x, y=y, z=z)
        run("spatial.assign_container", f, relating_structure=storey, products=[e])
        return e

    fx, fy, fz, fsx, fsy, fh = SITE["footing"]
    element("IfcFooting", "Footing", run("geometry.add_slab_representation", f, context=body, depth=fh, polyline=[(0, 0), (fsx, 0), (fsx, fsy), (0, fsy)]), fx, fy, fz)
    sx, sy, sz, ssx, ssy, sh = SITE["slab"]
    element("IfcSlab", "Floor slab", run("geometry.add_slab_representation", f, context=body, depth=sh, polyline=[(0, 0), (ssx, 0), (ssx, ssy), (0, ssy)]), sx, sy, sz)
    for name, y in (("Wall A", SITE["wall_a_y"]), ("Wall B", SITE["wall_b_y"])):
        element("IfcWall", name, run("geometry.add_wall_representation", f, context=body, length=4.0, height=3.0, thickness=0.2), 0.0, y, 0.2)
    bx, by, bz = SITE["closed_box"]
    for name, top, x in (("Closed box", True, 8.0), ("Open box", False, 10.0)):
        v, t = _box(0, 0, 0, bx, by, bz, top=top)
        element("IfcBuildingElementProxy", name, run("geometry.add_mesh_representation", f, context=body, vertices=[v], faces=[t]), x, 0.0, 0.0)

    space = run("root.create_entity", f, ifc_class="IfcSpace", name="Room 1")
    _inside(f, space)
    run("aggregate.assign_object", f, relating_object=ground, products=[space])
    rep = run("geometry.add_slab_representation", f, context=body, depth=2.7, polyline=[(0, 0), (4, 0), (4, 4), (0, 4)])
    run("geometry.assign_representation", f, product=space, representation=rep)
    _place(f, space, x=0.0, y=0.0, z=0.2)

    grid = run("root.create_entity", f, ifc_class="IfcGrid", name="Grid")
    _place(f, grid)
    run("spatial.assign_container", f, relating_structure=ground, products=[grid])
    a = run("grid.create_grid_axis", f, grid=grid, axis_tag="A", uvw_axes="UAxes")
    a.AxisCurve = f.createIfcPolyline([f.createIfcCartesianPoint((1000.0, -2000.0)), f.createIfcCartesianPoint((1000.0, 6000.0))])
    one = run("grid.create_grid_axis", f, grid=grid, axis_tag="1", uvw_axes="VAxes")
    one.AxisCurve = f.createIfcPolyline([f.createIfcCartesianPoint((-2000.0, 1000.0)), f.createIfcCartesianPoint((14000.0, 1000.0))])
    return f


def rooms_on_a_floor(rooms: list[tuple[str, tuple[float, float, float, float]]], schema: str = "IFC4") -> ifcopenshell.file:
    """One storey, "Level 1", with a floor slab 12 x 6 m and the rooms given,
    each as (name, (x0, y0, x1, y1)) in metres, 2.7 m tall: a room may lie
    inside another, as a zone is traced inside the room that holds it."""
    run = ifcopenshell.api.run
    f = run("project.create_file", version=schema)
    project = run("root.create_entity", f, ifc_class="IfcProject", name="Rooms")
    mm = run("unit.add_si_unit", f, unit_type="LENGTHUNIT", prefix="MILLI")
    m2 = run("unit.add_si_unit", f, unit_type="AREAUNIT")
    run("unit.assign_unit", f, units=[mm, m2])
    model3d = run("context.add_context", f, context_type="Model")
    body = run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model3d)
    site = run("root.create_entity", f, ifc_class="IfcSite", name="Site")
    bldg = run("root.create_entity", f, ifc_class="IfcBuilding", name="Building")
    level = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="Level 1")
    level.Elevation = 0.0
    run("aggregate.assign_object", f, relating_object=project, products=[site])
    run("aggregate.assign_object", f, relating_object=site, products=[bldg])
    run("aggregate.assign_object", f, relating_object=bldg, products=[level])
    for p in (site, bldg, level):
        _place(f, p)
    slab = run("root.create_entity", f, ifc_class="IfcSlab", name="Floor slab")
    run("geometry.assign_representation", f, product=slab, representation=run("geometry.add_slab_representation", f, context=body, depth=0.2, polyline=[(0, 0), (12, 0), (12, 6), (0, 6)]))
    _place(f, slab, z=-0.2)
    run("spatial.assign_container", f, relating_structure=level, products=[slab])
    for name, (x0, y0, x1, y1) in rooms:
        space = run("root.create_entity", f, ifc_class="IfcSpace", name=name)
        _inside(f, space)
        run("aggregate.assign_object", f, relating_object=level, products=[space])
        rep = run("geometry.add_slab_representation", f, context=body, depth=2.7, polyline=[(0, 0), (x1 - x0, 0), (x1 - x0, y1 - y0), (0, y1 - y0)])
        run("geometry.assign_representation", f, product=space, representation=rep)
        _place(f, space, x=x0, y=y0, z=0.0)
    return f


#: A turned and shifted building (turned_storey): its plan is turned this many degrees about the vertical, its
#: origin is at TURN_ORIGIN (metres, world), and its storey "L1" stands TURN_ORIGIN's z above it.
TURN_DEGREES = 26.03
TURN_ORIGIN = (10.0, 5.0, 3.0)


def _turned(degrees: float, x: float, y: float, z: float) -> np.ndarray:
    m = np.eye(4)
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    m[:2, :2] = [[c, -s], [s, c]]
    m[:3, 3] = (x, y, z)
    return m


def turned_storey(turn_at: str = "site", schema: str = "IFC4") -> ifcopenshell.file:
    """A model in metres whose storey "L1" is turned TURN_DEGREES and shifted to TURN_ORIGIN in world: the turn is in
    the site's placement (`turn_at="site"`) or in the building's (`"building"`), as a model drawn square to its own
    walls and set on its plot is (fact:building-steps-take-plan-points-in-world-coordinates-not-the-storeys-frame-
    2026-10-25). Each placement is given as its WORLD matrix: edit_object_placement makes it relative to its parent."""
    if turn_at not in ("site", "building"):
        raise ValueError(turn_at)
    run = ifcopenshell.api.run
    f = run("project.create_file", version=schema)
    project = run("root.create_entity", f, ifc_class="IfcProject", name="Turned")
    run("unit.assign_unit", f, units=[run("unit.add_si_unit", f, unit_type="LENGTHUNIT")])
    model3d = run("context.add_context", f, context_type="Model")
    run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model3d)
    site = run("root.create_entity", f, ifc_class="IfcSite", name="Site")
    bldg = run("root.create_entity", f, ifc_class="IfcBuilding", name="Building")
    storey = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="L1")
    storey.Elevation = TURN_ORIGIN[2]
    run("aggregate.assign_object", f, relating_object=project, products=[site])
    run("aggregate.assign_object", f, relating_object=site, products=[bldg])
    run("aggregate.assign_object", f, relating_object=bldg, products=[storey])
    x, y, z = TURN_ORIGIN
    at_site = _turned(TURN_DEGREES if turn_at == "site" else 0.0, x, y, 0.0)
    at_building = _turned(TURN_DEGREES, x, y, 0.0)
    run("geometry.edit_object_placement", f, product=site, matrix=at_site)
    run("geometry.edit_object_placement", f, product=bldg, matrix=at_building.copy())
    run("geometry.edit_object_placement", f, product=storey, matrix=_turned(TURN_DEGREES, x, y, z))
    return f


#: wall_with_a_door's sizes, in metres: a wall 5 long, 3 high, 0.2 thick along x from the origin, centred on y = 0;
#: an opening 0.9 wide and 2.1 high through it, 2 m from its start; a door 0.05 thick filling it.
DOOR = {"wall": (5.0, 3.0, 0.2), "opening_at": 2.0, "opening": (0.9, 2.1), "door_thickness": 0.05}


def wall_with_a_door(schema: str = "IFC4") -> ifcopenshell.file:
    """One storey "L1" (metres) holding one wall with an opening cut in it (feature.add_feature) and a door filling
    the opening (feature.add_filling), made the way the skill's recipe makes them
    (fact:measures-and-drawings-skip-opening-subtraction-so-a-cut-wall-reads-whole-2026-10-25). The wall's volume
    with its opening cut is 5 x 3 x 0.2 - 0.9 x 2.1 x 0.2 = 2.622 m3."""
    run = ifcopenshell.api.run
    f = run("project.create_file", version=schema)
    project = run("root.create_entity", f, ifc_class="IfcProject", name="Door")
    run("unit.assign_unit", f, units=[run("unit.add_si_unit", f, unit_type="LENGTHUNIT")])
    model3d = run("context.add_context", f, context_type="Model")
    body = run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model3d)
    site = run("root.create_entity", f, ifc_class="IfcSite", name="Site")
    bldg = run("root.create_entity", f, ifc_class="IfcBuilding", name="Building")
    storey = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="L1")
    storey.Elevation = 0.0
    run("aggregate.assign_object", f, relating_object=project, products=[site])
    run("aggregate.assign_object", f, relating_object=site, products=[bldg])
    run("aggregate.assign_object", f, relating_object=bldg, products=[storey])
    for p in (site, bldg, storey):
        _place(f, p)
    length, height, thick = DOOR["wall"]
    wall = run("root.create_entity", f, ifc_class="IfcWall", name="Wall")
    run("geometry.assign_representation", f, product=wall, representation=run("geometry.add_wall_representation", f, context=body, length=length, height=height, thickness=thick))
    _place(f, wall, y=-thick / 2)
    run("spatial.assign_container", f, relating_structure=storey, products=[wall])
    width, high = DOOR["opening"]
    opening = run("root.create_entity", f, ifc_class="IfcOpeningElement", name="Opening")
    run("geometry.assign_representation", f, product=opening, representation=run("geometry.add_wall_representation", f, context=body, length=width, height=high, thickness=2 * thick))
    _place(f, opening, x=DOOR["opening_at"], y=-thick)
    run("feature.add_feature", f, feature=opening, element=wall)
    door = run("root.create_entity", f, ifc_class="IfcDoor", name="Door")
    run("geometry.assign_representation", f, product=door, representation=run("geometry.add_wall_representation", f, context=body, length=width, height=high, thickness=DOOR["door_thickness"]))
    _place(f, door, x=DOOR["opening_at"], y=-DOOR["door_thickness"] / 2)
    run("feature.add_filling", f, opening=opening, element=door)
    run("spatial.assign_container", f, relating_structure=storey, products=[door])
    return f


#: through_two_storeys(), in metres: storeys GROUND at 0 and LOFT at 3; a wall rising from GROUND through LOFT.
TWO_STOREYS = {"loft_z": 3.0, "wall": (6.0, 6.0, 0.2), "door_at": 1.0, "window_at": 3.5}


def through_two_storeys(schema: str = "IFC4") -> ifcopenshell.file:
    """Two storeys, GROUND (0) and LOFT (3 m), and an outer wall 6 m long and 6 m high that rises from GROUND
    through LOFT: CONTAINED in GROUND and REFERENCED into LOFT (IfcRelReferencedInSpatialStructure), as IFC asks
    of an element that spans storeys. A door fills an opening in it on GROUND (contained in GROUND) and a window
    fills one on LOFT (contained in LOFT), and LOFT holds its own partition.
    fact:loft-plan-still-omits-walls-referenced-into-the-loft-2026-10-25 (Shop sample 671a764fa790c030): a plan
    of the upper storey drew the windows and left out the wall they sit in."""
    run = ifcopenshell.api.run
    f = run("project.create_file", version=schema)
    project = run("root.create_entity", f, ifc_class="IfcProject", name="Two storeys")
    run("unit.assign_unit", f, units=[run("unit.add_si_unit", f, unit_type="LENGTHUNIT")])
    model3d = run("context.add_context", f, context_type="Model")
    body = run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model3d)
    site = run("root.create_entity", f, ifc_class="IfcSite", name="Site")
    bldg = run("root.create_entity", f, ifc_class="IfcBuilding", name="Building")
    ground = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="GROUND")
    loft = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="LOFT")
    ground.Elevation, loft.Elevation = 0.0, TWO_STOREYS["loft_z"]
    run("aggregate.assign_object", f, relating_object=project, products=[site])
    run("aggregate.assign_object", f, relating_object=site, products=[bldg])
    run("aggregate.assign_object", f, relating_object=bldg, products=[ground, loft])
    for p in (site, bldg, ground):
        _place(f, p)
    _place(f, loft, z=TWO_STOREYS["loft_z"])

    def made(cls, name, length, height, thick, x=0.0, y=0.0, z=0.0):
        e = run("root.create_entity", f, ifc_class=cls, name=name)
        rep = run("geometry.add_wall_representation", f, context=body, length=length, height=height, thickness=thick)
        run("geometry.assign_representation", f, product=e, representation=rep)
        _place(f, e, x=x, y=y, z=z)
        return e

    length, height, thick = TWO_STOREYS["wall"]
    wall = made("IfcWall", "Outer wall", length, height, thick)
    run("spatial.assign_container", f, relating_structure=ground, products=[wall])
    run("spatial.reference_structure", f, products=[wall], relating_structure=loft)
    for cls, name, at, z, w, h, storey in (
        ("IfcDoor", "Ground door", TWO_STOREYS["door_at"], 0.0, 0.9, 2.1, ground),
        ("IfcWindow", "Loft window", TWO_STOREYS["window_at"], TWO_STOREYS["loft_z"] + 0.9, 1.2, 1.2, loft),
    ):
        opening = made("IfcOpeningElement", f"Opening for the {name.lower()}", w, h, 2 * thick, x=at, y=-thick / 2, z=z)
        run("feature.add_feature", f, feature=opening, element=wall)
        filling = made(cls, name, w, h, 0.05, x=at, y=thick / 2 - 0.025, z=z)
        run("feature.add_filling", f, opening=opening, element=filling)
        run("spatial.assign_container", f, relating_structure=storey, products=[filling])
    partition = made("IfcWall", "Loft partition", 3.0, 2.4, 0.1, x=1.0, y=2.0, z=TWO_STOREYS["loft_z"])
    run("spatial.assign_container", f, relating_structure=loft, products=[partition])
    return f


def rooms_and_area_outlines(schema: str = "IFC4") -> ifcopenshell.file:
    """rooms_on_a_floor with two rooms side by side, "Unit 1" and "Unit 2", each 6 x 6 m, and two spaces over the
    whole floor that are NOT rooms but area outlines, the two ways a model says so:

    - "FLOOR GFA", as Revit's IFC exporter writes an area from an area plan: an IfcSpace whose PredefinedType says
      nothing, with Revit's own property set "Other" reading Category "Areas", assigned to an IfcGroup named after
      its area scheme ("Gross Building");
    - "LEVEL GFA", as IFC4 says it: PredefinedType GFA (gross floor area)."""
    run = ifcopenshell.api.run
    f = rooms_on_a_floor([("Unit 1", (0, 0, 6, 6)), ("Unit 2", (6, 0, 12, 6)), ("FLOOR GFA", (0, 0, 12, 6)), ("LEVEL GFA", (0, 0, 12, 6))], schema=schema)
    spaces = {s.Name: s for s in f.by_type("IfcSpace")}
    revit_area = spaces["FLOOR GFA"]
    pset = run("pset.add_pset", f, product=revit_area, name="Other")
    run("pset.edit_pset", f, pset=pset, properties={"Category": "Areas", "Area Type": "Gross Building Area"})
    group = run("group.add_group", f, name="Gross Building")
    run("group.assign_group", f, products=[revit_area], group=group)
    for name in ("Unit 1", "Unit 2"):
        room = run("pset.add_pset", f, product=spaces[name], name="Other")
        run("pset.edit_pset", f, pset=room, properties={"Category": "Rooms"})
    if schema != "IFC2X3":
        spaces["LEVEL GFA"].PredefinedType = "GFA"
    return f


#: a_basement(): in metres. Each wall is 12 m long, 3 m high and 0.2 m thick, from its placement along x; each has
#: `doors` openings 0.9 m wide, each holding a door 0.8 m wide (clear of the jambs, so no touching ends); a column
#: 0.3 m square stands clear beyond each wall's far end. POST pierces the checked wall's near end.
BASEMENT = {"wall": (12.0, 3.0, 0.2), "opening": (0.9, 2.1), "door": (0.8, 2.0, 0.05), "column": 0.3, "spacing": (14.0, 3.0)}


def a_basement(walls: int = 6, doors: int = 2, schema: str = "IFC4") -> tuple[ifcopenshell.file, ifcopenshell.entity_instance]:
    """One storey "Basement" holding `walls` walls in rows, each with `doors` doors in openings and a column, and a
    post through the middle wall's near end: (the model, the middle wall). Large storeys are what ifc_clash meshes
    whole (clashing.py)."""
    run = ifcopenshell.api.run
    f = run("project.create_file", version=schema)
    if schema == "IFC2X3":
        _owner(f)
    project = run("root.create_entity", f, ifc_class="IfcProject", name="Basement")
    run("unit.assign_unit", f, units=[run("unit.add_si_unit", f, unit_type="LENGTHUNIT")])
    model3d = run("context.add_context", f, context_type="Model")
    body = run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model3d)
    site = run("root.create_entity", f, ifc_class="IfcSite", name="Site")
    bldg = run("root.create_entity", f, ifc_class="IfcBuilding", name="Building")
    storey = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="Basement")
    storey.Elevation = 0.0
    run("aggregate.assign_object", f, relating_object=project, products=[site])
    run("aggregate.assign_object", f, relating_object=site, products=[bldg])
    run("aggregate.assign_object", f, relating_object=bldg, products=[storey])
    for p in (site, bldg, storey):
        _place(f, p)
    length, height, thick = BASEMENT["wall"]
    width, high = BASEMENT["opening"]
    door_w, door_h, door_t = BASEMENT["door"]
    side = BASEMENT["column"]
    dx, dy = BASEMENT["spacing"]
    per_row = max(1, int(walls**0.5))

    def column(name, x, y):
        c = run("root.create_entity", f, ifc_class="IfcColumn", name=name)
        profile = f.createIfcRectangleProfileDef("AREA", None, None, side, side)
        run("geometry.assign_representation", f, product=c, representation=run("geometry.add_profile_representation", f, context=body, profile=profile, depth=height))
        _place(f, c, x=x, y=y)
        run("spatial.assign_container", f, relating_structure=storey, products=[c])
        return c

    made = []
    for i in range(walls):
        x, y = (i % per_row) * dx, (i // per_row) * dy
        wall = run("root.create_entity", f, ifc_class="IfcWall", name=f"Wall {i:03d}")
        run("geometry.assign_representation", f, product=wall, representation=run("geometry.add_wall_representation", f, context=body, length=length, height=height, thickness=thick))
        _place(f, wall, x=x, y=y)
        run("spatial.assign_container", f, relating_structure=storey, products=[wall])
        for j in range(doors):
            at = x + 1.0 + j * (length - 2.0) / max(doors, 1)
            opening = run("root.create_entity", f, ifc_class="IfcOpeningElement", name=f"Opening {i:03d}.{j}")
            run("geometry.assign_representation", f, product=opening, representation=run("geometry.add_wall_representation", f, context=body, length=width, height=high, thickness=2 * thick))
            _place(f, opening, x=at, y=y - thick / 2)
            run("feature.add_feature", f, feature=opening, element=wall)
            door = run("root.create_entity", f, ifc_class="IfcDoor", name=f"Door {i:03d}.{j}")
            run("geometry.assign_representation", f, product=door, representation=run("geometry.add_wall_representation", f, context=body, length=door_w, height=door_h, thickness=door_t))
            _place(f, door, x=at + (width - door_w) / 2, y=y + (thick - door_t) / 2)
            run("feature.add_filling", f, opening=opening, element=door)
            run("spatial.assign_container", f, relating_structure=storey, products=[door])
        column(f"Column {i:03d}", x + length + 1.0, y + thick / 2)
        made.append(wall)
    middle = made[len(made) // 2]
    m = ifcopenshell.util.placement.get_local_placement(middle.ObjectPlacement)
    column("Post", float(m[0][3]) + side / 2, float(m[1][3]) + thick / 2)
    return f, middle
