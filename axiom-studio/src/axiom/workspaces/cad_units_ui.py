"""Spin box that shows a length in the active unit system (MMGS, IPS, CGS) while the program works in millimetres."""  # module purpose

from __future__ import annotations  # modern hints

from PySide6.QtWidgets import QDoubleSpinBox  # base widget

from ..engines import cad_units as units  # unit systems


class MmSpinBox(QDoubleSpinBox):  # setValue, setRange and value() all speak millimetres; the user sees and types the unit system's length
    def __init__(self, parent=None) -> None:  # build
        super().__init__(parent)  # base
        self._u = units.current()  # unit system the box shows
        self._lo_mm, self._hi_mm = 0.0, 99.99  # limits in mm (Qt's own default range)
        self._exact: float | None = None  # last value set by the program, in mm
        self._want_decimals = 2  # digits the caller asked for
        super().setSuffix(" " + self._u.length)  # shows mm, in or cm
        super().setDecimals(max(self._want_decimals, self._u.decimals))  # enough digits for inches

    def setSuffix(self, text: str) -> None:  # callers pass " mm"; the unit system decides
        pass  # ignored on purpose

    def setDecimals(self, n: int) -> None:  # keep at least the unit system's digits
        self._want_decimals = n  # remember
        super().setDecimals(max(n, self._u.decimals))  # base

    def setRange(self, lo: float, hi: float) -> None:  # limits are given in mm
        self._lo_mm, self._hi_mm = lo, hi  # remember
        super().setRange(self._u.to_display(lo), self._u.to_display(hi))  # converted

    def setValue(self, mm: float) -> None:  # value in mm
        self._exact = mm  # the box rounds what it shows; the program keeps the exact mm until the user types something else
        super().setValue(self._u.to_display(mm))  # converted

    def value(self) -> float:  # value in mm
        shown = super().value()  # what the box holds
        if self._exact is not None and abs(shown - round(self._u.to_display(self._exact), self.decimals())) < 1e-12:  # unchanged by the user
            return self._exact  # exact mm, no rounding drift
        return self._u.from_display(shown)  # typed value converted

    def display_value(self) -> float:  # the number the user sees
        return super().value()  # raw

    def retarget(self) -> None:  # the unit system changed: same millimetres, new display
        mm = self.value()  # keep this
        self._u = units.current()  # new system
        super().setSuffix(" " + self._u.length)  # unit
        super().setDecimals(max(self._want_decimals, self._u.decimals))  # digits
        super().setRange(self._u.to_display(self._lo_mm), self._u.to_display(self._hi_mm))  # limits
        super().setValue(self._u.to_display(mm))  # value
