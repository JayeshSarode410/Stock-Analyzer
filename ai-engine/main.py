"""Stock Analyzer - intelligence service (FastAPI).

Run:  uvicorn main:app --port 8000
"""
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="Stock Analyzer - Intelligence Service", version=settings.MODEL_VERSION,
              docs_url=None if settings.PRODUCTION else "/docs", redoc_url=None,
              openapi_url=None if settings.PRODUCTION else "/openapi.json")
app.include_router(router)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    logging.getLogger("api").exception("unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "internal error"})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=settings.PORT, reload=False)
