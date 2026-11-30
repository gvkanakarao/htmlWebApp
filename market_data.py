import json
import pandas as pd
import yfinance as yf


def _extract_ticker_df(data: pd.DataFrame, yf_sym: str, total_symbols: int) -> pd.DataFrame:
    if data is None or data.empty:
        return pd.DataFrame()

    if total_symbols == 1:
        # Handle MultiIndex columns (e.g., ('Close', 'INFY.NS')) or flat columns
        if isinstance(data.columns, pd.MultiIndex):
            if yf_sym in data.columns.get_level_values(0):
                return data[yf_sym].copy()
            if yf_sym in data.columns.get_level_values(1):
                return data.xs(yf_sym, level=1, axis=1).copy()
        return data.copy()

    if isinstance(data.columns, pd.MultiIndex):
        if yf_sym in data.columns.get_level_values(0):
            return data[yf_sym].copy()
        if yf_sym in data.columns.get_level_values(1):
            return data.xs(yf_sym, level=1, axis=1).copy()
        return pd.DataFrame()

    return data[yf_sym].copy() if yf_sym in data else pd.DataFrame()


async def refresh_market_data(client):
    # """Fetches ticker & y_symbol from current_holdings, pulls yfinance data, and updates Turso."""
    t_res = await client.execute("""SELECT h.ticker, c.y_symbol 
                                   FROM current_holdings AS h
                                   LEFT JOIN stock_cat AS c ON h.ticker = c.ticker
                                   ORDER BY h.ticker""")
    holdings = [list(row) for row in t_res.rows] if t_res.rows else []
    if not holdings:
        return {"updated": 0, "last_refresh_date": None}

    hold_dict = {}
    for i in holdings:
        hold_dict[i[0]] = i[1]
    
    yf_symbols = list(hold_dict.values())

    try:

        data = yf.download(
            yf_symbols,
            period="2y",
            group_by="ticker",
            auto_adjust=True,
            progress=False,
            threads=True,
        )
    except Exception as e:
        pass

    updated_count = 0
    refresh_comment = "Refreshed @ " + pd.Timestamp.now(tz="Asia/Kolkata").strftime("%d-%m-%Y %H:%M")
    failed_syms = []
    for ticker, yf_symbol in hold_dict.items():
        df = data[yf_symbol]

        if df.empty or "Close" not in df.columns:
            failed_syms.append(ticker)
            continue

        df = df.dropna(subset=["Close"]).copy()
        if df.empty:
            failed_syms.append(ticker)
            continue

        df["50_DMA"] = df["Close"].rolling(window=50).mean()
        df["200_DMA"] = df["Close"].rolling(window=200).mean()

        latest_date = df.index.max()
        one_year_ago = latest_date - pd.DateOffset(years=1)
        df_1yr = df.loc[one_year_ago:latest_date].copy()
        if df_1yr.empty:
            continue

        high_52 = float(df_1yr["High"].max())
        positive_lows = df_1yr.loc[df_1yr["Low"] > 0, "Low"]
        low_52 = float(positive_lows.min()) if not positive_lows.empty else float(df_1yr["Low"].min())
        ltp = float(df_1yr["Close"].iloc[-1])

        raw_50 = df_1yr["50_DMA"].iloc[-1]
        raw_200 = df_1yr["200_DMA"].iloc[-1]

        dma_50 = None if pd.isna(raw_50) else float(raw_50)
        dma_200 = None if pd.isna(raw_200) else float(raw_200)
        dist_50 = int(((ltp - dma_50) / dma_50) * 100) if dma_50 else None

        cols = [c for c in ["Close", "50_DMA", "200_DMA", "Volume"] if c in df_1yr.columns]
        json_df = df_1yr[cols].reset_index()
        date_col = json_df.columns[0]
        json_df.rename(columns={date_col: "Date"}, inplace=True)
        json_df["Date"] = json_df["Date"].astype(str)
        hist_json = json_df.to_json(orient="records")
        #print(f"{ticker}: {yf_sym}:{ltp:.1f}", flush=True)
        await client.execute(
            """
            UPDATE current_holdings
            SET last_traded_price = ?,
                dma_50 = ?,
                dma_200 = ?,
                high_52 = ?,
                low_52 = ?,
                dist_dma_50_pct = ?,
                history_252d_json = ?
            WHERE ticker = ?
            """,
            [ltp, dma_50, dma_200, high_52, low_52, dist_50, hist_json, ticker],
        )
        updated_count += 1
    try:
        if updated_count > 0:
            await client.execute(
                """
                INSERT INTO app_metadata (key, value) VALUES ('last_refresh_date', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                [refresh_comment],
            )
    except Exception as e:
        pass
    print(refresh_comment)
    failed_syms_str = ",".join(failed_syms)
    return {"updated": updated_count, "failed" : failed_syms_str, "last_refresh_date": refresh_comment if updated_count > 0 else None}

@app.post("/api/refresh-market-data")
async def api_refresh_market_data():
    try:
        client = get_db_client()
        result = await refresh_market_data(client)
        return {"status": "ok", **result}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Market data refresh failed: {exc}")
    finally:
        client.close()