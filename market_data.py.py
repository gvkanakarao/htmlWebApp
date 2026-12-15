import asyncio
import pandas as pd
import yfinance as yf
from fastapi import HTTPException


def _download_yf_history(yf_symbols: list[str]):
    return yf.download(
        yf_symbols,
        period="2y",
        group_by="ticker",
        auto_adjust=True,
        progress=False,
        threads=False,  # threads=True often triggers extra 429s/unclosed sessions on cloud IPs
    )


async def refresh_market_data(client):
    t_res = await client.execute("""
        SELECT h.ticker, c.y_symbol
        FROM current_holdings AS h
        LEFT JOIN stock_cat AS c ON h.ticker = c.ticker
        ORDER BY h.ticker
    """)
    holdings = [list(row) for row in t_res.rows] if t_res.rows else []
    if not holdings:
        return {"updated": 0, "failed": "", "last_refresh_date": None}

    hold_dict = {}
    failed_syms = []
    for ticker, y_sym in holdings:
        if not y_sym:
            failed_syms.append(ticker)
        else:
            hold_dict[ticker] = y_sym.strip()

    yf_symbols = sorted(set(hold_dict.values()))
    if not yf_symbols:
        return {
            "updated": 0,
            "failed": ",".join(failed_syms),
            "last_refresh_date": None,
        }

    try:
        data = await asyncio.to_thread(_download_yf_history, yf_symbols)
    except Exception as e:
        print(f"Error fetching data from Yahoo Finance: {e}")
        return {
            "updated": 0,
            "failed": ",".join(hold_dict.keys()),
            "last_refresh_date": None,
            "error": str(e),
        }

    if data is None or data.empty:
        return {
            "updated": 0,
            "failed": ",".join(hold_dict.keys()),
            "last_refresh_date": None,
            "error": "Empty response from Yahoo Finance (possible rate limit)",
        }

    updated_count = 0
    refresh_comment = "Refreshed @ " + pd.Timestamp.now(tz="Asia/Kolkata").strftime("%d-%m-%Y %H:%M")
    is_multi = isinstance(data.columns, pd.MultiIndex)
    top_levels = set(data.columns.get_level_values(0)) if is_multi else set()

    for ticker, yf_symbol in hold_dict.items():
        try:
            if is_multi:
                if yf_symbol not in top_levels:
                    failed_syms.append(ticker)
                    continue
                df = data[yf_symbol]
            else:
                # Single-ticker DataFrame fallback
                df = data[yf_symbol] if yf_symbol in data.columns else data

            if df is None or df.empty or "Close" not in df.columns:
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
                failed_syms.append(ticker)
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
        except Exception as e:
            print(f"Error processing {ticker} ({yf_symbol}): {e}")
            failed_syms.append(ticker)

    if updated_count > 0:
        try:
            await client.execute(
                """
                INSERT INTO app_metadata (key, value) VALUES ('last_refresh_date', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                [refresh_comment],
            )
        except Exception as e:
            print(f"Error updating last_refresh_date: {e}")

    return {
        "updated": updated_count,
        "failed": ",".join(failed_syms),
        "last_refresh_date": refresh_comment if updated_count > 0 else None,
    }


@app.post("/api/refresh-market-data")
async def api_refresh_market_data():
    client = None
    try:
        client = get_db_client()
        result = await refresh_market_data(client)
        return {"status": "ok", **result}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Market data refresh failed: {exc}")
    finally:
        if client is not None:
            await client.close()