"""
Display Helper Functions

This module contains utility functions for rendering HTML elements,
color interpolation, and creating sparkline charts in the NSE application.
"""

import html
import plotly.graph_objects as go


def _safe_html(s: str) -> str:
    """
    Sanitize a string for safe HTML rendering by removing angle brackets
    and converting newlines to HTML breaks.

    Args:
        s: Input string to sanitize

    Returns:
        Sanitized string safe for HTML rendering
    """
    return (str(s) or "").replace("<", "").replace(">", "").replace("\n", "<br>").strip()


def lerp(a, b, u):
    """
    Linear interpolation between two values.

    Args:
        a: Start value
        b: End value
        u: Interpolation factor (0.0 to 1.0)

    Returns:
        Interpolated integer value between a and b
    """
    return int(a + (b - a) * u)


def _interp_color(t: float) -> str:
    """
    Interpolate a color based on a normalized value (0.0 to 1.0).

    Creates a gradient from red (0.0) -> orange (0.5) -> green (1.0).
    - Red: #ef4444
    - Orange: #f97316
    - Green: #16a34a

    Args:
        t: Normalized value between 0.0 and 1.0

    Returns:
        Hex color string in format #RRGGBB
    """
    r1, g1, b1 = (0xef, 0x44, 0x44)  # Red
    r2, g2, b2 = (0xf9, 0x73, 0x16)  # Orange
    r3, g3, b3 = (0x16, 0xa3, 0x4a)  # Green

    if t <= 0.5:
        u = t / 0.5
        r = lerp(r1, r2, u)
        g = lerp(g1, g2, u)
        b = lerp(b1, b2, u)
    else:
        u = (t - 0.5) / 0.5
        r = lerp(r2, r3, u)
        g = lerp(g2, g3, u)
        b = lerp(b2, b3, u)

    return f"#{r:02x}{g:02x}{b:02x}"


def _alpha_rgba(hexcol, alpha=0.22):
    """
    Convert a hex color to rgba format with specified alpha transparency.

    Args:
        hexcol: Hex color string (e.g., '#ff5733' or 'ff5733')
        alpha: Alpha transparency value (0.0 to 1.0), defaults to 0.22

    Returns:
        RGBA color string in format rgba(r,g,b,alpha)
    """
    hexcol = hexcol.lstrip('#')
    r = int(hexcol[0:2], 16)
    g = int(hexcol[2:4], 16)
    b = int(hexcol[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def _sparkline(series, height=36):
    """
    Create a compact sparkline chart using Plotly.

    This is used in KPI displays and provides a minimal line chart
    without axes or labels.

    Args:
        series: Data series to plot (list or pandas Series)
        height: Height of the chart in pixels, defaults to 36

    Returns:
        Plotly Figure object configured as a sparkline
    """
    fig = go.Figure()
    if len(series) > 0:
        fig.add_trace(go.Scatter(
            x=list(range(len(series))),
            y=series,
            mode='lines',
            line=dict(width=1)
        ))
        fig.update_xaxes(visible=False)
        fig.update_yaxes(visible=False)
    fig.update_layout(
        margin=dict(l=0, r=0, t=0, b=0),
        height=height,
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)'
    )
    return fig


def small_sparkline(series, height=36):
    """
    Create a small sparkline chart with fixed range axes.

    Similar to _sparkline but with fixedrange enabled on axes
    to prevent zooming/panning interactions.

    Args:
        series: Data series to plot (list or pandas Series)
        height: Height of the chart in pixels, defaults to 36

    Returns:
        Plotly Figure object configured as a small sparkline
    """
    fig = go.Figure()
    if len(series) > 0:
        fig.add_trace(go.Scatter(
            x=list(range(len(series))),
            y=series,
            mode='lines',
            line=dict(width=1)
        ))
        fig.update_yaxes(visible=False, fixedrange=True)
        fig.update_xaxes(visible=False, fixedrange=True)
    fig.update_layout(
        margin=dict(l=0, r=0, t=0, b=0),
        height=height,
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)'
    )
    return fig
