"""Build website CSVs from DNSE prices, the annual workbook and evidence CSVs."""
from argparse import ArgumentParser
from pathlib import Path
import json

import numpy as np
import pandas as pd

BANKS = sorted("VCB CTG BID TCB VPB MBB ACB HDB SHB STB VIB TPB MSB LPB SSB OCB NAB EIB NVB ABB BAB VBB VAB KLB PGB BVB SGB".split())
FIELDS = dict(zip([
    "Mã", "Năm", "Tổng tài sản", "Tiền gửi khách hàng", "Cho vay khách hàng gộp",
    "Tổng vốn chủ sở hữu", "Thu nhập lãi thuần", "Chi phí hoạt động",
    "Lợi nhuận sau thuế", "Tổng thu nhập hoạt động", "LN trước dự phòng tín dụng",
    "Lợi nhuận trước thuế", "Lãi thuần dịch vụ", "Dự phòng cho vay khách hàng",
    "Tiền gửi không kỳ hạn", "Tổng nợ xấu khách hàng (nhóm 3–5)"
], "symbol fiscal_year assets deposits loans equity nii opex pat toi ppop pbt fees provision casa npl".split()))
FIN_METRICS = "roe_pct roa_pct npl_pct casa_pct cir_pct asset_growth_pct loan_growth_pct deposit_growth_pct pat_growth_pct npl_coverage_pct ldr_pct nim_pct nim_reported_pct".split()


def require_unique(frame, fields, label):
    if frame[fields].isna().any().any() or frame.duplicated(fields).any():
        raise ValueError(f"{label}: invalid or duplicate key {fields}")


def parse_dates(frame, fields):
    for name in fields:
        frame[name] = pd.to_datetime(frame[name], format="mixed").dt.normalize()
    return frame


def read_evidence(directory, filename, keys, dates=()):
    frame = parse_dates(pd.read_csv(directory / filename), dates)
    require_unique(frame, keys, filename)
    return frame


def divide(numerator, denominator):
    return numerator / denominator.where(denominator.gt(0))


def annual_ratios(values, opening):
    previous = values.assign(fiscal_year=values.fiscal_year + 1)
    previous = previous.set_index(["symbol", "fiscal_year"])
    current = values.set_index(["symbol", "fiscal_year"])
    previous = previous.reindex(current.index).copy()
    for row in opening.itertuples():
        previous.loc[(row.symbol, row.fiscal_year), row.field] = row.opening_value_million
    result = pd.DataFrame(index=current.index)
    result["roe_pct"] = 100 * divide(current.pat, (current.equity + previous.equity) / 2)
    result["roa_pct"] = 100 * divide(current.pat, (current.assets + previous.assets) / 2)
    for metric, num, den in [("npl", "npl", "loans"), ("casa", "casa", "deposits"),
                             ("cir", "opex", "toi"), ("npl_coverage", "provision", "npl"),
                             ("ldr", "loans", "deposits")]:
        result[f"{metric}_pct"] = 100 * divide(current[num].abs(), current[den])
    for field, label in [("assets", "asset"), ("loans", "loan"), ("deposits", "deposit"), ("pat", "pat")]:
        result[f"{label}_growth_pct"] = 100 * (divide(current[field], previous[field]) - 1)
    result["nim_pct"] = np.nan
    return result.reset_index()


def make_financials(workbook, evidence):
    original = pd.read_excel(workbook, sheet_name="BCTC").rename(columns=FIELDS)
    original = original[list(FIELDS.values())]
    require_unique(original, ["symbol", "fiscal_year"], "BCTC")
    if set(original.symbol) != set(BANKS):
        raise ValueError("Workbook universe differs from the project universe")
    corrected = original.copy().set_index(["symbol", "fiscal_year"])
    changes = read_evidence(evidence, "corrections.csv", ["symbol", "fiscal_year", "field"])
    if changes.source.isna().any():
        raise ValueError("A correction lacks a source")
    for row in changes.itertuples():
        key = (row.symbol, row.fiscal_year)
        old = corrected.loc[key, row.field]
        if not np.isclose(old, row.old_value, equal_nan=True, rtol=0, atol=1e-9):
            raise ValueError(f"Correction no longer matches source workbook {key} {row.field}")
        corrected.loc[key, row.field] = row.new_value
    base_keys = ["symbol", "fiscal_year", "field"]
    opening = read_evidence(evidence, "opening_overrides.csv", base_keys)
    corrected = corrected.reset_index()
    ratios = annual_ratios(corrected, opening)
    nim = read_evidence(evidence, "reported_nim.csv", ["symbol", "fiscal_year"])
    ratios = ratios.merge(nim, on=["symbol", "fiscal_year"], how="left", validate="1:1")
    ratios = ratios.merge(corrected[["symbol", "fiscal_year", "assets"]], on=["symbol", "fiscal_year"])
    before = annual_ratios(original, opening.iloc[0:0])
    affected = set()
    for symbol, year in changes[["symbol", "fiscal_year"]].itertuples(index=False, name=None):
        affected.update([(symbol, year), (symbol, year + 1)])
    impact = before.merge(ratios, on=["symbol", "fiscal_year"], suffixes=("_old", "_new"))
    impact = impact[impact[["symbol", "fiscal_year"]].apply(tuple, axis=1).isin(affected)]
    items = []
    for row in impact.to_dict("records"):
        for metric in FIN_METRICS[:-1]:
            old, new = row[f"{metric}_old"], row[f"{metric}_new"]
            if not np.isclose(old, new, equal_nan=True):
                items.append((row["symbol"], row["fiscal_year"], metric, old, new))
    return corrected, ratios, pd.DataFrame(items, columns=["symbol", "fiscal_year", "metric", "old_value", "new_value"])


def make_history(prices_path, evidence, cutoff, last_fiscal_year):
    prices = pd.read_csv(prices_path).rename(columns={
        "date": "price_date", "close": "close_input", "source_price": "price_source",
        "market_cap_vnd": "market_cap_input_vnd_label"})
    prices = parse_dates(prices, ["price_date"])
    require_unique(prices, ["symbol", "price_date"], "DNSE")
    if (set(prices.symbol) - set(BANKS)):
        raise ValueError("Price CSV has symbols outside the project universe")
    dates = prices.loc[prices.close_input.notna(), "price_date"]
    if dates.empty:
        raise ValueError("Price CSV has no sessions with prices")
    cutoff = dates.max() if cutoff is None else pd.Timestamp(cutoff).normalize()
    if cutoff not in set(dates):
        raise ValueError("Cutoff must be a session in the supplied price CSV")
    prices = prices.loc[prices.price_date.le(cutoff) & prices.close_input.notna()].copy()
    prices = prices[["symbol", "price_date", "close_input", "price_source", "ohlc_valid",
                     "registered_shares", "market_cap_input_vnd_label"]]
    prices["close_input_scaled_vnd"] = prices.close_input * 1000
    raw = read_evidence(evidence, "raw_trade_prices.csv", ["symbol", "price_date"], ["price_date"])
    prices = prices.merge(raw, on=["symbol", "price_date"], how="left", validate="1:1")
    prices["price_basis"] = np.select([
        prices.unadjusted_close_vnd.isna() | prices.unadjusted_close_vnd.le(0),
        np.isclose(prices.close_input_scaled_vnd, prices.unadjusted_close_vnd, atol=0.01, rtol=0)
    ], ["unverified", "matches_trade_close"], default="differs_from_trade_close")
    prices["close_vnd"] = prices.unadjusted_close_vnd.where(prices.unadjusted_close_vnd.gt(0))
    prices["close_basis"] = np.where(prices.close_vnd.notna(), "unadjusted_trade_close", "unverified")

    events = read_evidence(evidence, "annual_valuation.csv", ["symbol", "fiscal_year"], ["publication_date", "eps_basis_date"])
    if events.publication_source.isna().any() or (events.publication_date.dt.year <= events.fiscal_year).any():
        raise ValueError("Annual publication lacks evidence or precedes year end")
    events = events[events.fiscal_year <= last_fiscal_year]
    basis = read_evidence(evidence, "share_basis.csv", ["symbol", "start_date"], ["start_date", "end_date"])
    if (basis.start_date.gt(basis.end_date).any() or basis.share_basis_source.isna().any() or
            basis.outstanding_shares.le(0).any()):
        raise ValueError("Invalid share evidence")
    split = read_evidence(evidence, "split_events.csv", ["symbol", "ex_date"], ["ex_date"])
    if split.factor.le(0).any() or split.split_source.isna().any():
        raise ValueError("Invalid split evidence")
    chunks = []
    transitions = []
    for symbol, chunk in prices.groupby("symbol", sort=True):
        g = chunk.sort_values("price_date").copy()
        publication = events[events.symbol.eq(symbol)].sort_values(["publication_date", "fiscal_year"])
        publication = publication.loc[publication.fiscal_year.eq(publication.fiscal_year.cummax())]
        publication = publication.drop_duplicates("publication_date", keep="last")
        g = pd.merge_asof(g, publication.drop(columns="symbol"), left_on="price_date",
                          right_on="publication_date", allow_exact_matches=False)
        active = g.groupby("fiscal_year").price_date.transform("min")
        # The first observed session is the effective session only if the input
        # reaches back to the announcement boundary for this symbol.
        g["fiscal_start_session"] = active.where(g.publication_date.ge(chunk.price_date.min()))
        g["successor_date_verified"] = g.fiscal_year.isin(publication.fiscal_year - 1)

        intervals = basis[basis.symbol.eq(symbol)].sort_values("start_date")
        if intervals.start_date.le(intervals.end_date.shift()).any():
            raise ValueError(f"Overlapping share evidence for {symbol}")
        g = pd.merge_asof(g, intervals.drop(columns="symbol"), left_on="price_date", right_on="start_date")
        share_fields = ["outstanding_shares", "share_basis_source", "share_basis_method"]
        for name in share_fields:
            g[name] = g[name].where(g.price_date.le(g.end_date))
        g["eps_split_factor"] = 1.0
        g["bvps_split_factor"] = 1.0
        g["eps_split_sources"] = ""
        for event in split[split.symbol.eq(symbol)].itertuples():
            applies = g.price_date.ge(event.ex_date) & g.eps_basis_date.lt(event.ex_date)
            g.loc[applies, "eps_split_factor"] *= event.factor
            books = g.price_date.ge(event.ex_date) & g.fiscal_year.lt(event.ex_date.year)
            g.loc[books, "bvps_split_factor"] *= event.factor
            g.loc[applies, "eps_split_sources"] += event.split_source + " | "

        for idx in np.flatnonzero(g.fiscal_year.fillna(-1).diff().ne(0).to_numpy()):
            if idx > 0 and pd.notna(g.iloc[idx].fiscal_year):
                transitions.append(g.iloc[[idx-1, idx]].assign(transition_session=g.iloc[idx].price_date))
        chunks.append(g)
    history = pd.concat(chunks, ignore_index=True)
    history["eps_split_sources"] = history.eps_split_sources.str.rstrip(" |").replace("", np.nan)
    history["valuation_period_status"] = np.select([
        history.fiscal_year.isna(),
        history.price_date.dt.year.gt(history.fiscal_year + 1) &
        history.fiscal_year.lt(last_fiscal_year) & ~history.pop("successor_date_verified")
    ], ["no_verified_publication", "later_year_date_unverified"], default="verified")
    period_ok = history.valuation_period_status.eq("verified")
    history["bvps_basis_shares"] = (history.fiscal_end_shares * history.bvps_split_factor).where(
        period_ok & history.share_basis_source.notna())
    history["bvps_vnd"] = divide(history.common_equity_million * 1e6, history.bvps_basis_shares)
    history["eps_annual_vnd"] = divide(history.eps_as_published_vnd, history.eps_split_factor).where(
        period_ok & history.share_basis_source.notna() & history.eps_basis_date.notna())
    history["pb"] = divide(history.close_vnd, history.bvps_vnd)
    history["pe"] = divide(history.close_vnd, history.eps_annual_vnd)
    history["pb_missing_reason"] = np.select([
        ~period_ok, history.share_basis_source.isna(), history.common_equity_million.isna(), history.fiscal_end_shares.isna(),
        ~history.bvps_vnd.gt(0), history.close_vnd.isna()
    ], [history.valuation_period_status, "share_basis_unverified", "common_equity_unverified", "year_end_shares_unverified",
        "bvps_non_positive", "raw_trade_close_unverified"], default="")
    history["pe_missing_reason"] = np.select([
        ~period_ok, history.eps_as_published_vnd.isna(), history.share_basis_source.isna(),
        history.eps_basis_date.isna(), ~history.eps_annual_vnd.gt(0), history.close_vnd.isna()
    ], [history.valuation_period_status, "annual_eps_unverified", "share_basis_unverified",
        "eps_basis_unverified", "eps_non_positive", "raw_trade_close_unverified"], default="")
    history["market_cap_vnd"] = history.close_vnd * history.outstanding_shares
    history["market_cap_registered_proxy_vnd"] = (
        history.close_vnd * history.registered_shares.where(history.registered_shares.gt(0)))
    pending = history.share_basis_method.eq("exright_pending_issuance_confirmation")
    history.loc[pending, "market_cap_registered_proxy_vnd"] = np.nan
    history["market_cap_method"] = np.select([
        history.market_cap_vnd.notna(), history.market_cap_registered_proxy_vnd.notna()
    ], ["trade_close_x_verified_outstanding", "trade_close_x_registered_proxy"], default="unverified")
    history["market_cap_vnd"] = history.market_cap_vnd.fillna(history.market_cap_registered_proxy_vnd)
    history["cutoff_date"] = cutoff
    require_unique(history, ["symbol", "price_date"], "chart")
    active = history.fiscal_year.notna()
    assert history.loc[active, "price_date"].gt(history.loc[active, "publication_date"]).all()
    starts = history.fiscal_start_session.notna()
    assert history.loc[starts, "fiscal_start_session"].gt(history.loc[starts, "publication_date"]).all()
    assert history.loc[history.pe.notna(), "eps_annual_vnd"].gt(0).all()
    transition_keys = (pd.concat(transitions, ignore_index=True)[["symbol", "price_date", "transition_session"]]
                       if transitions else pd.DataFrame(columns=["symbol", "price_date", "transition_session"]))
    return history, cutoff, transition_keys


def screen(history, financials, cutoff, financial_year):
    s = (history.sort_values("price_date").groupby("symbol", as_index=False).tail(1)
         .set_index("symbol").reindex(BANKS).reset_index())
    s["cutoff_date"] = cutoff
    s["price_status"] = np.select([s.price_date.isna(), s.price_date.lt(cutoff), s.close_vnd.isna()],
                                  ["missing", "stale", "basis_unverified"], default="current")
    s = s.rename(columns={"fiscal_year": "valuation_fiscal_year"})
    s = s.merge(financials[financials.fiscal_year.eq(financial_year)].rename(
        columns={"fiscal_year": "financial_fiscal_year"}), on="symbol", how="left", validate="1:1")
    s["financial_fiscal_year"] = s.financial_fiscal_year.fillna(financial_year)
    s["financial_status"] = np.where(s[FIN_METRICS[:9]].notna().all(axis=1), "available", "partial")
    s["data_status"] = np.select([
        s.price_status.ne("current"), s.pb.isna() | s.pe.isna(), s.financial_status.ne("available")
    ], [s.price_status, "partial_valuation", "partial_financial"], default="available")
    s["related_valuation_status"] = np.where(s.price_status.eq("current"), "same_session", s.price_status)
    benchmark = []
    members = []
    for metric in ("pb", "pe"):
        eligible = s.price_status.eq("current") & s[metric].gt(0)
        reference = s[metric].where(eligible)
        median = reference.median() if eligible.any() else np.nan
        s[f"{metric}_eligible"] = eligible
        s[f"{metric}_rank"] = reference.rank(method="min").astype("Int64")
        s[f"{metric}_vs_median_pct"] = 100 * (reference / median - 1)
        for suffix, threshold, inclusive in [("below_median",0,False), ("discount_ge_20pct",-20,True),
                                              ("discount_ge_40pct",-40,True)]:
            relative = s[f"{metric}_vs_median_pct"]
            flag = relative.le(threshold + 1e-10) if inclusive else relative.lt(threshold)
            s[f"{metric}_{suffix}"] = flag.astype("boolean").where(eligible)
        symbols = ",".join(s.loc[eligible, "symbol"])
        benchmark.append((cutoff, metric, median, int(eligible.sum()), symbols))
        for row in s.itertuples():
            included = getattr(row, f"{metric}_eligible")
            reason = "" if included else (row.price_status if row.price_status != "current"
                                          else getattr(row, f"{metric}_missing_reason"))
            members.append((cutoff, metric, row.symbol, included, getattr(row, metric), reason))
    assert s.symbol.tolist() == BANKS
    return (s, pd.DataFrame(benchmark, columns="cutoff_date metric group_median eligible_count eligible_symbols".split()),
            pd.DataFrame(members, columns="cutoff_date metric symbol eligible multiple exclusion_reason".split()))


def summarize(history, screener, cutoff):
    rows = []
    ranges = []
    for symbol in BANKS:
        g = history[history.symbol.eq(symbol)]
        for metric in ("pb", "pe"):
            valid = g[g[metric].notna()]
            ranges.append((symbol, metric, len(g), g.price_date.min(), g.price_date.max(),
                           len(valid), valid.price_date.min(), valid.price_date.max()))
            current = screener.loc[screener.symbol.eq(symbol) & screener.price_status.eq("current"), metric]
            for years in (1, 3, 5, 10):
                start = cutoff - pd.DateOffset(years=years)
                priced = g[g.price_date.between(start, cutoff)]
                v = valid[valid.price_date.between(start, cutoff)]
                first, last = v.price_date.min(), v.price_date.max()
                status = "no_data"
                if len(v):
                    full = (g.price_date.min() <= start and last == cutoff and len(v) == len(priced))
                    status = "full_observed_price_coverage" if full else "partial"
                rows.append((cutoff, symbol, years, metric, start, current.iloc[0] if len(current) else np.nan,
                             v[metric].min(), v[metric].max(), v[metric].median(), len(v), len(priced),
                             first, last, status, bool(len(v))))
    return (pd.DataFrame(rows, columns="""cutoff_date symbol window_years metric window_start current_multiple
            historical_min historical_max historical_median valid_sessions price_sessions first_valid_session
            last_valid_session coverage_status window_available""".split()),
            pd.DataFrame(ranges, columns="""symbol metric all_price_sessions first_price_session
            last_price_session all_valid_sessions first_valid_session last_valid_session""".split()))


def save_csv(frame, path):
    frame.to_csv(path, index=False, encoding="utf-8", date_format="%Y-%m-%d", float_format="%.12g")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--prices", type=Path, required=True)
    parser.add_argument("--workbook", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, default=Path(__file__).parent / "inputs")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cutoff")
    parser.add_argument("--financial-year", type=int, default=2025)
    args = parser.parse_args()

    corrected, ratios, impact = make_financials(args.workbook, args.evidence)
    if args.financial_year not in set(corrected.fiscal_year):
        raise ValueError("Financial comparison year absent from workbook")
    history, cutoff, transitions = make_history(args.prices, args.evidence, args.cutoff, int(corrected.fiscal_year.max()))
    if cutoff.year <= args.financial_year:
        raise ValueError("Financial comparison year must precede the cutoff calendar year")
    screener, benchmarks, members = screen(history, ratios, cutoff, args.financial_year)
    windows, ranges = summarize(history, screener, cutoff)
    chart = history.drop(columns=["start_date", "end_date"])
    screener = screener.drop(columns=["start_date", "end_date"])
    files = {
        "chart_daily": chart, "chart_windows": windows, "screener": screener,
        "group_benchmarks": benchmarks, "group_members": members, "symbol_coverage": ranges,
        "financials_clean": corrected, "annual_ratios": ratios, "correction_impact": impact,
        "publication_checks": transitions.merge(chart, on=["symbol", "price_date"], validate="m:1"),
    }
    coverage = []
    for name in ("chart_daily", "screener"):
        table = files[name].replace("", np.nan)
        for field in table.columns:
            count = int(table[field].notna().sum())
            coverage.append((name, field, count, len(table), count / len(table) * 100))
    files["field_coverage"] = pd.DataFrame(coverage, columns="dataset field filled rows coverage_pct".split())
    args.out.mkdir(parents=True, exist_ok=True)
    for name, table in files.items():
        save_csv(table, args.out / f"{name}.csv")
    print(json.dumps({"cutoff_date": str(cutoff.date()), "chart_rows": len(history),
                      "screener_rows": len(screener), "benchmarks": benchmarks.eligible_count.tolist()}))


if __name__ == "__main__":
    main()
