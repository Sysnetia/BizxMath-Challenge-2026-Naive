"""Independently validate published keys, dates, ratios, coverage and corrections."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from bank_valuation import BANKS


def read(folder, name):
    return pd.read_csv(folder / f"{name}.csv", low_memory=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, default=Path(__file__).parent / "inputs")
    args = parser.parse_args()
    data = args.data
    chart = read(data, "chart_daily")
    screen = read(data, "screener")
    medians = read(data, "group_benchmarks").set_index("metric")
    members = read(data, "group_members")
    windows = read(data, "chart_windows")
    annual = read(args.evidence, "annual_valuation")
    cleaned = read(data, "financials_clean").set_index(["symbol", "fiscal_year"])
    ratios = read(data, "annual_ratios").set_index(["symbol", "fiscal_year"])
    patches = read(args.evidence, "corrections")

    assert not chart.duplicated(["symbol", "price_date"]).any()
    assert sorted(screen.symbol) == BANKS and screen.cutoff_date.nunique() == 1
    assert screen.financial_fiscal_year.nunique() == 1
    assert screen.loc[screen.price_date.lt(screen.cutoff_date), "price_status"].eq("stale").all()
    active = chart.fiscal_year.notna()
    assert chart.loc[active, "price_date"].gt(chart.loc[active, "publication_date"]).all()
    for event in annual.itertuples():
        on_next = chart[chart.symbol.eq(event.symbol) & chart.price_date.gt(event.publication_date)]
        if not on_next.empty:
            assert on_next.iloc[0].fiscal_year >= event.fiscal_year
    assert chart.loc[chart.pe.notna(), "eps_annual_vnd"].gt(0).all()
    for field, denom in [("pb", "bvps_vnd"), ("pe", "eps_annual_vnd")]:
        g = chart[chart[field].notna()]
        np.testing.assert_allclose(g[field], g.close_vnd / g[denom], rtol=1e-9)
        selected = screen.price_status.eq("current") & screen[field].gt(0)
        population = screen.loc[selected, field]
        assert medians.loc[field, "eligible_count"] == len(population)
        eligible_members = members.loc[members.metric.eq(field) & members.eligible, "symbol"]
        assert set(eligible_members) == set(screen.loc[selected, "symbol"])
        if len(population):
            midpoint = sorted(population)
            median = (midpoint[(len(midpoint)-1)//2] + midpoint[len(midpoint)//2]) / 2
            assert np.isclose(medians.loc[field, "group_median"], median)
            rel = 100 * (population / median - 1)
            np.testing.assert_allclose(screen.loc[selected, f"{field}_vs_median_pct"], rel, atol=1e-8)
            for flag, expected in [("below_median", rel.lt(0)), ("discount_ge_20pct", rel.le(-20)),
                                   ("discount_ge_40pct", rel.le(-40))]:
                decisive = ~np.isclose(rel, -20 if "20" in flag else -40 if "40" in flag else 0, atol=1e-8)
                assert screen.loc[selected, f"{field}_{flag}"][decisive].tolist() == expected[decisive].tolist()
    for row in windows.itertuples():
        current = chart.loc[chart.symbol.eq(row.symbol) & chart.price_date.between(row.window_start, row.cutoff_date)]
        sample = current[row.metric].dropna()
        assert len(sample) == row.valid_sessions and len(current) == row.price_sessions
        np.testing.assert_allclose([row.historical_min, row.historical_median, row.historical_max],
                                   [sample.min(), sample.median(), sample.max()], rtol=1e-9, equal_nan=True)
    for row in patches.itertuples():
        assert np.isclose(cleaned.loc[(row.symbol, row.fiscal_year), row.field], row.new_value, equal_nan=True)
    for s, year in patches[["symbol", "fiscal_year"]].drop_duplicates().itertuples(index=False, name=None):
        for y in (year, year + 1):
            prior, current = cleaned.loc[(s, y - 1)], cleaned.loc[(s, y)]
            assert np.isclose(ratios.loc[(s, y), "roa_pct"], 200 * current.pat / (prior.assets + current.assets))
            assert np.isclose(ratios.loc[(s, y), "roe_pct"], 200 * current.pat / (prior.equity + current.equity))
            assert np.isclose(ratios.loc[(s, y), "loan_growth_pct"], 100 * (current.loans / prior.loans - 1))
            assert np.isclose(ratios.loc[(s, y), "deposit_growth_pct"], 100 * (current.deposits / prior.deposits - 1))
    print(f"PASS: {len(chart):,} rows, {len(screen)} bank symbols, {len(windows)} windows, {len(patches)} corrections")


if __name__ == "__main__":
    main()
