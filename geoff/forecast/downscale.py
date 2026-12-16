r"""Elevation downscaling of meteorological fields.

The upper Beas valley spans roughly 1,400 m to 6,200 m. A single point
forecast is therefore meaningless for the valley as a whole: at a 6 °C/km
lapse rate the temperature difference between the valley floor and the ridge
above Solang exceeds 20 °C, which is the difference between rain and deep
powder.

Method
------
Temperature is lapsed from the reference elevation to the target:

.. math:: T(z) = T(z_0) - \Gamma (z - z_0)

GEOFF uses a saturated lapse rate of 6.0 °C/km rather than the dry adiabatic
9.8 °C/km, because precipitating air masses are close to saturated and the dry
rate would badly overstate cooling with height during exactly the storms of
interest.

Dew point is lapsed more weakly, at about 2 °C/km, which is standard practice
and reflects that moisture decreases with height more slowly than temperature.
Because the two lapse at different rates, **relative humidity rises with
elevation**, and this is the physically important consequence: the
precipitation-phase calculation sees both a colder and a more humid
atmosphere aloft, and both push towards snow.

Pressure follows the barometric formula, which matters here because the
trivariate phase model takes pressure and because 790 hPa at Manali is far
from the 1013 hPa a sea-level fit implicitly assumes.

Limitations stated plainly
--------------------------
This is a *statistical* downscaling of a coarse model field, not a dynamical
simulation. It cannot create orographic precipitation enhancement, valley cold
pools, temperature inversions, or the wind channelling that a real mountain
atmosphere produces. Inversions matter most: during clear calm winter nights
the valley floor is frequently *colder* than the slopes above it, which is the
exact opposite of what a constant lapse rate predicts.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.forecast.downscale")

#: Magnus coefficients over water, for dew point and saturation vapour pressure.
_MAGNUS_A, _MAGNUS_B = 17.625, 243.04


def downscale_temperature(
    t_ref_c: np.ndarray,
    z_ref_m: float,
    z_target_m: float | np.ndarray,
    lapse_c_per_km: float | None = None,
) -> np.ndarray:
    """Lapse temperature from a reference elevation to a target elevation."""
    gamma = gcfg.LAPSE_RATE_C_PER_KM if lapse_c_per_km is None else lapse_c_per_km
    dz_km = (np.asarray(z_target_m, dtype=float) - float(z_ref_m)) / 1000.0
    return np.asarray(t_ref_c, dtype=float) - gamma * dz_km


def downscale_dewpoint(
    td_ref_c: np.ndarray,
    z_ref_m: float,
    z_target_m: float | np.ndarray,
    lapse_c_per_km: float | None = None,
) -> np.ndarray:
    """Lapse dew point, which falls more slowly with height than temperature."""
    gamma = gcfg.DEWPOINT_LAPSE_C_PER_KM if lapse_c_per_km is None else lapse_c_per_km
    dz_km = (np.asarray(z_target_m, dtype=float) - float(z_ref_m)) / 1000.0
    return np.asarray(td_ref_c, dtype=float) - gamma * dz_km


def saturation_vapour_pressure_hpa(t_c: np.ndarray) -> np.ndarray:
    """Saturation vapour pressure over water by the Magnus formula."""
    t = np.asarray(t_c, dtype=float)
    return 6.1094 * np.exp(_MAGNUS_A * t / (_MAGNUS_B + t))


def relative_humidity_from_dewpoint(
    t_c: np.ndarray, td_c: np.ndarray
) -> np.ndarray:
    """Relative humidity in percent from temperature and dew point."""
    e = saturation_vapour_pressure_hpa(td_c)
    es = saturation_vapour_pressure_hpa(t_c)
    with np.errstate(divide="ignore", invalid="ignore"):
        rh = 100.0 * e / es
    return np.clip(np.nan_to_num(rh, nan=50.0), 1.0, 100.0)


def dewpoint_from_relative_humidity(
    t_c: np.ndarray, rh_pct: np.ndarray
) -> np.ndarray:
    """Dew point from temperature and relative humidity (Magnus inversion)."""
    t = np.asarray(t_c, dtype=float)
    rh = np.clip(np.asarray(rh_pct, dtype=float), 1.0, 100.0)
    gamma = np.log(rh / 100.0) + _MAGNUS_A * t / (_MAGNUS_B + t)
    return _MAGNUS_B * gamma / (_MAGNUS_A - gamma)


def pressure_at_elevation(
    z_m: float | np.ndarray,
    p_ref_hpa: float = 1013.25,
    z_ref_m: float = 0.0,
    t_ref_c: float = 0.0,
) -> np.ndarray:
    """Barometric pressure at elevation, using a mean-layer temperature."""
    z = np.asarray(z_m, dtype=float)
    t_mean_k = 273.15 + t_ref_c - 0.5 * gcfg.LAPSE_RATE_C_PER_KM * (z - z_ref_m) / 1000.0
    t_mean_k = np.maximum(t_mean_k, 200.0)
    return p_ref_hpa * np.exp(-9.80665 * 0.0289644 * (z - z_ref_m) / (8.31447 * t_mean_k))


def freezing_level_from_profile(
    t_ref_c: np.ndarray, z_ref_m: float, lapse_c_per_km: float | None = None
) -> np.ndarray:
    """Elevation of the 0 °C isotherm implied by the reference and lapse rate."""
    gamma = gcfg.LAPSE_RATE_C_PER_KM if lapse_c_per_km is None else lapse_c_per_km
    t = np.asarray(t_ref_c, dtype=float)
    return z_ref_m + (t / gamma) * 1000.0


@dataclass
class ElevationProfile:
    """Meteorological variables resolved across elevation bands."""

    bands_m: np.ndarray
    times: list[str] = field(default_factory=list)
    temperature_c: np.ndarray | None = None       # (n_bands, n_times)
    relative_humidity_pct: np.ndarray | None = None
    dewpoint_c: np.ndarray | None = None
    pressure_hpa: np.ndarray | None = None
    precipitation_mm: np.ndarray | None = None
    reference_elevation_m: float = 0.0
    lapse_c_per_km: float = gcfg.LAPSE_RATE_C_PER_KM
    assumptions: list[str] = field(default_factory=list)

    @property
    def n_bands(self) -> int:
        return int(self.bands_m.size)

    def band_index(self, elevation_m: float) -> int:
        return int(np.argmin(np.abs(self.bands_m - float(elevation_m))))

    def at_elevation(self, elevation_m: float) -> dict[str, np.ndarray]:
        i = self.band_index(elevation_m)
        out: dict[str, np.ndarray] = {}
        for name in ("temperature_c", "relative_humidity_pct", "dewpoint_c",
                     "pressure_hpa", "precipitation_mm"):
            arr = getattr(self, name)
            if arr is not None:
                out[name] = arr[i]
        return out

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "n_bands": self.n_bands,
            "band_range_m": [float(self.bands_m.min()), float(self.bands_m.max())],
            "n_times": len(self.times),
            "reference_elevation_m": self.reference_elevation_m,
            "lapse_c_per_km": self.lapse_c_per_km,
        }
        if self.temperature_c is not None:
            out["temp_at_lowest_band_mean_c"] = round(
                float(np.nanmean(self.temperature_c[0])), 2
            )
            out["temp_at_highest_band_mean_c"] = round(
                float(np.nanmean(self.temperature_c[-1])), 2
            )
        if self.relative_humidity_pct is not None:
            out["rh_at_lowest_band_mean_pct"] = round(
                float(np.nanmean(self.relative_humidity_pct[0])), 1
            )
            out["rh_at_highest_band_mean_pct"] = round(
                float(np.nanmean(self.relative_humidity_pct[-1])), 1
            )
        return out


def build_elevation_profile(
    series,
    bands_m: Sequence[float] | None = None,
    lapse_c_per_km: float | None = None,
    precipitation_gradient_pct_per_km: float = 0.0,
) -> ElevationProfile:
    """Expand a point weather series across elevation bands.

    ``precipitation_gradient_pct_per_km`` optionally applies an orographic
    enhancement to precipitation with height. It defaults to **zero**, because
    GEOFF has no calibrated orographic gradient for this valley and inventing
    one would fabricate the very signal a mountain forecast is judged on. The
    parameter exists so a user with local knowledge can supply a value and see
    its effect, and any non-zero setting is recorded as an assumption.
    """
    bands = np.asarray(
        bands_m if bands_m is not None else gcfg.ELEVATION_BANDS, dtype=float
    )
    gamma = gcfg.LAPSE_RATE_C_PER_KM if lapse_c_per_km is None else lapse_c_per_km
    z_ref = float(
        series.requested_elevation_m
        if series.requested_elevation_m is not None
        else (series.model_elevation_m or 0.0)
    )

    t_ref = series.var("temperature_2m")
    rh_ref = series.var("relative_humidity_2m")
    td_ref = series.var("dew_point_2m")
    if not np.isfinite(td_ref).any():
        td_ref = dewpoint_from_relative_humidity(t_ref, rh_ref)
    precip_ref = series.var("precipitation")
    p_ref = series.var("surface_pressure")
    p_ref_val = float(np.nanmedian(p_ref)) if np.isfinite(p_ref).any() else None

    n_t = series.n_hours
    temp = np.zeros((bands.size, n_t))
    dew = np.zeros((bands.size, n_t))
    rh = np.zeros((bands.size, n_t))
    pres = np.zeros((bands.size, n_t))
    precip = np.zeros((bands.size, n_t))

    assumptions = [
        f"Temperature lapsed at {gamma} degC/km (saturated rate, appropriate "
        "to precipitating air; the dry adiabatic rate would overstate cooling "
        "aloft during a storm).",
        f"Dew point lapsed at {gcfg.DEWPOINT_LAPSE_C_PER_KM} degC/km, so "
        "relative humidity increases with elevation. Both effects push the "
        "phase calculation towards snow at height.",
        f"Reference elevation {z_ref:.0f} m, taken from the elevation the "
        "forecast was downscaled to by the provider.",
    ]

    for i, z in enumerate(bands):
        temp[i] = downscale_temperature(t_ref, z_ref, z, gamma)
        dew[i] = downscale_dewpoint(td_ref, z_ref, z)
        # dew point cannot exceed temperature
        dew[i] = np.minimum(dew[i], temp[i])
        rh[i] = relative_humidity_from_dewpoint(temp[i], dew[i])
        if p_ref_val is not None:
            pres[i] = pressure_at_elevation(
                z, p_ref_val, z_ref, float(np.nanmedian(t_ref)) if np.isfinite(t_ref).any() else 0.0
            )
        else:
            pres[i] = pressure_at_elevation(z)
        if precipitation_gradient_pct_per_km:
            factor = 1.0 + precipitation_gradient_pct_per_km / 100.0 * (z - z_ref) / 1000.0
            precip[i] = precip_ref * max(factor, 0.0)
        else:
            precip[i] = precip_ref

    if precipitation_gradient_pct_per_km:
        assumptions.append(
            f"Orographic precipitation enhancement of "
            f"{precipitation_gradient_pct_per_km}% per km applied. This is a "
            "USER-SUPPLIED assumption, not a calibrated value, and it scales "
            "every snowfall figure in the profile."
        )
    else:
        assumptions.append(
            "No orographic precipitation enhancement applied. Precipitation is "
            "held constant with elevation, which is known to be wrong in "
            "mountain terrain but is preferable to inventing an uncalibrated "
            "gradient. Snowfall totals at high elevation are therefore likely "
            "underestimates."
        )
    assumptions.append(
        "Constant lapse rates cannot represent valley cold pools or "
        "temperature inversions. On clear calm winter nights the valley floor "
        "is often colder than the slopes above, the reverse of what this "
        "downscaling predicts."
    )

    prof = ElevationProfile(
        bands_m=bands, times=list(series.times), temperature_c=temp,
        relative_humidity_pct=rh, dewpoint_c=dew, pressure_hpa=pres,
        precipitation_mm=precip, reference_elevation_m=z_ref,
        lapse_c_per_km=gamma, assumptions=assumptions,
    )
    log.info("elevation profile: %s", prof.summary())
    return prof
