"""Regression tests built from synthetic orders only."""

import csv
from datetime import date
from io import StringIO
import unittest

from streamlit.testing.v1 import AppTest

from analysis import Interventions, InvalidOrders, ScenarioModel, read_orders, seek_goal

HEADERS = (
    "Order_ID", "Order_Date", "City", "Category", "Campaign", "Units",
    "Gross_Sales_INR", "Net_Sales_INR", "Unit_Cost_INR", "Delivery_Cost_INR",
    "Return_Handling_Cost_INR", "Returned", "Contribution_Profit_INR",
    "Customer_Rating", "Actual_Delivery_Hours", "Promised_Delivery_Hours",
)
ROWS = (
    ("1", "2025-01-01", "North", "Books", "Event", 2, 200, 180, 50, 10, 0, "No", 70, 5, 12, 24),
    ("2", "2025-01-02", "South", "Books", "Event", 1, 300, 210, 120, 20, 15, "Yes", -155, "", 26, 24),
    ("3", "2025-01-03", "South", "Home", "Regular", 2, 400, 340, 100, 20, 0, "No", 120, 3, 10, 24),
)


def csv_bytes(rows=ROWS, headers=HEADERS):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(headers)
    writer.writerows(rows)
    return buffer.getvalue().encode()


def changed_row(index, **changes):
    row = dict(zip(HEADERS, ROWS[index]))
    row.update(changes)
    return tuple(row[name] for name in HEADERS)


def run_upload(app, payload, name="renamed-compatible.csv"):
    return app.file_uploader[0].set_value((name, payload, "text/csv")).run()


def metric(app, name):
    return next(item.value for item in app.metric if item.label == name)


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.frame = read_orders(csv_bytes()).frame
        self.model = ScenarioModel.from_orders(self.frame)

    def test_ledger_and_interactions(self):
        baseline = self.model.evaluate()
        self.assertEqual((baseline.gross, baseline.discount, baseline.refund, baseline.revenue), (900, 170, 210, 520))
        self.assertEqual(baseline.profit, 35)
        self.assertEqual(baseline.profit, self.frame["Profit"].sum())
        self.assertEqual(baseline, self.model.evaluate(Interventions()))
        result = self.model.evaluate(Interventions(0.5, 0.5, 0.2))
        self.assertEqual((result.discount, result.refund, result.delivery_cost, result.handling), (85, 127.5, 40, 7.5))
        self.assertEqual(result.revenue, 687.5)
        self.assertEqual(result.profit, 220)
        self.assertAlmostEqual(result.return_rate, 1 / 6)
        self.assertAlmostEqual(result.margin, 220 / 687.5)

    def test_goal_and_upper_bound(self):
        caps = Interventions(0.5, 0.5, 0.2)
        for metric_name, target in (("profit", 200), ("margin", 0.3)):
            goal = seek_goal(self.model, metric_name, target, caps)
            self.assertEqual(goal.status, "feasible")
            self.assertGreaterEqual(getattr(goal.result, metric_name), target)
            self.assertLess(getattr(self.model.evaluate(goal.change.scaled(0.9999)), metric_name), target)
        no_solution = seek_goal(self.model, "profit", 221, caps)
        self.assertEqual(no_solution.status, "unattainable")
        self.assertEqual(no_solution.result.profit, 220)
        self.assertEqual(seek_goal(self.model, "profit", 35, caps).status, "baseline")

    def test_zero_revenue_and_invalid_inputs(self):
        model = ScenarioModel.from_orders(self.frame[self.frame["Returned"]])
        self.assertIsNone(model.evaluate().margin)
        self.assertEqual(seek_goal(model, "margin", 0.0, Interventions()).status, "unattainable")
        self.assertEqual(seek_goal(model, "margin", 0.0, Interventions(1, 1, 0)).status, "feasible")
        for value in (-0.01, 1.01, float("nan")):
            with self.assertRaisesRegex(ValueError, "between 0% and 100%"):
                Interventions(value)
        with self.assertRaisesRegex(ValueError, "finite"):
            seek_goal(model, "profit", float("inf"), Interventions())

    def test_validation(self):
        for values, error in (
            ({"Returned": "unknown"}, "Returned"),
            ({"Net_Sales_INR": "inf"}, "Net_Sales_INR"),
            ({"Net_Sales_INR": 300}, "exceeds"),
            ({"Units": 1.5}, "whole numbers"),
            ({"Contribution_Profit_INR": 10}, "Reported contribution differs"),
        ):
            with self.subTest(values=values), self.assertRaisesRegex(InvalidOrders, error):
                read_orders(csv_bytes((changed_row(0, **values),)))
        self.assertEqual(len(read_orders(csv_bytes((*ROWS, ROWS[0]))).frame), 3)
        with self.assertRaisesRegex(InvalidOrders, "repeated IDs"):
            read_orders(csv_bytes((*ROWS, changed_row(0, Category="New"))))


class StreamlitTest(unittest.TestCase):
    def new_app(self):
        return AppTest.from_file("app.py", default_timeout=20).run()

    def test_upload_filters_and_scenarios(self):
        app = self.new_app()
        self.assertIn("Upload a CSV", app.info[0].value)
        run_upload(app, csv_bytes())
        self.assertFalse(app.exception)
        self.assertEqual(metric(app, "Contribution profit"), "₹35.00")
        self.assertEqual(metric(app, "Estimated contribution"), "₹35.00")
        self.assertEqual(metric(app, "On-time delivery"), "66.67%")
        self.assertEqual(metric(app, "Average customer rating"), "4.00 / 5")

        app.slider(key="orders_view_price").set_value(50)
        app.slider(key="orders_view_returns").set_value(50)
        app.slider(key="orders_view_freight").set_value(20).run()
        self.assertEqual(metric(app, "Estimated contribution"), "₹220.00")
        app.number_input(key="orders_view_goal_profit").set_value(200).run()
        self.assertIn("unattainable", app.warning[0].value)
        for index, cap in enumerate((50, 50, 20)):
            app.number_input(key=f"orders_view_cap_{index}").set_value(cap)
        app.run()
        self.assertIn("feasible", app.success[0].value)
        app.radio(key="orders_view_goal_type").set_value("Contribution margin").run()
        app.number_input(key="orders_view_goal_margin").set_value(101.0).run()
        self.assertIn("unattainable", app.warning[0].value)

        app.multiselect(key="orders_view_City").set_value(["North"]).run()
        self.assertEqual(metric(app, "Contribution profit"), "₹70.00")
        app.multiselect(key="orders_view_Category").set_value(["Home"]).run()
        self.assertIn("No orders match", app.warning[0].value)
        app.multiselect(key="orders_view_Category").set_value([])
        app.multiselect(key="orders_view_City").set_value([])
        app.checkbox(key="orders_view_use_date").set_value(True).run()
        day = date(2025, 1, 2)
        app.date_input(key="orders_view_dates").set_value((day, day)).run()
        self.assertEqual(metric(app, "Contribution profit"), "₹-155.00")
        self.assertFalse(app.exception)

    def test_invalid_upload_replacement_removal_and_session_isolation(self):
        app = run_upload(self.new_app(), csv_bytes())
        app.slider(key="orders_view_price").set_value(50)
        app.multiselect(key="orders_view_City").set_value(["North"]).run()
        other = self.new_app()
        self.assertIn("Upload a CSV", other.info[0].value)
        self.assertNotIn("orders_analysis", other.session_state)
        modified = csv_bytes((
            ROWS[0], changed_row(1, Campaign="New Event", Category="Alternate"),
            changed_row(2, Gross_Sales_INR=500, Net_Sales_INR=440, Contribution_Profit_INR=220),
        ))
        run_upload(other, modified, "different-export.csv")
        self.assertEqual(metric(other, "Contribution profit"), "₹135.00")
        self.assertTrue(any("New Event" in part.value for part in other.markdown))
        self.assertEqual(metric(app, "Contribution profit"), "₹70.00")

        run_upload(app, modified)
        self.assertFalse(app.exception)
        self.assertEqual(metric(app, "Contribution profit"), "₹135.00")
        self.assertEqual(app.slider(key="orders_view_price").value, 0)
        self.assertEqual(app.multiselect(key="orders_view_City").value, [])
        app.file_uploader[0].clear().run()
        self.assertFalse(app.metric)
        self.assertNotIn("orders_analysis", app.session_state)
        self.assertEqual(metric(other, "Contribution profit"), "₹135.00")

        run_upload(app, b"Order_ID,Units\n1,2\n", "missing-fields.csv")
        self.assertIn("Missing required columns", app.error[0].value)
        self.assertIn("Gross_Sales_INR", app.error[0].value)
        run_upload(app, b"\xff", "bad-encoding.csv")
        self.assertIn("UTF-8", app.error[0].value)
        run_upload(app, csv_bytes(), "corrected.csv")
        self.assertEqual(metric(app, "Contribution profit"), "₹35.00")
        self.assertFalse(app.exception)

    def test_visual_controls_and_optional_fields(self):
        app = run_upload(self.new_app(), csv_bytes())
        self.assertGreaterEqual(len(app.get("plotly_chart")), 10)
        app.selectbox(key="orders_view_cross_metric").set_value("Order volume")
        app.segmented_control(key="orders_view_trend_interval").set_value("Weekly")
        app.segmented_control(key="orders_view_sensitivity_metric").set_value("Contribution margin").run()
        self.assertFalse(app.exception)
        self.assertEqual(metric(app, "Contribution profit"), "₹35.00")

        app.multiselect(key="orders_view_City").set_value(["North"]).run()
        app.button(key="orders_view_clear_filters").click().run()
        self.assertEqual(metric(app, "Contribution profit"), "₹35.00")
        self.assertEqual(app.multiselect(key="orders_view_City").value, [])

        columns = ("Units", "Gross_Sales_INR", "Net_Sales_INR", "Unit_Cost_INR",
                   "Delivery_Cost_INR", "Return_Handling_Cost_INR", "Returned")
        row = tuple(dict(zip(HEADERS, ROWS[1]))[name] for name in columns)
        run_upload(app, csv_bytes((row,), columns))
        app.segmented_control(key="orders_view_sensitivity_metric").set_value("Contribution margin").run()
        self.assertEqual(metric(app, "Contribution profit"), "₹-155.00")
        self.assertEqual(metric(app, "Contribution margin"), "—")
        self.assertFalse(app.exception)


if __name__ == "__main__":
    unittest.main()
