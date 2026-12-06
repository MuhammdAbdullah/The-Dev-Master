"""Hand calculations used to sanity-check every solver result (beam, conduction, convection, duct flow)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # formulas

AIR_NU = 1.5e-5  # kinematic viscosity of air, m²/s
AIR_RHO = 1.2  # density of air, kg/m³


def cantilever_end_load(length_mm: float, width_mm: float, height_mm: float, force_n: float, youngs_mpa: float) -> dict[str, float]:  # Euler-Bernoulli
    inertia = width_mm * height_mm ** 3 / 12.0  # second moment of area, mm⁴
    deflection = force_n * length_mm ** 3 / (3.0 * youngs_mpa * inertia)  # tip deflection, mm
    stress = force_n * length_mm * (height_mm / 2.0) / inertia  # root bending stress, MPa
    return {"tip_deflection_mm": deflection, "root_stress_mpa": stress}  # results


def conduction_rise(power_w: float, length_mm: float, area_mm2: float, k_w_mk: float) -> float:  # 1D bar temperature rise, K
    return power_w * (length_mm / 1000.0) / (k_w_mk * area_mm2 * 1e-6)  # P L / (k A)


def convection_rise(power_w: float, area_mm2: float, h_w_m2k: float) -> float:  # surface-to-air temperature rise, K
    return power_w / (h_w_m2k * area_mm2 * 1e-6)  # P / (h A)


def duct_pressure_drop(length_mm: float, width_mm: float, height_mm: float, velocity_m_s: float) -> dict[str, float]:  # fully developed flow
    dh = 2 * width_mm * height_mm / (width_mm + height_mm) / 1000.0  # hydraulic diameter, m
    re = velocity_m_s * dh / AIR_NU  # Reynolds number
    if re < 2300:  # laminar: rectangular duct friction (Shah and London fit)
        a = min(width_mm, height_mm) / max(width_mm, height_mm)  # aspect ratio ≤ 1
        f_re = 96 * (1 - 1.3553 * a + 1.9467 * a ** 2 - 1.7012 * a ** 3 + 0.9564 * a ** 4 - 0.2537 * a ** 5)  # Darcy f·Re
        f = f_re / re  # Darcy friction factor
        k_inf = 0.6796 + 1.2197 * a + 3.3089 * a ** 2 - 9.5921 * a ** 3 + 8.9089 * a ** 4 - 2.9959 * a ** 5  # Shah and London incremental pressure drop for a flat inlet profile
    else:  # turbulent smooth duct (Blasius)
        f = 0.316 / re ** 0.25  # Darcy friction factor
        k_inf = 0.0  # entrance effect small in turbulent flow; not added
    q = AIR_RHO * velocity_m_s ** 2 / 2  # dynamic pressure, Pa
    dp = f * (length_mm / 1000.0) / dh * q  # Darcy-Weisbach, Pa
    return {"reynolds": re, "friction_factor": f, "pressure_drop_pa": dp,  # fully developed (no entrance or exit losses)
            "developing_pressure_drop_pa": dp + k_inf * q}  # plus the laminar entrance length from a flat inlet profile
