"""Nuage de points Plotly interactif."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from moneyballer.analysis import pareto_mask, pct_rank
from moneyballer.config import COST_COLS, LOWER_IS_BETTER, PLAYER_COLORS, RELIABILITY_MINS

UID_IDX = 6  # position de l'UID dans customdata
COLOR_IDX = 7  # valeur de la colonne « Couleur », déjà formatée
MAX_CATEGORIES = 10
CATEGORY_PALETTE = [
    "#6c7ab8", "#00bfff", "#00e676", "#f0a500", "#ff4d4d",
    "#a259ff", "#ff9800", "#00e5ff", "#e91e63", "#cddc39",
]

_HOVER_DETAILS = (
    "Note: %{customdata[0]:.2f}<br>"
    "Mins: %{customdata[1]:.0f}<br>"
    "Apps: %{customdata[2]}<br>"
    "Valeur transfert: %{customdata[3]}<br>"
    "Position: %{customdata[4]}<br>"
    "Âge: %{customdata[5]:.0f}<extra></extra>"
)


def _color_text(values: pd.Series) -> np.ndarray:
    if pd.api.types.is_numeric_dtype(values):
        return np.array(["—" if pd.isna(v) else f"{v:.2f}" for v in values], dtype=object)
    return values.fillna("—").astype(str).values


def _hover_data(df: pd.DataFrame, color_by: str | None = None) -> np.ndarray:
    """customdata objet : les nombres restent des nombres pour le formatage."""
    n = len(df)

    def num(col):
        return df[col].fillna(0.0).values if col in df.columns else np.zeros(n)

    def txt(col):
        return df[col].fillna("—").astype(str).values if col in df.columns else np.full(n, "—")

    data = np.empty((n, 8), dtype=object)
    data[:, 0] = num("Av Rat")
    data[:, 1] = num("Mins")
    data[:, 2] = txt("Apps")
    data[:, 3] = txt("Transfer Value")
    data[:, 4] = txt("Position")
    data[:, 5] = num("Age")
    # Chaîne : un UID 64 bits perdrait sa précision en JavaScript
    data[:, UID_IDX] = df["UID"].astype(str).values
    data[:, COLOR_IDX] = _color_text(df[color_by]) if color_by else "—"
    return data


def _iqr_outlier(v: np.ndarray, k: float) -> np.ndarray:
    finite = v[np.isfinite(v)]
    q1, q3 = np.percentile(finite, [25, 75])
    iqr = q3 - q1
    return (v < q1 - k * iqr) | (v > q3 + k * iqr)


def _opacity(mins: np.ndarray) -> np.ndarray:
    low, high = RELIABILITY_MINS
    return np.where(mins < low, 0.25, np.where(mins < high, 0.55, 0.9))


def _sizes(mins: np.ndarray) -> np.ndarray:
    top = np.nanmax(mins) if len(mins) and np.nanmax(mins) > 0 else 1
    return 4 + 12 * np.sqrt(np.clip(mins, 0, None) / top)


def _upper_range(values: np.ndarray, median: float) -> tuple[float, float]:
    """Laisser les marqueurs visibles sur la médiane et à l'extrémité de l'axe."""
    maximum = float(values.max())
    margin = 0.05 * (maximum - median or abs(median) or 1.0)
    return median - margin, maximum + margin


def draw_scatter(
    pop: pd.DataFrame,
    x_col: str,
    y_col: str,
    highlighted: list,
    pct_mode: bool = False,
    show_outliers: bool = False,
    outlier_k: float = 1.5,
    *,
    color_by: str | None = None,
    size_by_minutes: bool = False,
    reliability_opacity: bool = False,
    pareto: bool = False,
    minimize_x: bool = False,
    focus_top_right: bool = False,
    percentile_ref: pd.DataFrame | None = None,
) -> go.Figure:
    if pct_mode:
        ref = pop if percentile_ref is None else percentile_ref
        x_data = pct_rank(ref[x_col], pop[x_col]).values * 100
        y_data = pct_rank(ref[y_col], pop[y_col]).values * 100
        x_label = f"Percentile · {x_col}"
        y_label = f"Percentile · {y_col}"
    else:
        x_data = pop[x_col].values.astype(float)
        y_data = pop[y_col].values.astype(float)
        x_label = x_col
        y_label = y_col

    names = pop["Name"].values if "Name" in pop.columns else np.full(len(pop), "")
    if color_by not in pop.columns:
        color_by = None
    customdata = _hover_data(pop, color_by)
    mins = pop["Mins"].values.astype(float) if "Mins" in pop.columns else np.ones(len(pop))
    mask = np.isfinite(x_data) & np.isfinite(y_data)

    # Détection outliers (IQR bivarié)
    if show_outliers and mask.sum() >= 4:
        outlier_mask = mask & (
            _iqr_outlier(x_data, outlier_k) | _iqr_outlier(y_data, outlier_k)
        )
        normal_mask = mask & ~outlier_mask
    else:
        outlier_mask = np.zeros(len(mask), dtype=bool)
        normal_mask = mask

    hover_tmpl = (
        "<b>%{text}</b><br>"
        + x_label
        + ": %{x:.2f}<br>"
        + y_label
        + ": %{y:.2f}<br>"
        + (f"{color_by}: %{{customdata[{COLOR_IDX}]}}<br>" if color_by else "")
        + _HOVER_DETAILS
    )

    fig = go.Figure()

    def marker(m, color="#6c7ab8", **extra):
        style = dict(color=color, size=_sizes(mins[m]) if size_by_minutes else 5,
                     opacity=_opacity(mins[m]) if reliability_opacity else 0.75)
        style.update(extra)
        return style

    def population_trace(m, name, color="#6c7ab8", legend=False, **extra):
        fig.add_trace(
            go.Scatter(
                x=x_data[m],
                y=y_data[m],
                mode="markers",
                marker=marker(m, color, **extra),
                text=names[m],
                customdata=customdata[m],
                hovertemplate=hover_tmpl,
                name=name,
                showlegend=legend,
            )
        )

    if color_by:
        values = pop[color_by]
        if pd.api.types.is_numeric_dtype(values):
            population_trace(
                normal_mask,
                "Population",
                color=values.values[normal_mask].astype(float),
                colorscale="Viridis",
                colorbar=dict(title=dict(text=color_by, side="right"), thickness=12),
            )
        else:
            cats = values.fillna("—").astype(str).values
            top = pd.Series(cats[normal_mask]).value_counts().index[:MAX_CATEGORIES]
            for i, cat in enumerate(top):
                population_trace(
                    normal_mask & (cats == cat), cat,
                    CATEGORY_PALETTE[i % len(CATEGORY_PALETTE)], legend=True,
                )
            rest = normal_mask & ~np.isin(cats, top)
            if rest.any():
                population_trace(rest, "Autres", "#555566", legend=True)
    else:
        population_trace(normal_mask, "Population")

    if show_outliers and outlier_mask.sum() > 0:
        fig.add_trace(
            go.Scatter(
                x=x_data[outlier_mask],
                y=y_data[outlier_mask],
                mode="markers+text",
                marker=dict(
                    color="#f0a500",
                    size=8,
                    opacity=0.9,
                    symbol="diamond",
                    line=dict(color="#ffffff", width=0.8),
                ),
                text=names[outlier_mask],
                customdata=customdata[outlier_mask],
                textposition="top center",
                textfont=dict(color="#f0a500", size=8),
                hovertemplate=hover_tmpl,
                name=f"Outliers ({outlier_mask.sum()})",
            )
        )

    # Tendance (exclut les outliers pour une régression robuste)
    trend_mask = normal_mask if show_outliers and outlier_mask.sum() > 0 else mask
    if trend_mask.sum() >= 2 and np.ptp(x_data[trend_mask]) > 0:
        coeffs = np.polyfit(x_data[trend_mask], y_data[trend_mask], 1)
        x_line = np.linspace(x_data[trend_mask].min(), x_data[trend_mask].max(), 300)
        fig.add_trace(
            go.Scatter(
                x=x_line,
                y=np.polyval(coeffs, x_line),
                mode="lines",
                line=dict(color="#f0a500", width=2, dash="dash"),
                name="Tendance",
                hoverinfo="skip",
            )
        )

    if pareto and mask.any():
        front = pareto_mask(x_data, y_data, minimize_x=minimize_x)
        order = np.argsort(x_data[front])
        fig.add_trace(
            go.Scatter(
                x=x_data[front][order],
                y=y_data[front][order],
                mode="lines+markers+text",
                line=dict(color="#00e676", width=2, shape="hv" if minimize_x else "vh"),
                marker=dict(color="#00e676", size=9, symbol="star"),
                text=names[front][order],
                customdata=customdata[front][order],
                textposition="top left",
                textfont=dict(color="#00e676", size=9),
                hovertemplate=hover_tmpl,
                name=f"Frontière de Pareto ({front.sum()})",
            )
        )

    if mask.any():
        med_x = float(np.median(x_data[mask]))
        med_y = float(np.median(y_data[mask]))
        if focus_top_right:
            fig.update_xaxes(range=_upper_range(x_data[mask], med_x))
            fig.update_yaxes(range=_upper_range(y_data[mask], med_y))
        fig.add_vline(
            x=med_x,
            line_color="#6666cc",
            line_width=1.5,
            line_dash="dot",
            annotation_text=f"Méd. X: {med_x:.1f}",
            annotation_font_color="#6666cc",
            annotation_position="top right",
        )
        fig.add_hline(
            y=med_y,
            line_color="#cc6666",
            line_width=1.5,
            line_dash="dot",
            annotation_text=f"Méd. Y: {med_y:.1f}",
            annotation_font_color="#cc6666",
            annotation_position="right",
        )

    for i, p in enumerate(highlighted):
        idx = np.flatnonzero(pop["UID"].values == p["id"])
        if len(idx) == 0:
            continue
        j = idx[0]
        c = PLAYER_COLORS[i % len(PLAYER_COLORS)]
        fig.add_trace(
            go.Scatter(
                x=[x_data[j]],
                y=[y_data[j]],
                mode="markers+text",
                marker=dict(color=c, size=12, line=dict(color="white", width=1.5)),
                text=[p["name"]],
                customdata=customdata[[j]],
                textposition="top right",
                textfont=dict(color=c, size=10),
                name=p["name"],
                hovertemplate=hover_tmpl,
            )
        )

    fig.update_layout(
        plot_bgcolor="#1a1a28",
        paper_bgcolor="#0f0f13",
        font=dict(color="#e0e0e0"),
        xaxis=dict(title=x_label, gridcolor="#2a2a3a", zerolinecolor="#2a2a3a"),
        yaxis=dict(title=y_label, gridcolor="#2a2a3a", zerolinecolor="#2a2a3a"),
        legend=dict(
            bgcolor="#16161e", bordercolor="#2a2a3a", font=dict(color="#e0e0e0")
        ),
        hoverlabel=dict(bgcolor="#16161e", bordercolor="#2a2a3a", font_color="#e0e0e0"),
        height=600,
        margin=dict(l=40, r=40, t=30, b=40),
        # Avec le lasso actif par défaut, Streamlit ne transmet pas le clic simple.
        clickmode="event+select",
        dragmode="zoom",
    )
    return fig


def pareto_minimizes_x(x_col: str) -> bool:
    """Coût en X (valeur, salaire, âge…) : la frontière cherche le X le plus bas."""
    return x_col in COST_COLS or x_col in LOWER_IS_BETTER
