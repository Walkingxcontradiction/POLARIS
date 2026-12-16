# GEOFF — start here

**G.E.O.F.F.** (Genuinely Elegantly Oriented Forecasting Fellow) is a digital
twin, Earth observation and human-impact platform for Manali and the upper
Beas valley. It is built on POLARIS, which is preserved intact.

```bash
pip install -r requirements.txt
streamlit run app.py
```

Then read, in this order:

| Document | What it is |
|---|---|
| [research/GEOFF_DEMONSTRATION.md](research/GEOFF_DEMONSTRATION.md) | A five-minute walkthrough of the eight views |
| [research/GEOFF_README.md](research/GEOFF_README.md) | What GEOFF is, how it is arranged, what it is connected to |
| [research/GEOFF_TECHNICAL.md](research/GEOFF_TECHNICAL.md) | Methods, with the numbers they produced |
| [research/GEOFF_LIMITATIONS.md](research/GEOFF_LIMITATIONS.md) | What GEOFF cannot do, including where it fails its own tests |
| [README.md](README.md) | POLARIS, the research codebase underneath |

Tests:

```bash
python -m pytest tests_geoff/ -q    # 124 GEOFF tests
python -m pytest tests/ -q          # 173 POLARIS tests
```

## Two things worth knowing before you start

**GEOFF is not an emergency-warning authority.** It declines questions about
evacuation and safety outright. Operational guidance for this valley comes
from the India Meteorological Department and the Himachal Pradesh State
Disaster Management Authority.

**GEOFF fails its own negative control.** Over a dry-period window it
produced snow on 3 of 11 days the reference records as dry. That result is
on the Historical Event Replay page as its headline finding, not buried in a
footnote, because it is the most important thing the validation exercise
established. See [GEOFF_LIMITATIONS.md §11a](research/GEOFF_LIMITATIONS.md).
