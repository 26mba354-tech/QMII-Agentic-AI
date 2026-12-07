"""Validate one-order-per-row exports and model contribution on a consistent ledger."""

import csv
from dataclasses import dataclass
from io import BytesIO, TextIOWrapper
from math import isfinite

import numpy as np
import pandas as pd

DIMENSIONS = {
    "Category": "Category",
    "Campaign": "Campaign",
    "City": "City",
    "Product": "Product",
    "Sales_Channel": "Channel",
}
MONEY_COLUMNS = (
    "Gross_Sales_INR",
    "Net_Sales_INR",
    "Unit_Cost_INR",
    "Delivery_Cost_INR",
    "Return_Handling_Cost_INR",
)
REQUIRED = (*MONEY_COLUMNS, "Units", "Returned")
OPTIONAL = (
    *DIMENSIONS,
    "Order_ID",
    "Order_Date",
    "List_Price_INR",
    "Discount_Pct",
    "Contribution_Profit_INR",
    "Customer_Rating",
    "Actual_Delivery_Hours",
    "Promised_Delivery_Hours",
    "Return_Reason",
)
RETURN_VALUES = {
    "yes": True, "y": True, "true": True, "1": True,
    "no": False, "n": False, "false": False, "0": False,
}


class InvalidOrders(ValueError):
    """An upload cannot be interpreted under this app's data contract."""


@dataclass(frozen=True)
class Orders:
    frame: pd.DataFrame
    notes: tuple[str, ...]


def read_orders(payload: bytes) -> Orders:
    """Read the upload in memory and keep only fields used by the app."""
    try:
        with TextIOWrapper(BytesIO(payload), encoding="utf-8-sig", newline="") as source:
            reader = csv.reader(source, strict=True)
            header = [part.strip() for part in next(reader, [])]
            if not header:
                raise InvalidOrders("The CSV is empty. Include a header and at least one order.")
            if "" in header or len(header) != len(set(header)):
                raise InvalidOrders("CSV column names must be nonblank and unique.")
            missing = [name for name in REQUIRED if name not in header]
            if missing:
                raise InvalidOrders("Missing required columns: " + ", ".join(missing) + ".")
            fields = [(index, name) for index, name in enumerate(header) if name in (*REQUIRED, *OPTIONAL)]
            records = []
            for row in reader:
                if not row or all(not cell.strip() for cell in row):
                    continue
                if len(row) != len(header):
                    raise InvalidOrders(f"CSV line {reader.line_num} has the wrong number of fields.")
                records.append(tuple(row[index].strip() for index, _ in fields))
    except UnicodeDecodeError:
        raise InvalidOrders("Save the file as a UTF-8 CSV and upload it again.") from None
    except csv.Error:
        raise InvalidOrders("The CSV is malformed. Check its commas, quotes, and field lengths.") from None

    if not records:
        raise InvalidOrders("The CSV contains a header but no orders.")

    frame = pd.DataFrame.from_records(records, columns=[name for _, name in fields])
    notes = []
    if "Order_ID" in frame and frame["Order_ID"].ne("").all():
        initial_count = len(frame)
        frame = frame.drop_duplicates().reset_index(drop=True)
        if initial_count != len(frame):
            notes.append(f"Removed {initial_count - len(frame):,} repeated rows with matching order IDs.")
    if "Order_ID" in frame:
        ids = frame.loc[frame["Order_ID"].ne(""), "Order_ID"]
        if ids.duplicated().any():
            raise InvalidOrders("Order_ID must identify one row per order. Resolve repeated IDs before uploading.")

    for name in (*MONEY_COLUMNS, "Units"):
        numeric = pd.to_numeric(frame[name], errors="coerce").astype(float)
        invalid = ~np.isfinite(numeric) | (numeric < 0)
        if name == "Units":
            invalid |= (numeric <= 0) | (numeric % 1 != 0)
        if invalid.any():
            rule = "positive whole numbers" if name == "Units" else "finite, nonnegative numbers"
            raise InvalidOrders(f"{name} must contain {rule}. Affected orders: {invalid.sum():,}.")
        frame[name] = numeric

    returned = frame["Returned"].str.casefold().map(RETURN_VALUES)
    if returned.isna().any():
        raise InvalidOrders("Returned must be Yes/No, True/False, Y/N, or 1/0 for every order.")
    frame["Returned"] = returned.astype(bool)
    gross = frame["Gross_Sales_INR"]
    net = frame["Net_Sales_INR"]
    if (net > gross).any():
        raise InvalidOrders("Net_Sales_INR exceeds Gross_Sales_INR. Use pre-refund, after-discount net sales.")

    frame["Discount"] = gross - net
    frame["Refund"] = net.where(frame["Returned"], 0.0)
    frame["Revenue"] = net - frame["Refund"]
    frame["Product cost"] = frame["Units"] * frame["Unit_Cost_INR"]
    frame["Profit"] = (
        frame["Revenue"] - frame["Product cost"]
        - frame["Delivery_Cost_INR"] - frame["Return_Handling_Cost_INR"]
    )
    ledger_columns = [*MONEY_COLUMNS, "Product cost", "Profit"]
    # Bound magnitudes before aggregating and before sending numeric values to the browser.
    if (frame[ledger_columns].abs() > 1e15).any().any():
        raise InvalidOrders("An order amount exceeds the supported INR range.")

    if "Contribution_Profit_INR" in frame:
        raw_profit = frame["Contribution_Profit_INR"]
        reported = pd.to_numeric(raw_profit, errors="coerce").astype(float)
        mismatch = raw_profit.ne("") & (~np.isfinite(reported) | ((reported - frame["Profit"]).abs() > 0.0500001))
        if mismatch.any():
            raise InvalidOrders(
                f"Reported contribution differs by more than ₹0.05 on {mismatch.sum():,} orders. "
                "Check whether Net_Sales_INR is pre-refund and returned orders are fully refunded with "
                "product, delivery, and handling costs retained."
            )
        if raw_profit.eq("").any():
            notes.append("Missing reported profit values were filled by the contribution calculation.")
        else:
            notes.append("Reported contribution reconciles to the calculated ledger within ₹0.05 per order.")

    for name in (*DIMENSIONS, "Return_Reason"):
        if name in frame:
            frame[name] = frame[name].replace("", "Unspecified")

    if "Order_Date" in frame:
        dates = pd.to_datetime(frame["Order_Date"], format="%Y-%m-%d", errors="coerce")
        if dates.isna().any():
            notes.append(f"Excluded {dates.isna().sum():,} undated or invalid-date orders from date views and active date filters.")
        frame["Order_Date"] = dates

    ranges = {
        "Customer_Rating": (1, 5),
        "Actual_Delivery_Hours": (0, np.inf),
        "Promised_Delivery_Hours": (0, np.inf),
        "List_Price_INR": (0, np.inf),
        "Discount_Pct": (0, 100),
    }
    for name, (low, high) in ranges.items():
        if name in frame:
            raw = frame[name]
            values = pd.to_numeric(raw, errors="coerce").astype(float)
            valid = np.isfinite(values) & values.between(low, high)
            invalid = raw.ne("") & ~valid
            if invalid.any():
                notes.append(f"Excluded {invalid.sum():,} invalid {name} values from field-level analysis.")
            frame[name] = values.where(valid)

    if "List_Price_INR" in frame:
        mismatched = (gross - frame["Units"] * frame["List_Price_INR"]).abs() > 0.0500001
        if mismatched.any():
            notes.append(f"Gross sales differs from units × list price on {mismatched.sum():,} orders. Used posted gross sales.")
    if "Discount_Pct" in frame:
        implied = 100 * frame["Discount"] / gross.where(gross > 0)
        mismatched = (implied - frame["Discount_Pct"]).abs() > 0.11
        if mismatched.any():
            notes.append(f"Stated discount differs from implied discount on {mismatched.sum():,} orders. Used posted sales amounts.")

    if {"Actual_Delivery_Hours", "Promised_Delivery_Hours"} <= set(frame):
        measured = frame[["Actual_Delivery_Hours", "Promised_Delivery_Hours"]].notna().all(axis=1)
        late = frame["Actual_Delivery_Hours"] > frame["Promised_Delivery_Hours"]
        frame["Late"] = late.astype("boolean").where(measured)
    frame["Effective discount"] = frame["Discount"] / gross.where(gross > 0)
    return Orders(frame, tuple(notes))


def filter_orders(frame, selections, date_range=None):
    selected = pd.Series(True, index=frame.index)
    for column, values in selections.items():
        if values:
            selected &= frame[column].isin(values)
    if date_range is not None:
        selected &= frame["Order_Date"].between(*map(pd.Timestamp, date_range))
    return frame.loc[selected]


def segment_results(frame, dimension):
    summary = frame.groupby(dimension, observed=True, sort=False).agg(
        orders=("Profit", "size"),
        revenue=("Revenue", "sum"),
        profit=("Profit", "sum"),
        return_rate=("Returned", "mean"),
        loss_orders=("Profit", lambda values: values.lt(0).sum()),
        loss_exposure=("Profit", lambda values: -values.clip(upper=0).sum()),
    )
    summary["margin"] = summary["profit"] / summary["revenue"].where(summary["revenue"] > 0)
    return summary.sort_values("loss_exposure", ascending=False)


@dataclass(frozen=True)
class Interventions:
    discount_recovery: float = 0.0
    returns_prevented: float = 0.0
    delivery_savings: float = 0.0

    def __post_init__(self):
        for value in (self.discount_recovery, self.returns_prevented, self.delivery_savings):
            if not isfinite(value) or not 0 <= value <= 1:
                raise ValueError("Interventions must be between 0% and 100%.")

    def scaled(self, factor):
        return Interventions(
            self.discount_recovery * factor,
            self.returns_prevented * factor,
            self.delivery_savings * factor,
        )


@dataclass(frozen=True)
class Result:
    gross: float
    discount: float
    refund: float
    revenue: float
    product_cost: float
    delivery_cost: float
    handling: float
    profit: float
    return_rate: float

    @property
    def margin(self):
        return self.profit / self.revenue if self.revenue > 0 else None


@dataclass(frozen=True)
class ScenarioModel:
    """Aggregate coefficients for uniformly applied changes to filtered orders."""

    gross: float
    discount: float
    kept_discount: float
    returned_discount: float
    refund: float
    retained_revenue: float
    product_cost: float
    delivery_cost: float
    kept_handling: float
    returned_handling: float
    order_return_rate: float

    @classmethod
    def from_orders(cls, frame):
        if frame.empty:
            raise ValueError("The selected orders are empty.")
        returned = frame["Returned"]
        return cls(
            gross=float(frame["Gross_Sales_INR"].sum()),
            discount=float(frame["Discount"].sum()),
            kept_discount=float(frame.loc[~returned, "Discount"].sum()),
            returned_discount=float(frame.loc[returned, "Discount"].sum()),
            refund=float(frame["Refund"].sum()),
            retained_revenue=float(frame["Revenue"].sum()),
            product_cost=float(frame["Product cost"].sum()),
            delivery_cost=float(frame["Delivery_Cost_INR"].sum()),
            kept_handling=float(frame.loc[~returned, "Return_Handling_Cost_INR"].sum()),
            returned_handling=float(frame.loc[returned, "Return_Handling_Cost_INR"].sum()),
            order_return_rate=float(returned.mean()),
        )

    def evaluate(self, change=Interventions()):
        discount = self.discount * (1 - change.discount_recovery)
        still_returned = 1 - change.returns_prevented
        refund = (self.refund + self.returned_discount * change.discount_recovery) * still_returned
        # Build revenue from the kept orders to avoid subtracting two large, nearly equal totals.
        revenue = (
            self.retained_revenue + self.kept_discount * change.discount_recovery
            + (self.refund + self.returned_discount * change.discount_recovery) * change.returns_prevented
        )
        delivery = self.delivery_cost * (1 - change.delivery_savings)
        handling = self.kept_handling + self.returned_handling * still_returned
        profit = revenue - self.product_cost - delivery - handling
        return Result(
            self.gross, discount, refund, revenue, self.product_cost, delivery, handling,
            profit, self.order_return_rate * still_returned,
        )


@dataclass(frozen=True)
class Goal:
    status: str
    change: Interventions
    result: Result


def seek_goal(model, target_metric, target, caps):
    """Find the smallest shared share of the caps meeting the target."""
    if target_metric not in {"profit", "margin"} or not isfinite(target):
        raise ValueError("Provide a finite profit or profit margin target.")

    def meets(result):
        value = getattr(result, target_metric)
        return value is not None and value >= target

    zero = Interventions()
    baseline = model.evaluate(zero)
    if meets(baseline):
        return Goal("baseline", zero, baseline)
    maximum = model.evaluate(caps)
    if not meets(maximum):
        return Goal("unattainable", caps, maximum)

    low, high = 0.0, 1.0
    for _ in range(55):
        midpoint = (low + high) / 2
        if meets(model.evaluate(caps.scaled(midpoint))):
            high = midpoint
        else:
            low = midpoint
    change = caps.scaled(high)
    return Goal("feasible", change, model.evaluate(change))
