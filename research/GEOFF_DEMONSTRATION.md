# GEOFF: a five-minute walkthrough

Everything below is reproducible from a clean checkout. Figures are from a
live run on the Manali study area.

```bash
pip install -r requirements.txt
streamlit run app.py
```

---

## 1. Intelligence Dashboard

The opening view answers "what is the situation" in five tiles, each
carrying a provenance chip. On the live forecast: 102 cm of snow at the
valley floor over the period, 40 cm in the heaviest 24 hours, 101 mm of
rain partitioned out of the same precipitation, 368 cm on the high ground,
snowline at 2,208 m.

Below it, access to care: median 18 minutes, worst 81 minutes, first
settlement cut off at 10 cm of fresh snow.

**Ask GEoff anything in the box.** Try:

- *What is the expected snowfall in Manali?*
- *Which roads could become inaccessible?*
- *How long does it take to reach a hospital from Koksar?*
- *How high is Rohtang Pass?*

Each answer shows which analysis it routed to and why, in plain keywords.

Then try a question GEOFF should refuse:

- *Should I evacuate?* → declined, with a pointer to the actual authorities.
- *What is the airspeed velocity of an unladen swallow?* → "I could not tell
  which analysis you want", followed by what it can answer.

---

## 2. Manali Digital Twin

Real Copernicus 30 m terrain rendered as a GPU mesh. Drag to rotate, scroll
to zoom, right-drag to tilt. Click any marker, road or river to inspect it:
the panel gives its DEM elevation, its OSM elevation tag where one exists,
and the difference between them.

Five camera presets fly between vantage points. **Rohtang corridor** is the
one to try: the climb to the 3,978 m pass that is the only road link to the
settlements beyond it.

The vertical exaggeration slider runs 1× to 4×, and the camera rises with
the terrain so a close view never ends up inside a mountain.

Tick **Snow cover overlay** to composite the modelled snow field onto the
surface. Tick **Falling snow** for the animation, which is labelled
ILLUSTRATIVE in the title bar because no animation can convey an intensity
precisely enough to be read as a measurement.

---

## 3. Snowfall Forecast

Switch the **precipitation-phase method** radio between the four options and
watch the totals move. The four disagree by about 15% of water equivalent on
identical inputs; that spread is method uncertainty.

The elevation chart shows snow rising and rain falling with height, with the
plausible range as a band and the snowline marked. The snowline sits a few
hundred metres below the provider's own freezing level, which is correct
physics and an independent cross-check.

At the bottom, **GEOFF against the provider**: 102 cm against 61 cm, with
the difference decomposed into its phase and ratio components.

---

## 4. Weather and Hazards

Drag the elevation slider to move the whole view up and down the valley. The
temperature heat map shows the freezing level as the boundary between the
blue and warm bands moving through the period.

Scroll to **Avalanche susceptibility**. Note what it refuses to do: it is an
index for triage, not a danger rating, and it says so in red.

---

## 5. Storm Scenario Lab

Seven scenarios through the same downstream model. The instructive pair:

- **Two degrees warmer** produces *less* snow but more rain-on-snow, which
  is the more dangerous outcome in this valley.
- **Strong orographic enhancement** leaves the valley floor unchanged and
  raises the peak band from 370 cm to 876 cm. That is the size of the
  calibration GEOFF is missing.

The model-ceiling notice explains why four of the seven produce identical
access figures.

---

## 6. Historical Event Replay

Press **Run the hindcast**. The headline finding appears first, and it is
unflattering: GEOFF detects every snow day the reference records, but half
the days it calls snowy the reference calls dry, and **the negative control
fails**.

That is the most valuable output of the exercise. The attribution panel sets
out both readings honestly, including the reference reporting 255 mm of
precipitation, zero snowfall and rising snow depth in the same window.

---

## 7. Human Impact Assessment

Five tabs. The two to read:

**Access under snow** plots the journey to care against fresh snow depth:
18 → 40 → 89 → 130 → 187 minutes from 0 to 45 cm. The settlements that lose
access first are listed with the depth at which it happens, which converts a
snowfall forecast into a list of places and a deadline.

**Priority** ranks settlements with the four components shown separately, so
the reason a place ranks high is visible. Rank stability 0.988 means the
ordering reflects the valley rather than the weighting.

Press **Run the critical-segment sweep** in the last tab to split the graph
at each bridge in turn and see which ones sever the valley.

---

## 8. Data Observatory

Nineteen sources with live-tested status. Press **Re-test all sources** to
probe every one again and watch the HTTP codes and latencies update.

The **Known gaps** section is the point of the page: no station
observations, no gridded population, no visitor occupancy, no snowpack
stratigraphy, no published clearance criteria, no orographic calibration,
and ISRO's services reachable only with credentials GEOFF does not have.
