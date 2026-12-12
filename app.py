import streamlit as st
import pandas as pd
import plotly.express as px

st.set_page_config(page_title="DVD Rental Inventory Decision", layout="wide")
st.title("DVD Rental Inventory: Where Should the Next 10 Copies Go?")
st.caption("July 1–31, 2005 | Two stores | Action, Comedy, and Family")

@st.cache_data
def load_data(file):
    df = pd.read_csv(file)
    required = {
        "store_id", "category_name", "film_id", "film_title",
        "inventory_id", "rental_id", "rental_date", "customer_id"
    }
    missing = required - set(df.columns)
    if missing:
        raise ValueError("CSV is missing these columns: " + ", ".join(sorted(missing)))
    df["store_id"] = pd.to_numeric(df["store_id"], errors="raise").astype(int)
    df["inventory_id"] = pd.to_numeric(df["inventory_id"], errors="raise").astype(int)
    df["rental_id"] = pd.to_numeric(df["rental_id"], errors="coerce")
    df["customer_id"] = pd.to_numeric(df["customer_id"], errors="coerce")
    df["film_id"] = pd.to_numeric(df["film_id"], errors="raise").astype(int)
    df["rental_date"] = pd.to_datetime(df["rental_date"], errors="coerce")
    return df

uploaded = st.file_uploader("Upload dvd_july_2005.csv", type="csv")
if uploaded is None:
    st.info("Upload the CSV exported from PostgreSQL to generate all five visualizations.")
    st.stop()

try:
    raw = load_data(uploaded)
except Exception as exc:
    st.error(f"Could not read the file: {exc}")
    st.stop()

allowed = ["Action", "Comedy", "Family"]
raw = raw[raw["category_name"].isin(allowed)].copy()

# Inventory has one row per stocked copy, regardless of how many times it was rented.
inventory = raw[
    ["store_id", "category_name", "film_id", "film_title", "inventory_id"]
].drop_duplicates("inventory_id")

# Rentals are distinct checkout records; blank rental IDs represent copies not rented.
rentals = raw[raw["rental_id"].notna()].drop_duplicates("rental_id").copy()

combos = pd.MultiIndex.from_product(
    [[1, 2], allowed], names=["store_id", "category_name"]
).to_frame(index=False)
combo_counts = (
    inventory.groupby(["store_id", "category_name"])["inventory_id"]
    .nunique().rename("stocked_copies").reset_index()
)
rental_counts = (
    rentals.groupby(["store_id", "category_name"])["rental_id"]
    .nunique().rename("july_rentals").reset_index()
)
customer_counts = (
    rentals.groupby(["store_id", "category_name"])["customer_id"]
    .nunique().rename("distinct_customers").reset_index()
)

summary = combos.merge(combo_counts, how="left").merge(rental_counts, how="left").merge(customer_counts, how="left")
for col in ["stocked_copies", "july_rentals", "distinct_customers"]:
    summary[col] = summary[col].fillna(0).astype(int)
summary["rentals_per_copy"] = summary.apply(
    lambda x: x["july_rentals"] / x["stocked_copies"] if x["stocked_copies"] else 0,
    axis=1
)
summary["choice"] = summary.apply(
    lambda x: f"Store {x.store_id} – {x.category_name}", axis=1
)
summary = summary.sort_values(
    ["rentals_per_copy", "july_rentals", "distinct_customers"],
    ascending=False
).reset_index(drop=True)

st.subheader("Data validation")
st.write("All six store–category combinations are shown, including combinations with zero activity.")
st.dataframe(summary[[
    "choice", "stocked_copies", "july_rentals",
    "rentals_per_copy", "distinct_customers"
]], use_container_width=True, hide_index=True)

missing_combos = summary[(summary["stocked_copies"] == 0)]
if not missing_combos.empty:
    st.warning("At least one store–category combination has no inventory records. Check the SQL extract before making a recommendation.")

# Keep one consistent category color mapping across the first three charts.
category_colors = {"Action": "#2563eb", "Comedy": "#f59e0b", "Family": "#16a34a"}
summary["store_category"] = summary["choice"]

# Visualization 1
st.subheader("1. July rental demand: total checkouts by store and category")
fig1 = px.bar(
    summary.sort_values("july_rentals", ascending=False),
    x="choice", y="july_rentals", color="category_name",
    color_discrete_map=category_colors, text="july_rentals",
    labels={"choice": "Store and category", "july_rentals": "July rentals", "category_name": "Category"}
)
fig1.update_layout(xaxis_title="", yaxis_title="Distinct July rentals", legend_title="Category")
st.plotly_chart(fig1, use_container_width=True)

# Visualization 2
st.subheader("2. Shelf productivity: rentals per stocked copy")
fig2 = px.bar(
    summary.sort_values("july_rentals", ascending=False),
    x="choice", y="rentals_per_copy", color="category_name",
    color_discrete_map=category_colors, text=summary.sort_values("july_rentals", ascending=False)["rentals_per_copy"].map(lambda x: f"{x:.2f}"),
    labels={"choice": "Store and category", "rentals_per_copy": "Rentals per copy", "category_name": "Category"}
)
fig2.update_layout(xaxis_title="", yaxis_title="July rentals per stocked copy", legend_title="Category")
st.plotly_chart(fig2, use_container_width=True)

# Visualization 3
st.subheader("3. Customer reach: distinct customers by store and category")
fig3 = px.bar(
    summary.sort_values("july_rentals", ascending=False),
    x="choice", y="distinct_customers", color="category_name",
    color_discrete_map=category_colors, text="distinct_customers",
    labels={"choice": "Store and category", "distinct_customers": "Distinct customers", "category_name": "Category"}
)
fig3.update_layout(xaxis_title="", yaxis_title="Distinct customers", legend_title="Category")
st.plotly_chart(fig3, use_container_width=True)

# Determine the leader and strongest alternative using rentals per copy.
finalists = summary.sort_values(
    ["rentals_per_copy", "july_rentals", "distinct_customers"],
    ascending=False
).head(2).copy()

st.subheader("4. Demand concentration: are the top three films driving the finalists?")
concentration_rows = []
top_titles_by_choice = {}

for _, finalist in finalists.iterrows():
    sid = int(finalist["store_id"])
    cat = finalist["category_name"]
    choice = finalist["choice"]
    inv_f = inventory[(inventory["store_id"] == sid) & (inventory["category_name"] == cat)]
    rent_f = rentals[(rentals["store_id"] == sid) & (rentals["category_name"] == cat)]
    title_rentals = (
        rent_f.groupby("film_title")["rental_id"].nunique()
        .sort_values(ascending=False)
    )
    top3 = title_rentals.head(3)
    top_titles_by_choice[choice] = list(top3.index)
    total = int(title_rentals.sum())
    top3_total = int(top3.sum())
    other_total = total - top3_total
    top_pct = (top3_total / total * 100) if total else 0
    other_pct = (other_total / total * 100) if total else 0
    concentration_rows.extend([
        {"Finalist": choice, "Film group": "Top 3 films", "Rentals": top3_total, "Share": top_pct,
         "Titles": ", ".join([f"{name} ({int(count)})" for name, count in top3.items()]) or "No rentals"},
        {"Finalist": choice, "Film group": "All remaining films", "Rentals": other_total, "Share": other_pct,
         "Titles": "All other titles"}
    ])

conc = pd.DataFrame(concentration_rows)
fig4 = px.bar(
    conc, x="Finalist", y="Share", color="Film group", text=conc["Share"].map(lambda x: f"{x:.1f}%"),
    hover_data=["Rentals", "Titles"], barmode="stack",
    labels={"Share": "Share of finalist rentals (%)", "Finalist": "Store and category"}
)
fig4.update_layout(yaxis_title="Share of July rentals (%)", xaxis_title="", yaxis=dict(range=[0, 100]))
st.plotly_chart(fig4, use_container_width=True)
for choice, titles in top_titles_by_choice.items():
    st.write(f"**{choice} — leading films:** " + (", ".join(titles) if titles else "No rentals recorded"))

# Visualization 5
st.subheader("5. Sensitivity test: exclude the top-rented film?")
st.write("Uncheck a box to remove that finalist's most-rented film AND all inventory copies of that film before recalculating rentals per copy.")
include_flags = {}
for _, finalist in finalists.iterrows():
    choice = finalist["choice"]
    titles = top_titles_by_choice.get(choice, [])
    top_title = titles[0] if titles else None
    if top_title:
        include_flags[choice] = st.checkbox(
            f"Include top film for {choice}: {top_title}", value=True, key=f"include_{choice}"
        )
    else:
        include_flags[choice] = True
        st.caption(f"{choice}: no top film is available to exclude.")

sensitivity_rows = []
for _, finalist in finalists.iterrows():
    sid = int(finalist["store_id"])
    cat = finalist["category_name"]
    choice = finalist["choice"]
    top_title = (top_titles_by_choice.get(choice) or [None])[0]

    inv_f = inventory[(inventory["store_id"] == sid) & (inventory["category_name"] == cat)].copy()
    rent_f = rentals[(rentals["store_id"] == sid) & (rentals["category_name"] == cat)].copy()

    base_copies = inv_f["inventory_id"].nunique()
    base_rentals = rent_f["rental_id"].nunique()
    base_rate = base_rentals / base_copies if base_copies else 0

    if top_title and not include_flags[choice]:
        excluded_ids = inv_f.loc[inv_f["film_title"] == top_title, "inventory_id"]
        inv_f = inv_f[inv_f["film_title"] != top_title]
        rent_f = rent_f[~rent_f["inventory_id"].isin(excluded_ids)]

    copies = inv_f["inventory_id"].nunique()
    count = rent_f["rental_id"].nunique()
    rate = count / copies if copies else 0
    sensitivity_rows.append({
        "Finalist": choice,
        "Scenario": "Adjusted selection",
        "Rentals per copy": rate,
        "Rentals": count,
        "Stocked copies": copies,
        "Original rentals per copy": base_rate
    })

sensitivity = pd.DataFrame(sensitivity_rows)
fig5 = px.bar(
    sensitivity, x="Finalist", y="Rentals per copy",
    text=sensitivity["Rentals per copy"].map(lambda x: f"{x:.2f}"),
    hover_data=["Rentals", "Stocked copies", "Original rentals per copy"],
    labels={"Rentals per copy": "Rentals per copy", "Finalist": "Store and category"}
)
fig5.update_layout(xaxis_title="", yaxis_title="July rentals per remaining stocked copy")
st.plotly_chart(fig5, use_container_width=True)

st.subheader("Management decision snapshot")
leader = finalists.iloc[0]
alternative = finalists.iloc[1]
st.write(
    f"**Current leader by rentals per copy:** {leader['choice']} "
    f"({leader['rentals_per_copy']:.2f} rentals per copy; {int(leader['july_rentals'])} rentals; "
    f"{int(leader['distinct_customers'])} distinct customers)."
)
st.write(
    f"**Strongest alternative:** {alternative['choice']} "
    f"({alternative['rentals_per_copy']:.2f} rentals per copy; {int(alternative['july_rentals'])} rentals; "
    f"{int(alternative['distinct_customers'])} distinct customers)."
)
st.caption("The sensitivity chart uses the include/exclude settings selected above. Review whether the adjusted ranking changes before finalizing the recommendation.")
st.caption("Metric definitions: inventory copies = distinct inventory_id; rentals = distinct nonblank rental_id; customers = distinct customer_id.")
