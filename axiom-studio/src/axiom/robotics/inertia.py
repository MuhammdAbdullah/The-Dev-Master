"""Inertia tensors for simple shapes (solid, uniform density), in kg m^2."""  # module purpose

from __future__ import annotations  # allow modern type hints

Inertia = tuple[float, float, float, float, float, float]  # ixx, ixy, ixz, iyy, iyz, izz


def box_inertia(mass: float, x: float, y: float, z: float) -> Inertia:  # solid box with sides x, y, z in metres
    k = mass / 12.0  # common factor m/12
    return (k * (y * y + z * z), 0.0, 0.0, k * (x * x + z * z), 0.0, k * (x * x + y * y))  # diagonal tensor


def cylinder_inertia(mass: float, radius: float, length: float) -> Inertia:  # solid cylinder along its local z axis
    side = mass * (3 * radius * radius + length * length) / 12.0  # about x and y
    axial = mass * radius * radius / 2.0  # about z
    return (side, 0.0, 0.0, side, 0.0, axial)  # diagonal tensor


def sphere_inertia(mass: float, radius: float) -> Inertia:  # solid sphere
    i = 2.0 * mass * radius * radius / 5.0  # same about every axis
    return (i, 0.0, 0.0, i, 0.0, i)  # diagonal tensor


def from_freecad_matrix(mass: float, matrix_kg_mm2: list[list[float]]) -> Inertia:  # FreeCAD gives inertia in kg mm^2 (with density applied) about the centre of mass
    s = 1e-6  # mm^2 to m^2
    m = matrix_kg_mm2  # short name
    return (m[0][0] * s, m[0][1] * s, m[0][2] * s, m[1][1] * s, m[1][2] * s, m[2][2] * s)  # upper triangle in SI units
