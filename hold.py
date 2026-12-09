#1. Fetch all data from current holdings table
from datetime import datetime

from pyxirr import xirr


@app.get("/all/holdings_data")
async def holdings_data():
    client = get_db_client()
    try:
        t_res = await client.execute("""
            SELECT h.*, c.comments, a.announcements, cat.category, cat.y_symbol
            FROM current_holdings as h
            LEFT JOIN stock_comments as c ON h.ticker = c.ticker
            LEFT JOIN stock_announcements as a ON h.ticker = a.ticker
            LEFT JOIN stock_cat as cat ON h.ticker = cat.ticker
            ORDER BY h.ticker""")
        #For calculating xirr
        raw_res = await client.execute("SELECT trade_date, quantity, price, action FROM raw_trades")
        raw_data = [list(row) for row in raw_res.rows] if raw_res.rows else []
        mkt_res = await client.execute("SELECT value FROM app_metadata WHERE key = 'last_refresh_date'")
        ff_res = await client.execute("SELECT value FROM app_metadata WHERE key = 'last_ff_refresh_date'")
        ff_refresh_date = ff_res[0][0] if ff_res.rows else ""
        hold = [list(row) for row in t_res.rows] if t_res.rows else []
        refresh_date = mkt_res[0][0] if mkt_res.rows else ""
        invested = 0
        currentVal = 0
        ltp_miss = []
        for row in hold:
            qty = row[1] or 0
            b_price = row[2] or 0
            ltp = row[3] or 0
            if ltp == 0:
                ltp_miss.append(row[0])
            invested += qty * b_price
            currentVal += qty * ltp
        xirr_val = calculate_xirr(raw_data,currentVal)
        return {"hold":hold, "top_metrics" : [invested,currentVal,xirr_val],"refreshed":refresh_date, "ltp_missing": ltp_miss, "ff_refreshed": ff_refresh_date }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


    finally:
        await client.close()

def calculate_xirr(raw_data,currentVal):
    try:
        cash_flows = []
        for row in raw_data:
            trade_date, quantity, price, action = row
            if action == 'BUY':
                cash_flows.append((trade_date, -quantity * price))
            elif action == 'SELL':
                cash_flows.append((trade_date, quantity * price))

        cash_flows.append((datetime.now().date(), currentVal))
        xirr_val = f"{xirr(cash_flows)*100:.1f}%"
        return xirr_val

    except Exception:
        return "-?"
