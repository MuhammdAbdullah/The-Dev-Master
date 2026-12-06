"""Fastener library: every size of every kind is checked against a hand-calculated volume and size."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # needs the OpenCASCADE wheel

from axiom.engines import fasteners as fx  # engine under test
from axiom.engines import features as ft  # volume and bounding box
from axiom.engines.features import FeatureError  # errors


@pytest.mark.parametrize("size", fx.SIZES)  # M2 to M12
def test_screw_volume_and_size(size):  # shank + head - hex socket
    d, (dk, k, s), length = float(size[1:]), fx.SCREW[size], 12.0  # nominal, head table, length
    shape = fx.screw(size, length)  # build
    expected = math.pi * (d / 2) ** 2 * length + math.pi * (dk / 2) ** 2 * k - fx.hex_area(s) * (k / 2)  # parts
    assert ft.volume(shape) == pytest.approx(expected, rel=1e-6)  # exact
    x0, y0, z0, x1, y1, z1 = ft.bbox(shape)  # extent
    assert (round(x1 - x0, 3), round(z0, 3), round(z1, 3)) == (dk, -length, k)  # head diameter, shank down to -length, head up to k


@pytest.mark.parametrize("size", fx.SIZES)  # M2 to M12
def test_nut_volume_and_size(size):  # hex prism - hole
    d, (s, m) = float(size[1:]), fx.NUT[size]  # nominal, table
    shape = fx.nut(size)  # build
    assert ft.volume(shape) == pytest.approx(fx.hex_area(s) * m - math.pi * (d / 2) ** 2 * m, rel=1e-6)  # exact
    x0, y0, z0, x1, y1, z1 = ft.bbox(shape)  # extent
    assert (round(x1 - x0, 3), round(y1 - y0, 3), round(z1 - z0, 3)) == (s, round(2 * s / math.sqrt(3), 3), m)  # across flats in x, across corners in y, height


@pytest.mark.parametrize("size", fx.SIZES)  # M2 to M12
def test_washer_volume(size):  # disc - hole
    d1, d2, h = fx.WASHER[size]  # table
    assert ft.volume(fx.washer(size)) == pytest.approx(math.pi * ((d2 / 2) ** 2 - (d1 / 2) ** 2) * h, rel=1e-6)  # exact


@pytest.mark.parametrize("size", fx.SIZES)  # M2 to M12
def test_standoff_volume(size):  # hex prism - through hole
    d, (s, _m), length = float(size[1:]), fx.NUT[size], 15.0  # nominal, width, length
    assert ft.volume(fx.standoff(size, length)) == pytest.approx(fx.hex_area(s) * length - math.pi * (d / 2) ** 2 * length, rel=1e-6)  # exact


def test_the_socket_fits_inside_every_head():  # sanity check of the table: the hex socket corners stay inside the head
    for size, (dk, _k, s) in fx.SCREW.items():  # each size
        assert s / math.sqrt(3) < dk / 2, size  # socket corner radius < head radius


def test_make_and_source_keys():  # round trip through the key an assembly component stores
    assert ft.volume(fx.make("screw", "M3", 10)) == pytest.approx(ft.volume(fx.screw("M3", 10)))  # same thing
    key = fx.source_key("screw", "M4", 16)  # key
    assert key == "fastener:screw:M4:16" and ft.volume(fx.from_source_key(key)) == pytest.approx(ft.volume(fx.screw("M4", 16)))  # round trip
    assert fx.designation("screw", "M3", 10) == "Socket head cap screw ISO 4762 M3x10" and fx.designation("nut", "M3") == "Hex nut ISO 4032 M3"  # names
    assert fx.designation("washer", "M5") == "Plain washer ISO 7089 M5" and fx.designation("standoff", "M3", 8) == "Hex standoff M3x8"  # names


def test_errors_are_clear():  # bad input
    with pytest.raises(FeatureError, match="Size must be one of"):
        fx.screw("M7", 10)  # no such size
    with pytest.raises(FeatureError, match="Fastener kind"):
        fx.make("rivet", "M3")  # no such kind
    with pytest.raises(FeatureError, match="length"):
        fx.screw("M3", 0)  # no length
    with pytest.raises(FeatureError, match="length"):
        fx.standoff("M3", -2)  # negative length
    with pytest.raises(FeatureError, match="Not a fastener source"):
        fx.from_source_key("fastener:screw")  # malformed
