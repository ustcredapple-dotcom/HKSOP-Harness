"""Offline LBTEK part selection and HKSOP/0.7 component binding helpers."""
from functools import lru_cache
from copy import deepcopy
from fractions import Fraction
from pathlib import Path

from language.hksop06.lang_core import loads

ROOT = Path(__file__).resolve().parent
__all__ = ["catalog", "select", "native_lens", "native_mount"]


@lru_cache(maxsize=1)
def _parts():
    doc = loads((ROOT / "lbtek.json").read_text(encoding="utf-8"))
    if doc["format"] != "HKSOP-Selection/1":
        raise ValueError("Unsupported parts catalogue")
    for sku, part in doc["parts"].items():
        part["sku"] = sku
        if part["kind"] != "mount":
            lo, hi = part["band_nm"]
            if not (0 < lo <= hi and part["brand"] == "LBTEK"):
                raise ValueError(f"Invalid optical entry {sku}")
    return doc["parts"]


def catalog():
    """Isolated per-call copy. Decimals use the language's exact rational encoding."""
    return deepcopy(_parts())


def _number(x):
    if isinstance(x, bool) or not isinstance(x, (int, float, Fraction)):
        return None
    if isinstance(x, float):
        try:
            return Fraction(str(x))
        except ValueError:
            return None
    return x


def _matches(part, key, requested):
    op = key[:4] if key.startswith(("min_", "max_")) and key not in part else None
    value = part.get(key[4:] if op else key)
    if value is None or requested is None:
        return False
    if isinstance(value, (int, Fraction)) and type(value) is not bool:
        other = _number(requested)
        if other is None:
            return False
        if op == "min_":
            return value >= other
        if op == "max_":
            return value <= other
        return value == other
    return op is None and type(requested) is type(value) and value == requested


def select(kind, wavelength_nm, **filters):
    """Return sorted candidates. Band endpoints are inclusive. Unknowns never match."""
    wave = _number(wavelength_nm)
    if not (kind == "mount" and wavelength_nm is None) and (wave is None or wave <= 0):
        return []
    found = []
    for sku, row in _parts().items():
        if row["kind"] != kind:
            continue
        if kind != "mount":
            lo, hi = row["band_nm"]
            if not lo <= wave <= hi:
                continue
        if all(_matches(row, key, val) for key, val in filters.items()):
            found.append(sku)
    return sorted(found)


def native_lens(sku, wavelength_nm, maps, *, instance="objective"):
    """Bind a single physical PCX to one or more ray1@2 lens operations.

    Nominal EFL at d-line only. A double pass should list both maps once.
    """
    from language.hksop06.lang_core import ident, ids
    ident(instance)
    if not ids(maps):
        raise ValueError("A lens instance needs at least one mapping")
    if sku not in select("lens", wavelength_nm):
        raise ValueError(f"Unsupported lens or wavelength: {sku} at {wavelength_nm} nm")
    item = _parts()[sku]
    return {
        "format": "HKSOP-Components/1",
        "id": f"lbtek-{sku}-{instance}@1",
        "types": {sku: {
            "params": {"focal": item["focal_mm"]}, "factors": {},
            "source": item["source"],
            "note": f"Nominal thin lens at {item['design_nm']} nm. Dispersion not applied.",
        }},
        "instances": {instance: {"type": sku, "maps": list(maps), "bind": {}}},
    }


def native_mount(sku, maps, *, instance="holder", axis="tip", turns=0, limit_urad=None):
    """Bind one axis of a mirror mount. Input turns are mechanical screw turns.

    No motor transfer function, lock error or cross-coupling is inferred. All
    occurrences of this physical mirror share the same control, even on return.
    """
    from language.hksop06.lang_core import ident, ids
    from language.hksop07.period_core import PI

    ident(instance)
    ident(axis)
    if not ids(maps):
        raise ValueError("A mount needs at least one mapping")
    if sku not in select("mount", None):
        raise ValueError(f"Unsupported mount: {sku}")
    part = _parts()[sku]
    u = _number(turns)
    if u is None:
        raise ValueError("Expected finite screw turns")
    deg_to_urad = PI * 1_000_000 / 180
    lo, hi = (a * deg_to_urad for a in part["travel_deg"])
    if limit_urad is not None:
        lim = _number(limit_urad)
        if lim is None or not 0 < lim <= min(-lo, hi):
            raise ValueError("Local limit exceeds reference travel or is not positive")
        lo, hi = -lim, lim
    angle = u * part["deg_per_turn"] * deg_to_urad
    if not lo <= angle <= hi:
        raise ValueError("Mechanical angle exceeds the modelled range")
    ref = part.get("proxy_sku", sku)
    note = f"{part['brand']} {sku}. Mechanical reference LBTEK {ref}. "
    note += "Reference data only. No motor or locking-error calibration."
    return {
        "format": "HKSOP-Components/1",
        "id": f"mount-{sku}-{instance}@1",
        "types": {sku: {
            "source": part["source"], "note": note,
            "params": {"turn": ["@tilt"]},
            "factors": {"tilt": {
                "role": "control", "unit": "urad", "value": angle, "range": [lo, hi],
                "source": f"{note} {part['source']}",
            }},
        }},
        "instances": {instance: {"type": sku, "maps": list(maps), "bind": {"tilt": axis}}},
    }
