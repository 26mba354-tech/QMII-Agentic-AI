# Profitability Review

A Streamlit decision-support app for reviewing e-commerce contribution, comparing operating changes, and finding a feasible path to a profit target. The dashboard starts with an upload prompt and computes its results from the selected orders.

## Run locally

Use **Python 3.12**. The app was developed with Python 3.12.4 in an isolated project environment. From the project root on macOS or Linux:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py
```

On Windows, create the environment with `py -3.12 -m venv .venv` and use `.venv\Scripts\python.exe` for the remaining commands. Open the local URL printed by Streamlit and upload a compatible CSV from the sidebar.

## Explore the dashboard

- **Management overview** shows revenue and contribution over time, losses on kept and returned orders, and the contribution waterfall. Set the trend to daily, weekly, or monthly.
- **Segment explorer** compares revenue and margin, ranks losses with a cumulative share, and shows the underlying segment table. Cross two dimensions in the heatmap to compare margin, contribution, returns, or order volume.
- **Returns & delivery** shows return reasons, return rates by delivery performance, the spread of promised and actual delivery times, and the customer rating distribution when the upload supports them.
- **Scenarios & targets** keeps the historical and scenario ledger side by side. The heatmap shows how discount recovery and return prevention interact at the selected delivery savings. The target solver still uses the intervention limits you enter.

Sidebar filters apply to every view. Hover over charts for counts and exact values.

## CSV format and privacy

Use a comma-delimited UTF-8 file with one order per row and amounts in INR. The filename can vary. Uploads are limited to 25 MB.

| Required column | Meaning |
| --- | --- |
| `Units` | Positive whole number of items sold |
| `Gross_Sales_INR` | Posted sales before discounts and returns |
| `Net_Sales_INR` | Posted sales after discounts, before refunds |
| `Unit_Cost_INR` | Product cost per unit |
| `Delivery_Cost_INR` | Outbound delivery cost per order |
| `Return_Handling_Cost_INR` | Handling expense recorded for the order |
| `Returned` | `Yes/No`, `True/False`, `Y/N`, or `1/0` |

Optional fields enable further analysis.

- `Order_Date` in YYYY-MM-DD enables date filtering and trends. `Category`, `Campaign`, `City`, `Product`, and `Sales_Channel` enable grouping and filtering.
- `Customer_Rating` uses a 1–5 scale. The app averages observed ratings. `Actual_Delivery_Hours` enables median delivery time, and `Promised_Delivery_Hours` enables on-time reporting. On-time means actual hours are at or below promised hours.
- `Return_Reason` enables a return-reason insight. `Order_ID` identifies orders and allows detection of repeated rows and conflicting order IDs.
- `List_Price_INR`, `Discount_Pct` on a 0–100 scale, and `Contribution_Profit_INR` are optional checks. Supplied contribution values must be consistent with the ledger within ₹0.05 per order. Missing or invalid optional ratings, dates, and delivery times are excluded from their corresponding measures.

Do not upload confidential or personal data to the classroom app. The app keeps uploads and derived data in session memory, clears analytical and widget state when the file is removed or replaced, and uses no shared upload cache. It does not persist uploads, log their contents, or send upload data to external services. The source dataset remains local and is ignored by Git.

## Financial and scenario logic

| Measure | Calculation |
| --- | --- |
| Discounts | Gross sales minus posted net sales |
| Refunds | Full posted net sales on returned orders |
| Recognized revenue | Gross sales minus discounts and refunds |
| Contribution profit | Recognized revenue minus product cost, outbound delivery, and return handling |
| Contribution margin | Contribution profit divided by recognized revenue. Undefined at zero revenue. |
| Return rate | Returned orders divided by selected orders |

Product cost is units multiplied by unit cost and remains charged on returned orders. The model assumes no recovery through restocking. Overhead, taxes, and costs absent from the input are outside this ledger.

Scenarios keep volumes, list prices, mix, and product costs fixed. Discount recovery removes a share of existing discounts. Return prevention converts a uniform share of historical returns into retained sales in expectation and avoids their return handling costs. Orders still returned receive a full refund at the revised selling price. Delivery savings apply to outbound cost on all orders. Together these changes account for overlapping effects on refunds and revenue. Implementation costs and behavioral responses are outside the model.

Goal-seeking accepts a contribution profit or margin target and independent limits on the three levers. More intervention under these assumptions can only preserve or increase revenue and preserve or reduce costs. Consequently the all-caps result is the maximum over the entire permitted range. If it falls short, the target is unattainable within the model and limits. A margin target is also unattainable when revenue is zero even at the caps. When feasible, the app uses bisection to find the smallest common proportion of the caps that meets the target. Other combinations may also work. Historical differences between groups are associations, and modeled gains should be validated before a wider rollout.

## Test

```sh
.venv/bin/python -m unittest -v
```

The automated tests generate CSVs in memory and cover ledger reconciliation, scenario interactions, zero-change parity, target feasibility, upload validation, filters, replacement and removal, independent sessions, and recalculation from a modified file.

## Deploy later on Streamlit Community Cloud

1. After publication is authorized, commit and push the application files and dependency specification. Keep datasets, `.venv`, and secrets out of Git.
2. Create an app in the Streamlit Community Cloud workspace and select the GitHub repository, the `main` branch, and `app.py` as the entrypoint.
3. Under **Advanced settings** select Python **3.12**. The repo-root `requirements.txt` supplies the dependencies. The app requires no secrets or external service credentials.
4. Deploy, open the generated app URL, and use a de-identified CSV to check the upload and dashboard. [Streamlit Community Cloud deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)
