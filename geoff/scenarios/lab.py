r"""The Storm Lab: sliders in, an event reading and an impact estimate out.

What this adds over :mod:`geoff.scenarios.storm`
------------------------------------------------
The preset scenarios answer "what if it were twice as wet". A lab should
answer "what if it were *this* wet", which needs the weather inputs to be
continuous controls. Three pieces make that usable:

``LabParams``
    The slider positions, in one object, convertible to a
    :class:`~geoff.scenarios.storm.StormScenario` so the full model can be
    run at any point in the space.

``detect_event``
    A **transparent** reading of what the parameters describe: which kind of
    event this is, how sure that reading is, and which hazards follow. Every
    statement it makes is a threshold applied to a number computed by the
    forecast chain, and the number is printed beside it. There is no learned
    classifier in this function on purpose: a label that cannot be traced to
    a threshold is not something an emergency manager should act on.

``SurrogateModel``
    A **learned** approximation of the expensive part. Running the road
    network takes about 0.4 s per setting, which is too slow for a slider
    that moves continuously, so a small model is fitted to a grid of real
    runs and predicts the same quantities in microseconds. This one *is*
    fitted rather than written by hand, and it is a neural network by
    default, but it accelerates the interface: it does not replace the
    model, and the view always offers the exact run alongside it.

The distinction matters and is repeated in the module docstring of the
storm engine: GEOFF does not simulate a storm. The lab does not change that.
It changes the *inputs*, and everything after the input is the same code
the live forecast uses.
"""
from __future__ import annotations

import hashlib
import pickle
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from geoff.forecast.downscale import build_elevation_profile
from geoff.forecast.snowfall import forecast_snowfall_profile
from geoff.impact.accessibility import time_to_essential_services
from geoff.impact.network import RoadCondition
from geoff.scenarios.storm import StormScenario, _modified_series

log = get_logger("geoff.scenarios.lab")


#: The five controls, in the order the surrogate sees them. Bounds are the
#: slider ranges: wide enough to cover a plausible forecast error and a
#: genuine outlier, not so wide that half the space is obviously absurd.
PARAM_SPECS: dict[str, dict[str, Any]] = {
    "precip_multiplier": {
        "label": "Precipitation", "slider_label": "Precipitation multiplier",
        "unit": "× forecast", "format": "×%.2f",
        "min": 0.3, "max": 3.0, "step": 0.05, "default": 1.0,
        "help": (
            "A multiplier on every precipitation variable in the forecast. "
            "×1.00 is the forecast as issued; ×2.00 is twice the forecast "
            "precipitation; ×0.50 is half of it."
        ),
    },
    "temperature_offset_c": {
        "label": "Temperature", "slider_label": "Temperature shift",
        "unit": "°C from forecast", "format": "%+.1f °C",
        "min": -8.0, "max": 8.0, "step": 0.5, "default": 0.0,
        "help": (
            "A shift applied to the whole air column in degrees Celsius. "
            "+3.0 °C means 3 °C warmer than the forecast; −7.0 °C means 7 °C "
            "colder. The freezing level moves with it at the lapse rate. "
            "This is what decides rain against snow."
        ),
    },
    "humidity_offset_pct": {
        "label": "Humidity", "slider_label": "Relative humidity shift",
        "unit": "% from forecast", "format": "%+.0f %%",
        "min": -15.0, "max": 15.0, "step": 1.0, "default": 0.0,
        "help": (
            "A shift in relative humidity, in percentage points. +8 % means "
            "8 points more humid than the forecast; −5 % means 5 points "
            "drier. Feeds the rain-versus-snow partition."
        ),
    },
    "duration_multiplier": {
        "label": "Duration", "slider_label": "Duration (share of forecast window)",
        "unit": "× window", "format": "×%.2f",
        "min": 0.5, "max": 2.0, "step": 0.05, "default": 1.0,
        "help": (
            "How much of the forecast window the storm is allowed to use. "
            "×1.00 is the whole window; ×0.50 keeps only the first half of "
            "it. The window cannot be stretched past the forecast, so any "
            "value above ×1.00 gives the same result as ×1.00."
        ),
    },
    "orographic_gradient_pct_per_km": {
        "label": "Orographic gradient", "slider_label": "Orographic gradient",
        "unit": "% per km", "format": "%.0f %%/km",
        "min": 0.0, "max": 60.0, "step": 1.0, "default": 0.0,
        "help": (
            "How much precipitation increases per kilometre of elevation, "
            "in percent. 0 %/km is GEOFF's baseline because it has no "
            "calibrated gradient here; 40 %/km makes rain and snow roughly "
            "40 % heavier a kilometre higher up."
        ),
    },
}

FEATURES: tuple[str, ...] = tuple(PARAM_SPECS)

#: The quantities the surrogate predicts, in the order it returns them.
TARGETS: tuple[str, ...] = (
    "loading_snow_cm", "valley_snow_cm", "valley_rain_mm",
    "median_effective_min", "p90_effective_min",
    "n_over_2h", "n_over_4h", "n_losing_access",
)

#: Bumped when the pickled surrogate's shape changes.
SURROGATE_SCHEMA = 3


def _mean_r2(metrics: dict[str, dict[str, float]]) -> float:
    """Mean held-out R2 over targets that actually vary in the training grid."""
    r2 = [m["r2"] for m in metrics.values() if m.get("std", 0.0) > 1e-6]
    return float(np.mean(r2)) if r2 else float("nan")

TARGET_LABELS: dict[str, str] = {    "loading_snow_cm": "fresh snow in the heaviest 24 h (cm)",
    "valley_snow_cm": "snow at the valley floor (cm, period total)",
    "valley_rain_mm": "rain at the valley floor (mm)",
    "median_effective_min": "median journey to care (min)",
    "p90_effective_min": "slowest tenth, journey to care (min)",
    "n_over_2h": "settlements over 2 h from care",
    "n_over_4h": "settlements over 4 h from care",
    "n_losing_access": "settlements losing vehicle access",
}


@dataclass
class LabParams:
    """One point in the slider space."""

    precip_multiplier: float = 1.0
    temperature_offset_c: float = 0.0
    humidity_offset_pct: float = 0.0
    duration_multiplier: float = 1.0
    orographic_gradient_pct_per_km: float = 0.0

    def as_vector(self) -> np.ndarray:
        return np.array([getattr(self, k) for k in FEATURES], dtype=float)

    @classmethod
    def from_vector(cls, v: Sequence[float]) -> "LabParams":
        return cls(**{k: float(x) for k, x in zip(FEATURES, v)})

    def to_scenario(self, name: str = "Lab setting") -> StormScenario:
        return StormScenario(
            name=name,
            description="Set by hand in the Storm Lab.",
            precip_multiplier=self.precip_multiplier,
            temperature_offset_c=self.temperature_offset_c,
            humidity_offset_pct=self.humidity_offset_pct,
            duration_multiplier=self.duration_multiplier,
            orographic_gradient_pct_per_km=self.orographic_gradient_pct_per_km,
        )

    def label(self) -> str:
        return self.to_scenario().label()

    def is_baseline(self, tol: float = 1e-9) -> bool:
        n = LabParams().as_vector()
        return bool(np.all(np.abs(self.as_vector() - n) < tol))

    def describe(self) -> list[str]:
        """One plain sentence per control that is not at its default."""
        out = []
        if self.precip_multiplier != 1.0:
            direction = "more" if self.precip_multiplier > 1 else "less"
            out.append(
                f"{abs(self.precip_multiplier - 1) * 100:.0f}% {direction} "
                "precipitation than forecast"
            )
        if self.temperature_offset_c:
            warmer = self.temperature_offset_c > 0
            out.append(
                f"{abs(self.temperature_offset_c):.1f} °C "
                f"{'warmer' if warmer else 'colder'} than forecast"
            )
        if self.humidity_offset_pct:
            out.append(f"humidity {self.humidity_offset_pct:+.0f}%")
        if self.duration_multiplier != 1.0:
            out.append(
                f"the first {self.duration_multiplier * 100:.0f}% of the "
                "forecast window"
            )
        if self.orographic_gradient_pct_per_km:
            out.append(
                f"precipitation rising "
                f"{self.orographic_gradient_pct_per_km:.0f}% per km of elevation"
            )
        return out or ["exactly the forecast as issued"]


# ---------------------------------------------------------------- detection

#: Thresholds behind the event labels. They are stated here, in one place,
#: because the labels are only defensible if a reader can check them.
DETECTION_RULES = {
    "heavy_24h_cm": 30.0,
    "extreme_24h_cm": 60.0,
    "valley_snow_cm": 5.0,
    "rain_on_snow_mm": 25.0,
    "snowline_rise_m": 400.0,
    "orographic_ratio": 1.8,
}


def _series_stats(
    params: LabParams,
    series,
    valley_elevation_m: float,
) -> dict[str, Any]:
    """Run the cheap half of the chain and summarise it.

    The snow profile is milliseconds of work; the road routing is not. The
    detector therefore sees everything up to and including the snowfall
    estimate, which is all it needs, and the expensive part is left to the
    surrogate or to an exact run.
    """
    modified = _modified_series(series, params.to_scenario())
    profile = build_elevation_profile(
        modified,
        precipitation_gradient_pct_per_km=params.orographic_gradient_pct_per_km,
    )
    snow = forecast_snowfall_profile(profile, method="bivariate")
    bands = sorted(snow)
    valley_band = min(bands, key=lambda z: abs(z - valley_elevation_m))
    high_band = bands[-1]

    v = snow[valley_band]
    #: Mean valley temperature is the number the phase partition acts on,
    #: so it is the one printed beside the label.
    ti = profile.band_index(valley_elevation_m)
    valley_temp_c = float(np.nanmean(profile.temperature_c[ti])) \
        if profile.temperature_c is not None else float("nan")

    return {
        "profile": profile,
        "snowfall": snow,
        "valley_band": valley_band,
        "valley_temp_c": valley_temp_c,
        "valley_snow_cm": v.total_snow_cm,
        "valley_rain_mm": v.total_rain_mm,
        "valley_peak_24h_cm": v.peak_24h_cm,
        "valley_swe_mm": v.total_swe_mm,
        "high_snow_cm": snow[high_band].total_snow_cm,
        "high_band_m": high_band,
        #: Mean 80%-probability crossing of the rain/snow line over the
        #: period, computed from the same profile the forecast shows.
        "snow_prob_valley": float(np.nanmean(v.p_snow)) if v.p_snow.size else 0.0,
    }


def detect_event(
    params: LabParams, series, valley_elevation_m: float = 2000.0
) -> dict[str, Any]:
    """Name the event the sliders describe, and say why.

    Every branch below is a stated threshold on a number that is returned in
    ``basis``, so the reading can be checked rather than trusted. The
    confidence reflects how far the numbers sit from the threshold, not a
    statistical guarantee.
    """
    st = _series_stats(params, series, valley_elevation_m)
    r = DETECTION_RULES

    peak = st["valley_peak_24h_cm"]
    valley_snow = st["valley_snow_cm"]
    valley_rain = st["valley_rain_mm"]
    p_snow = st["snow_prob_valley"]
    t = st["valley_temp_c"]
    oro_ratio = (
        st["high_snow_cm"] / valley_snow if valley_snow > 1e-6 else float("inf")
    )

    hazards: list[dict[str, str]] = []
    basis: list[str] = []

    rainfall_severe = valley_rain >= r["rain_on_snow_mm"] and p_snow < 0.5
    snow_severe = peak >= r["heavy_24h_cm"]

    if params.duration_multiplier < 1.0:
        basis.append(
            f"the window is cut to the first "
            f"{params.duration_multiplier * 100:.0f}% of the forecast"
        )

    if rainfall_severe and snow_severe:
        kind = "mixed: heavy rain, then snow"
        headline = (
            "A wet start turning to heavy snow, the sequence that loads "
            "roofs and roads together."
        )
        confidence = "moderate"
    elif rainfall_severe:
        kind = "rain-on-snow"
        headline = (
            "Warm, wet conditions onto a lying snowpack. GEOFF flags the "
            "co-occurrence; it does not model snowpack response or runoff."
        )
        confidence = "high" if valley_rain >= 1.5 * r["rain_on_snow_mm"] else "moderate"
        hazards.append({
            "name": "Wet-snow instability",
            "severity": "high",
            "why": (
                f"{valley_rain:.0f} mm of rain with the snow probability at "
                f"the valley floor down to {p_snow:.0%}."
            ),
        })
    elif snow_severe:
        kind = "snowstorm"
        if peak >= r["extreme_24h_cm"]:
            headline = (
                "Extreme snowfall: every road class, including the trunk "
                "route, closes within one 24-hour period."
            )
            confidence = "high"
        else:
            headline = (
                "Heavy snowfall: the through route closes, and access above "
                "the closure point is lost with it."
            )
            confidence = "moderate"
        hazards.append({
            "name": "Road closure",
            "severity": "high" if peak >= r["extreme_24h_cm"] else "moderate",
            "why": (
                f"{peak:.0f} cm of fresh snow in the heaviest 24 h at "
                f"{st['valley_band']:.0f} m."
            ),
        })
    elif valley_snow >= r["valley_snow_cm"]:
        kind = "light snow"
        headline = (
            "Snow reaching the valley floor but staying under the closure "
            "thresholds for the through route."
        )
        confidence = "moderate"
    elif valley_rain > 1.0:
        kind = "rain"
        headline = (
            "Liquid precipitation throughout the profile, so access is not "
            "snow-limited at these settings."
        )
        confidence = "high"
    else:
        kind = "quiet"
        headline = (
            "Little or no precipitation over the window. Nothing in the "
            "access chain is stressed by these settings."
        )
        confidence = "high"

    if oro_ratio >= r["orographic_ratio"] and valley_snow > 1.0:
        hazards.append({
            "name": "High-altitude loading",
            "severity": "moderate",
            "why": (
                f"{st['high_snow_cm']:.0f} cm at {st['high_band_m']:.0f} m "
                f"against {valley_snow:.0f} cm at the valley floor "
                f"(x{oro_ratio:.1f})."
            ),
        })
        basis.append(
            f"precipitation grows x{oro_ratio:.1f} between "
            f"{st['valley_band']:.0f} m and {st['high_band_m']:.0f} m"
        )

    if t < -1.0 and p_snow > 0.8:
        basis.append(f"valley temperature {t:.1f} degC and snow probability {p_snow:.0%}")
    elif t > 2.0:
        basis.append(f"valley temperature {t:.1f} degC keeps the valley in rain")

    if valley_snow > 0:
        basis.append(f"{valley_snow:.0f} cm of snow and {valley_rain:.0f} mm of rain at the valley floor over the window")
    else:
        basis.append(f"{valley_rain:.0f} mm of rain and no snow at the valley floor")

    basis.append(f"peak 24-hour snowfall at the valley band: {peak:.0f} cm")

    return {
        "kind": kind,
        "headline": headline,
        "confidence": confidence,
        "basis": basis,
        "hazards": hazards,
        "stats": {k: v for k, v in st.items()
                  if k not in ("profile", "snowfall")},
        "profile": st["profile"],
        "snowfall": st["snowfall"],
        "rules": dict(r),
    }


# ---------------------------------------------------------------- surrogate


def series_fingerprint(series) -> str:
    """Short stable hash of the forecast the surrogate is fitted to.

    The surrogate learns a mapping from slider positions to outcomes *for
    one forecast*. When the forecast refreshes, that mapping is stale, so
    the cache is keyed on the data rather than on the day.
    """
    h = hashlib.sha256()
    for name in sorted(series.variables):
        arr = np.asarray(series.variables[name], dtype=float)
        h.update(name.encode())
        h.update(np.round(arr, 3).tobytes())
    h.update(str(len(getattr(series, "times", []) or [])).encode())
    return h.hexdigest()[:16]


def _sample_params(
    n: int, seed: int = 0, include: Sequence[LabParams] = ()
) -> list[LabParams]:
    """Space-filling sample of the slider box.

    A plain random sample leaves gaps that the fit interpolates badly. Latin
    hypercube sampling gives one point per stratum in every dimension for the
    same cost, and the extremes are included explicitly because those are
    where a surrogate is most likely to be asked a hard question.
    """
    rng = np.random.default_rng(seed)
    k = len(FEATURES)
    # one stratified sample per dimension, then shuffled independently
    strata = (np.arange(n)[:, None] + rng.random((n, k))) / n
    for j in range(k):
        rng.shuffle(strata[:, j])

    lo = np.array([PARAM_SPECS[f]["min"] for f in FEATURES], dtype=float)
    hi = np.array([PARAM_SPECS[f]["max"] for f in FEATURES], dtype=float)
    pts = [LabParams.from_vector(lo + (hi - lo) * row) for row in strata]

    # baseline and the corners of the box, so extrapolation is never needed
    # for the settings a reader is most likely to try first
    for p in list(include) + [LabParams()]:
        pts.append(p)
    for j in range(k):
        a = LabParams().as_vector(); a[j] = lo[j]
        b = LabParams().as_vector(); b[j] = hi[j]
        pts.extend([LabParams.from_vector(a), LabParams.from_vector(b)])
    return pts


@dataclass
class SurrogateModel:
    """A fitted approximation of the road-network response."""

    family: str
    fingerprint: str
    n_samples: int
    #: Bumped whenever the cached object's shape changes, so a pickle from an
    #: older build is ignored rather than half-loaded.
    schema: int = SURROGATE_SCHEMA
    metrics: dict[str, dict[str, float]] = field(default_factory=dict)
    targets: tuple[str, ...] = TARGETS
    trained_at: float = 0.0
    seconds: float = 0.0
    #: Observed range of every target in the training grid. A regression
    #: asked about a corner of the slider box can return a negative count or
    #: a journey time below the fastest run ever seen; clipping to what the
    #: model actually produced keeps the interface from inventing numbers
    #: that the model itself never generated.
    bounds: dict[str, tuple[float, float]] = field(default_factory=dict)
    #: Every fitted candidate, not just the winner (schema 3+): name ->
    #: {"pipeline", "kind", "metrics", "mean_r2", "score", "architecture"}.
    #: The app can run the neural network live, so it is kept rather than
    #: discarded after the bake-off.
    candidates: dict[str, dict[str, Any]] = field(default_factory=dict)
    _model: Any = None
    _scaler: Any = None

    def predict(self, params: LabParams) -> dict[str, float]:
        v = params.as_vector().reshape(1, -1)
        out = self._model.predict(v)[0]
        pred = {k: float(x) for k, x in zip(self.targets, out)}
        for k, (lo, hi) in self.bounds.items():
            if k in pred:
                pred[k] = float(np.clip(pred[k], lo, hi))
        return pred

    def accuracy(self) -> dict[str, Any]:
        """Typical and worst held-out error, in each target's own units."""
        informative = {
            k: m for k, m in self.metrics.items() if m.get("std", 0) > 1e-6
        }
        r2 = [m["r2"] for m in informative.values()]
        worst = min(
            informative.items(), key=lambda kv: kv[1]["r2"]
        ) if informative else ("", {"r2": float("nan")})
        return {
            "mean_r2": float(np.mean(r2)) if r2 else float("nan"),
            "worst_target": worst[0],
            "worst_r2": worst[1]["r2"],
            "mae": {k: m["mae"] for k, m in self.metrics.items()},
        }

    def summary(self) -> dict[str, Any]:
        return {
            "family": self.family,
            "n_samples": self.n_samples,
            "fingerprint": self.fingerprint,
            "trained_at": self.trained_at,
            "seconds": round(self.seconds, 1),
            "metrics": self.metrics,
            "candidates": {
                name: {
                    "kind": c.get("kind"),
                    "metrics": c.get("metrics"),
                    "mean_r2": c.get("mean_r2"),
                    "score": c.get("score"),
                    "architecture": c.get("architecture"),
                    "selected": name == self.family,
                }
                for name, c in (self.candidates or {}).items()
            },
        }


def _fit_candidates(x: np.ndarray, y: np.ndarray, seed: int):
    """Fit a neural net and a gradient-boosted model, return both."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.multioutput import MultiOutputRegressor
    from sklearn.neural_network import MLPRegressor
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    out = {}
    out["neural (MLP)"] = Pipeline([
        ("scale", StandardScaler()),
        ("mlp", MLPRegressor(
            hidden_layer_sizes=(64, 32), activation="relu",
            alpha=1e-4, learning_rate_init=3e-3, max_iter=3000,
            early_stopping=True, n_iter_no_change=40,
            validation_fraction=0.15, random_state=seed,
        )),
    ])
    # One booster per target: this sklearn version's histogram booster is
    # single-output, and eight small models fit the same grid faster than
    # one deep model would.
    out["gradient boosting"] = Pipeline([
        ("scale", StandardScaler()),
        ("hgb", MultiOutputRegressor(HistGradientBoostingRegressor(
            max_iter=300, learning_rate=0.08, max_leaf_nodes=15,
            min_samples_leaf=4, l2_regularization=1e-3, random_state=seed,
        ))),
    ])
    fitted = {}
    for name, pipe in out.items():
        pipe.fit(x, y)
        fitted[name] = pipe
    return fitted


def train_surrogate(
    series,
    net,
    settlements: Sequence[dict],
    facilities: Sequence[dict],
    n_samples: int = 120,
    seed: int = 7,
    valley_elevation_m: float = 2000.0,
    progress: Callable[[float, str], None] | None = None,
) -> SurrogateModel:
    """Fit the lab's fast path to a grid of real model runs.

    Each grid point is a full scenario: the modified weather series, the
    elevation profile, the snowfall estimate and the road routing. That is
    what makes the surrogate's predictions meaningful: it is fitting the
    model, not a hand-written formula that looks like one.
    """
    t0 = time.time()
    pts = _sample_params(n_samples, seed=seed)
    rows: list[dict[str, float]] = []
    skipped = 0

    for i, p in enumerate(pts):
        try:
            s = _run_once(series, p, net, settlements, facilities,
                          valley_elevation_m)
        except Exception as exc:  # a single bad corner must not lose the set
            skipped += 1
            log.warning("surrogate sample %d failed: %s", i, exc)
            continue
        row = {**{k: float(getattr(p, k)) for k in FEATURES}, **s}
        rows.append(row)
        if progress is not None and (i % 5 == 0 or i == len(pts) - 1):
            progress((i + 1) / len(pts), f"{i + 1} of {len(pts)} settings run")

    if not rows:
        raise RuntimeError("every surrogate sample failed")

    x = np.array([[r[k] for k in FEATURES] for r in rows], dtype=float)
    y = np.array([[r[k] for k in TARGETS] for r in rows], dtype=float)

    # Held-out split, by sample: a model that memorises the grid would score
    # perfectly in-sample and tell a reader nothing about slider positions
    # between grid points, which is the only place it is ever used.
    rng = np.random.default_rng(seed + 1)
    idx = rng.permutation(len(rows))
    n_test = max(4, int(round(0.2 * len(rows))))
    test, train = idx[:n_test], idx[n_test:]

    fitted = _fit_candidates(x[train], y[train], seed)
    best_name, best = None, np.inf
    metrics_all: dict[str, dict[str, dict[str, float]]] = {}
    scores: dict[str, float] = {}
    for name, pipe in fitted.items():
        pred = pipe.predict(x[test])
        per = {}
        for j, target in enumerate(TARGETS):
            truth = y[test, j]
            err = pred[:, j] - truth
            std = float(np.std(truth))
            denom = float(np.sum((truth - truth.mean()) ** 2))
            r2 = 1.0 - float(np.sum(err ** 2)) / denom if denom > 1e-9 else 0.0
            per[target] = {
                "r2": round(r2, 3),
                "mae": round(float(np.mean(np.abs(err))), 3),
                "std": round(std, 3),
            }
        metrics_all[name] = per
        # Selection by normalised error rather than R2: two of these targets
        # (settlements losing access, and the over-4h count) are nearly
        # constant across the slider box, and R2 on a near-constant target
        # swings wildly on a handful of held-out points without saying
        # anything about the fit. MAE divided by the target's own spread
        # stays meaningful in that situation.
        score = float(np.mean([
            m["mae"] / max(m["std"], 1e-6) for m in per.values()
        ]))
        scores[name] = score
        if score < best:
            best_name, best = name, score

    # Keep every candidate (with its real architecture) so the neural network
    # can be run live next to the boosted trees instead of being thrown away.
    candidates: dict[str, dict[str, Any]] = {}
    for name, pipe in fitted.items():
        kind = "mlp" if "mlp" in pipe.named_steps else "boosted_trees"
        arch: dict[str, Any] = {}
        if kind == "mlp":
            mlp = pipe.named_steps["mlp"]
            arch = {
                "hidden_layers": [int(n) for n in mlp.hidden_layer_sizes],
                "activation": mlp.activation,
                "n_inputs": len(FEATURES),
                "n_outputs": len(TARGETS),
                "n_weights": int(sum(w.size for w in mlp.coefs_) + sum(b.size for b in mlp.intercepts_)),
                "optimizer": mlp.solver,
                "alpha": mlp.alpha,
                "learning_rate_init": mlp.learning_rate_init,
                "max_iter": mlp.max_iter,
                "early_stopping": bool(mlp.early_stopping),
                "n_iter": int(mlp.n_iter_),
                "n_layers": len(mlp.coefs_) + 1,
            }
        else:
            ests = list(pipe.named_steps["hgb"].estimators_)
            n_trees = int(sum(len(e._predictors) for e in ests))
            arch = {
                "n_trees": n_trees,
                "max_iter": 300,
                "learning_rate": 0.08,
                "max_leaf_nodes": 15,
                "min_samples_leaf": 4,
                "l2_regularization": 1e-3,
                "n_inputs": len(FEATURES),
                "n_outputs": len(TARGETS),
            }
        candidates[name] = {
            "pipeline": pipe,
            "kind": kind,
            "metrics": metrics_all[name],
            "mean_r2": round(_mean_r2(metrics_all[name]), 3),
            "score": round(scores[name], 4),
            "architecture": arch,
        }

    model = SurrogateModel(
        family=best_name or "neural (MLP)",
        fingerprint=series_fingerprint(series),
        n_samples=len(rows),
        metrics=metrics_all[best_name],
        trained_at=time.time(),
        seconds=time.time() - t0,
        bounds={
            k: (float(y[:, j].min()), float(y[:, j].max()))
            for j, k in enumerate(TARGETS)
        },
        candidates=candidates,
        _model=fitted[best_name],
        _scaler=fitted[best_name].named_steps["scale"],
    )
    log.info(
        "surrogate trained: %s on %d settings in %.1fs, held-out scores %s",
        model.family, model.n_samples, model.seconds,
        {n: round(_mean_r2(m), 3) for n, m in metrics_all.items()},
    )
    return model


def _run_once(
    series, params: LabParams, net, settlements, facilities, valley_elevation_m
) -> dict[str, float]:
    """One exact evaluation of a slider setting, in surrogate target order."""
    modified = _modified_series(series, params.to_scenario())
    profile = build_elevation_profile(
        modified,
        precipitation_gradient_pct_per_km=params.orographic_gradient_pct_per_km,
    )
    snow = forecast_snowfall_profile(profile, method="bivariate")
    bands = sorted(snow)
    valley_band = min(bands, key=lambda z: abs(z - valley_elevation_m))
    v = snow[valley_band]
    loading = float(v.peak_24h_cm)

    cond = RoadCondition.from_snow(loading)
    ttes = time_to_essential_services(net, settlements, facilities, cond)
    eff = np.array(
        [r["ttes_effective_min"] for r in ttes.rows
         if np.isfinite(r["ttes_effective_min"])], dtype=float,
    )
    return {
        "loading_snow_cm": loading,
        "valley_snow_cm": float(v.total_snow_cm),
        "valley_rain_mm": float(v.total_rain_mm),
        "median_effective_min": float(np.median(eff)) if eff.size else 0.0,
        "p90_effective_min": (
            float(np.percentile(eff, 90)) if eff.size else 0.0
        ),
        "n_over_2h": float((eff > 120).sum()) if eff.size else 0.0,
        "n_over_4h": float((eff > 240).sum()) if eff.size else 0.0,
        "n_losing_access": float(len(ttes.snow_closed)),
    }


def exact_run(
    series, params: LabParams, net, settlements, facilities,
    valley_elevation_m: float = 2000.0,
) -> dict[str, float]:
    """The full model at one setting, for checking the surrogate."""
    return _run_once(series, params, net, settlements, facilities,
                     valley_elevation_m)


def one_at_a_time(
    model: "SurrogateModel",
    params: LabParams,
    targets: Sequence[str] = ("median_effective_min", "loading_snow_cm"),
) -> list[dict[str, Any]]:
    """How much each slider moves the predicted outcome, others held.

    For every control the slider range is swept end to end with the other
    four left where the user has them, and the predicted target is read at
    the low end, at the current setting and at the high end. The swing is
    the distance between the ends. This is the surrogate being used as
    designed: a cheap query over the fitted response surface, not a new
    model. It answers "which knob matters most right now", which is the
    question a reader has after seeing one number move.

    Returns rows sorted by the first target's swing, largest first.
    """
    base = params.as_vector()
    out: list[dict[str, Any]] = []
    for j, f in enumerate(FEATURES):
        spec = PARAM_SPECS[f]
        lo_v = base.copy()
        hi_v = base.copy()
        lo_v[j] = float(spec["min"])
        hi_v[j] = float(spec["max"])
        p_lo = model.predict(LabParams.from_vector(lo_v))
        p_hi = model.predict(LabParams.from_vector(hi_v))
        row: dict[str, Any] = {
            "feature": f, "label": spec["label"], "unit": spec["unit"],
            "low_value": float(spec["min"]), "high_value": float(spec["max"]),
            "current": float(getattr(params, f)),
        }
        for t in targets:
            row[f"{t}_low"] = float(p_lo[t])
            row[f"{t}_high"] = float(p_hi[t])
            row[f"{t}_swing"] = abs(float(p_hi[t]) - float(p_lo[t]))
        out.append(row)
    key = f"{targets[0]}_swing" if targets else "feature"
    out.sort(key=lambda r: -float(r.get(key, 0.0)))
    return out


def response_sweep(
    model: "SurrogateModel",
    params: LabParams,
    feature: str,
    target: str = "median_effective_min",
    n: int = 41,
) -> tuple[np.ndarray, np.ndarray]:
    """Predicted target as one slider is swept across its full range."""
    if feature not in PARAM_SPECS:
        raise KeyError(feature)
    spec = PARAM_SPECS[feature]
    xs = np.linspace(float(spec["min"]), float(spec["max"]), int(n))
    base = params.as_vector()
    j = FEATURES.index(feature)
    ys = []
    for x in xs:
        v = base.copy()
        v[j] = float(x)
        ys.append(model.predict(LabParams.from_vector(v))[target])
    return xs, np.asarray(ys, dtype=float)


def ceiling(pred: dict[str, float]) -> dict[str, Any] | None:
    """Say when the road model has run out of resolution at this setting.

    Above the trunk closure depth every class is shut and the whole network
    moves at walking pace, so two very different storms produce identical
    access numbers. Presenting that plateau without comment would let a
    reader conclude the valley is indifferent to another 60 cm of snow.
    """
    trunk_cm = float(gcfg.ROAD_CLOSURE_SNOW_CM.get("trunk", 40.0))
    loading = pred.get("loading_snow_cm", 0.0)
    if loading < trunk_cm:
        return None
    return {
        "trunk_closure_cm": trunk_cm,
        "loading_cm": loading,
        "text": (
            f"At {loading:.0f} cm of fresh snow in 24 hours every road class, "
            f"including the trunk route (closes at {trunk_cm:.0f} cm), is shut "
            "and the whole network is at walking pace. Access numbers stop "
            "responding above this point: the snow figure still rises, the "
            "journey times do not. Distinguishing this from a worse storm "
            "would need clearance rates and ploughing priorities that GEOFF "
            "does not have."
        ),
    }


# ------------------------------------------------------------------ storage
def _cache_path(area_key: str, fingerprint: str) -> Path:
    # Per-area cache; Manali keeps using the legacy GEOFF_CACHE directory.
    return gcfg.area_cache_dir(area_key) / f"storm_lab_surrogate_{area_key}_{fingerprint}.pkl"


def save_surrogate(model: SurrogateModel, area_key: str) -> Path:
    """Write the surrogate for this forecast and drop older ones.

    Only one forecast is current, so a pickle keyed to a previous forecast
    will never be loaded again. Keeping them would leave a multi-megabyte
    file behind on every refresh.
    """
    p = _cache_path(area_key, model.fingerprint)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("wb") as fh:
        pickle.dump(model, fh)
    for old in p.parent.glob(f"storm_lab_surrogate_{area_key}_*.pkl"):
        if old != p:
            try:
                old.unlink()
            except OSError:
                pass
    return p


def load_surrogate(area_key: str, fingerprint: str) -> SurrogateModel | None:
    p = _cache_path(area_key, fingerprint)
    if not p.exists():
        return None
    try:
        with p.open("rb") as fh:
            model = pickle.load(fh)
    except Exception as exc:  # a stale pickle must not break the view
        log.warning("surrogate cache unreadable (%s); ignoring", exc)
        return None
    if not isinstance(model, SurrogateModel) or model.fingerprint != fingerprint:
        return None
    if getattr(model, "schema", 0) != SURROGATE_SCHEMA:
        log.info("surrogate cache is from an older schema; it will be refitted")
        return None
    return model


def get_or_train(
    series,
    net,
    settlements: Sequence[dict],
    facilities: Sequence[dict],
    area_key: str = gcfg.DEFAULT_STUDY_AREA,
    n_samples: int = 120,
    progress: Callable[[float, str], None] | None = None,
    valley_elevation_m: float | None = None,
) -> SurrogateModel:
    """Load the cached surrogate for this forecast, or fit a new one."""
    fp = series_fingerprint(series)
    cached = load_surrogate(area_key, fp)
    if cached is not None:
        return cached
    if valley_elevation_m is None:
        area = gcfg.STUDY_AREAS.get(area_key)
        valley_elevation_m = float(getattr(area, "reference_elevation_m", 2000.0))
    model = train_surrogate(
        series, net, settlements, facilities, n_samples=n_samples,
        progress=progress, valley_elevation_m=valley_elevation_m,
    )
    save_surrogate(model, area_key)
    return model
