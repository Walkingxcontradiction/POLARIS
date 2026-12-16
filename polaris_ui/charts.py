"""Plotly chart builders with consistent styling.

Every function returns a Figure rather than calling ``st.plotly_chart``, so the
callers control layout and the builders stay testable without a Streamlit
runtime.
"""
from __future__ import annotations

from typing import Any, Sequence

import numpy as np
import plotly.graph_objects as go

import config
from .theme import PALETTE, SERIES_COLORS, plotly_layout


def grid_heatmap(
    values: np.ndarray,
    grid,
    title: str | None = None,
    colorscale: list | str | None = None,
    units: str = "",
    height: int = 460,
    zmid: float | None = None,
    reverse: bool = False,
) -> go.Figure:
    """Map a 2D field over the analysis grid in geographic coordinates."""
    arr = np.asarray(values, dtype=float)
    if arr.shape != grid.shape:
        arr = arr.reshape(grid.shape)

    lon = grid.lon[0, :]
    lat = grid.lat[:, 0]
    fig = go.Figure(
        go.Heatmap(
            z=arr, x=lon, y=lat,
            colorscale=colorscale or config.SEQUENTIAL_COLORSCALE,
            reversescale=reverse,
            zmid=zmid,
            colorbar={
                "title": {"text": units, "side": "right"},
                "thickness": 13, "len": 0.82,
                "tickfont": {"size": 10, "color": PALETTE["muted"]},
                "outlinecolor": PALETTE["grid"], "outlinewidth": 1,
            },
            hovertemplate="lon %{x:.3f}<br>lat %{y:.3f}<br>value %{z:.4g}<extra></extra>",
        )
    )
    layout = plotly_layout(height=height, showlegend=False, title=title,
                           xaxis_title="longitude", yaxis_title="latitude")
    layout["yaxis"]["scaleanchor"] = "x"
    layout["yaxis"]["scaleratio"] = 1.0
    fig.update_layout(**layout)
    return fig


def scatter_map(
    lon: Sequence[float],
    lat: Sequence[float],
    colour: Sequence[float] | None = None,
    size: Sequence[float] | None = None,
    labels: Sequence[str] | None = None,
    title: str | None = None,
    colour_title: str = "",
    height: int = 460,
    background: np.ndarray | None = None,
    grid=None,
) -> go.Figure:
    """Point map, optionally over a background field."""
    fig = go.Figure()
    if background is not None and grid is not None:
        fig.add_trace(
            go.Heatmap(
                z=np.asarray(background, dtype=float).reshape(grid.shape),
                x=grid.lon[0, :], y=grid.lat[:, 0],
                colorscale=config.SEQUENTIAL_COLORSCALE, showscale=False,
                opacity=0.55, hoverinfo="skip",
            )
        )
    marker: dict[str, Any] = {
        "size": 7 if size is None else np.clip(np.asarray(size, dtype=float), 4, 22),
        "line": {"width": 0.6, "color": PALETTE["bg"]},
    }
    if colour is not None:
        marker.update(
            color=np.asarray(colour, dtype=float),
            colorscale=[[0.0, PALETTE["blue"]], [0.5, PALETTE["cyan"]],
                        [1.0, PALETTE["amber"]]],
            showscale=True,
            colorbar={"title": {"text": colour_title, "side": "right"},
                      "thickness": 13, "len": 0.8,
                      "tickfont": {"size": 10, "color": PALETTE["muted"]}},
        )
    else:
        marker["color"] = PALETTE["cyan"]

    fig.add_trace(
        go.Scatter(
            x=np.asarray(lon, dtype=float), y=np.asarray(lat, dtype=float),
            mode="markers", marker=marker,
            text=list(labels) if labels is not None else None,
            hovertemplate=(
                "%{text}<br>lon %{x:.3f}, lat %{y:.3f}<extra></extra>"
                if labels is not None
                else "lon %{x:.3f}, lat %{y:.3f}<extra></extra>"
            ),
        )
    )
    layout = plotly_layout(height=height, showlegend=False, title=title,
                           xaxis_title="longitude", yaxis_title="latitude")
    layout["yaxis"]["scaleanchor"] = "x"
    fig.update_layout(**layout)
    return fig


def network_map(
    net,
    node_values: np.ndarray | None = None,
    node_ids: np.ndarray | None = None,
    title: str | None = None,
    value_title: str = "",
    failed_nodes: set[int] | None = None,
    height: int = 560,
    max_edges: int = 4000,
) -> go.Figure:
    """Draw the road graph with optional per-node colouring and failure overlay."""
    g = net.road_graph
    fig = go.Figure()

    edge_lon: list[float] = []
    edge_lat: list[float] = []
    repair_lon: list[float] = []
    repair_lat: list[float] = []
    for i, (u, v, d) in enumerate(g.edges(data=True)):
        if i >= max_edges:
            break
        nu, nv = g.nodes[u], g.nodes[v]
        if "lon" not in nu or "lon" not in nv:
            continue
        target_lon = repair_lon if d.get("synthetic_bridge") else edge_lon
        target_lat = repair_lat if d.get("synthetic_bridge") else edge_lat
        target_lon.extend([nu["lon"], nv["lon"], None])
        target_lat.extend([nu["lat"], nv["lat"], None])

    if edge_lon:
        fig.add_trace(go.Scatter(
            x=edge_lon, y=edge_lat, mode="lines",
            line={"color": PALETTE["grid"], "width": 1.1},
            hoverinfo="skip", name="road links",
        ))
    if repair_lon:
        fig.add_trace(go.Scatter(
            x=repair_lon, y=repair_lat, mode="lines",
            line={"color": PALETTE["violet"], "width": 1.0, "dash": "dot"},
            hoverinfo="skip", name="connectivity repair (not mapped road)",
        ))

    ids = node_ids if node_ids is not None else np.array(sorted(g.nodes()))
    lon = np.array([g.nodes[int(n)].get("lon", np.nan) for n in ids])
    lat = np.array([g.nodes[int(n)].get("lat", np.nan) for n in ids])
    deg = np.array([g.degree(int(n)) for n in ids], dtype=float)

    marker: dict[str, Any] = {
        "size": np.clip(3.2 + deg * 1.25, 4, 15),
        "line": {"width": 0.4, "color": PALETTE["bg"]},
    }
    if node_values is not None:
        marker.update(
            color=np.asarray(node_values, dtype=float),
            colorscale=[[0.0, PALETTE["blue"]], [0.55, PALETTE["cyan"]],
                        [1.0, PALETTE["amber"]]],
            showscale=True,
            colorbar={"title": {"text": value_title, "side": "right"},
                      "thickness": 13, "len": 0.78,
                      "tickfont": {"size": 10, "color": PALETTE["muted"]}},
        )
        hover = "node %{text}<br>" + (value_title or "value") + " %{marker.color:.4g}<extra></extra>"
    else:
        marker["color"] = PALETTE["cyan"]
        hover = "node %{text}<extra></extra>"

    fig.add_trace(go.Scatter(
        x=lon, y=lat, mode="markers", marker=marker,
        text=[str(int(n)) for n in ids], hovertemplate=hover, name="junctions",
    ))

    if failed_nodes:
        mask = np.array([int(n) in failed_nodes for n in ids])
        if mask.any():
            fig.add_trace(go.Scatter(
                x=lon[mask], y=lat[mask], mode="markers",
                marker={"size": 12, "color": "rgba(0,0,0,0)",
                        "line": {"width": 2.0, "color": PALETTE["red"]},
                        "symbol": "circle"},
                name="failed (simulated)",
                hovertemplate="FAILED node %{text}<extra></extra>",
                text=[str(int(n)) for n in ids[mask]],
            ))

    fac_kinds = {"hospital": ("diamond", PALETTE["green"]),
                 "shelter": ("square", PALETTE["amber"]),
                 "fire": ("triangle-up", PALETTE["red"])}
    for kind, (symbol, colour) in fac_kinds.items():
        sel = [f for f in net.facilities if f["kind"] == kind]
        if not sel:
            continue
        fig.add_trace(go.Scatter(
            x=[f["lon"] for f in sel], y=[f["lat"] for f in sel],
            mode="markers",
            marker={"symbol": symbol, "size": 10, "color": colour,
                    "line": {"width": 0.8, "color": PALETTE["bg"]}},
            name=f"{kind} (unverified)",
            text=[f["facility_id"] for f in sel],
            hovertemplate="%{text}<br>" + kind + " (operational status unverified)<extra></extra>",
        ))
    if net.substations:
        fig.add_trace(go.Scatter(
            x=[s["lon"] for s in net.substations], y=[s["lat"] for s in net.substations],
            mode="markers",
            marker={"symbol": "x", "size": 9, "color": PALETTE["violet"],
                    "line": {"width": 1.0}},
            name="substation (unverified)",
            text=[s["asset_id"] for s in net.substations],
            hovertemplate="%{text}<br>substation (operational status unverified)<extra></extra>",
        ))

    layout = plotly_layout(height=height, showlegend=True, title=title,
                           xaxis_title="longitude", yaxis_title="latitude")
    layout["yaxis"]["scaleanchor"] = "x"
    layout["legend"].update(orientation="h", yanchor="bottom", y=1.01, x=0)
    fig.update_layout(**layout)
    return fig


def bar_comparison(
    labels: Sequence[str],
    values: Sequence[float],
    title: str | None = None,
    value_title: str = "",
    reference: float | None = None,
    reference_label: str = "baseline",
    errors: Sequence[tuple[float, float]] | None = None,
    height: int = 380,
    highlight: str | None = None,
) -> go.Figure:
    colours = [
        PALETTE["amber"] if highlight and l == highlight else PALETTE["cyan"]
        for l in labels
    ]
    err = None
    if errors is not None:
        err = {
            "type": "data", "symmetric": False,
            "array": [hi - v for v, (lo, hi) in zip(values, errors)],
            "arrayminus": [v - lo for v, (lo, hi) in zip(values, errors)],
            "color": PALETTE["muted"], "thickness": 1.3, "width": 4,
        }
    fig = go.Figure(go.Bar(
        x=list(labels), y=list(values), marker_color=colours, error_y=err,
        hovertemplate="%{x}<br>%{y:.4f}<extra></extra>",
    ))
    if reference is not None:
        fig.add_hline(
            y=reference, line_dash="dash", line_color=PALETTE["muted"],
            annotation_text=reference_label, annotation_position="top right",
            annotation_font_color=PALETTE["muted"],
        )
    fig.update_layout(**plotly_layout(height=height, showlegend=False, title=title,
                                      yaxis_title=value_title))
    return fig


def horizontal_bars(
    labels: Sequence[str],
    values: Sequence[float],
    title: str | None = None,
    value_title: str = "",
    errors: Sequence[float] | None = None,
    height: int | None = None,
    diverging: bool = False,
) -> go.Figure:
    n = len(labels)
    colours = (
        [PALETTE["green"] if v >= 0 else PALETTE["red"] for v in values]
        if diverging else [PALETTE["cyan"]] * n
    )
    err = (
        {"type": "data", "array": list(errors), "color": PALETTE["muted"],
         "thickness": 1.2, "width": 3}
        if errors is not None else None
    )
    fig = go.Figure(go.Bar(
        y=list(labels), x=list(values), orientation="h",
        marker_color=colours, error_x=err,
        hovertemplate="%{y}<br>%{x:.4f}<extra></extra>",
    ))
    layout = plotly_layout(
        height=height or max(260, 26 * n + 110), showlegend=False, title=title,
        xaxis_title=value_title,
        margin={"l": 210, "r": 30, "t": 44 if title else 18, "b": 48},
    )
    layout["yaxis"]["autorange"] = "reversed"
    fig.update_layout(**layout)
    return fig


def forest_plot(
    rows: Sequence[dict[str, Any]],
    label_key: str = "label",
    value_key: str = "observed_difference",
    low_key: str = "ci_low",
    high_key: str = "ci_high",
    title: str | None = None,
    value_title: str = "difference",
    height: int | None = None,
) -> go.Figure:
    """Point estimates with confidence intervals and a zero reference line.

    The zero line is the whole point: an interval crossing it means the data do
    not distinguish the two models.
    """
    labels = [str(r.get(label_key, "")) for r in rows]
    vals = [float(r.get(value_key, np.nan)) for r in rows]
    los = [float(r.get(low_key, np.nan)) for r in rows]
    his = [float(r.get(high_key, np.nan)) for r in rows]

    fig = go.Figure()
    for i, (lab, v, lo, hi) in enumerate(zip(labels, vals, los, his)):
        crosses_zero = not (np.isfinite(lo) and np.isfinite(hi)) or (lo <= 0 <= hi)
        colour = PALETTE["muted"] if crosses_zero else (
            PALETTE["green"] if v > 0 else PALETTE["red"]
        )
        if np.isfinite(lo) and np.isfinite(hi):
            fig.add_trace(go.Scatter(
                x=[lo, hi], y=[lab, lab], mode="lines",
                line={"color": colour, "width": 2.4}, showlegend=False,
                hoverinfo="skip",
            ))
        fig.add_trace(go.Scatter(
            x=[v], y=[lab], mode="markers",
            marker={"size": 11, "color": colour,
                    "line": {"width": 1, "color": PALETTE["bg"]}},
            showlegend=False,
            hovertemplate=f"{lab}<br>%{{x:.4f}} [{lo:.4f}, {hi:.4f}]<extra></extra>",
        ))
    fig.add_vline(x=0.0, line_dash="dash", line_color=PALETTE["text"],
                  annotation_text="no difference", annotation_position="top",
                  annotation_font_color=PALETTE["muted"])
    layout = plotly_layout(
        height=height or max(240, 44 * len(labels) + 120), showlegend=False,
        title=title, xaxis_title=value_title,
        margin={"l": 240, "r": 40, "t": 50 if title else 20, "b": 52},
    )
    layout["yaxis"]["autorange"] = "reversed"
    fig.update_layout(**layout)
    return fig


def calibration_plot(
    data: dict[str, np.ndarray], title: str | None = None, height: int = 400
) -> go.Figure:
    """Reliability curve with Wilson intervals and the ideal diagonal."""
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=[0, 1], y=[0, 1], mode="lines",
        line={"color": PALETTE["muted"], "dash": "dash", "width": 1.2},
        name="perfect calibration", hoverinfo="skip",
    ))
    pred = np.asarray(data.get("predicted", []), dtype=float)
    obs = np.asarray(data.get("observed", []), dtype=float)
    lo = np.asarray(data.get("ci_low", []), dtype=float)
    hi = np.asarray(data.get("ci_high", []), dtype=float)
    cnt = np.asarray(data.get("count", []), dtype=float)
    if pred.size:
        fig.add_trace(go.Scatter(
            x=pred, y=obs, mode="markers+lines",
            marker={"size": np.clip(6 + 14 * cnt / max(cnt.max(), 1), 6, 20),
                    "color": PALETTE["cyan"]},
            line={"color": PALETTE["cyan"], "width": 1.6},
            error_y={"type": "data", "symmetric": False,
                     "array": hi - obs, "arrayminus": obs - lo,
                     "color": PALETTE["muted"], "thickness": 1.1, "width": 3},
            name="observed frequency",
            customdata=cnt,
            hovertemplate=(
                "predicted %{x:.3f}<br>observed %{y:.3f}"
                "<br>%{customdata:.0f} cells<extra></extra>"
            ),
        ))
    fig.update_layout(**plotly_layout(
        height=height, title=title,
        xaxis_title="mean predicted probability",
        yaxis_title="observed frequency",
    ))
    fig.update_xaxes(range=[-0.02, 1.02])
    fig.update_yaxes(range=[-0.02, 1.02])
    return fig


def reliability_table(data: dict[str, np.ndarray]) -> list[dict[str, Any]]:
    out = []
    for i in range(len(np.asarray(data.get("predicted", [])))):
        out.append({
            "bin": i + 1,
            "predicted": round(float(data["predicted"][i]), 4),
            "observed": round(float(data["observed"][i]), 4),
            "gap": round(float(data["observed"][i] - data["predicted"][i]), 4),
            "n_cells": int(data["count"][i]),
            "ci_low": round(float(data["ci_low"][i]), 4),
            "ci_high": round(float(data["ci_high"][i]), 4),
        })
    return out


def pr_curve(
    curves: dict[str, tuple[np.ndarray, np.ndarray]],
    prevalence: float | None = None,
    title: str | None = None,
    height: int = 420,
) -> go.Figure:
    """Precision-recall curves. The prevalence line is the meaningful floor."""
    fig = go.Figure()
    for i, (name, (recall, precision)) in enumerate(curves.items()):
        fig.add_trace(go.Scatter(
            x=recall, y=precision, mode="lines", name=name,
            line={"color": SERIES_COLORS[i % len(SERIES_COLORS)], "width": 2.1},
            hovertemplate=f"{name}<br>recall %{{x:.3f}}<br>precision %{{y:.3f}}<extra></extra>",
        ))
    if prevalence is not None:
        fig.add_hline(
            y=prevalence, line_dash="dash", line_color=PALETTE["muted"],
            annotation_text=f"prevalence {prevalence:.3f} (random baseline)",
            annotation_position="bottom right",
            annotation_font_color=PALETTE["muted"],
        )
    fig.update_layout(**plotly_layout(
        height=height, title=title, xaxis_title="recall", yaxis_title="precision",
    ))
    fig.update_xaxes(range=[0, 1])
    fig.update_yaxes(range=[0, 1])
    return fig


def line_chart(
    x: Sequence[float],
    series: dict[str, Sequence[float]],
    title: str | None = None,
    xaxis_title: str = "",
    yaxis_title: str = "",
    height: int = 380,
    fill: bool = False,
) -> go.Figure:
    fig = go.Figure()
    for i, (name, ys) in enumerate(series.items()):
        fig.add_trace(go.Scatter(
            x=list(x), y=list(ys), mode="lines", name=name,
            line={"color": SERIES_COLORS[i % len(SERIES_COLORS)], "width": 2.0},
            fill="tozeroy" if fill and i == 0 else None,
        ))
    fig.update_layout(**plotly_layout(
        height=height, title=title, xaxis_title=xaxis_title, yaxis_title=yaxis_title,
        showlegend=len(series) > 1,
    ))
    return fig


def service_curve(
    curves: dict[str, dict[str, list[float]]],
    title: str | None = None,
    height: int = 400,
) -> go.Figure:
    """Service restoration curves, one line per priority rule."""
    fig = go.Figure()
    for i, (name, d) in enumerate(curves.items()):
        colour = PALETTE["muted"] if name == "random" else SERIES_COLORS[i % len(SERIES_COLORS)]
        fig.add_trace(go.Scatter(
            x=d["times_h"], y=d["served"], mode="lines",
            name=f"{name} (control)" if name == "random" else name,
            line={"color": colour, "width": 2.2,
                  "dash": "dot" if name == "random" else "solid"},
            hovertemplate=f"{name}<br>%{{x:.0f}} h<br>%{{y:.1%}} restored<extra></extra>",
        ))
    fig.update_layout(**plotly_layout(
        height=height, title=title, xaxis_title="hours since event",
        yaxis_title="fraction of service restored",
    ))
    fig.update_yaxes(range=[0, 1.02], tickformat=".0%")
    return fig


def histogram(
    values: np.ndarray, title: str | None = None, xaxis_title: str = "",
    nbins: int = 40, height: int = 320, colour: str | None = None,
) -> go.Figure:
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    fig = go.Figure(go.Histogram(
        x=v, nbinsx=nbins, marker_color=colour or PALETTE["cyan"],
        hovertemplate="%{x}<br>%{y} cells<extra></extra>",
    ))
    fig.update_layout(**plotly_layout(
        height=height, showlegend=False, title=title,
        xaxis_title=xaxis_title, yaxis_title="cells",
    ))
    return fig


def scatter_xy(
    x: Sequence[float], y: Sequence[float], title: str | None = None,
    xaxis_title: str = "", yaxis_title: str = "", labels: Sequence[str] | None = None,
    colour: Sequence[float] | None = None, colour_title: str = "", height: int = 400,
) -> go.Figure:
    marker: dict[str, Any] = {"size": 8, "color": PALETTE["cyan"],
                              "line": {"width": 0.5, "color": PALETTE["bg"]}}
    if colour is not None:
        marker.update(
            color=np.asarray(colour, dtype=float),
            colorscale=[[0.0, PALETTE["blue"]], [1.0, PALETTE["amber"]]],
            showscale=True,
            colorbar={"title": {"text": colour_title, "side": "right"},
                      "thickness": 12, "len": 0.8},
        )
    fig = go.Figure(go.Scatter(
        x=list(x), y=list(y), mode="markers", marker=marker,
        text=list(labels) if labels else None,
        hovertemplate=(
            "%{text}<br>%{x:.4g}, %{y:.4g}<extra></extra>" if labels
            else "%{x:.4g}, %{y:.4g}<extra></extra>"
        ),
    ))
    fig.update_layout(**plotly_layout(
        height=height, showlegend=False, title=title,
        xaxis_title=xaxis_title, yaxis_title=yaxis_title,
    ))
    return fig
