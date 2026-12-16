"""Streamlit presentation helpers.

This package holds only presentation concerns: styling, chart builders and the
cached session-state bridge to the scientific backend. The architectural rule
is one-way: ``polaris_ui`` may import from ``polaris``, never the reverse, so
every scientific subsystem stays runnable and testable headless.
"""
from .theme import inject_css, PALETTE, plotly_layout, metric_row, section
from .state import (
    get_pipeline, get_civi, get_cascade, get_recovery, get_allocation,
    get_comparison, sidebar_controls, integrity_banner, require_pipeline,
    clear_all_caches, SessionConfig,
)
from .charts import (
    grid_heatmap, bar_comparison, calibration_plot, reliability_table,
    network_map, scatter_map, line_chart, horizontal_bars, pr_curve,
    forest_plot, service_curve,
)

__all__ = [
    "inject_css", "PALETTE", "plotly_layout", "metric_row", "section",
    "get_pipeline", "get_civi", "get_cascade", "get_recovery", "get_allocation",
    "get_comparison", "sidebar_controls", "integrity_banner", "require_pipeline",
    "clear_all_caches", "SessionConfig",
    "grid_heatmap", "bar_comparison", "calibration_plot", "reliability_table",
    "network_map", "scatter_map", "line_chart", "horizontal_bars", "pr_curve",
    "forest_plot", "service_curve",
]
