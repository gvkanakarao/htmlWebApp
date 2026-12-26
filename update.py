@app.post("/upload-table")
async def upload_table(
    table_name: str = Form(...),
    file: UploadFile = File(...),
):
    # Read uploaded file bytes into memory
    contents = await file.read()

    # Convert CSV bytes into a pandas DataFrame
    df = pd.read_csv(io.BytesIO(contents))

    df_cols = df.columns.tolist()
    for col in df_cols:
        if "id" in col:
            df = df.drop(columns=[col], errors="ignore")
        if "_date" in col:
            d1 = pd.to_datetime(df[col],format = '%Y-%m-%d', errors='coerce')
            d2 = pd.to_datetime(df[col],format = '%d-%m-%Y', errors='coerce')
            df[col] = d1.fillna(d2).dt.date
    df = df.dropna().reset_index(drop=True)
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

    res = await client.execute(f"SELECT * FROM {fname}")
    df = pd.DataFrame(res.rows, columns=res.columns)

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

#Function to settle trades in raw_df, no database access here.
def sync_data(raw_df):
    if raw_df.empty:
        empty_settle = pd.DataFrame(
            columns=["ticker", "buy_date", "sell_date", "buy_price", "sell_price", "quantity"]
        )
        return [], {}, empty_settle, []
    
    #format the dates
    d1 = pd.to_datetime(raw_df['trade_date'],format = '%Y-%m-%d', errors='coerce')
    d2 = pd.to_datetime(raw_df['trade_date'],format = '%d-%m-%Y', errors='coerce')
    raw_df['trade_date'] = d1.fillna(d2).dt.date

    #clean df such that sort on ticker then on dates(oldest first) then on action (Buy first)
    raw_df = raw_df.sort_values(by=['ticker', 'trade_date', 'action']).reset_index(drop=True)

    buy_update = {} # Dictionary to store remaining quantity of partially-filled BUY trades
    sell_delete,buy_delete,errors,settled = [],[],[],[]
    epsilon = 1e-4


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
    # tr_id_del = raw_df.loc[sell_delete + buy_delete, 'trade_id'].tolist()
    tr_id_del = set(sell_delete + buy_delete)
    print(f'trade_id:{buy_update.keys()}, qty:{buy_update_values()}')
    # raw_df['qty'] = raw_df['trade_id'].map(buy_update).fillna(raw_df['qty'])
#     tr_id_upd = {
#     raw_df.at[idx, 'trade_id']: qty 
#     for idx, qty in buy_update.items()
# }
    return tr_id_del, buy_update, settle_df, errors

#This will be called when pressed sync button
@app.post("/sync-raw-table")
async def sync_raw_table():
    client = get_db_client()
    try:
        res = await client.execute(f"SELECT * FROM raw_trades")

        raw_df = pd.DataFrame(res.rows,columns = res.columns)
        #raw_df = pd.DataFrame([list(r) for r in res.rows], columns=list(res.columns))
        kk_log = f"Fetched {len(raw_df)} records from raw_trades table.<br>"
        tr_id_del, tr_id_upd, settle_df, errors = sync_data(raw_df)

        sold_ticks = ', '.join(set(settle_df['ticker']))
        sold_ticks = sold_ticks or "Nil"
        errors = errors or "Nil"
        kk_log += f"Errors in settling:{errors} <br>Sold tickers: {sold_ticks}<br>"
     
        # Update the raw_trades table with the modified DataFrame
        for trade_id in tr_id_del:
            await client.execute(
                "DELETE FROM raw_trades WHERE trade_id = ?",
                [trade_id]
            )
            raw_df = raw_df[raw_df['trade_id'] != trade_id]
        for trade_id, quantity in tr_id_upd.items():
            await client.execute(
                "UPDATE raw_trades SET quantity = ? WHERE trade_id = ?",
                [quantity, trade_id]
            )
            raw_df.loc[raw_df['trade_id'] == trade_id, 'quantity'] = quantity

        # Update the settled_trades table with the new settled trades
        for _, row in settle_df.iterrows():
            pnl = (row['sell_price'] - row['buy_price']) * row['quantity']
            await client.execute(
                "INSERT INTO settled_trades (ticker, buy_date, sell_date, buy_price, sell_price, quantity,realized_pnl) VALUES (?, ?, ?, ?, ?, ?,?)",
                [row['ticker'], str(row['buy_date']), str(row['sell_date']), row['buy_price'], row['sell_price'], row['quantity'], pnl]
            )

        # Update the current_holdings table based on the new raw_trades data
        kk_log += await clear_update_hold_table(client,raw_df)
        return   {"status": "success", "message": kk_log}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)+" while syncing data from raw_trades to settled_trades")
    finally:
        await client.close()


async def clear_update_hold_table(client, raw_df):
    
    #Get current holdings data
    hold_res = await client.execute("SELECT ticker,quantity,average_price FROM current_holdings")

    # print(type(hold_res))          # Exact class and module path
    # print(dir(hold_res))           # All attributes and methods on the instance


    old_hold_df = pd.DataFrame(hold_res.rows, columns = hold_res.columns)
    #old_hold_df = pd.DataFrame([list(r) for r in hold_res.rows], columns=list(hold_res.columns))
    
    old_hold_df = old_hold_df.dropna()
    old_hold_dict = old_hold_df.set_index('ticker').to_dict(orient = 'index')
    raw_df = raw_df.dropna()

    # new_hold_df = raw_df.groupby('ticker').agg(
    #     quantity=('quantity', 'sum'),
    #     average_price=('price', 'mean')
    # ).reset_index()
    #Just modification to above commented code
    if raw_df.empty:
        new_hold_df = pd.DataFrame(columns=['ticker', 'quantity', 'average_price'])
    else:
        raw_df = raw_df.copy()
        raw_df['_weighted_cost'] = raw_df['price'] * raw_df['quantity']

        grouped = raw_df.groupby('ticker', as_index=False).agg(
            quantity=('quantity', 'sum'),
            weighted_cost=('_weighted_cost', 'sum'),
        )

        grouped['average_price'] = grouped.apply(
            lambda r: (r['weighted_cost'] / r['quantity']) if r['quantity'] != 0 else 0.0,
            axis=1,
        )

        new_hold_df = pd.DataFrame({
            'ticker': grouped['ticker'],
            'quantity': grouped['quantity'].astype(float),
            'average_price': grouped['average_price'].astype(float),
        })

    #Update holdings data with new_hold_df.
    dels,ins,ups = [], [],[]
    epsilon  = 0.001
    for old_tick in old_hold_dict:
        if old_tick not in new_hold_df['ticker'].values:
            dels.append(old_tick)
            await client.execute(
                "DELETE FROM current_holdings WHERE ticker = ?",
                [old_tick]
            )
    
    for _, row in new_hold_df.iterrows():
        if row['ticker'] not in  old_hold_dict:
            ins.append(row['ticker'])
            await client.execute(
                "INSERT INTO current_holdings (ticker, quantity, average_price) VALUES (?, ?, ?)",
                [row['ticker'], row['quantity'], row['average_price']]
            )
        else:
            qty = abs(row['quantity']-old_hold_dict[row['ticker']]['quantity'])
            avg_price = abs(row['average_price']-old_hold_dict[row['ticker']]['average_price'])
            # print(f'for {row['ticker']}, qty+avg_price is {qty+avg_price}')
            if (qty+avg_price) > epsilon:
                ups.append(row['ticker'])
            
                await client.execute(
                    "UPDATE current_holdings SET quantity = ?, average_price = ? WHERE ticker = ?",
                    [row['quantity'], row['average_price'], row['ticker']]
                )
    #Update stock_cat table for new ticks.
    print(ins)
    for tick in ins:
        ti = str(tick).upper()
        await client.execute("INSERT OR REPLACE INTO stock_cat (ticker,category, y_symbol) VALUES (?, ?,?)", [ti, 'EQ_NOT_FF',f'{ti}.NS'])

    kk_log = f"Updated current_holdings table with {len(ins+dels+ups)} records.<br>"
    in_tiks = ', '.join(ins) or "Nil"
    del_tiks = ', '.join(dels) or "Nil"
    ups_tiks = ', '.join(ups) or "Nil"
    x = ("Check STOCK_CAT table for inserted ticks "+in_tiks+"<br>") if ins else ""
    return kk_log+f"no.of inserted ticks: {len(ins)}, deleted ticks: {del_tiks}, updated ticks: {ups_tiks}<br>{x}"


#Function to show category data
@app.get("/get-cat-table")
async def show_category_data():
    client = get_db_client()
    query = f"SELECT * FROM stock_cat ORDER BY category, ticker"

    try:
        res = await client.execute(query)
        cat_df = pd.DataFrame([list(r) for r in res.rows], columns=list(res.columns))
        return cat_df.to_dict(orient='records')

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        await client.close()

# to update category table
class CategoryUpdate(BaseModel):
    ticker: str
    category: str
    y_symbol: str

@app.post("/update-category")
async def update_category(data: CategoryUpdate):
    client = get_db_client()
    try:
        # Parameterized query prevents SQL injection
        res = await client.execute(
            """
            UPDATE stock_cat
            SET category = ?, y_symbol = ?
            WHERE ticker = ?
            """,
            [data.category, data.y_symbol, data.ticker]
        )

        # Optional: check if the ticker actually existed in the table
        if res.rows_affected == 0:
            raise HTTPException(status_code=404, detail=f"Ticker '{data.ticker}' not found")

        return {"status": "success", "ticker": data.ticker}

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        await client.close()

@app.get("/get-etf-table")
async def get_etf_table():
    client = get_db_client()
    query = f"SELECT * FROM Foreign_ETFs"

    try:
        res = await client.execute(query)
        etf_df = pd.DataFrame(res.rows,columns = res.columns).drop(columns=["one_y_data"], errors="ignore")
        return etf_df.to_dict(orient='records')

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        await client.close()
