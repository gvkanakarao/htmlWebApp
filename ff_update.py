#this function is used in market_data.py file and subsequently used in hold.py
@app.post("/api/refresh-ff-data")
async def api_refresh_ff_data():
    client = None
    try:
        client = get_db_client()
        result = await update_ff_data(client)
        return {"status": "ok", **(result or {})}
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
        # raise HTTPException(status_code=500, detail=f"ff refresh failed: {exc}")
    finally:
        if client is not None:
            await client.close()

async def update_ff_data(client):
    try:
        res = await client.execute("""SELECT c.ticker FROM current_holdings AS c
         LEFT JOIN  stock_cat AS s ON c.ticker = s.ticker
         WHERE s.category = 'EQ_FF' """)
        
        ticks = [row[0] for row in res.rows] if res.rows else []
        # print(ticks)
        for tick in ticks:
            ff_string = get_ff_string(tick)
            # print(f"{tick} ff: {ff_string}")
            await client.execute(
                "UPDATE current_holdings SET ff_string = ? WHERE ticker = ?",
                [ff_string, tick]
            )
        refresh_comment = "FF @ " + pd.Timestamp.now(tz="Asia/Kolkata").strftime("%d-%m-%Y %H:%M")
        await client.execute(
                """
                INSERT INTO app_metadata (key, value) VALUES ('last_ff_refresh_date', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                [refresh_comment],
            )

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return 

#-------------------------Function to get total data from FF valuaiton sheet------------
DEFAULT_FF_COOKIE = (
    "_ga=GA1.1.651989394.1750081975; "
    "EXP_76e307c794_identity=JTIyJTdCJTVDJTIyd2ViX2V4cF9pZF92MiU1QyUyMiUzQSU1QyUyMmRmZTMzZDkwLWY2NzYtNGEyOC05NjM0LWFiZjZmZDk2YmMyZSU1QyUyMiUyQyU1QyUyMmZpcnN0X3NlZW4lNUMlMjIlM0ElNUMlMjIxNzUwNTg5NjU4Ljg1NSU1QyUyMiU3RCUyMg==; "
    "AMP_MKTG_76e307c794=JTdCJTdE; "
    "ff_session=eyJhbGciOiJIUzI1NiJ9.eyJpZCI6IjQzMTMxMjgiLCJlbWFpbCI6Imd2a2FuYWthcmFvQGdtYWlsLmNvbSIsImZ1bGxOYW1lIjoia2FuYWthIHJhbyIsIm1mVXNlcklkIjo5NjAsImZmVXNlcklkIjo0MzEzMTI4LCJpYXQiOjE3OTc2OTgyMTAsImV4cCI6MTc5Nzc0MTQxMH0.o5OzOk2FxuCzya9JrZ34PK401A1g67Qhy2SgsX3Fc4M; "
    "AMP_76e307c794=JTdCJTIyZGV2aWNlSWQlMjIlM0ElMjIyNjdhYzdkMS1jNzI4LTRiOGMtODFhOC04NzQwZjNjZGQxMjIlMjIlMkMlMjJzZXNzaW9uSWQlMjIlM0ExNzk3NzAzMzY3NzY2JTJDJTIyb3B0T3V0JTIyJTNBZmFsc2UlMkMlMjJsYXN0RXZlbnRUaW1lJTIyOjE3OTc3MDMzODA4OTElMkMlMjJsYXN0RXZlbnRJZCUyMiUzQTcyMjYlMkMlMjJwYWdlQ291bnRlciUyMiUzQTIlMkMlMjJjb29raWVEb21haW4lMjIlM0ElMjIuZmluYW5jaWFsbHlmcmVlLmluJTIyJTdE; "
    "_ga_2HN43JZXB8=GS2.1.s1797701812$o511$g1$t1797703381$j45$l0$h0; "
    "_ga_6LE20DFWFG=GS2.1.s1797701812$o511$g1$t1797703381$j45$l0$h0; "
    "_ga_WY1K6YXMCL=GS2.1.s1797701812$o511$g1$t1797703381$j45$l0$h0"
)

def get_raw_ff_data(tick):
  url = "https://mastertracker.financiallyfree.in/api/valuation/"+tick
  data = None
  headers = {
        "accept": "*/*",
        "accept-language": "en-GB,en;q=0.9,en-US;q=0.8,en-IN;q=0.7",
        "content-type": "application/json",
        "referer": f"https://mastertracker.financiallyfree.in/val/{tick}",
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0"
        ),
        "cookie": os.getenv("FF_COOKIE", DEFAULT_FF_COOKIE),
    }

  response = requests.get(url, headers=headers)
  if response.status_code == 200:
    data = response.json()
    return data
  else:
    print(f"Error {response.status_code}: {response.text}")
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
