"""Single-process web/API service. Run with uvicorn server:app."""

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from service import BinanceHistory, MAX_DAYS, MIN_DATE, SimulationError, TZ, simulate


class SimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    symbol: str = Field(pattern=r"^[A-Z0-9]{1,30}USDT$", min_length=5, max_length=34)
    direction: Literal["short", "long"] = "short"
    input_mode: Literal["amount", "quantity"] = "amount"
    capital: float = Field(gt=0, le=1_000_000_000)
    entry_price: float | None = Field(default=None, ge=0.00000001, le=1_000_000_000)
    start: date
    end: date

    @field_validator("symbol", mode="before")
    @classmethod
    def normalize_symbol(cls, value):
        if not isinstance(value, str):
            return value
        value = value.strip().upper()
        return value + "USDT" if value and not value.endswith("USDT") else value

    @model_validator(mode="after")
    def validate_dates(self):
        yesterday = datetime.now(TZ).date() - timedelta(days=1)
        if self.start < MIN_DATE or self.end > yesterday:
            raise ValueError(f"日期范围必须在 {MIN_DATE} 至 {yesterday} 之间。")
        if self.start > self.end:
            raise ValueError("开始日期不能晚于结束日期。")
        if (self.end - self.start).days + 1 > MAX_DAYS:
            raise ValueError(f"单次模拟区间不能超过 {MAX_DAYS} 天。")
        return self


app = FastAPI(title="Funding Lab", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
history = BinanceHistory()


@app.exception_handler(SimulationError)
async def simulation_error_handler(request: Request, exc: SimulationError):
    return JSONResponse(status_code=exc.status, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    message = "模拟参数无效，请检查交易对、日期、金额及开仓价。"
    for error in errors:
        if error["loc"] == ("body", "symbol"):
            message = "请输入有效的合约品种代码，例如 SOL。"
            break
        if error["type"] == "value_error":
            message = error["msg"].removeprefix("Value error, ")
            break
    return JSONResponse(status_code=422, content={"detail": message})


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/config")
def config():
    latest = datetime.now(TZ).date() - timedelta(days=1)
    return {"minDate": MIN_DATE.isoformat(), "maxDate": latest.isoformat(), "maxDays": MAX_DAYS, "timezone": "UTC+8"}


@app.post("/api/simulate")
def run_simulation(request: SimulationRequest):
    return simulate(request, history)


app.mount("/", StaticFiles(directory=Path(__file__).parent / "web", html=True), name="web")
