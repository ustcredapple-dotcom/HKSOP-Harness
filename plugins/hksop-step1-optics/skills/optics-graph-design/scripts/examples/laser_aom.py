"""Edit the design parameters here, then replay with the Step 1 runner."""
from optical_graph.laser import laser_split


def build_graph():
    return laser_split(wavelength_nm=556, power_mw=100, diameter_mm=0.8,
                       source_height_mm=100, plane_height_mm=62.5,
                       branches=(("SP", -80, 1), ("DIR", 0, 1), ("DP", 80, 1)),
                       input_dump_fraction=0.1, trunk_weight=1, f_mm=100,
                       active_aperture_mm=2)
