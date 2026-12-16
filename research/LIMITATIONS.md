# POLARIS: limitations

The complete list, grouped by what each constrains. Per-dataset limitations are
additionally recorded in the provenance ledger and shown on page 09 of the
application.

Read this before trusting any number POLARIS produces.

---

## 1. What the results can support

### 1.1 Single region, single event
Every headline result comes from one region and one event window. This
establishes nothing about general predictive capability. The
`transferability_midwest` configuration exists to **test** transfer in a
different snow climatology and settlement pattern, not to assume it. A result
that differs there is evidence against general applicability and should be
reported as such.

### 1.2 Predictive improvement, not causal contribution
Network-derived features are correlated with static exposure features, because
road topology and settlement pattern are not independent. A positive result
shows that features derived from dependency structure carry additional
*predictive* signal. It does not establish that dependency structure *causes*
disruption. Separating the two needs an intervention or an instrument that this
observational design does not have. Asserted in
`test_zero_causal_effect_can_still_improve_prediction`.

### 1.3 Report-based labels
NOAA Storm Events records an impact only if it was observed and reported.
Reporting probability rises with population and with the presence of trained
spotters. Population is also a model feature, making it a confounder rather
than a nuisance. Model Z quantifies the confound; it does not remove it. On the
shipped configuration Z out-predicts the weather-only baseline, so this is not
hypothetical.

### 1.4 Event geometry
Storm Events locations are point or county locators, not damage footprints.
Rasterising them onto a 5 km grid with an influence radius inflates the
positive class and induces short-range label autocorrelation. This is why
evaluation uses buffered spatial blocks, and it remains a source of label
noise that no amount of careful cross-validation removes.

### 1.5 Statistical power
The shipped configuration has 675 positive cells over 38 features. That is
adequate for the gradient-boosting fit at 17.7 events per variable, but thin
for a strong claim: intervals are wide, and at coarser grid resolutions several
pairwise comparisons become inconclusive. The capacity guard refuses
configurations that would be worse, which means some configurations return a
prevalence baseline rather than a model.

---

## 2. Data

### 2.1 Optical sensors fail when the hazard is present
MODIS and Sentinel-2 snow products are obscured by cloud, and winter storms are
cloudy. The valid-pixel fraction is recorded, and when it is low the composite
rests on a minority of observations.

### 2.2 Frozen precipitation is the weakest satellite retrieval regime
Passive-microwave precipitation estimation is least reliable over cold land
surfaces, which is exactly this study's regime. IMERG accumulations carry large
unquantified bias here.

### 2.3 Reanalysis is a model, not a measurement
ERA5 is a numerical weather model constrained by assimilated observations.
Treating it as ground truth overstates both its resolution and its
independence from the satellite products also used.

### 2.4 Mapped is not operational
Every OpenStreetMap feature is `operational_status="unverified"`. A count of
substations is a count of mapped features, not of confirmed energised assets.
OSM completeness varies by region and feature class; rural roads and power
infrastructure are less complete than urban road geometry.

### 2.5 Facility capacity is largely unknown
Beds and shelter places are rarely tagged. Where capacity is absent POLARIS
assigns an assumed value and records that it did. Any capacity-binding result
is an artefact of that assumption.

### 2.6 Not implemented
VIIRS Black Marble needs an authenticated LAADS session and tile-level HDF5
handling, which is not implemented; it is reported unavailable rather than
approximated. Sentinel-1 and Sentinel-2 are discovery only, because defensible
wet-snow and snow-index retrievals need calibration and cloud screening that
are not implemented. No value in the feature table originates from these
collections.

---

## 3. Geospatial processing

### 3.1 Aggregation does not create information
Grid resolution is coarser than most sources. Cell values are aggregates and
sub-cell heterogeneity is not represented. Where a source is coarser than the
grid, values are sampled rather than aggregated and the layer is flagged
`upsampled`.

### 3.2 Gap filling is interpolation
Missing cells are filled by iterative neighbour averaging and the interpolated
fraction is recorded. Above 25% the layer carries an explicit caution. An
imputed cell is indistinguishable from an observed one at the typical value.

### 3.3 Slope at kilometre scale is not road gradient
Slope derived from a DEM resampled to a 5 km cell systematically understates
local gradient. It is a regional descriptor, not a road-segment gradient.

### 3.4 Without pyproj, coordinates are approximate
The fallback is a local tangent-plane approximation anchored at the region
centroid; distance error grows with distance from the anchor. The fallback is
recorded in the grid's provenance.

---

## 4. Infrastructure representation

### 4.1 Dependency topology is inferred from proximity
Real supply topology is not public for most networks, so each facility is
modelled as drawing from its two nearest substations within 25 km. **This is
the largest structural assumption in the model** and every cascade result is
conditional on it.

### 4.2 Service areas are circles
Facility catchments are circular, not derived from administrative boundaries or
observed patient flows.

### 4.3 Free-flow travel times
Speeds are assigned by road class with no congestion, no winter speed
reduction, and no closures. Under the conditions this study concerns, real
response times would be longer. Travel times are therefore optimistic in a
direction that matters.

### 4.4 Synthetic topology is an abstraction
A spanning tree with partial loop closure is not a planar road network: it
permits crossing edges without an intersection node and omits grid and
cul-de-sac structure. Mean degree and articulation density are tuned to be
realistic; the topology is not a map.

### 4.5 Junction snapping is a tunable with consequences
OSM vertices are merged on a 60 m tolerance grid. Too coarse merges distinct
junctions and raises connectivity; too fine fails to merge intended ones.
Connectivity metrics are sensitive to this parameter.

### 4.6 Connectivity repairs
Isolated components are joined to the giant component by `synthetic_bridge`
links so shortest paths are defined. These are marked, excluded from every
road-length feature, and drawn distinctly on the network map.

### 4.7 Declared approximations
Betweenness switches to Brandes pivot sampling above 1,200 nodes. Local k-edge
connectivity is approximated as min(degree, 3), set to 1 at articulation
points; exact local edge connectivity would need a min-cut per node pair.
Fragmentation and CIVI's accessibility component are restricted to
articulation points plus high-degree nodes on large graphs.

---

## 5. Modelling and evaluation

### 5.1 Window aggregates lose timing
All weather features are aggregates over the whole event window. No model built
on them can distinguish a single severe hour from a prolonged moderate episode.

### 5.2 The cold anomaly is spatial, not climatological
Without a climatology dataset, `cold_anomaly_vs_baseline_c` is computed against
the within-window regional spatial mean. It measures spatial anomaly, not
anomaly against climate normals.

### 5.3 The gust factor is an assumption
Where only sustained wind is available, gusts are estimated at 1.42× using a
conventional mixed-terrain factor. That is an assumption, not an observation.

### 5.4 Correlated features mask each other
Leave-one-out ablation deltas near zero indicate redundancy, not irrelevance.
Read importance at block level.

### 5.5 Threshold selection is mildly optimistic
The F1-maximising operating threshold is chosen on the evaluation set, which is
an in-sample choice. The selection method is always recorded.

### 5.6 One-at-a-time sensitivity
The sensitivity sweep varies one analytical choice at a time. It cannot detect
interactions between choices. A conclusion surviving every single-parameter
perturbation could still fail under a particular combination.

### 5.7 Synthetic performance is an upper bound
In synthetic mode the generator and the models share feature construction, so
measured performance exceeds what the same methods would achieve on real,
noisier observations.

---

## 6. Simulation

### 6.1 No load flow, no traffic reassignment
The cascade model has no electrical power flow, so no voltage collapse,
protective tripping or islanding; and no traffic reassignment, so no
congestion-induced failure or rerouting delay.

### 6.2 Static hazard, no restoration during the event
The hazard field is the window aggregate held fixed throughout propagation, so
the timing of failures within the event is not modelled. Restoration is a
separate simulation.

### 6.3 Generations are not time
Propagation generations are iteration steps. The model says nothing about how
long a step takes.

### 6.4 Cascade parameters are uncalibrated
Extent depends strongly on the fragility threshold and dependency tolerance,
neither of which is empirically calibrated. Report the sweep range, not a
single run. On the shipped configuration amplification spans 1.55× to 12.5×.

### 6.5 Population at failed components is not people without service
The reported figure is population co-located with failed components. No
customer-level supply data was used.

### 6.6 Uniform repair durations, no precedence
Restoration assigns the same duration to a substation and a road junction, and
imposes no precedence constraints such as energising a feeder before the
facilities on it.

### 6.7 AUSRC is horizon-dependent
When restoration does not complete within the horizon the curve is truncated
and AUSRC understates performance. POLARIS flags truncation; comparisons
between rules remain valid because all face the same horizon.

### 6.8 CIVI is unvalidated
CIVI has not been compared against observed cascade severity, because no
suitable labelled dataset was acquired. Its utility is unproven. On the shipped
configuration it **fails** as a restoration-prioritisation rule, scoring below
a random-ordering control.

---

## 7. Optimisation

### 7.1 Decision support, not guidance
Every allocation result is decision support for a hypothetical scenario. It is
not authoritative emergency guidance and must not be used to site real
facilities.

### 7.2 The emergency demand rate is a planning assumption
Converting resident population to emergency demand uses an explicit rate
(default 0.2%). Every result scales with it. It is exposed in the interface
rather than buried.

### 7.3 Instances are capped
The MILP has one binary per facility-demand pair, so demand cells are capped
and the excluded demand is reported. Excluded cells are outside every
strategy's objective.

### 7.4 Routing from the nearest node
Each demand cell routes from its centroid's nearest graph node, which in sparse
areas can be kilometres away, understating true travel time.

### 7.5 Heuristics carry no guarantee
Only the capacitated p-median is solved exactly, and only when HiGHS proves
optimality within the time limit. Every other strategy's objective is an upper
bound on the achievable minimum.

### 7.6 Robustness covers demand only
The robustness analysis perturbs demand. Travel times, capacities and the
hazard field are held at point estimates, so reported variability understates
total decision uncertainty.

---

## 8. Software

### 8.1 Optional dependencies change behaviour
Without pyproj, CRS handling is approximate. Without rasterio, COGs cannot be
read. Without pystac-client, no discovery. Without XGBoost or LightGBM, the
capacity guard substitutes a same-family estimator. Each degradation is
recorded, never silent.

### 8.2 Cache invalidation is by content hash only
Cached entries key on the call signature. A change in provider data under an
unchanged signature is not detected; use `force_refresh` or clear the cache.

### 8.3 Icon fonts require network access
The application renders correctly offline, but Streamlit's own expander and
status glyphs come from a web font. On a machine with no internet those glyphs
appear as literal text. This is cosmetic and affects no result.

---

## 9. What would most improve confidence

1. Run against live data for a real event, which the acquisition layer already
   supports.
2. Extend to several events for genuine temporal validation.
3. Calibrate cascade parameters against documented outage records.
4. Validate CIVI against observed cascade severity, or retire it.
5. Replace the proximity dependency assumption with published supply topology
   where it exists.
6. Obtain a label source less confounded by reporting behaviour, for example
   utility outage feeds or road-closure records.
