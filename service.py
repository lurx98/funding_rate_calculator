"""History retrieval and fixed-position funding simulation."""

from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import math
import os
from threading import Lock
from time import monotonic

import requests

from funding_rate_calculator import FundingRateCalculator


TZ = timezone(timedelta(hours=8))
PAGE_SIZE = 1000
MAX_PAGES = 16
CACHE_SECONDS = 300
MIN_DATE = date(2019, 9, 1)
MAX_DAYS = 366


class SimulationError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Settlement:
    time: int
    price: float
    rate: float


def date_bounds(start, end):
    return (
        int(datetime.combine(start, time.min, TZ).timestamp() * 1000),
        int(datetime.combine(end + timedelta(days=1), time.min, TZ).timestamp() * 1000) - 1,
    )


class BinanceHistory:
    def __init__(self):
        self.base_url = os.getenv("BINANCE_BASE_URL", "https://fapi.binance.com").rstrip("/")
        self.cache = OrderedDict()
        self.lock = Lock()

    def fetch(self, symbol, start_ms, end_ms):
        key = (symbol, start_ms, end_ms)
        with self.lock:
            entry = self.cache.get(key)
            if entry and monotonic() - entry[0] < CACHE_SECONDS:
                self.cache.move_to_end(key)
                return entry[1]
        rows = self._fetch_all(symbol, start_ms, end_ms)
        # Cache only a successfully exhausted query, never a partial page sequence.
        with self.lock:
            self.cache[key] = (monotonic(), rows)
            self.cache.move_to_end(key)
            while len(self.cache) > 64:
                self.cache.popitem(last=False)
        return rows

    def _fetch_all(self, symbol, start_ms, end_ms):
        cursor = start_ms
        records = {}
        deadline = monotonic() + 90
        with requests.Session() as session:
            for _ in range(MAX_PAGES):
                if monotonic() >= deadline:
                    raise SimulationError("历史数据获取超时，请缩短模拟区间后重试。", 504)
                try:
                    response = session.get(
                        f"{self.base_url}/fapi/v1/fundingRate",
                        params={"symbol": symbol, "startTime": cursor, "endTime": end_ms, "limit": PAGE_SIZE},
                        timeout=(5, 15),
                    )
                    if response.status_code in (418, 429):
                        raise SimulationError("币安接口请求受限，请稍后重试。", 503)
                    if response.status_code in (403, 451):
                        raise SimulationError("币安拒绝了服务器的访问，请检查部署地区与网络连通性。", 502)
                    response.raise_for_status()
                    payload = response.json()
                except requests.Timeout as exc:
                    raise SimulationError("连接币安超时，请检查服务器网络后重试。", 504) from exc
                except (requests.RequestException, ValueError) as exc:
                    raise SimulationError("无法获取币安资金费历史，请稍后重试。") from exc
                if not isinstance(payload, list):
                    raise SimulationError("币安返回了非预期的数据格式。")
                if not payload:
                    return tuple(records[key] for key in sorted(records))
                parsed = []
                try:
                    for item in payload:
                        if item["symbol"] != symbol:
                            raise ValueError("Unexpected symbol")
                        timestamp = int(item["fundingTime"])
                        price = float(item["markPrice"])
                        rate = float(item["fundingRate"])
                        if not math.isfinite(price) or price <= 0 or not math.isfinite(rate):
                            raise ValueError("Invalid numeric value")
                        if timestamp < cursor or timestamp > end_ms:
                            raise ValueError("Unexpected settlement time")
                        parsed.append(Settlement(timestamp, price, rate))
                except (KeyError, TypeError, ValueError, OverflowError) as exc:
                    raise SimulationError("历史记录的标记价、费率或时间无效，本次计算已停止。") from exc
                for row in parsed:
                    if row.time in records and records[row.time] != row:
                        raise SimulationError("币安返回了冲突的重复结算记录。")
                    records[row.time] = row
                cursor = max(row.time for row in parsed) + 1
                if cursor > end_ms or len(payload) < PAGE_SIZE:
                    return tuple(records[key] for key in sorted(records))
        raise SimulationError("历史数据超过单次查询限制，请缩短模拟区间。", 422)


def simulate(request, history):
    start_ms, end_ms = date_bounds(request.start, request.end)
    settlements = history.fetch(request.symbol, start_ms, end_ms)
    if not settlements:
        raise SimulationError("所选交易对在该区间没有资金费结算记录。", 404)
    opening = request.entry_price if request.entry_price is not None else settlements[0].price
    quantity = request.capital / opening if request.input_mode == "amount" else request.capital
    notional = quantity * opening
    total = 0.0
    rows = []
    calculator = FundingRateCalculator(request.symbol)
    for row in settlements:
        fee = calculator.calculate_funding_fee(quantity, row.rate, row.price, request.direction == "short")
        total += fee
        price_pnl = quantity * (row.price - opening) * (-1 if request.direction == "short" else 1)
        combined_pnl = price_pnl + total
        if not all(math.isfinite(value) for value in (fee, total, price_pnl, combined_pnl)):
            raise SimulationError("计算结果超出数值范围，请调整模拟仓位。", 422)
        rows.append({
            "time": row.time, "price": row.price, "rate": row.rate, "fee": fee,
            "cumulative": total, "pricePnl": price_pnl, "combinedPnl": combined_pnl,
        })
    if not all(math.isfinite(value) for value in (opening, quantity, notional)) or notional <= 0:
        raise SimulationError("计算结果超出数值范围，请调整模拟仓位。", 422)
    first_date = datetime.fromtimestamp(rows[0]["time"] / 1000, TZ).date()
    last_date = datetime.fromtimestamp(rows[-1]["time"] / 1000, TZ).date()
    days = (last_date - first_date).days + 1
    warnings = []
    if first_date != request.start or last_date != request.end:
        warnings.append("实际结算记录未覆盖所选区间的全部日期；日均收入按实际首末记录之间的自然日计算。")
    return {
        "rows": rows, "quantity": quantity, "price": opening, "notional": notional,
        "total": total, "symbol": request.symbol, "direction": request.direction,
        "endPrice": rows[-1]["price"], "endPriceTime": rows[-1]["time"],
        "priceChange": rows[-1]["price"] - opening,
        "pricePnl": rows[-1]["pricePnl"], "combinedPnl": rows[-1]["combinedPnl"],
        "start": request.start.isoformat(), "end": request.end.isoformat(), "days": days,
        "source": "binance", "warnings": warnings,
        "coverage": {"start": first_date.isoformat(), "end": last_date.isoformat(), "queryComplete": True},
    }
