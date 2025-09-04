from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import List
import logging
import asyncio
from Screener.ScreenerUtility import fetch_batch_data

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Screener Service", 
    version="2.1",
    description="Conservative screener service with VPN support"
)

class ScreenerBatchRequest(BaseModel):
    symbols: List[str] = Field(..., min_items=1, max_items=50, description="List of stock symbols (max 50)")

@app.get("/health")
async def health():
    """Health check endpoint"""
    return {
        "status": "ok",
        "service": "screener",
        "version": "2.1"
    }

@app.get("/ip")
async def get_ip():
    """Get current external IP (for VPN verification)"""
    import aiohttp
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://ifconfig.me", timeout=10) as resp:
                ip = await resp.text()
                return {"ip": ip.strip()}
    except Exception as e:
        logger.error(f"Failed to get IP: {e}")
        return {"ip": "unknown", "error": str(e)}

@app.post("/screener/batch")
async def screener_batch(req: ScreenerBatchRequest):
    """
    Batch fetch EPS/TTM data for multiple symbols.
    Conservative implementation with rate limiting.
    """
    if not req.symbols:
        raise HTTPException(
            status_code=400,
            detail="symbols must be a non-empty list"
        )
    
    if len(req.symbols) > 50:
        raise HTTPException(
            status_code=400,
            detail="Maximum 50 symbols allowed per request"
        )
    
    # Log the request
    logger.info(f"Processing batch request for {len(req.symbols)} symbols")
    
    try:
        # Add timeout for the entire operation
        results = await asyncio.wait_for(
            fetch_batch_data(req.symbols),
            timeout=300  # 5 minutes max
        )
        
        # Count successful vs failed
        successful = sum(1 for v in results.values() if v is not None)
        failed = len(results) - successful
        
        logger.info(f"Batch completed: {successful} successful, {failed} failed")
        
        return {
            "status": "ok",
            "data": results,
            "stats": {
                "total": len(results),
                "successful": successful,
                "failed": failed
            }
        }
        
    except asyncio.TimeoutError:
        logger.error("Batch request timed out after 5 minutes")
        return JSONResponse(
            status_code=504,
            content={
                "status": "timeout",
                "message": "Request timed out after 5 minutes",
                "suggestion": "Try with fewer symbols or retry later"
            }
        )
    except Exception as e:
        logger.error(f"Batch request failed: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "message": str(e),
                "type": type(e).__name__
            }
        )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)