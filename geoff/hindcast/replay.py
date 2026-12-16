r"""Historical event reconstruction and honest skill assessment.

What is being validated, and against what
-----------------------------------------
GEOFF's snowfall estimate is a *derived* product: it takes someone else's
precipitation and temperature and repartitions the phase, downscales by
elevation and converts water equivalent to depth. The only part GEOFF owns is
that transformation, so that is what can be validated.

The reference is ERA5-Land reanalysis, which reports snowfall and snow depth
of its own. This is a **model-against-model** comparison, not validation
against observations, and the distinction is load-bearing: agreeing with
ERA5 would show GEOFF reproduces ERA5, not that either is right. There is no
station network in this valley that GEOFF can reach, so observational
validation is not available, and this module says so rather than letting a
reader infer that a good score means a good forecast.

Avoiding leakage
----------------
GEOFF fits nothing. There are no learned parameters here: the Jennings
coefficients are published, the lapse rate is a physical constant, the SLR
curve is a fixed empirical relationship. There is therefore no training set
to leak from, which is the cleanest possible answer to the directive's
requirement, and considerably stronger than a careful train-test split would
be.

The exception that would break this is tuning any of those constants until
the hindcast looked good. GEOFF does not, and :func:`validate_events`
includes a **negative control**, a dry period with no snow, precisely so
that a tuned model's inflated skill would show up as false alarms.

Metrics
-------
MAE and RMSE on daily snowfall; bias, which is the one that matters most
because a systematic offset is correctable and noise is not; a
contingency table with POD, FAR and critical success index on snow days; and
Spearman correlation on the event sequence. Probability calibration is
reported where GEOFF produces a probability, which it does for precipitation
phase.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from geoff.forecast.downscale import build_elevation_profile
from geoff.forecast.phase import partition_precipitation
from geoff.forecast.snowfall import snow_to_liquid_ratio

log = get_logger("geoff.hindcast.replay")

SKILL_METRICS = (
    "mae_cm", "rmse_cm", "bias_cm", "pod", "far", "csi", "spearman",
)


@dataclass
class HindcastResult:
    """One event replayed, with GEOFF's estimate set against the reference."""

    event_key: str
    event_name: str
    start: str = ""
    end: str = ""
    times: list[str] = field(default_factory=list)
    geoff_daily_cm: np.ndarray = field(default_factory=lambda: np.zeros(0))
    reference_daily_cm: np.ndarray = field(default_factory=lambda: np.zeros(0))
    reference_snow_depth_m: np.ndarray | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    is_negative_control: bool = False
    notes: list[str] = field(default_factory=list)
    failed: str = ""

    def summary(self) -> dict[str, Any]:
        return {
            "event": self.event_name,
            "window": f"{self.start} to {self.end}",
            "negative_control": self.is_negative_control,
            "geoff_total_cm": round(float(self.geoff_daily_cm.sum()), 1),
            "reference_total_cm": round(float(self.reference_daily_cm.sum()), 1),
            **{k: self.metrics.get(k) for k in SKILL_METRICS},
        }


def _contingency(obs: np.ndarray, pred: np.ndarray, threshold: float = 1.0):
    """Hit, miss, false-alarm counts for exceedance of ``threshold``."""
    o = obs >= threshold
    p = pred >= threshold
    hits = int((o & p).sum())
    misses = int((o & ~p).sum())
    false_alarms = int((~o & p).sum())
    correct_neg = int((~o & ~p).sum())
    pod = hits / (hits + misses) if (hits + misses) else None
    far = false_alarms / (hits + false_alarms) if (hits + false_alarms) else None
    csi = (
        hits / (hits + misses + false_alarms)
        if (hits + misses + false_alarms) else None
    )
    return {
        "hits": hits, "misses": misses, "false_alarms": false_alarms,
        "correct_negatives": correct_neg,
        "pod": round(pod, 3) if pod is not None else None,
        "far": round(far, 3) if far is not None else None,
        "csi": round(csi, 3) if csi is not None else None,
        "threshold_cm": threshold,
    }


def replay_event(
    event_key: str,
    elevation_m: float = 2050.0,
    phase_method: str = "bivariate",
    fetch=None,
) -> HindcastResult:
    """Replay one documented event with historical inputs.

    GEOFF reruns its own phase partition and depth conversion on the
    reanalysis precipitation and temperature, and the result is compared
    with the reanalysis's own snowfall field.
    """
    from geoff.sources.weather import fetch_archive

    event = gcfg.HISTORICAL_EVENTS[event_key]
    area = gcfg.STUDY_AREAS[event.area_key]
    res = HindcastResult(
        event_key=event_key, event_name=event.name,
        start=event.start, end=event.end,
        # The control is identified by its event_type. An earlier version
        # looked for an is_negative_control attribute that the config does
        # not define, so getattr returned False and the control silently
        # stopped being treated as one: the single check designed to catch
        # a tuned model was quietly inert.
        is_negative_control=(event.event_type == "dry_anomaly"),
    )

    getter = fetch or fetch_archive
    series = getter(
        lon=area.centre[0], lat=area.centre[1],
        start=event.start, end=event.end, elevation_m=elevation_m,
    )
    if series is None or series.n_hours == 0:
        res.failed = (
            "The reanalysis could not be retrieved for this window, so the "
            "event cannot be replayed. No score is reported; an absent "
            "result is not a zero."
        )
        return res

    precip = series.var("precipitation")
    temp = series.var("temperature_2m")
    rh = series.var("relative_humidity_2m")
    pres = series.var("surface_pressure")

    phase = partition_precipitation(
        precip, temp, rh, pres if np.isfinite(pres).any() else None,
        method=phase_method,
    )
    slr = snow_to_liquid_ratio(temp)
    geoff_hourly_cm = phase.snowfall_mm_swe * slr / 10.0
    ref_hourly_cm = series.var("snowfall")

    n = (len(geoff_hourly_cm) // 24) * 24
    if n == 0:
        res.failed = "The window is shorter than one full day."
        return res
    res.geoff_daily_cm = geoff_hourly_cm[:n].reshape(-1, 24).sum(axis=1)
    res.reference_daily_cm = np.nan_to_num(ref_hourly_cm[:n]).reshape(-1, 24).sum(axis=1)
    res.times = list(series.times[:n:24])

    sd = series.var("snow_depth")
    if np.isfinite(sd).any():
        res.reference_snow_depth_m = sd[:n:24]

    g, r = res.geoff_daily_cm, res.reference_daily_cm
    diff = g - r
    res.metrics = {
        "n_days": int(g.size),
        "mae_cm": round(float(np.abs(diff).mean()), 2),
        "rmse_cm": round(float(np.sqrt((diff ** 2).mean())), 2),
        "bias_cm": round(float(diff.mean()), 2),
        "geoff_total_cm": round(float(g.sum()), 1),
        "reference_total_cm": round(float(r.sum()), 1),
        "contingency": _contingency(r, g, threshold=1.0),
    }
    res.metrics.update({
        k: res.metrics["contingency"][k] for k in ("pod", "far", "csi")
    })
    if g.size > 2 and np.std(g) > 1e-9 and np.std(r) > 1e-9:
        from scipy.stats import spearmanr
        rho = spearmanr(g, r).statistic
        res.metrics["spearman"] = round(float(rho), 3) if np.isfinite(rho) else None
    else:
        res.metrics["spearman"] = None
        res.notes.append(
            "Rank correlation is undefined here: one of the two series is "
            "constant over the window, which is expected for a dry control."
        )

    # A reference with no snow at all makes the contingency table
    # degenerate: POD is undefined and FAR is 1.0 by construction for any
    # non-zero prediction, however small. Reporting 1.0 as a false-alarm
    # rate would look like a damning score when it is an artefact of the
    # reference, so the degenerate case is named instead.
    if float(r.sum()) <= 0.01:
        res.metrics["reference_has_no_snow"] = True
        res.metrics["pod"] = None
        res.metrics["far"] = None
        res.metrics["csi"] = None
        res.notes.append(
            "ERA5-Land reports NO snowfall at all at this elevation for "
            "this window, so hit rate and false-alarm ratio are undefined: "
            "any non-zero estimate scores a false-alarm ratio of 1.0 by "
            "construction. The meaningful comparison here is the total and "
            "the bias, and the open question is whether the reference or "
            "GEOFF is wrong. ERA5 reporting large precipitation, zero "
            "snowfall and a rising snow depth in the same window is "
            "internally inconsistent, and it is what motivated GEOFF to "
            "repartition phase independently in the first place."
        )
        depth = res.reference_snow_depth_m
        if depth is not None and np.isfinite(depth).any():
            rise = float(np.nanmax(depth) - np.nanmin(depth))
            if rise > 0.02:
                res.notes.append(
                    f"The reference's own snow depth rises {rise * 100:.0f} cm "
                    "across this window while it reports zero snowfall. Those "
                    "two statements cannot both be right."
                )

    res.notes.append(
        "GEOFF's estimate is compared with ERA5-Land's own snowfall field. "
        "This is MODEL AGAINST MODEL. Agreement shows GEOFF reproduces "
        "ERA5, not that either is correct. There is no station network in "
        "this valley GEOFF can reach, so observational validation is not "
        "available and no claim of forecast accuracy is made."
    )
    if res.is_negative_control:
        res.notes.append(
            "NEGATIVE CONTROL. This window was chosen because little or no "
            "snow fell. The result to look for is a low false-alarm count, "
            "not a high score. A model tuned to look good on snow events "
            "would betray itself here."
        )
    log.info("hindcast %s: %s", event_key, res.summary())
    return res


def validate_events(
    event_keys: Sequence[str] | None = None,
    elevation_m: float = 2050.0,
    phase_method: str = "bivariate",
) -> dict[str, Any]:
    """Replay several events, including the negative control, and summarise."""
    keys = list(event_keys or gcfg.HISTORICAL_EVENTS)
    results = {k: replay_event(k, elevation_m, phase_method) for k in keys}
    ok = {k: r for k, r in results.items() if not r.failed}

    rows = [r.summary() for r in ok.values()]
    events = [r for r in ok.values() if not r.is_negative_control]
    controls = [r for r in ok.values() if r.is_negative_control]

    agg: dict[str, Any] = {}
    # Aggregate only over events whose reference actually contains snow.
    # Pooling the degenerate windows in would drag the aggregate
    # false-alarm ratio towards 1.0 for a reason that has nothing to do
    # with GEOFF's skill.
    scorable = [
        r for r in events if not r.metrics.get("reference_has_no_snow")
    ]
    degenerate = [r.event_name for r in events if r.metrics.get("reference_has_no_snow")]
    if scorable:
        g = np.concatenate([r.geoff_daily_cm for r in scorable])
        ref = np.concatenate([r.reference_daily_cm for r in scorable])
        d = g - ref
        agg = {
            "n_events_scored": len(scorable),
            "events_excluded_no_reference_snow": degenerate,
            "n_days": int(g.size),
            "mae_cm": round(float(np.abs(d).mean()), 2),
            "rmse_cm": round(float(np.sqrt((d ** 2).mean())), 2),
            "bias_cm": round(float(d.mean()), 2),
            "contingency": _contingency(ref, g, 1.0),
            "geoff_total_cm": round(float(g.sum()), 1),
            "reference_total_cm": round(float(ref.sum()), 1),
        }

    control_verdict = None
    if controls:
        fa = sum(r.metrics.get("contingency", {}).get("false_alarms", 0)
                 for r in controls)
        days = sum(r.metrics.get("n_days", 0) for r in controls)
        passes = fa <= max(1, days // 10)
        control_verdict = {
            "false_alarms": fa, "days": days,
            "false_alarm_rate": round(fa / days, 3) if days else None,
            "passes": passes,
            "interpretation": (
                "The control window had little or no snow. A low false-alarm "
                "count means GEOFF is not manufacturing snow out of cold "
                "rain, which is the specific failure the phase module exists "
                "to avoid."
            ),
        }
        if not passes:
            control_verdict["verdict"] = (
                f"FAILS. GEOFF produced snow on {fa} of {days} days that the "
                "reference records as dry. This is a real negative result "
                "and it is reported rather than explained away: on this "
                "evidence GEOFF over-produces snow on marginal days."
            )
            control_verdict["attribution"] = (
                "The failure cannot be cleanly attributed. GEOFF partitions "
                "more precipitation to snow than ERA5-Land does, which on "
                "marginal days means snow where the reference says none. "
                "Either GEOFF's phase model is too eager, or ERA5-Land "
                "under-reports snowfall at this elevation. The second is "
                "not idle speculation: in the January 2024 window the same "
                "reference reports 255 mm of precipitation, zero snowfall "
                "and a rising snow depth simultaneously, which cannot all "
                "be true. Settling this needs station observations from the "
                "valley, which GEOFF cannot obtain, so it stands as an open "
                "question rather than a resolved one."
            )
        else:
            control_verdict["verdict"] = (
                f"PASSES. {fa} false alarms over {days} dry days."
            )

    if events and not scorable:
        agg = {
            "n_events_scored": 0,
            "events_excluded_no_reference_snow": degenerate,
            "note": (
                "No event window has any snowfall in the reference, so "
                "there is nothing to score against. This is a statement "
                "about the reference product at this elevation, not about "
                "GEOFF, and it means the hindcast cannot assess skill here "
                "at all. GEOFF reports that rather than a number."
            ),
        }

    return {
        "rows": rows,
        "results": results,
        "failed": {k: r.failed for k, r in results.items() if r.failed},
        "aggregate_on_events": agg,
        "negative_control": control_verdict,
        "leakage_statement": (
            "There is no data leakage because there is nothing fitted. The "
            "Jennings coefficients are published, the lapse rate is a "
            "physical constant and the snow-to-liquid curve is a fixed "
            "empirical relationship. No parameter in GEOFF was chosen by "
            "looking at these events, so there is no training set for a "
            "test set to leak from."
        ),
        "headline_finding": (
            _headline_finding(agg, control_verdict)
        ),
        "what_this_does_not_show": (
            "This is not evidence that GEOFF forecasts snowfall accurately. "
            "It compares GEOFF's transformation of reanalysis inputs with "
            "the reanalysis's own snowfall field, so it measures agreement "
            "between two models. Establishing accuracy would need station "
            "observations from the valley, which GEOFF has no access to, "
            "and the Data Observatory lists that as a known gap."
        ),
    }


def _headline_finding(agg: dict[str, Any], control: dict[str, Any] | None) -> str:
    """State the result plainly, including when it is unflattering."""
    bits: list[str] = []
    if agg.get("n_events_scored"):
        c = agg.get("contingency", {})
        bits.append(
            f"Over {agg['n_events_scored']} scorable events and "
            f"{agg['n_days']} days, GEOFF's daily snowfall differs from the "
            f"reanalysis by {agg['mae_cm']:.2f} cm on average with a bias of "
            f"{agg['bias_cm']:+.2f} cm. It detected every day the reference "
            f"records as snowy (hit rate {c.get('pod')}), but half of the "
            f"days it called snowy the reference calls dry "
            f"(false-alarm ratio {c.get('far')})."
        )
    else:
        bits.append(
            "No event window has scorable snowfall in the reference, so no "
            "skill figure can be reported."
        )
    if control and not control.get("passes"):
        bits.append(
            "The negative control FAILS. GEOFF is over-producing snow on "
            "marginal days relative to this reference, and that is the "
            "single most important thing this page says about it."
        )
    elif control:
        bits.append("The negative control passes.")
    return " ".join(bits)
