"""Charts for exploring contribution, operating performance and scenario sensitivity."""

from html import escape

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from analysis import DIMENSIONS, Interventions, segment_results

TEAL = "#08796D"
RED = "#B34841"
BLUE = "#3E6899"
AMBER = "#AC631E"
INK = "#253F3A"
MUTED = "#526A64"
GRID = "#E0EBE7"
DIVERGING = [[0, "#DBA4A0"], [0.5, "#F8F9F7"], [1, "#8CCBBB"]]
CELL_SEQUENTIAL = [[0, "#EFF6F3"], [1, "#8CCBBB"]]
SEQUENTIAL = [[0, "#EFF6F3"], [1, "#0D756D"]]


def labels(values):
    return [escape(str(value)) for value in values]


def plot(figure, height=340):
    figure.update_layout(
        height=height, margin=dict(l=12, r=16, t=18, b=12),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "system-ui, sans-serif", "color": INK, "size": 12},
        hoverlabel={"bgcolor": "#183A34", "font_color": "#FFFFFF"},
        legend={"orientation": "h", "y": 1.08, "font_size": 11},
    )
    figure.update_xaxes(automargin=True, gridcolor=GRID, zerolinecolor="#9EB8B0")
    figure.update_yaxes(automargin=True, gridcolor=GRID, zerolinecolor="#9EB8B0")
    st.plotly_chart(figure, width="stretch", theme=None, config={"displaylogo": False, "scrollZoom": False})


def loss_sources(frame):
    """Compare gains and losses without netting across order outcomes."""
    groups = frame.assign(
        outcome=np.where(frame["Returned"], "Returned", "Kept"),
        gain=frame["Profit"].clip(lower=0),
        loss=frame["Profit"].clip(upper=0),
    ).groupby("outcome").agg(gains=("gain", "sum"), losses=("loss", "sum"), orders=("Profit", "size"))
    if groups.empty:
        return
    fig = go.Figure()
    for column, name, color in (("gains", "Profit on positive orders", TEAL), ("losses", "Losses on negative orders", RED)):
        fig.add_bar(
            y=groups.index.tolist(), x=groups[column], orientation="h", name=name,
            marker_color=color, customdata=groups["orders"],
            hovertemplate="%{y}<br>₹%{x:,.2f}<br>%{customdata:,} orders in group<extra>%{fullData.name}</extra>",
        )
    fig.update_layout(barmode="relative")
    fig.update_xaxes(title="Contribution (INR)", tickprefix="₹")
    plot(fig, 270)


def trend(frame, key_prefix):
    dates = frame["Order_Date"].dropna() if "Order_Date" in frame else pd.Series(dtype="datetime64[ns]")
    if dates.empty:
        st.info("Add valid order dates to chart revenue and contribution over time.")
        return
    dated = frame.loc[dates.index]
    days = int((dates.max() - dates.min()).days)
    interval = st.segmented_control(
        "Trend interval", ("Daily", "Weekly", "Monthly"),
        default="Monthly" if days > 180 else "Weekly" if days > 90 else "Daily",
        key=key_prefix + "trend_interval",
    ) or "Daily"
    by = {"Daily": "D", "Weekly": "W-SUN", "Monthly": "M"}[interval]
    period = dated["Order_Date"].dt.to_period(by).dt.start_time
    summary = dated.groupby(period).agg(
        revenue=("Revenue", "sum"), profit=("Profit", "sum"), orders=("Profit", "size"),
    )
    figure = make_subplots(specs=[[{"secondary_y": True}]])
    figure.add_bar(
        x=summary.index, y=summary["revenue"], name="Revenue", marker_color="#B6CCE2",
        customdata=summary["orders"], hovertemplate="₹%{y:,.2f}<br>%{customdata:,} orders<extra>Revenue</extra>",
    )
    figure.add_scatter(
        x=summary.index, y=summary["profit"], name="Contribution", mode="lines+markers",
        line={"color": TEAL, "width": 2.5}, marker_size=5,
        hovertemplate="₹%{y:,.2f}<extra>Contribution</extra>", secondary_y=True,
    )
    figure.update_layout(hovermode="x unified")
    figure.update_yaxes(title="Revenue (INR)", tickprefix="₹", secondary_y=False)
    figure.update_yaxes(title="Contribution (INR)", tickprefix="₹", showgrid=False, secondary_y=True)
    plot(figure, 300)
    st.caption("Revenue uses the left axis. Contribution uses the right axis. Only dates with observed orders are shown.")


def portfolio(summary):
    """Position segments by their scale and efficiency."""
    defined = summary[summary["margin"].notna()]
    if defined.empty:
        st.info("The selected segments have no recognized revenue, so margin cannot be plotted.")
        return
    shown = defined.nlargest(25, "orders")
    figure = go.Figure(go.Scatter(
        x=shown["revenue"], y=shown["margin"], text=labels(shown.index),
        mode="markers",
        marker={
            "size": np.sqrt(shown["orders"] / shown["orders"].max()) * 34 + 8,
            "color": [RED if value < 0 else TEAL for value in shown["margin"]],
            "opacity": 0.78, "line": {"color": "white", "width": 1.2},
        },
        customdata=shown[["orders", "profit", "return_rate"]],
        hovertemplate=(
            "<b>%{text}</b><br>Revenue ₹%{x:,.2f}<br>Margin %{y:.1%}<br>"
            "Contribution ₹%{customdata[1]:,.2f}<br>Returns %{customdata[2]:.1%}<br>"
            "%{customdata[0]:,.0f} orders<extra></extra>"
        ),
    ))
    figure.update_xaxes(title="Recognized revenue (INR)", tickprefix="₹")
    figure.update_yaxes(title="Contribution margin", tickformat=".0%", zeroline=True)
    plot(figure, 340)
    note = "Bubble size reflects order count. Red marks negative margin."
    if len(defined) > len(shown):
        note += f" Showing the {len(shown)} largest segments by order count."
    if len(summary) > len(defined):
        note += f" {len(summary) - len(defined)} segments with undefined margins are in the detail table."
    st.caption(note)


def loss_pareto(summary):
    loss = summary.loc[summary["loss_exposure"] > 0, "loss_exposure"].sort_values(ascending=False)
    if loss.empty:
        st.info("There are no losses on individual orders in this selection.")
        return
    shown = loss.head(8)
    names = labels(shown.index)
    values = shown.to_list()
    if len(loss) > len(shown):
        names.append(f"Remaining segments ({len(loss) - len(shown)})")
        values.append(float(loss.iloc[len(shown):].sum()))
    ranks = list(range(len(names)))
    cumulative = np.cumsum(values) / loss.sum()
    figure = make_subplots(specs=[[{"secondary_y": True}]])
    figure.add_bar(
        x=ranks, y=values, customdata=names, marker_color=RED, name="Losses",
        hovertemplate="<b>%{customdata}</b><br>₹%{y:,.2f}<extra>Losses on negative orders</extra>",
    )
    figure.add_scatter(
        x=ranks, y=cumulative, customdata=names, mode="lines+markers", name="Cumulative share",
        line={"color": INK, "width": 2.5},
        hovertemplate="<b>%{customdata}</b><br>%{y:.1%} of all losses<extra></extra>", secondary_y=True,
    )
    figure.update_xaxes(tickmode="array", tickvals=ranks, ticktext=names, tickangle=-30)
    figure.update_yaxes(tickprefix="₹", secondary_y=False)
    figure.update_yaxes(tickformat=".0%", range=[0, 1.08], showgrid=False, secondary_y=True)
    plot(figure, 340)
    st.caption("Bars show losses on negative orders before any offsets. The line shows how much of the total those segments explain.")


def cross_segments(frame, dimensions, key_prefix, preferred):
    if len(dimensions) < 2:
        return
    st.subheader("Cross two dimensions")
    first, second, third = st.columns(3)
    rows = first.selectbox("Heatmap rows", dimensions, index=dimensions.index(preferred),
                           format_func=DIMENSIONS.get, key=key_prefix + "cross_rows")
    remaining = [dimension for dimension in dimensions if dimension != rows]
    columns = second.selectbox("Heatmap columns", remaining, format_func=DIMENSIONS.get,
                               key=key_prefix + "cross_columns")
    metrics = {
        "Contribution margin": ("margin", ".1%", True),
        "Contribution profit": ("profit", "₹,.0f", True),
        "Return rate": ("return_rate", ".1%", False),
        "Order volume": ("orders", ",.0f", False),
    }
    choice = third.selectbox("Cell measure", metrics, key=key_prefix + "cross_metric")
    column, fmt, diverging = metrics[choice]
    top_rows = frame[rows].value_counts().head(10).index
    top_cols = frame[columns].value_counts().head(10).index
    shown = frame.loc[frame[rows].isin(top_rows) & frame[columns].isin(top_cols)]
    if shown.empty:
        st.info("The highest-volume groups do not intersect. Use sidebar filters to narrow the comparison.")
        return

    grouped = segment_results(shown, [rows, columns])

    def matrix(name):
        return grouped[name].unstack(columns).reindex(index=top_rows, columns=top_cols).to_numpy()

    values = matrix(column)
    if np.isnan(values).all():
        st.info("Contribution margin requires positive recognized revenue. Select another cell measure.")
        return
    order_counts = matrix("orders")
    financial = fmt.startswith("₹")
    text = [
        ["" if pd.isna(value) else (f"₹{value:,.0f}" if financial else format(value, fmt)) for value in row]
        for row in values
    ]
    limit = max(float(np.nanmax(abs(values))), 1e-9)
    figure = go.Figure(go.Heatmap(
        x=labels(top_cols), y=labels(top_rows), z=values, customdata=order_counts,
        text=text, texttemplate="%{text}", textfont={"size": 11, "color": INK},
        colorscale=DIVERGING if diverging else CELL_SEQUENTIAL,
        zmin=-limit if diverging else 0, zmax=limit, xgap=3, ygap=3, hoverongaps=False,
        colorbar={"tickformat": fmt.removeprefix("₹"), "tickprefix": "₹" if financial else "", "thickness": 12},
        hovertemplate="<b>%{y} · %{x}</b><br>%{text}<br>%{customdata:,.0f} orders<extra>" + choice + "</extra>",
    ))
    figure.update_yaxes(autorange="reversed", showgrid=False)
    figure.update_xaxes(tickangle=-20, side="top", showgrid=False)
    plot(figure, max(230, 130 + 31 * len(top_rows)))
    st.caption("Each axis shows up to 10 groups by order volume. Blank cells represent missing combinations or undefined margins.")


def return_reasons(frame):
    if "Return_Reason" not in frame or not frame["Returned"].any():
        st.info("Return reasons are available when the CSV includes Return_Reason and returned orders.")
        return
    returned = frame.loc[frame["Returned"]]
    grouped = returned.groupby("Return_Reason")["Profit"].agg(["size", "sum"]).nlargest(10, "size").iloc[::-1]
    figure = go.Figure(go.Bar(
        x=grouped["size"], y=labels(grouped.index), orientation="h", marker_color=AMBER,
        customdata=grouped["sum"],
        hovertemplate="<b>%{y}</b><br>%{x:,} returns<br>₹%{customdata:,.2f} contribution<extra></extra>",
    ))
    figure.update_xaxes(title="Returned orders")
    plot(figure, max(240, 150 + 21 * len(grouped)))


def service_comparison(frame):
    if "Late" not in frame or not frame["Late"].notna().any():
        st.info("Compare service outcomes by supplying promised and actual delivery hours.")
        return
    measured = frame.loc[frame["Late"].notna()]
    grouped = measured.groupby("Late").agg(
        orders=("Returned", "size"), rate=("Returned", "mean"), avg_profit=("Profit", "mean"),
    )
    names = ["Late" if value else "On time" for value in grouped.index]
    figure = go.Figure(go.Bar(
        x=names, y=grouped["rate"], marker_color=[AMBER if value else TEAL for value in grouped.index],
        customdata=grouped[["orders", "avg_profit"]], text=[f"{rate:.1%}" for rate in grouped["rate"]],
        textposition="outside", cliponaxis=False,
        hovertemplate="<b>%{x}</b><br>%{y:.1%} returned<br>%{customdata[0]:,.0f} orders<br>"
                      "₹%{customdata[1]:,.2f} contribution per order<extra></extra>",
    ))
    figure.update_yaxes(title="Order return rate", tickformat=".0%", rangemode="tozero")
    plot(figure, 280)
    st.caption("Historical rates describe the groups. They do not estimate the effect of speeding up delivery.")


def delivery_distribution(frame):
    if "Actual_Delivery_Hours" not in frame or not frame["Actual_Delivery_Hours"].notna().any():
        st.info("Add actual delivery hours to see the spread of delivery times.")
        return
    figure = go.Figure()
    for name, color in (("Actual", TEAL), ("Promised", BLUE)):
        field = f"{name}_Delivery_Hours"
        if field in frame and frame[field].notna().any():
            values = frame[field].dropna()
            quantiles = values.quantile([.05, .25, .50, .75, .95])
            figure.add_box(
                name=name, q1=[quantiles.loc[.25]], median=[quantiles.loc[.50]], q3=[quantiles.loc[.75]],
                lowerfence=[quantiles.loc[.05]], upperfence=[quantiles.loc[.95]],
                marker_color=color, boxpoints=False, orientation="h",
            )
    figure.update_xaxes(title="Hours", rangemode="tozero")
    figure.update_layout(showlegend=False)
    plot(figure, 230)
    st.caption("Boxes show the middle half. Whiskers show the 5th and 95th percentiles.")


def ratings_distribution(frame):
    if "Customer_Rating" not in frame or not frame["Customer_Rating"].notna().any():
        st.info("Add customer ratings to see the distribution.")
        return
    rated = frame["Customer_Rating"].dropna()
    ranges = pd.cut(rated, [.99, 2, 3, 4, 5], labels=["1–2", ">2–3", ">3–4", ">4–5"])
    counts = ranges.value_counts(sort=False)
    figure = go.Figure(go.Bar(
        x=counts.index.tolist(), y=counts.values, marker_color=[RED, AMBER, BLUE, TEAL],
        hovertemplate="Rating %{x}<br>%{y:,} ratings<extra></extra>",
    ))
    figure.update_yaxes(title="Rated orders")
    plot(figure, 230)
    st.caption(f"Ratings are available on {len(rated):,} of {len(frame):,} selected orders ({len(rated) / len(frame):.1%}).")


def sensitivity(model, change, key_prefix):
    st.subheader("How the two decisions interact")
    metric = st.segmented_control(
        "Heatmap measure", ("Contribution gain", "Contribution margin"),
        default="Contribution gain", key=key_prefix + "sensitivity_metric",
    ) or "Contribution gain"
    baseline = model.evaluate()
    margin = metric == "Contribution margin"
    # Use a useful starting range and expand it whenever the selected scenario sits outside it.
    prices = np.linspace(0, max(.5, change.discount_recovery), 11)
    returns = np.linspace(0, max(.5, change.returns_prevented), 11)
    grid = []
    for prevented in returns:
        row = []
        for discount in prices:
            result = model.evaluate(Interventions(discount, prevented, change.delivery_savings))
            row.append(result.margin if margin else result.profit - baseline.profit)
        grid.append(row)
    if all(value is None for row in grid for value in row):
        st.info("Recognized revenue stays at zero. Choose contribution gain to view this selection.")
        return
    figure = go.Figure(go.Heatmap(
        x=prices, y=returns, z=grid, colorscale=SEQUENTIAL,
        colorbar={"tickformat": ".1%" if margin else "~s", "tickprefix": "" if margin else "₹", "thickness": 14},
        hovertemplate="Discount recovery %{x:.1%}<br>Returns prevented %{y:.1%}<br>"
                      + ("%{z:.2%} margin" if margin else "₹%{z:,.2f} gain") + "<extra></extra>",
    ))
    figure.add_scatter(
        x=[change.discount_recovery], y=[change.returns_prevented], mode="markers", name="Selected scenario",
        marker={"size": 14, "color": "white", "line": {"color": INK, "width": 2.5}},
        hovertemplate="Selected scenario<br>Discount recovery %{x:.1%}<br>Returns prevented %{y:.1%}<extra></extra>",
    )
    figure.update_layout(showlegend=False)
    figure.update_xaxes(title="Discount recovered", tickformat=".0%")
    figure.update_yaxes(title="Returns prevented", tickformat=".0%")
    plot(figure, 365)
    st.caption(f"The outlined dot marks the scenario above. Delivery savings stay at {change.delivery_savings:.0%} across the grid. "
               "The gain is measured against historical contribution.")
