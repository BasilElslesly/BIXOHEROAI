import json
import sqlite3
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

app = FastAPI(title="BIXOHEROAI Trading")

app.mount("/static", StaticFiles(directory="static"), name="static")

templates = Jinja2Templates(directory="templates")


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):

    conn = sqlite3.connect("data/trading.db")
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS account_history(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            time TEXT,
            data TEXT
        )
    """)

    cur.execute("""
        SELECT time,data
        FROM account_history
        ORDER BY id DESC
        LIMIT 20
    """)

    rows = cur.fetchall()

    conn.close()

    history = []

    for t, d in rows:
        history.append({
            "time": t,
            "data": json.loads(d)
        })

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "history": history
        }
    )


@app.post("/account")
async def receive_account(request: Request):

    data = await request.json()

    conn = sqlite3.connect("data/trading.db")

    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS account_history(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            time TEXT,
            data TEXT
        )
    """)

    cur.execute(
        """
        INSERT INTO account_history(time,data)
        VALUES(?,?)
        """,
        (
            datetime.now().isoformat(),
            json.dumps(data)
        )
    )

    conn.commit()
    conn.close()

    return {"status": "saved"}
