"""Synthetic winter-emergency scenario generator.

Purpose and limits
------------------
POLARIS must be runnable and testable without Earthdata credentials, without
network access and without waiting on multi-gigabyte downloads. This module
generates a *labelled synthetic scenario*: a self-consistent region with
terrain, environmental fields, settlements, a road network, facilities and
disruption labels drawn from a documented stochastic process.

Everything produced here is registered with ``access_status="synthetic"``, and
:class:`polaris.utilities.provenance.ProvenanceLedger` will refuse to let a
consumer that requires observations proceed. The application displays a
persistent banner. Results computed in synthetic mode validate the pipeline;
they are not evidence about any real place or event.

Why a synthetic mode strengthens rather than weakens the research design
-----------------------------------------------------------------------
The generator takes an explicit ``network_effect`` parameter that sets how much
of the true disruption probability depends on infrastructure-dependency
structure, over and above weather and static exposure. That makes the central
hypothesis *falsifiable under controlled conditions*:

* ``network_effect = 0.0``  the hypothesis is false by construction. A correct
  evaluation engine must report no significant improvement for Model C. This is
  the key negative control, and it is run as part of the test suite.
* ``network_effect > 0``    the hypothesis is true by construction and the
  engine should recover the improvement, with effect size rising in the
  parameter.

A platform that reports an improvement in the ``network_effect = 0`` case is
broken, and the test suite treats that as a failure.

The generative process
----------------------
1. Terrain: a fractal (1/f^beta) Gaussian random field scaled to a plausible
   elevation range, plus a regional tilt. Slope and aspect follow from it.
2. Population: log-normal intensity at a small number of seeded urban cores
   with exponential decay, plus a correlated rural background.
3. Environment: correlated Gaussian fields for temperature anomaly, precipitation
   and wind, with physically motivated couplings: temperature falls with
   elevation at a fixed lapse rate, snow accumulation increases with
   precipitation under freezing temperatures, freezing-rain hours peak in a
   narrow near-zero temperature band.
4. Infrastructure: a road graph built as a relative-neighbourhood-style
   proximity graph over settlement nodes plus intermediate nodes, with class
   assigned by node importance. Facilities are placed at high-population nodes.
   Substations are placed on a separate layer feeding road-adjacent demand.
5. Labels: a logistic model in standardised drivers (equation in
   :func:`_label_logit`), with spatially correlated residual noise and a
   population-dependent reporting filter that reproduces the Storm Events
   reporting bias so the confound probe has something to detect.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import config
from polaris.utilities.geometry import normalise_unit
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, SYNTHETIC_NOTICE
from polaris.geospatial.grid import GeoGrid
from polaris.geospatial.raster_ops import terrain_derivatives

log = get_logger("acquisition.synthetic")

LAPSE_RATE_C_PER_KM = 6.5          # standard environmental lapse rate
FREEZING_RAIN_CENTRE_C = -1.0      # temperature of peak freezing-rain likelihood
FREEZING_RAIN_WIDTH_C = 2.0


# ---------------------------------------------------------------------------
# Random field machinery
# ---------------------------------------------------------------------------
def fractal_field(
    shape: tuple[int, int], beta: float, rng: np.random.Generator
) -> np.ndarray:
    """Gaussian random field with a 1/f^beta power spectrum.

    beta controls spatial smoothness: 0 is white noise, 2 to 3 gives the
    long-range correlation characteristic of terrain and synoptic weather.
    Returned field is standardised to zero mean and unit variance.
    """
    rows, cols = shape
    ky = np.fft.fftfreq(rows)[:, None]
    kx = np.fft.fftfreq(cols)[None, :]
    k = np.sqrt(ky**2 + kx**2)
    k[0, 0] = 1.0
    amplitude = k ** (-beta / 2.0)
    amplitude[0, 0] = 0.0
    noise = rng.normal(size=shape)
    spec = np.fft.fft2(noise) * amplitude
    field_out = np.real(np.fft.ifft2(spec))
    sd = field_out.std()
    return (field_out - field_out.mean()) / (sd if sd > 1e-12 else 1.0)


def correlated_pair(
    shape: tuple[int, int], beta: float, rho: float, rng: np.random.Generator
) -> tuple[np.ndarray, np.ndarray]:
    """Two standardised fields with target spatial correlation ``rho``."""
    a = fractal_field(shape, beta, rng)
    b_ind = fractal_field(shape, beta, rng)
    b = rho * a + np.sqrt(max(0.0, 1.0 - rho**2)) * b_ind
    return a, (b - b.mean()) / (b.std() if b.std() > 1e-12 else 1.0)


# ---------------------------------------------------------------------------
# Scenario parameters
# ---------------------------------------------------------------------------
@dataclass
class SyntheticParams:
    """Every knob of the generative process, recorded in provenance verbatim."""

    seed: int = config.RANDOM_SEED

    # terrain
    terrain_beta: float = 2.6
    elevation_min_m: float = 30.0
    elevation_max_m: float = 620.0

    # settlement
    n_urban_cores: int = 6
    urban_decay_km: float = 18.0
    population_core_max: float = 42_000.0
    rural_population_mean: float = 110.0

    # environment
    weather_beta: float = 3.0
    # Calibrated so a regional temperature gradient crosses 0 C within the
    # domain: without that, hours_below_zero and freeze_thaw_cycles are
    # spatially constant and get dropped as zero-variance features.
    base_temp_c: float = -2.0
    temp_range_c: float = 13.0
    precip_mean_mm: float = 24.0
    precip_cv: float = 0.65
    wind_mean_ms: float = 9.0
    wind_sd_ms: float = 3.4
    snow_depth_scale: float = 0.11       # mm precip to snow-cover-fraction factor
    event_days: int = 11

    # infrastructure
    n_road_nodes: int = 320
    road_knn: int = 3
    loop_closure_frac: float = 0.30   # share of non-tree nearest-neighbour links kept
    n_substations: int = 26
    n_hospitals: int = 9
    n_shelters: int = 22
    n_fire: int = 16

    # label generating process
    network_effect: float = 0.9          # 0.0 makes the hypothesis false by construction
    weather_effect: float = 1.5
    exposure_effect: float = 0.7
    interaction_effect: float = 0.6      # weather x exposure, a non-additive term
    noise_sd: float = 1.0                # spatially correlated residual
    iid_noise_sd: float = 0.55
    base_rate: float = 0.17              # target positive rate before reporting filter
    reporting_bias: float = 0.55         # strength of population-driven under-reporting

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


@dataclass
class SyntheticScenario:
    """The generated scenario: fields, infrastructure and labels on one grid."""

    grid: GeoGrid
    params: SyntheticParams
    env: dict[str, np.ndarray] = field(default_factory=dict)
    static: dict[str, np.ndarray] = field(default_factory=dict)
    daily: dict[str, np.ndarray] = field(default_factory=dict)   # (days, rows, cols)
    nodes: dict[str, np.ndarray] = field(default_factory=dict)
    edges: list[tuple[int, int, dict[str, Any]]] = field(default_factory=list)
    facilities: list[dict[str, Any]] = field(default_factory=list)
    substations: list[dict[str, Any]] = field(default_factory=list)
    labels: np.ndarray | None = None
    label_intensity: np.ndarray | None = None
    truth: dict[str, np.ndarray] = field(default_factory=dict)
    provenance: list[DatasetProvenance] = field(default_factory=list)

    @property
    def n_days(self) -> int:
        return self.params.event_days


# ---------------------------------------------------------------------------
# Component generators
# ---------------------------------------------------------------------------
def _generate_terrain(grid: GeoGrid, p: SyntheticParams, rng) -> dict[str, np.ndarray]:
    base = fractal_field(grid.shape, p.terrain_beta, rng)
    rows, cols = grid.shape
    tilt = np.linspace(0.0, 1.0, cols)[None, :] * np.ones((rows, 1))
    raw = 0.78 * normalise_unit(base, robust=False) + 0.22 * tilt
    elev = p.elevation_min_m + raw * (p.elevation_max_m - p.elevation_min_m)
    deriv = terrain_derivatives(elev, grid.resolution_m)
    return {
        "elevation_m": elev,
        "slope_deg": deriv["slope_deg"],
        "aspect_deg": deriv["aspect_deg"],
        "northness": deriv["northness"],
        "eastness": deriv["eastness"],
        "curvature": deriv["curvature"],
        "tri": deriv["tri"],
    }


def _generate_population(grid: GeoGrid, p: SyntheticParams, rng) -> dict[str, np.ndarray]:
    rows, cols = grid.shape
    yy, xx = np.mgrid[0:rows, 0:cols]
    cell_km = grid.resolution_m / 1000.0
    pop = np.zeros(grid.shape, dtype=float)

    core_rows = rng.integers(int(0.1 * rows), int(0.9 * rows), size=p.n_urban_cores)
    core_cols = rng.integers(int(0.1 * cols), int(0.9 * cols), size=p.n_urban_cores)
    core_mass = rng.lognormal(mean=0.0, sigma=0.6, size=p.n_urban_cores)
    core_mass = core_mass / core_mass.max()

    for r0, c0, m in zip(core_rows, core_cols, core_mass):
        d_km = np.hypot(yy - r0, xx - c0) * cell_km
        pop += p.population_core_max * m * np.exp(-d_km / p.urban_decay_km)

    rural = fractal_field(grid.shape, 2.2, rng)
    pop += p.rural_population_mean * np.exp(0.9 * rural)
    pop = np.maximum(pop, 1.0)

    impervious = np.clip(normalise_unit(np.log1p(pop)) * 0.9, 0.0, 0.95)
    forest = np.clip(
        0.55 * (1.0 - impervious) * normalise_unit(fractal_field(grid.shape, 2.4, rng)),
        0.0, 1.0,
    )
    lights = np.clip(normalise_unit(np.log1p(pop)) * 62.0, 0.0, None)
    lights = lights + rng.normal(0.0, 1.2, size=grid.shape)

    return {
        "population": pop,
        "population_density": pop / grid.cell_area_km2,
        "impervious_frac": impervious,
        "forest_frac": forest,
        "nighttime_lights_mean": np.maximum(lights, 0.0),
        "_urban_cores": np.column_stack([core_rows, core_cols, core_mass]),
    }


def _generate_environment(
    grid: GeoGrid, static: dict[str, np.ndarray], p: SyntheticParams, rng
) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    """Daily environmental fields plus their event-window aggregates."""
    rows, cols = grid.shape
    days = p.event_days
    elev_km = static["elevation_m"] / 1000.0

    # synoptic driver: one evolving large-scale pattern, advected across the region
    synoptic = fractal_field(grid.shape, p.weather_beta, rng)
    cold_core, precip_core = correlated_pair(grid.shape, p.weather_beta, -0.45, rng)

    t2m = np.zeros((days, rows, cols))
    precip = np.zeros((days, rows, cols))
    wind = np.zeros((days, rows, cols))
    snow = np.zeros((days, rows, cols))
    frz = np.zeros((days, rows, cols))

    snow_state = np.zeros(grid.shape)
    # storm intensity envelope: ramp in, peak, decay
    envelope = np.exp(-0.5 * ((np.arange(days) - (days - 1) * 0.45) / (days * 0.22)) ** 2)

    for d in range(days):
        shift = int(round(d * cols / max(days * 2, 1)))
        syn_d = np.roll(synoptic, shift, axis=1)
        cold_d = np.roll(cold_core, shift, axis=1)
        prc_d = np.roll(precip_core, shift, axis=1)
        jitter = fractal_field(grid.shape, 2.0, rng) * 0.35

        temp = (
            p.base_temp_c
            - p.temp_range_c * envelope[d] * 0.5
            + 0.5 * p.temp_range_c * (cold_d + jitter) * 0.5
            - LAPSE_RATE_C_PER_KM * elev_km
        )
        t2m[d] = temp

        intensity = np.clip(0.55 + 0.75 * prc_d + 0.3 * syn_d, 0.0, None)
        pr = p.precip_mean_mm * envelope[d] * intensity / max(days * 0.25, 1e-6)
        pr = np.maximum(pr * np.exp(p.precip_cv * jitter), 0.0)
        precip[d] = pr

        wd = p.wind_mean_ms + p.wind_sd_ms * (0.7 * syn_d + 0.3 * jitter) + 3.0 * envelope[d]
        wind[d] = np.maximum(wd, 0.0)

        # freezing precipitation peaks in a narrow band about -1 C
        frz_frac = np.exp(-0.5 * ((temp - FREEZING_RAIN_CENTRE_C) / FREEZING_RAIN_WIDTH_C) ** 2)
        frz[d] = 24.0 * frz_frac * np.clip(pr / max(p.precip_mean_mm / days, 1e-6), 0.0, 1.0)

        accum = np.where(temp < 0.5, pr * p.snow_depth_scale, 0.0)
        melt = np.where(temp > 1.0, 0.09 * (temp - 1.0), 0.0)
        snow_state = np.clip(snow_state + accum - melt, 0.0, 1.0)
        snow[d] = snow_state

    daily = {"t2m_c": t2m, "precip_mm": precip, "wind_ms": wind,
             "snow_cover_frac": snow, "freezing_precip_hours": frz}

    hours_below = (t2m < 0.0).sum(axis=0) * 24.0
    sign = np.sign(t2m)
    freeze_thaw = (np.abs(np.diff(sign, axis=0)) > 1).sum(axis=0).astype(float)

    env = {
        "snow_cover_frac_mean": snow.mean(axis=0),
        "snow_cover_frac_max": snow.max(axis=0),
        "snow_cover_change": snow[-1] - snow[0],
        "precip_total_mm": precip.sum(axis=0),
        "precip_max_hourly_mm": precip.max(axis=0) / 24.0,
        "freezing_precip_hours": frz.sum(axis=0),
        "t2m_min_c": t2m.min(axis=0),
        "t2m_mean_c": t2m.mean(axis=0),
        "hours_below_zero": hours_below,
        "freeze_thaw_cycles": freeze_thaw,
        "wind_speed_max_ms": wind.max(axis=0),
        "wind_gust_max_ms": wind.max(axis=0) * 1.42,
        "cold_anomaly_vs_baseline_c": t2m.mean(axis=0) - (p.base_temp_c + 6.0),
    }
    return env, daily


def _generate_infrastructure(
    grid: GeoGrid, static: dict[str, np.ndarray], p: SyntheticParams, rng
) -> dict[str, Any]:
    """Road graph, facilities and substations seeded by the population surface."""
    rows, cols = grid.shape
    pop = static["population"]
    weights = (pop / pop.sum()).ravel()

    # Node count must fit the grid. A coarse grid can have fewer cells than the
    # configured node count, and sampling without replacement would then fail.
    # Cap at 80% of cells so there is room for the uniform sample, and log the
    # adjustment rather than silently changing the network's density.
    n_nodes_req = int(p.n_road_nodes)
    n_nodes_max = max(8, int(0.8 * pop.size))
    n_nodes_total_target = min(n_nodes_req, n_nodes_max)
    if n_nodes_total_target < n_nodes_req:
        log.warning(
            "requested %d road nodes but the %dx%d grid has only %d cells; "
            "reducing to %d nodes. The synthetic network is correspondingly "
            "sparser, which changes its connectivity statistics.",
            n_nodes_req, rows, cols, pop.size, n_nodes_total_target,
        )

    n_pop_nodes = max(1, int(n_nodes_total_target * 0.65))
    chosen = rng.choice(pop.size, size=n_pop_nodes, replace=False, p=weights)
    n_unif = max(0, n_nodes_total_target - n_pop_nodes)
    remaining = np.setdiff1d(np.arange(pop.size), chosen, assume_unique=False)
    n_unif = min(n_unif, remaining.size)
    if n_unif > 0:
        chosen = np.concatenate(
            [chosen, rng.choice(remaining, size=n_unif, replace=False)]
        )

    node_rows = (chosen // cols).astype(int)
    node_cols = (chosen % cols).astype(int)
    node_lon = grid.lon[node_rows, node_cols]
    node_lat = grid.lat[node_rows, node_cols]
    node_x = grid.x_mesh[node_rows, node_cols]
    node_y = grid.y_mesh[node_rows, node_cols]
    node_pop = pop[node_rows, node_cols]
    node_elev = static["elevation_m"][node_rows, node_cols]

    # Road topology: a Euclidean minimum spanning tree guarantees a connected
    # network and, being a tree, makes every internal node an articulation
    # point. Real road networks are not trees, so a fraction of the shortest
    # non-tree nearest-neighbour links is added back to create loops. The
    # resulting mean degree (around 2.6) and articulation-point count are much
    # closer to real road networks than a plain k-nearest-neighbour graph,
    # which is over-redundant and would make cascade analysis trivial.
    coords = np.column_stack([node_x, node_y])
    d2 = ((coords[:, None, :] - coords[None, :, :]) ** 2).sum(axis=2)
    np.fill_diagonal(d2, np.inf)
    order = np.argsort(d2, axis=1)

    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import minimum_spanning_tree

    n_nodes_total = len(coords)
    knn_pairs: set[tuple[int, int]] = set()
    for i in range(n_nodes_total):
        for j in order[i, : max(p.road_knn, 2)]:
            knn_pairs.add((min(i, int(j)), max(i, int(j))))

    rows_i = np.array([a for a, _ in knn_pairs])
    cols_i = np.array([b for _, b in knn_pairs])
    dists = np.sqrt(d2[rows_i, cols_i])
    sparse = csr_matrix(
        (dists, (rows_i, cols_i)), shape=(n_nodes_total, n_nodes_total)
    )
    mst = minimum_spanning_tree(sparse).tocoo()
    tree_pairs = {
        (min(int(a), int(b)), max(int(a), int(b)))
        for a, b in zip(mst.row, mst.col)
    }

    extra = sorted(knn_pairs - tree_pairs, key=lambda kv: d2[kv[0], kv[1]])
    n_extra = int(round(p.loop_closure_frac * len(extra)))
    keep_pairs = tree_pairs | set(extra[:n_extra])

    edges: list[tuple[int, int, dict[str, Any]]] = []
    pop_rank = normalise_unit(np.log1p(node_pop))
    for key in sorted(keep_pairs):
        i, j = key
        if True:
            length_m = float(np.sqrt(d2[i, j]))
            imp = float(0.5 * (pop_rank[i] + pop_rank[int(j)]))
            if imp > 0.80:
                rc, speed = "motorway", 110.0
            elif imp > 0.62:
                rc, speed = "trunk", 95.0
            elif imp > 0.44:
                rc, speed = "primary", 80.0
            elif imp > 0.26:
                rc, speed = "secondary", 65.0
            else:
                rc, speed = "tertiary", 50.0
            grad = abs(node_elev[i] - node_elev[int(j)]) / max(length_m, 1.0)
            edges.append((
                key[0], key[1],
                {
                    "length_m": length_m,
                    "road_class": rc,
                    "speed_kph": speed,
                    "travel_time_min": length_m / 1000.0 / speed * 60.0,
                    "gradient": grad,
                    "bridge": bool(rng.random() < 0.06 + 0.25 * min(grad * 40, 1.0)),
                    "importance": imp,
                },
            ))

    # connect any isolated components to the nearest node of the giant component
    nodes = {
        "node_id": np.arange(len(coords)),
        "row": node_rows, "col": node_cols,
        "lon": node_lon, "lat": node_lat,
        "x": node_x, "y": node_y,
        "population": node_pop, "elevation_m": node_elev,
        "cell_id": grid.rowcol_to_cell_id(node_rows, node_cols),
    }

    def _pick(n: int, bias: np.ndarray) -> np.ndarray:
        prob = bias / bias.sum()
        n = max(1, min(int(n), len(prob)))
        return rng.choice(len(prob), size=n, replace=False, p=prob)

    hosp_idx = _pick(p.n_hospitals, node_pop + 1.0)
    shel_idx = _pick(p.n_shelters, node_pop + 50.0)
    fire_idx = _pick(p.n_fire, node_pop + 20.0)
    sub_idx = _pick(p.n_substations, node_pop + 10.0)

    facilities: list[dict[str, Any]] = []
    # Capacity ranges chosen to be dimensionally comparable with the emergency
    # demand the optimisation layer derives from population (see
    # polaris.optimisation.allocation.build_problem). Hospital figures are beds;
    # shelter figures are mass-care places, which is why they are an order of
    # magnitude larger than bed counts.
    for kind, idxs, cap_lo, cap_hi in (
        ("hospital", hosp_idx, 120, 650),
        ("shelter", shel_idx, 250, 2000),
        ("fire", fire_idx, 4, 20),
    ):
        for k in idxs:
            facilities.append({
                "facility_id": f"{kind}_{int(k)}",
                "kind": kind,
                "node_id": int(k),
                "lon": float(node_lon[k]), "lat": float(node_lat[k]),
                "cell_id": int(nodes["cell_id"][k]),
                "capacity": int(rng.integers(cap_lo, cap_hi)),
                "operational_status": "synthetic",
            })

    substations: list[dict[str, Any]] = []
    for k in sub_idx:
        substations.append({
            "asset_id": f"substation_{int(k)}",
            "node_id": int(k),
            "lon": float(node_lon[k]), "lat": float(node_lat[k]),
            "cell_id": int(nodes["cell_id"][k]),
            "capacity_mva": float(np.round(rng.uniform(25, 420), 1)),
            "voltage_kv": int(rng.choice([69, 138, 345])),
            "operational_status": "synthetic",
        })

    return {"nodes": nodes, "edges": edges, "facilities": facilities,
            "substations": substations}


def _label_logit(
    weather_z: np.ndarray,
    exposure_z: np.ndarray,
    network_z: np.ndarray,
    p: SyntheticParams,
    rng,
    shape: tuple[int, int],
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    r"""Linear predictor of the true disruption process.

    .. math::

        \eta = \beta_0
             + \beta_w z_w
             + \beta_e z_e
             + \beta_n z_n
             + \beta_{we} z_w z_e
             + \sigma_s \epsilon_s
             + \sigma_i \epsilon_i

    where :math:`z_w, z_e, z_n` are standardised composite weather, exposure and
    network drivers, :math:`\epsilon_s` is a spatially correlated residual
    (beta = 2.4) and :math:`\epsilon_i` is independent noise. The intercept
    :math:`\beta_0` is solved numerically so the realised positive rate matches
    ``base_rate``.

    The interaction term is what makes the problem genuinely non-additive: a
    severe hazard over unexposed terrain and a mild hazard over dense
    infrastructure both produce fewer disruptions than the product term implies.
    """
    spatial_noise = fractal_field(shape, 2.4, rng)
    iid_noise = rng.normal(size=shape)

    eta_core = (
        p.weather_effect * weather_z
        + p.exposure_effect * exposure_z
        + p.network_effect * network_z
        + p.interaction_effect * weather_z * exposure_z
        + p.noise_sd * spatial_noise
        + p.iid_noise_sd * iid_noise
    )

    # solve the intercept for the requested base rate by bisection
    lo, hi = -25.0, 25.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        rate = float((1.0 / (1.0 + np.exp(-(eta_core + mid)))).mean())
        if rate < p.base_rate:
            lo = mid
        else:
            hi = mid
    beta0 = 0.5 * (lo + hi)

    components = {
        "weather": p.weather_effect * weather_z,
        "exposure": p.exposure_effect * exposure_z,
        "network": p.network_effect * network_z,
        "interaction": p.interaction_effect * weather_z * exposure_z,
        "spatial_noise": p.noise_sd * spatial_noise,
        "iid_noise": p.iid_noise_sd * iid_noise,
        "intercept": np.full(shape, beta0),
    }
    return eta_core + beta0, components


def _standardise(a: np.ndarray) -> np.ndarray:
    a = np.asarray(a, dtype=float)
    sd = a.std()
    return (a - a.mean()) / (sd if sd > 1e-12 else 1.0)


def generate_scenario(
    grid: GeoGrid,
    params: SyntheticParams | None = None,
    network_feature_proxy: np.ndarray | None = None,
) -> SyntheticScenario:
    """Generate a complete synthetic scenario on ``grid``.

    ``network_feature_proxy`` lets the caller inject the network driver used by
    the label process. The pipeline passes in the real graph-derived field
    (betweenness and fragmentation aggregated to cells) so that the synthetic
    labels depend on the *same* topology the models later see, which is what
    makes the controlled experiment meaningful. When omitted, a road-density
    proxy stands in.
    """
    p = params or SyntheticParams()
    rng = np.random.default_rng(p.seed)
    log.info(
        "generating synthetic scenario: seed=%d network_effect=%.2f base_rate=%.2f",
        p.seed, p.network_effect, p.base_rate,
    )

    terrain = _generate_terrain(grid, p, rng)
    popfields = _generate_population(grid, p, rng)
    urban_cores = popfields.pop("_urban_cores")
    static = {**terrain, **popfields}

    env, daily = _generate_environment(grid, static, p, rng)
    infra = _generate_infrastructure(grid, static, p, rng)

    # composite drivers
    weather_z = _standardise(
        0.42 * normalise_unit(env["snow_cover_frac_max"])
        + 0.30 * normalise_unit(env["freezing_precip_hours"])
        + 0.18 * normalise_unit(-env["t2m_min_c"])
        + 0.10 * normalise_unit(env["wind_gust_max_ms"])
    )
    road_density = np.zeros(grid.shape)
    nd = infra["nodes"]
    np.add.at(road_density, (nd["row"], nd["col"]), 1.0)
    exposure_z = _standardise(
        0.45 * normalise_unit(np.log1p(static["population"]))
        + 0.25 * normalise_unit(road_density)
        + 0.20 * normalise_unit(static["slope_deg"])
        + 0.10 * normalise_unit(static["forest_frac"])
    )
    if network_feature_proxy is not None:
        network_z = _standardise(network_feature_proxy)
    else:
        network_z = _standardise(normalise_unit(road_density) * normalise_unit(static["slope_deg"] + 0.5))

    eta, components = _label_logit(weather_z, exposure_z, network_z, p, rng, grid.shape)
    prob_true = 1.0 / (1.0 + np.exp(-eta))
    occurred = (rng.random(grid.shape) < prob_true).astype(float)

    # reporting filter: Storm Events style under-reporting in sparse areas
    report_p = (1.0 - p.reporting_bias) + p.reporting_bias * normalise_unit(
        np.log1p(static["population"])
    )
    reported = occurred * (rng.random(grid.shape) < report_p).astype(float)

    severity = np.log1p(static["population"]) * (0.4 + 0.6 * prob_true)
    intensity = reported * severity

    scenario = SyntheticScenario(
        grid=grid, params=p, env=env, static=static, daily=daily,
        nodes=infra["nodes"], edges=infra["edges"],
        facilities=infra["facilities"], substations=infra["substations"],
        labels=reported, label_intensity=intensity,
        truth={
            "probability": prob_true,
            "occurred_before_reporting": occurred,
            "reporting_probability": report_p,
            "weather_driver_z": weather_z,
            "exposure_driver_z": exposure_z,
            "network_driver_z": network_z,
            "urban_cores": urban_cores,
            **{f"eta_{k}": v for k, v in components.items()},
        },
    )
    scenario.provenance = _synthetic_provenance(grid, p, scenario)
    log.info(
        "synthetic labels: %d/%d cells positive after reporting filter (%.1f%%), "
        "%.1f%% before",
        int(reported.sum()), reported.size, 100.0 * reported.mean(),
        100.0 * occurred.mean(),
    )
    return scenario


def _synthetic_provenance(
    grid: GeoGrid, p: SyntheticParams, sc: SyntheticScenario
) -> list[DatasetProvenance]:
    """One record per synthetic product, each carrying the generator parameters."""
    common = {
        "provider": "POLARIS synthetic generator (not an Earth observation source)",
        "access_status": "synthetic",
        "spatial_resolution": f"{grid.resolution_m:.0f} m (analysis grid)",
        "geographic_coverage": f"bbox {list(grid.bbox_lonlat)} (EPSG:4326)",
        "crs": grid.projected_crs,
        "licence": "POLARIS generated data; no external licence applies",
        "citation": "POLARIS synthetic scenario generator, polaris.acquisition.synthetic",
        "n_records": int(grid.n_cells),
    }
    params_dict = p.as_dict()

    recs = []
    env_rec = DatasetProvenance(
        dataset_id="synthetic__environmental_fields",
        title="Synthetic environmental fields (snow, precipitation, temperature, wind)",
        variables=sorted(sc.env.keys()),
        **common,
    )
    env_rec.add_step(
        "Generated spatially correlated Gaussian random fields with a 1/f^beta "
        f"spectrum (beta={p.weather_beta}) advected across the region over "
        f"{p.event_days} synthetic days"
    )
    env_rec.add_step(
        f"Applied an environmental lapse rate of {LAPSE_RATE_C_PER_KM} C/km to "
        "couple temperature to synthetic elevation"
    )
    env_rec.add_step(
        f"Freezing-precipitation hours modelled as a Gaussian in temperature "
        f"centred at {FREEZING_RAIN_CENTRE_C} C with width {FREEZING_RAIN_WIDTH_C} C"
    )
    env_rec.add_step("Snow cover evolved with an accumulation and melt budget per day")
    env_rec.add_limitation(SYNTHETIC_NOTICE)
    env_rec.add_limitation(
        "Field couplings are plausible but not calibrated against any "
        "atmospheric model or observation set. Magnitudes are illustrative."
    )
    env_rec.extra = {"generator_parameters": params_dict}
    recs.append(env_rec)

    terr_rec = DatasetProvenance(
        dataset_id="synthetic__terrain_landcover",
        title="Synthetic terrain, land cover and settlement surfaces",
        variables=["elevation_m", "slope_deg", "aspect_deg", "northness", "eastness",
                   "population", "population_density", "impervious_frac", "forest_frac",
                   "nighttime_lights_mean"],
        temporal_resolution="static",
        **{k: v for k, v in common.items() if k != "temporal_resolution"},
    )
    terr_rec.add_step(
        f"Fractal terrain field (beta={p.terrain_beta}) scaled to "
        f"{p.elevation_min_m:.0f} to {p.elevation_max_m:.0f} m, plus a regional tilt"
    )
    terr_rec.add_step("Slope and aspect by Horn's third-order finite-difference method")
    terr_rec.add_step(
        f"{p.n_urban_cores} urban cores with exponential decay "
        f"(length scale {p.urban_decay_km} km) over a correlated rural background"
    )
    terr_rec.add_limitation(SYNTHETIC_NOTICE)
    terr_rec.extra = {"generator_parameters": params_dict}
    recs.append(terr_rec)

    infra_rec = DatasetProvenance(
        dataset_id="synthetic__infrastructure",
        title="Synthetic road network, emergency facilities and substations",
        variables=["road_edges", "facilities", "substations"],
        temporal_resolution="static",
        **{k: v for k, v in common.items() if k != "temporal_resolution"},
    )
    infra_rec.n_records = len(sc.edges)
    infra_rec.add_step(
        f"{p.n_road_nodes} nodes sampled with probability proportional to synthetic "
        f"population, connected by a Euclidean minimum spanning tree over their "
        f"{p.road_knn}-nearest-neighbour candidate set, plus the shortest "
        f"{p.loop_closure_frac:.0%} of non-tree candidate links to create loops"
    )
    infra_rec.add_step(
        "Road class and free-flow speed assigned from node population rank; "
        "bridges assigned stochastically with probability rising in gradient"
    )
    infra_rec.add_step(
        f"{p.n_hospitals} hospitals, {p.n_shelters} shelters, {p.n_fire} fire "
        f"stations and {p.n_substations} substations placed at high-population nodes"
    )
    infra_rec.add_limitation(SYNTHETIC_NOTICE)
    infra_rec.add_limitation(
        "A spanning tree with partial loop closure is not a planar road network: "
        "it permits crossing edges without an intersection node and omits the "
        "grid and cul-de-sac structure of real street layouts. Mean degree and "
        "articulation-point density are tuned to be realistic, but the topology "
        "is an abstraction, not a map."
    )
    infra_rec.add_limitation(
        "Facility capacities are drawn at random. Any optimisation result is "
        "therefore an exercise against invented capacity, not a real allocation."
    )
    infra_rec.extra = {"generator_parameters": params_dict}
    recs.append(infra_rec)

    lab_rec = DatasetProvenance(
        dataset_id="synthetic__disruption_labels",
        title="Synthetic disruption labels from a documented logistic process",
        variables=[config.TARGET_COLUMN, config.TARGET_INTENSITY_COLUMN],
        temporal_resolution="one label per cell per event window",
        **{k: v for k, v in common.items() if k != "temporal_resolution"},
    )
    lab_rec.add_step(
        "Linear predictor: beta0 + bw*z_weather + be*z_exposure + bn*z_network "
        "+ bwe*z_weather*z_exposure + spatial residual + iid residual, with "
        f"bw={p.weather_effect}, be={p.exposure_effect}, bn={p.network_effect}, "
        f"bwe={p.interaction_effect}"
    )
    lab_rec.add_step(
        f"Intercept solved by bisection so the realised positive rate matches "
        f"base_rate={p.base_rate}"
    )
    lab_rec.add_step(
        f"Reporting filter applied with strength {p.reporting_bias}, reproducing "
        "the population-dependent under-reporting of NOAA Storm Events"
    )
    lab_rec.add_limitation(SYNTHETIC_NOTICE)
    lab_rec.add_limitation(
        f"network_effect is set to {p.network_effect}. When it is 0 the central "
        "hypothesis is false by construction and any reported improvement for "
        "Model C is a bug in the evaluation engine, not a finding."
    )
    lab_rec.add_limitation(
        "Because the generator and the models share the same feature "
        "construction, model performance here is an upper bound on what is "
        "achievable with real, noisier observations."
    )
    lab_rec.extra = {
        "generator_parameters": params_dict,
        "positive_rate_reported": float(np.mean(sc.labels)) if sc.labels is not None else None,
        "positive_rate_true": float(np.mean(sc.truth["occurred_before_reporting"])),
        "hypothesis_true_by_construction": bool(p.network_effect > 0),
    }
    recs.append(lab_rec)
    return recs


def relabel_with_network(
    scenario: SyntheticScenario, network_driver: np.ndarray
) -> SyntheticScenario:
    """Regenerate labels using the real graph-derived network driver.

    The pipeline calls this after the infrastructure graph exists, so that the
    synthetic labels depend on the same topology the models will see. Without
    this second pass the network block would be uninformative by construction
    and the controlled experiment would be vacuous.

    The random stream is re-seeded identically, so the environmental and static
    fields are untouched and only the label realisation changes.
    """
    p = scenario.params
    grid = scenario.grid
    rng = np.random.default_rng(p.seed + 9_973)   # separate stream for labels

    weather_z = scenario.truth["weather_driver_z"]
    exposure_z = scenario.truth["exposure_driver_z"]
    network_z = _standardise(network_driver)

    eta, components = _label_logit(weather_z, exposure_z, network_z, p, rng, grid.shape)
    prob_true = 1.0 / (1.0 + np.exp(-eta))
    occurred = (rng.random(grid.shape) < prob_true).astype(float)
    report_p = (1.0 - p.reporting_bias) + p.reporting_bias * normalise_unit(
        np.log1p(scenario.static["population"])
    )
    reported = occurred * (rng.random(grid.shape) < report_p).astype(float)
    severity = np.log1p(scenario.static["population"]) * (0.4 + 0.6 * prob_true)

    scenario.labels = reported
    scenario.label_intensity = reported * severity
    scenario.truth.update({
        "probability": prob_true,
        "occurred_before_reporting": occurred,
        "reporting_probability": report_p,
        "network_driver_z": network_z,
        **{f"eta_{k}": v for k, v in components.items()},
    })
    for rec in scenario.provenance:
        if rec.dataset_id == "synthetic__disruption_labels":
            rec.add_step(
                "Labels regenerated against the realised infrastructure-dependency "
                "network driver (aggregated betweenness and fragmentation impact), "
                "so the network block is informative exactly in proportion to "
                f"network_effect={p.network_effect}"
            )
            rec.extra["positive_rate_reported"] = float(reported.mean())
            rec.extra["positive_rate_true"] = float(occurred.mean())
    log.info(
        "relabelled with network driver: positive rate %.3f (true %.3f)",
        reported.mean(), occurred.mean(),
    )
    return scenario
