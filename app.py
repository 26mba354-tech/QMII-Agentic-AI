"""Streamlit entry point for the contribution decision dashboard."""

from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analysis import (
    DIMENSIONS, REQUIRED, Interventions, InvalidOrders, ScenarioModel,
    filter_orders, read_orders, seek_goal, segment_results,
)
from visuals import (
    BLUE, RED, TEAL, cross_segments, delivery_distribution, loss_pareto, loss_sources,
    plot, portfolio, ratings_distribution, return_reasons, sensitivity, service_comparison, trend,
)

LEVER_NAMES = ("Discount recovery", "Returns prevented", "Delivery cost savings")
DEFAULT_CAPS = (15, 25, 15)
UPLOAD_KEY = "orders_upload"
ANALYSIS_KEY = "orders_analysis"
WIDGET_PREFIX = "orders_view_"

st.set_page_config(page_title="Profitability Review", layout="wide")
st.markdown(
    """
    <style>
    .block-container {max-width: 1460px; padding-top: 2.15rem; padding-bottom: 3rem}
    .review-hero {padding: 1.3rem 1.55rem; border-radius: .95rem;
        background: linear-gradient(112deg, #123C36, #176358); color: white}
    .review-hero h1 {color: white; font-size: clamp(1.8rem, 4vw, 2.5rem);
        letter-spacing: -.045em; padding: 0; margin: 0}
    .review-hero p {color: #E2F4EF; margin: .32rem 0 0; font-size: .95rem}
    [data-testid="stMetric"] {background: #FFFFFF; border: 1px solid #DCE9E4;
        border-radius: .78rem; padding: .7rem .8rem; min-width: 0}
    [data-testid="stMetricLabel"] p {font-weight: 600; font-size: .82rem}
    [data-testid="stMetricValue"] {font-size: clamp(1.1rem, 2.1vw, 1.6rem);
        font-weight: 650; letter-spacing: -.035em}
    [data-testid="stTabs"] [role="tablist"] {gap: .65rem; margin-top: .35rem}
    [data-testid="stTabs"] [role="tab"] {padding-inline: .65rem}
    [data-testid="stVerticalBlockBorderWrapper"], [data-testid="stVerticalBlockBorderWrapper"] > div {
        border-radius: .8rem}
    .insight {border-left: 3px solid #258675; padding: .35rem .8rem; margin-bottom: .6rem}
    .insight p {margin: .2rem 0 0; font-size: .93rem; line-height: 1.5}
    </style>
    <div class="review-hero">
      <h1>Profitability Review</h1>
      <p>See where orders lose money, investigate why, and test changes against a profit target.</p>
    </div>
    """,
    unsafe_allow_html=True,
)


def money(value):
    return "—" if pd.isna(value) else f"₹{value:,.2f}"


def compact_money(value):
    if abs(value) >= 10_000_000:
        return f"₹{value / 10_000_000:,.2f} cr"
    if abs(value) >= 100_000:
        return f"₹{value / 100_000:,.2f} lakh"
    return money(value)


def percent(value):
    return "—" if pd.isna(value) else f"{value:.2%}"


def points(value):
    return "—" if pd.isna(value) else f"{value * 100:+.2f} pp"


def clear_upload_analysis():
    st.session_state.pop(ANALYSIS_KEY, None)
    for key in tuple(st.session_state):
        if key.startswith(WIDGET_PREFIX):
            del st.session_state[key]


def clear_filters():
    for name in (*DIMENSIONS, "use_date", "dates"):
        st.session_state.pop(WIDGET_PREFIX + name, None)


def upload():
    with st.sidebar:
        st.header("Order data")
        file = st.file_uploader(
            "Upload an orders CSV", type="csv", key=UPLOAD_KEY, on_change=clear_upload_analysis,
        )
        st.caption("Use de-identified data. Do not upload confidential or personal data to this classroom app.")
    if file is None:
        st.info("Upload a CSV from the sidebar to begin. Any filename is accepted.")
        columns = st.columns(3)
        columns[0].markdown("**Management overview**\n\nSee how sales turn into profit and which losses matter most.")
        columns[1].markdown("**Segments and operations**\n\nCompare markets, products, promotions, returns, and delivery.")
        columns[2].markdown("**Scenarios and targets**\n\nTest changes and see which combinations can reach your target.")
        with st.expander("Required CSV fields"):
            st.code("\n".join(REQUIRED), language=None)
            st.write("Use one row per order. Net sales must be after discounts and before refunds.")
        return None
    if ANALYSIS_KEY not in st.session_state:
        try:
            st.session_state[ANALYSIS_KEY] = read_orders(file.getvalue())
        except InvalidOrders as error:
            st.session_state[ANALYSIS_KEY] = str(error)
    orders = st.session_state[ANALYSIS_KEY]
    if isinstance(orders, str):
        st.error(orders)
        return None
    return orders


def filters(frame):
    with st.sidebar:
        st.header("Filter orders")
        selections = {}
        for column, label in DIMENSIONS.items():
            if column in frame:
                selections[column] = st.multiselect(
                    label, sorted(frame[column].unique()), key=f"{WIDGET_PREFIX}{column}",
                    placeholder=f"All {label.lower()} values",
                )

        date_range = None
        if "Order_Date" in frame and frame["Order_Date"].notna().any():
            dates = frame["Order_Date"].dropna()
            bounds = (dates.min().date(), dates.max().date())
            if st.checkbox("Filter by order date", key=WIDGET_PREFIX + "use_date"):
                period = st.date_input(
                    "Inclusive date range", value=bounds, min_value=bounds[0], max_value=bounds[1],
                    key=WIDGET_PREFIX + "dates",
                )
                if len(period) != 2:
                    st.info("Select both a start and an end date.")
                    return None
                date_range = period
        if any(selections.values()) or date_range is not None:
            st.button("Clear all filters", on_click=clear_filters, key=WIDGET_PREFIX + "clear_filters", width="stretch")
    return filter_orders(frame, selections, date_range)


def metric_strip(result):
    cols = st.columns(5)
    cols[0].metric("Gross sales", compact_money(result.gross), help=money(result.gross))
    cols[1].metric("Revenue after refunds", compact_money(result.revenue), help=money(result.revenue))
    cols[2].metric("Contribution profit", compact_money(result.profit), help=money(result.profit))
    cols[3].metric("Contribution margin", percent(result.margin), help="Contribution divided by revenue after refunds.")
    cols[4].metric("Return rate", percent(result.return_rate), help="Returned orders divided by all selected orders.")


def service_metrics(frame):
    cols = st.columns(3)
    if "Customer_Rating" in frame:
        ratings = frame["Customer_Rating"].dropna()
        cols[0].metric("Average customer rating", f"{ratings.mean():.2f} / 5" if len(ratings) else "—",
                       help=f"{len(ratings):,} of {len(frame):,} orders have a valid rating.")
    if "Late" in frame:
        measured = frame["Late"].dropna()
        cols[1].metric("On-time delivery", percent(1 - measured.mean()) if len(measured) else "—",
                       help=f"{len(measured):,} orders have both promised and actual delivery times.")
    if "Actual_Delivery_Hours" in frame:
        duration = frame["Actual_Delivery_Hours"].dropna()
        cols[2].metric("Median delivery time", f"{duration.median():.1f} hrs" if len(duration) else "—",
                       help=f"Based on {len(duration):,} orders with a valid actual delivery time.")


def ledger_values(result):
    return (
        result.gross, -result.discount, -result.refund, result.revenue,
        -result.product_cost, -result.delivery_cost, -result.handling, result.profit,
    )


LEDGER_LABELS = (
    "Gross sales", "Discounts", "Refunds", "Recognized revenue",
    "Product costs", "Delivery costs", "Return handling", "Contribution profit",
)


def historical_ledger(result):
    st.subheader("From gross sales to contribution")
    bridge = go.Figure(go.Waterfall(
        x=LEDGER_LABELS,
        y=ledger_values(result),
        measure=["absolute", "relative", "relative", "total", "relative", "relative", "relative", "total"],
        totals={"marker": {"color": BLUE}}, increasing={"marker": {"color": TEAL}},
        decreasing={"marker": {"color": RED}},
        hovertemplate="%{x}<br>₹%{y:,.2f}<extra></extra>",
    ))
    bridge.update_yaxes(tickprefix="₹", title="INR")
    plot(bridge)
    with st.expander("Financial definitions and reconciliation"):
        st.dataframe(pd.DataFrame({
            "Ledger item": LEDGER_LABELS, "Amount (INR)": [money(value) for value in ledger_values(result)],
        }), hide_index=True, width="stretch")
        st.write(
            "Discounts are gross sales minus posted net sales. We use the posted amounts because "
            "the stated discount percentages may be rounded. We subtract the full posted net sale on "
            "returned orders. Recognized revenue is gross sales less discounts and refunds."
        )
        st.write(
            "Contribution profit is recognized revenue minus units × unit cost, outbound delivery, and "
            "return handling. Product cost remains charged on returned orders because no recovery is recorded. "
            "Contribution margin uses recognized revenue as the denominator. If that revenue is zero, margin "
            "is undefined. The ledger excludes overhead and expenses absent from the upload."
        )


def insight(title, message):
    st.markdown(
        f'<div class="insight"><strong>{escape(title)}</strong><p>{escape(message)}</p></div>',
        unsafe_allow_html=True,
    )


def management_insights(frame, result, segments):
    st.subheader("Management Insights")
    st.caption("Based on the selected orders. Segment overlap and historical associations do not establish cause.")
    negative = frame["Profit"].lt(0)
    loss = -float(frame.loc[negative, "Profit"].sum())
    returned_loss = -float(frame.loc[negative & frame["Returned"], "Profit"].sum())
    if loss > 0:
        insight("Where losses concentrate",
                f"{negative.sum():,} orders lost money, totaling {compact_money(loss)} in negative contribution. "
                f"Returned orders account for {percent(returned_loss / loss)} of these losses.")
    else:
        insight("Order-level losses", "The current selection contains no negative-contribution orders.")

    for dimension in ("Campaign", "Category"):
        if dimension not in segments:
            continue
        table = segments[dimension]
        label, row = next(iter(table.iterrows()))
        if row["loss_exposure"] > 0:
            action = ("Review promotion depth and test a margin floor for comparable orders."
                      if dimension == "Campaign" else
                      "Review the return reason breakdown and audit the affected products.")
            insight(f"{DIMENSIONS[dimension]} to review · {label}",
                    f"{int(row['orders']):,} orders, {percent(row['margin'])} margin and "
                    f"{compact_money(row['loss_exposure'])} in losses on negative orders. {action}")
    if "Return_Reason" in frame:
        reasons = frame.loc[frame["Returned"] & frame["Return_Reason"].ne("Unspecified"), "Return_Reason"].value_counts()
        if not reasons.empty:
            insight("Most frequent recorded return reason",
                    f"{reasons.index[0]} accounts for {int(reasons.iloc[0]):,} of {int(reasons.sum()):,} "
                    "returns with a recorded reason. Check the affected products before selecting a pilot.")

    if "Late" in frame:
        by_delivery = frame.groupby("Late", observed=True)["Returned"].agg(["size", "mean"])
        if len(by_delivery) == 2:
            on_time, late = by_delivery.loc[False], by_delivery.loc[True]
            insight("Delivery and returns",
                    f"Returns were {percent(late['mean'])} on {int(late['size']):,} late orders and "
                    f"{percent(on_time['mean'])} on {int(on_time['size']):,} on-time orders. "
                    "Compare similar orders before attributing the difference to delivery.")
    if result.gross:
        st.caption(f"Discounts account for {percent(result.discount / result.gross)} of gross sales. "
                   f"Refunds account for {percent(result.refund / (result.gross - result.discount)) if result.gross > result.discount else '—'} "
                   "of sales after discounts.")


def diagnostics(frame, segments):
    if segments:
        st.subheader("Segment profitability")
        labels = [DIMENSIONS[name] for name in segments]
        choice = st.selectbox("Group orders by", labels, key=WIDGET_PREFIX + "segment")
        dimension = next(name for name in segments if DIMENSIONS[name] == choice)
        table = segments[dimension]
        scale, exposure = st.columns(2)
        with scale.container(border=True):
            st.markdown("#### Revenue and margin")
            portfolio(table)
        with exposure.container(border=True):
            st.markdown("#### Concentration of losses")
            loss_pareto(table)

        st.markdown("#### Net contribution by segment")
        chart = table.head(12).iloc[::-1]
        figure = go.Figure(go.Bar(
            orientation="h", y=[escape(label) for label in chart.index], x=chart["profit"],
            marker_color=[RED if value < 0 else TEAL for value in chart["profit"]],
            hovertemplate="%{y}<br>Contribution ₹%{x:,.2f}<extra></extra>",
        ))
        figure.update_xaxes(title="Contribution (INR)", tickprefix="₹", zeroline=True, zerolinecolor="#6F8882")
        plot(figure, height=max(240, 140 + 25 * len(chart)))
        st.caption("Chart shows up to 12 segments with the most losses on negative orders. "
                   "These losses are before offsets from profitable orders.")
        display = table.reset_index(names=choice).rename(columns={
            "orders": "Orders", "revenue": "Revenue (INR)", "profit": "Contribution (INR)",
            "margin": "Margin (%)", "return_rate": "Return rate (%)",
            "loss_orders": "Loss-making orders", "loss_exposure": "Losses on negative orders (INR)",
        })
        for column in ("Margin (%)", "Return rate (%)"):
            display[column] *= 100
        st.dataframe(
            display, width="stretch", hide_index=True,
            column_config={
                column: st.column_config.NumberColumn(format="%.2f")
                for column in display if column.endswith("(INR)") or column.endswith("(%)")
            },
        )
        cross_segments(frame, list(segments), WIDGET_PREFIX, dimension)

    st.subheader("Discount depth and profitability")
    bands = pd.cut(
        frame["Effective discount"] * 100, [-0.001, 0, 10, 20, 30, 100.000001],
        labels=["0%", ">0–10%", ">10–20%", ">20–30%", ">30%"],
    )
    discount_name = "Discount range"
    table = segment_results(frame.assign(**{discount_name: bands}), discount_name).sort_index()
    if table.empty:
        st.info("Discount ranges require orders with positive gross sales.")
    else:
        figure = go.Figure(go.Bar(
            x=table.index.astype(str), y=table["profit"] / table["orders"],
            marker_color=[RED if value < 0 else TEAL for value in table["profit"]],
            customdata=table[["orders", "return_rate"]].to_numpy(),
            hovertemplate="%{x}<br>₹%{y:,.2f} contribution per order<br>"
                          "%{customdata[0]:,.0f} orders<br>%{customdata[1]:.1%} returned<extra></extra>",
        ))
        figure.update_yaxes(title="Contribution per order (INR)", tickprefix="₹")
        plot(figure, height=300)
        st.caption("The comparison is descriptive. Promotion mix, costs, and order characteristics can vary by range.")


def operations(frame):
    st.subheader("Returns, delivery, and customer ratings")
    service_metrics(frame)
    left, right = st.columns(2)
    with left.container(border=True):
        st.markdown("#### Why orders were returned")
        return_reasons(frame)
    with right.container(border=True):
        st.markdown("#### Return rate by delivery performance")
        service_comparison(frame)

    left, right = st.columns(2)
    with left.container(border=True):
        st.markdown("#### Actual and promised delivery times")
        delivery_distribution(frame)
    with right.container(border=True):
        st.markdown("#### Customer rating distribution")
        ratings_distribution(frame)


def scenario_inputs():
    st.subheader("Build a comparison")
    columns = st.columns(3)
    values = (
        columns[0].slider(LEVER_NAMES[0] + " (%)", 0, 100, 0, key=WIDGET_PREFIX + "price",
                          help="Recover this share of each existing discount. Gross list sales stay fixed."),
        columns[1].slider(LEVER_NAMES[1] + " (%)", 0, 100, 0, key=WIDGET_PREFIX + "returns",
                          help="Convert this share of historical returns to retained sales in expectation."),
        columns[2].slider(LEVER_NAMES[2] + " (%)", 0, 100, 0, key=WIDGET_PREFIX + "freight",
                          help="Reduce historical outbound delivery expense by this share across all orders."),
    )
    return Interventions(*(value / 100 for value in values))


def scenario_comparison(model, baseline, change):
    result = model.evaluate(change)
    columns = st.columns(4)
    columns[0].metric("Estimated contribution", compact_money(result.profit), compact_money(result.profit - baseline.profit))
    margin_change = result.margin - baseline.margin if result.margin is not None and baseline.margin is not None else None
    columns[1].metric("Estimated margin", percent(result.margin), points(margin_change))
    columns[2].metric("Estimated revenue", compact_money(result.revenue), compact_money(result.revenue - baseline.revenue))
    columns[3].metric("Estimated return rate", percent(result.return_rate),
                      points(result.return_rate - baseline.return_rate), delta_color="inverse")

    actual = ledger_values(baseline)
    estimate = ledger_values(result)
    st.dataframe(pd.DataFrame({
        "Ledger item": [*LEDGER_LABELS, "Contribution margin", "Return rate"],
        "Historical": [*map(money, actual), percent(baseline.margin), percent(baseline.return_rate)],
        "Scenario": [*map(money, estimate), percent(result.margin), percent(result.return_rate)],
        "Change": [*(money(new - old) for old, new in zip(actual, estimate)),
                   points(margin_change), points(result.return_rate - baseline.return_rate)],
    }), hide_index=True, width="stretch")
    with st.expander("Scenario assumptions"):
        st.write(
            "Order count, product mix, list prices, and product costs stay fixed. Discount recovery assumes "
            "no response in demand or returns. Return prevention uniformly converts a share of historical "
            "returns into kept orders, avoids their handling costs, and retains their post-intervention selling "
            "price. Orders still returned are refunded at the adjusted selling price. Delivery savings apply "
            "once per order. The calculation combines all interventions in one ledger."
        )
        st.write(
            "Projected changes exclude implementation costs and wider effects on customer behavior, "
            "service quality, and timing. Validate costs and test the assumptions in a pilot before scaling."
        )


def goal_tools(model, baseline):
    st.subheader("Find a path to a target")
    st.caption("Set intervention limits that your team considers realistic. The goal uses the selected orders.")
    target_type = st.radio("Target measure", ["Contribution profit", "Contribution margin"],
                           horizontal=True, key=WIDGET_PREFIX + "goal_type")
    if target_type == "Contribution profit":
        default = round(baseline.profit + max(abs(baseline.profit) * 0.1, 1), 2)
        target = st.number_input("Target contribution profit (INR)", value=float(default), step=1000.0,
                                 format="%.2f", key=WIDGET_PREFIX + "goal_profit")
        target_metric = "profit"
    else:
        default = min(100.0, (baseline.margin if baseline.margin is not None else 0) * 100 + 2)
        target = st.number_input("Target contribution margin (%)", value=float(round(default, 2)), step=1.0,
                                 format="%.2f", key=WIDGET_PREFIX + "goal_margin") / 100
        target_metric = "margin"
    columns = st.columns(3)
    limits = tuple(
        column.number_input(f"Maximum {name.lower()} (%)", min_value=0, max_value=100,
                            value=default, step=1, key=f"{WIDGET_PREFIX}cap_{index}")
        for index, (column, name, default) in enumerate(zip(columns, LEVER_NAMES, DEFAULT_CAPS))
    )
    caps = Interventions(*(limit / 100 for limit in limits))
    try:
        goal = seek_goal(model, target_metric, target, caps)
    except ValueError as error:
        st.error(str(error))
        return

    projected = (money(goal.result.profit) if target_metric == "profit" else percent(goal.result.margin))
    if goal.status == "baseline":
        st.success(f"Historical performance already meets the target ({projected}).")
    elif goal.status == "unattainable":
        if goal.result.margin is None and target_metric == "margin":
            st.warning("This target is unattainable within the limits. Recognized revenue stays zero, so margin is undefined.")
        else:
            st.warning(f"This target is unattainable within the limits. The model's best result is {projected}.")
    else:
        st.success(f"A feasible combination reaches {projected} under the model assumptions.")
        st.caption("The percentages below are rounded for display. The solver uses full precision.")

    changes = (goal.change.discount_recovery, goal.change.returns_prevented, goal.change.delivery_savings)
    st.dataframe(pd.DataFrame({
        "Intervention": LEVER_NAMES,
        "Limit": [f"{limit}%" for limit in limits],
        "Model setting": [percent(value) for value in changes],
    }), hide_index=True, width="stretch")
    st.caption(
        "Increasing any lever raises or preserves revenue and lowers or preserves costs. "
        "The caps together therefore give the maximum within these limits. When the target is feasible, "
        "the solver finds the smallest shared fraction of the caps that meets it."
    )

    st.markdown("#### Prioritize a pilot")
    rows = []
    for index, name in enumerate(LEVER_NAMES):
        individual = Interventions(*(limit / 100 if index == position else 0
                                     for position, limit in enumerate(limits)))
        rows.append((name, model.evaluate(individual).profit - baseline.profit))
    rows.sort(key=lambda row: row[1], reverse=True)
    st.dataframe(pd.DataFrame({
        "Intervention at its limit": [name for name, _ in rows],
        "Estimated contribution gain": [money(gain) for _, gain in rows],
    }), hide_index=True, width="stretch")
    st.caption("Use these individual estimates to shortlist pilots. Verify implementation costs and compare "
               "results against a control group before expanding. Individual gains should not be added together.")


def main():
    orders = upload()
    if orders is None:
        return
    frame = filters(orders.frame)
    if frame is None:
        return
    st.caption(f"{len(frame):,} of {len(orders.frame):,} orders in view · Currency INR")
    with st.expander("Data quality and coverage"):
        for note in orders.notes:
            st.write(note)
        if not orders.notes:
            st.write("The required fields passed validation.")
        for field, label in (("Customer_Rating", "Customer ratings"), ("Late", "Delivery against promise")):
            if field in frame:
                st.write(f"{label} available on {frame[field].notna().sum():,} selected orders.")
            else:
                st.write(f"{label} unavailable in this upload.")
    if frame.empty:
        st.warning("No orders match the selected filters. Clear or broaden them to continue.")
        return

    model = ScenarioModel.from_orders(frame)
    baseline = model.evaluate()
    metric_strip(baseline)
    overview, explore, service, scenario = st.tabs([
        "Management overview", "Segment explorer", "Returns & delivery", "Scenarios & targets",
    ])
    segments = {dimension: segment_results(frame, dimension) for dimension in DIMENSIONS if dimension in frame}
    with overview:
        performance, priorities = st.columns([1.35, 1])
        with performance.container(border=True):
            st.subheader("Revenue and contribution over time")
            trend(frame, WIDGET_PREFIX)
        with priorities.container(border=True):
            st.subheader("Where order losses sit")
            loss_sources(frame)
            st.caption("Positive and negative orders are shown separately for kept and returned orders.")
        with st.container(border=True):
            management_insights(frame, baseline, segments)
        with st.container(border=True):
            historical_ledger(baseline)
    with explore:
        diagnostics(frame, segments)
    with service:
        operations(frame)
    with scenario:
        with st.container(border=True):
            changes = scenario_inputs()
            scenario_comparison(model, baseline, changes)
        with st.container(border=True):
            sensitivity(model, changes, WIDGET_PREFIX)
        with st.container(border=True):
            goal_tools(model, baseline)


if __name__ == "__main__":
    main()
