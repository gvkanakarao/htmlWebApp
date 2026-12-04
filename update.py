from http.client import HTTPException


@app.post("/upload-table")
async def upload_table(
    table_name: str = Form(...),
    file: UploadFile = File(...),
):
    # Read uploaded file bytes into memory
    contents = await file.read()

    # Convert CSV bytes into a pandas DataFrame
    df = pd.read_csv(io.BytesIO(contents))
    #For uploading NA values not allowed, each cell should be a string.
    #Write a code to delete col_names with id in it, as they are auto generate..
    #no_na = df.isna.sum().sum()
    # if no_na > 0:
    #     return f"NAs present are {no_na}"
    id_cols = [col for col in df.columns if "_id" in col]
    if id_cols:
        df = df.drop(columns=id_cols, errors="ignore")

    df = df.map(lambda x: str(x).strip().upper())
    
    cols = "(" + " ,".join(str(st) for st in df.columns) + ")"
    val_st = "(" + ",".join("?" for st in df.columns) + ")"
    
    client = get_db_client()

    if (table_name != "raw_trades"):
        await client.execute(f"DELETE FROM {table_name}")

    query = f"INSERT OR REPLACE INTO {table_name} {cols} VALUES {val_st}"
    
    for _,row in df.iterrows():
        await client.execute(query,list(row))
    await client.close()
    return f"{table_name} is updated with {len(df)} records"

@app.get("/download-table")
async def download_table(fname: str):
    # 1. Run your SQL query directly into a DataFrame
    client = get_db_client()
    query = f"SELECT * FROM {fname}"
    col_query = f"PRAGMA table_info({fname});"

    res = await client.execute(query)
    res_col = await client.execute(col_query)

    hold = [list(row) for row in res.rows] if res.rows else []
    columns = [row[1] for row in res_col.rows] if res.rows else []

    df = pd.DataFrame(hold, columns=columns)
    
    # Convert DataFrame to CSV in memory
    stream = io.StringIO()
    df.to_csv(stream, index=False)

    response = StreamingResponse(
        iter([stream.getvalue()]),
        media_type="text/csv"
    )
    response.headers["Content-Disposition"] = f"attachment; filename={fname}.csv"
    await client.close()
    return response
#Function to parse date values from various formats into a standard yyyy-mm-dd format.    
def parse_date_val(val):
    if pd.isna(val):
        return pd.NaT
    s = str(val).strip()
    if not s or s.lower() in {"nan", "nat", "none"}:
        return pd.NaT

    parts = re.split(r"[-/]", s)
    if len(parts) != 3:
      return pd.NaT
    return pd.to_datetime(s, format="mixed", dayfirst=(len(parts[0]) < 3), errors="coerce")

def sync_data(raw_df):
    if raw_df.empty:
        empty_settle = pd.DataFrame(
            columns=["ticker", "buy_date", "sell_date", "buy_price", "sell_price", "quantity"]
        )
        return [], {}, empty_settle, []
    
    #convert dates strings to date type
    #print("columns of raw_df are ",raw_df.columns)
    parsed = raw_df['trade_date'].apply(parse_date_val)
    raw_df['trade_date'] = parsed.dt.strftime("%Y-%m-%d").where(parsed.notna(), None)

    #clean df such that sort on ticker then on dates(oldest first) then on action (Buy first)
    raw_df = raw_df.sort_values(by=['ticker', 'trade_date', 'action']).reset_index(drop=True)

    buy_update = {} # Dictionary to store remaining quantity of partially-filled BUY trades
    sell_delete = []
    buy_delete = []
    errors = []
    #settle_df = pd.DataFrame(columns = ["ticker","buy_date","sell_date","buy_price","sell_price","quantity"])
    epsilon = 1e-4
    settled = []

    for idx, row in raw_df.iterrows():
        if row['action'] == 'SELL':
            sell_delete.append(idx)
            s_qty = row['quantity']
        else:
            continue
        for tr_id in range(idx):
            b_row = raw_df.iloc[tr_id]
            if (b_row['ticker'] != row['ticker'] or tr_id in buy_delete or b_row['action'] == 'SELL'):
                continue
            b_qty = b_row['quantity'] if tr_id not in buy_update else buy_update[tr_id]

            qty = min(s_qty, b_qty)
            settled.append([row["ticker"],b_row["trade_date"],row["trade_date"],b_row["price"],row["price"],qty])
            b_qty -= qty
            s_qty -= qty
            if s_qty < epsilon:
                if b_qty > epsilon:
                    buy_update[tr_id] = b_qty
                else:
                    buy_delete.append(tr_id)
                    buy_update.pop(tr_id, None)
                break
            else:
                buy_delete.append(tr_id)
                buy_update.pop(tr_id, None)

        if s_qty > epsilon:
            errors.append(f"{s_qty}sales are more for {row['ticker']}")

    settle_df = pd.DataFrame(settled, columns = ["ticker","buy_date","sell_date","buy_price","sell_price","quantity"])   
    tr_id_del = raw_df.loc[sell_delete + buy_delete, 'trade_id'].tolist()
    tr_id_upd = {
    raw_df.at[idx, 'trade_id']: qty 
    for idx, qty in buy_update.items()
}
    return tr_id_del, tr_id_upd, settle_df, errors

@app.post("/sync-raw-table")
async def sync_raw_table():
    client = get_db_client()
    query = f"SELECT * FROM raw_trades"
    try:
        res = await client.execute(query)
        raw_df = pd.DataFrame([list(r) for r in res.rows], columns=list(res.columns))
        #raw_df = pd.DataFrame(res.rows, columns=[col[0] for col in res.columns])
        tr_id_del, tr_id_upd, settle_df, errors = sync_data(raw_df)

        # Update the raw_trades table with the modified DataFrame
        # Delete the rows with trade_ids in tr_id_del
        #raw_df = raw_df[~raw_df['trade_id'].isin(tr_id_del)]
        for trade_id in tr_id_del:
            await client.execute(
                "DELETE FROM raw_trades WHERE trade_id = ?",
                [trade_id]
            )
        #Update the rows with trade_ids in tr_id_upd
        #raw_df.loc[raw_df['trade_id'].isin(tr_id_upd.keys()), 'quantity'] = raw_df.loc[raw_df['trade_id'].isin(tr_id_upd.keys()), 'trade_id'].map(tr_id_upd)
        for trade_id, quantity in tr_id_upd.items():
            await client.execute(
                "UPDATE raw_trades SET quantity = ? WHERE trade_id = ?",
                [quantity, trade_id]
            )

        # Update the settled_trades table with the new settled trades
        for _, row in settle_df.iterrows():
            pnl = (row['sell_price'] - row['buy_price']) * row['quantity']
            await client.execute(
                "INSERT INTO settled_trades (ticker, buy_date, sell_date, buy_price, sell_price, quantity,realized_pnl) VALUES (?, ?, ?, ?, ?, ?,?)",
                [row['ticker'], row['buy_date'], row['sell_date'], row['buy_price'], row['sell_price'], row['quantity'], pnl]
            )
        #Need to update Holdings table with ticker, quantity, average_price
        # Delete current_holdings table and insert new values based on raw_trades table
        await client.execute("DELETE FROM current_holdings")
        res = await client.execute("SELECT * FROM raw_trades")
        raw_df = pd.DataFrame([list(r) for r in res.rows], columns=list(res.columns))
        holdings_df = raw_df.groupby('ticker').agg(
            quantity=('quantity', 'sum'),
            average_price=('price', 'mean')
        ).reset_index()
        for _, row in holdings_df.iterrows():
            await client.execute(
                "INSERT INTO current_holdings (ticker, quantity, average_price) VALUES (?, ?, ?)",
                [row['ticker'], row['quantity'], row['average_price']]
            )
        await update_ff_data(client)
        return {"message": "Data Sync completed ", "errors": errors}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)+" while syncing data from raw_trades to settled_trades")
    finally:
        await client.close()

async def update_ff_data(client):
    try:
        res = await client.execute("""SELECT c.ticker FROM current_holdings AS c
         LEFT JOIN  stock_cat AS s ON c.ticker = s.ticker
         WHERE s.category = 'EQ_FF' """)
        ticks = [row[0] for row in res.rows] if res.rows else []
        for tick in ticks:
            ff_string = get_ff_string(tick)
            #print(f" {tick} --> {ff_string}")
            await client.execute(
                "UPDATE current_holdings SET ff_string = ? WHERE ticker = ?",
                [ff_string, tick]
            )

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return 

#-------------------------Function to get total data from FF valuaiton sheet------------
def get_raw_ff_data(tick):
  url = "https://mastertracker.financiallyfree.in/api/valuation/"+tick
  data = None

  headers = {
      "accept": "*/*",
      "accept-language": "en-GB,en;q=0.9,en-US;q=0.8,en-IN;q=0.7",
      "content-type": "application/json",
      "referer": "https://mastertracker.financiallyfree.in/val/ADVAIT",
      "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36 Edg/156.0.0.0",
      "cookie": (
          "_ga=GA1.1.651989394.1750081975; "
          "EXP_76e307c794_identity=JTIyJTdCJTVDJTIyd2ViX2V4cF9pZF92MiU1QyUyMiUzQSU1QyUyMmRmZTMzZDkwLWY2NzYtNGEyOC05NjM0LWFiZjZmZDk2YmMyZSU1QyUyMiUyQyU1QyUyMmZpcnN0X3NlZW4lNUMlMjIlM0ElNUMlMjIxNzUwNTg5NjU4Ljg1NSU1QyUyMiU3RCUyMg==; "
          "AMP_MKTG_76e307c794=JTdCJTdE; "
          "ff_session=eyJhbGciOiJIUzI1NiJ9.eyJpZCI6IjQzMTMxMjgiLCJlbWFpbCI6Imd2a2FuYWthcmFvQGdtYWlsLmNvbSIsImZ1bGxOYW1lIjoia2FuYWthIHJhbyIsIm1mVXNlcklkIjo5NjAsImZmVXNlcklkIjo0MzEzMTI4LCJpYXQiOjE3OTMyNDkyMDEsImV4cCI6MTc5MzI5MjQwMX0.Gw_XCfTBV3ygowknxbY4mSMxwVWWsC3bud_ovoPDl_s; "
          "AMP_76e307c794=JTdCJTIyZGV2aWNlSWQlMjIlM0ElMjIyNjdhYzdkMS1jNzI4LTRiOGMtODFhOC04NzQwZjNjZGQxMjIlMjIlMkMlMjJzZXNzaW9uSWQlMjJsYXN0RXZlbnRUaW1lJTIycyUzQTE3OTMyNDkxOTk2Ax...; "
          "_ga_2HN43JZXB8=GS2.1.s1793254020; "
          "_ga_6LE20DFWFG=GS2.1.s1793254020; "
          "_ga_WY1K6YXMCL=GS2.1.s1793254020"
      )
  }

  response = requests.get(url, headers=headers)
  if response.status_code == 200:
    data = response.json()
    return data
  else:
    #print(f"Error {response.status_code}: {response.text}")
    return None

#------------------------Synthesise FF val data to get xirr,updation date,valuation method
def get_ff_string(tick):
  data = get_raw_ff_data(tick)
  if not data:
    return 'No FF data'

  current_price = data['currentPrice']
  updated_at = pd.to_datetime(data.get("updatedAt")[:10]).date()
  #Present date in indian time
  today = (pd.Timestamp.now() + pd.Timedelta(hours=5.5)).date()
  date_diff = (today - updated_at).days

  target_price = None
  target_year = None
  base_cagr = None


  for case in data.get("cases", []):
      if case.get("key") == "base":
          target_price = case.get("targetPrice")
          target_year = case.get("targetYear")
          upside_pct = case.get("upsidePct")
          val_method = case.get("valuationMethod")
          break

  #print(f"Target Year: {target_year}")
  #print(f"Target Price: ‹{target_price}")
  #print(f"current_price: {current_price}")

  if current_price and target_price and target_year:
    # Extract the year integer (e.g., 'FY2028' -> 2028)
    year_num = int(target_year.replace("FY", ""))
    # Use datetime(year, month, day).date() since datetime class is imported
    target_date = datetime(year_num, 3, 31).date()
    #today = datetime.now().date()

    days_remaining = (target_date - today).days
    if days_remaining > 0:
        base_cagr = ((target_price / current_price) ** (365 / days_remaining) - 1) * 100
        #print(f"Calculated Base CAGR: {base_cagr:.2f}% (over {days_remaining} days)")
    else:
        print("Target date has already passed.")

    #return base_cagr, updated_at
    return f'{base_cagr:.1f}% | {date_diff} days ago | {val_method.upper()}'
  else:
    #print('not entered loop')
    return None

#Function to show category data
@app.get("/get-cat-table")
async def show_category_data():
    client = get_db_client()
    query = f"SELECT * FROM stock_cat ORDER BY category, ticker"
    print(f"Executing query: {query}")
    try:
        res = await client.execute(query)
        cat_df = pd.DataFrame([list(r) for r in res.rows], columns=list(res.columns))
        return cat_df.to_dict(orient='records')

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        await client.close()