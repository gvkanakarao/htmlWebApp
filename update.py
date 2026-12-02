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
    df = df.replace(r"^\s*$", pd.NA, regex=True).dropna(how="all")
    id_cols = [col for col in df.columns if "_id" in col]
    if id_cols:
        df = df.drop(columns=id_cols, errors="ignore")
    date_cols = [col for col in df.columns if "_date" in col]
    
    for col in date_cols:
        parsed = pd.to_datetime(
        df["trade_date"],
        format="mixed",
        dayfirst=True,
        errors="coerce",)
        df[col] = parsed.dt.strftime("%Y-%m-%d").where(parsed.notna(), None)
        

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
