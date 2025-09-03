from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import List
from Screener.ScreenerUtility import fetch_batch_data

app = FastAPI(title="Screener Service", version="2.0")

class ScreenerBatchRequest(BaseModel):
    symbols: List[str]

@app.get("/health")
async def health():
    return {"status": "ok"}

@app.post("/screener/batch")
async def screener_batch(req: ScreenerBatchRequest):
    if not req.symbols:
        return JSONResponse(
            status_code=400,
            content={"status": "error", "message": "symbols must be a non-empty list"}
        )
    try:
        results = await fetch_batch_data(req.symbols)
        return {"status": "ok", "data": results}
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": str(e)}
        )
