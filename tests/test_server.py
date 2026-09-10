from datetime import date, datetime, timedelta
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
import requests

from server import app
from service import BinanceHistory, Settlement, SimulationError, TZ, date_bounds


START, END = date_bounds(date(2025, 1, 1), date(2025, 1, 1))


def record(timestamp=START, price="100", rate="0.0001"):
    return {"symbol": "BTCUSDT", "fundingTime": timestamp, "markPrice": price, "fundingRate": rate}


def response(data, status=200):
    result = Mock(status_code=status)
    result.json.return_value = data
    if status >= 400:
        result.raise_for_status.side_effect = requests.HTTPError()
    return result


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.session_patch = patch("service.requests.Session")
        self.session = self.session_patch.start().return_value.__enter__.return_value
        self.addCleanup(self.session_patch.stop)
        self.history = BinanceHistory()

    def test_pagination_moves_cursor_and_caches_complete_result(self):
        first = [record(START + i) for i in range(1000)]
        self.session.get.side_effect = [response(first), response([record(START + 1000)])]
        result = self.history.fetch("BTCUSDT", START, END)
        self.assertEqual(len(result), 1001)
        self.assertEqual(self.session.get.call_args_list[1].kwargs["params"]["startTime"], START + 1000)
        self.assertEqual(self.history.fetch("BTCUSDT", START, END), result)
        self.assertEqual(self.session.get.call_count, 2)

    def test_second_page_failure_never_returns_or_caches_partial_report(self):
        self.session.get.side_effect = [response([record(START + i) for i in range(1000)]), requests.Timeout()]
        with self.assertRaises(SimulationError) as error:
            self.history.fetch("BTCUSDT", START, END)
        self.assertEqual(error.exception.status, 504)
        self.assertEqual(len(self.history.cache), 0)

    def test_exact_full_page_requires_empty_followup(self):
        self.session.get.side_effect = [response([record(START + i) for i in range(1000)]), response([])]
        self.assertEqual(len(self.history.fetch("BTCUSDT", START, END)), 1000)
        self.assertEqual(self.session.get.call_count, 2)

    def test_repeated_page_is_rejected(self):
        full = [record(START + i) for i in range(1000)]
        self.session.get.side_effect = [response(full), response(full)]
        with self.assertRaises(SimulationError):
            self.history.fetch("BTCUSDT", START, END)

    def test_rows_are_sorted_and_identical_duplicates_deduplicated(self):
        self.session.get.return_value = response([record(START + 5), record(), record()])
        self.assertEqual([row.time for row in self.history.fetch("BTCUSDT", START, END)], [START, START + 5])

    def test_bad_records_and_conflicting_duplicates_fail(self):
        for payload in [
            [record(price="")], [record(price="nan")], [record(price="0")],
            [record(rate="Infinity")], [record(END + 1)], [record(START - 1)],
            [record(), record(price="101")], [{**record(), "symbol": "ETHUSDT"}],
            {"code": -1000}, [None],
        ]:
            with self.subTest(payload=payload):
                self.session.get.return_value = response(payload)
                with self.assertRaises(SimulationError):
                    self.history.fetch("BTCUSDT", START, END)
                self.assertEqual(len(self.history.cache), 0)

    def test_rate_limit_and_region_restriction(self):
        for status in (418, 429, 403, 451):
            self.session.get.return_value = response({}, status)
            with self.subTest(status=status), self.assertRaises(SimulationError) as error:
                self.history.fetch("BTCUSDT", START, END)
            self.assertEqual(error.exception.status, 503 if status in (418, 429) else 502)

    def test_page_limit_is_an_error(self):
        self.session.get.return_value = response([record(START + i) for i in range(1000)])
        with patch("service.MAX_PAGES", 1), self.assertRaises(SimulationError):
            self.history.fetch("BTCUSDT", START, END)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.history_patch = patch("server.history")
        self.history = self.history_patch.start()
        self.addCleanup(self.history_patch.stop)
        self.history.fetch.return_value = (Settlement(START, 100, 0.0001), Settlement(START + 8 * 3600000, 110, -0.0002))
        self.payload = {"symbol": "BTCUSDT", "direction": "short", "input_mode": "amount", "capital": 10000, "start": "2025-01-01", "end": "2025-01-01"}

    def test_static_files_health_and_config(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/vendor/chart.umd.js").status_code, 200)
        self.assertEqual(self.client.get("/server.py").status_code, 404)
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok"})
        self.assertEqual(self.client.get("/api/config").json()["maxDate"], (datetime.now(TZ).date() - timedelta(days=1)).isoformat())

    def test_fixed_quantity_and_each_settlements_mark_price(self):
        result = self.client.post("/api/simulate", json=self.payload)
        self.assertEqual(result.status_code, 200)
        data = result.json()
        self.assertEqual(data["quantity"], 100)
        self.assertEqual(data["notional"], 10000)
        self.assertAlmostEqual(data["total"], -1.2)
        self.assertEqual(data["rows"][0]["fee"], 1)
        self.assertEqual(data["rows"][1]["fee"], -2.2)
        self.assertEqual(data["days"], 1)
        self.assertEqual(data["source"], "binance")
        self.history.fetch.assert_called_once_with("BTCUSDT", START, END)

    def test_long_reverses_fees(self):
        self.payload["direction"] = "long"
        data = self.client.post("/api/simulate", json=self.payload).json()
        self.assertAlmostEqual(data["total"], 1.2)

    def test_custom_symbols_are_normalized_and_passed_to_history(self):
        for entered, expected in [
            (" sol ", "SOLUSDT"), ("xag", "XAGUSDT"), ("1000pepe", "1000PEPEUSDT"),
            (" solusdt ", "SOLUSDT"), ("DOGEUSDT", "DOGEUSDT"), ("1000pepeusdt", "1000PEPEUSDT"),
        ]:
            with self.subTest(symbol=entered):
                result = self.client.post("/api/simulate", json={**self.payload, "symbol": entered})
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json()["symbol"], expected)
                self.history.fetch.assert_called_with(expected, START, END)

    def test_price_pnl_for_both_directions_and_price_movements(self):
        for end_price, short_pnl in [(110, -1000), (90, 1000), (100, 0)]:
            for direction in ("short", "long"):
                with self.subTest(end_price=end_price, direction=direction):
                    self.history.fetch.return_value = (Settlement(START, 100, 0.0001), Settlement(START + 8 * 3600000, end_price, -0.0002))
                    result = self.client.post("/api/simulate", json={**self.payload, "direction": direction}).json()
                    self.assertEqual(result["endPrice"], end_price)
                    self.assertEqual(result["endPriceTime"], START + 8 * 3600000)
                    self.assertEqual(result["priceChange"], end_price - 100)
                    self.assertEqual(result["pricePnl"], short_pnl if direction == "short" else -short_pnl)
                    self.assertAlmostEqual(result["combinedPnl"], result["pricePnl"] + result["total"])
                    self.assertEqual(result["rows"][-1]["pricePnl"], result["pricePnl"])
                    self.assertEqual(result["rows"][-1]["combinedPnl"], result["combinedPnl"])
                    self.assertEqual(result["rows"][0]["pricePnl"], 0)

    def test_price_pnl_uses_custom_opening_and_actual_position_quantity(self):
        for mode, capital, expected in [("amount", 10000, 4500), ("quantity", 100, 9000)]:
            with self.subTest(mode=mode):
                result = self.client.post("/api/simulate", json={**self.payload, "input_mode": mode, "capital": capital, "entry_price": 200}).json()
                self.assertEqual(result["pricePnl"], expected)
                self.assertEqual(result["priceChange"], -90)

    def test_price_loss_and_positive_combined_pnl_are_distinct(self):
        self.history.fetch.return_value = (Settlement(START, 100, 0.001), Settlement(START + 8 * 3600000, 100.01, 0))
        result = self.client.post("/api/simulate", json=self.payload).json()
        self.assertLess(result["pricePnl"], 0)
        self.assertGreater(result["combinedPnl"], 0)

    def test_custom_price_changes_quantity_only_in_amount_mode(self):
        self.payload["entry_price"] = 200
        data = self.client.post("/api/simulate", json=self.payload).json()
        self.assertEqual(data["quantity"], 50)
        self.assertAlmostEqual(data["total"], -0.6)
        self.payload.update(input_mode="quantity", capital=100)
        data = self.client.post("/api/simulate", json=self.payload).json()
        self.assertEqual(data["quantity"], 100)
        self.assertEqual(data["notional"], 20000)
        self.assertAlmostEqual(data["total"], -1.2)

    def test_missing_boundary_dates_have_explicit_coverage(self):
        self.payload["end"] = "2025-01-03"
        data = self.client.post("/api/simulate", json=self.payload).json()
        self.assertEqual(data["days"], 1)
        self.assertEqual(data["coverage"]["end"], "2025-01-01")
        self.assertEqual(data["endPriceTime"], START + 8 * 3600000)
        self.assertTrue(data["warnings"])

    def test_invalid_parameters_fail_before_network(self):
        for change in [
            {"capital": 0}, {"capital": -1}, {"capital": "NaN"}, {"capital": "Infinity"},
            {"capital": 1e10}, {"entry_price": 0}, {"entry_price": "NaN"},
            {"entry_price": 1e-12}, {"symbol": "BAD!"}, {"symbol": ""}, {"symbol": "   "},
            {"symbol": "USDT"}, {"symbol": "BTC/USDT"}, {"symbol": "BTC USDT"},
            {"symbol": "../BTCUSDT"}, {"symbol": "A" * 31 + "USDT"}, {"symbol": "A" * 31},
            {"symbol": None}, {"symbol": 123}, {"direction": "other"},
            {"input_mode": "margin"}, {"start": "2025-01-02"}, {"start": "2023-01-01"},
            {"end": "2999-01-01"}, {"end": "bad-date"}, {"start": "2010-01-01"},
        ]:
            with self.subTest(change=change):
                result = self.client.post("/api/simulate", json={**self.payload, **change})
                self.assertEqual(result.status_code, 422)
                self.assertIsInstance(result.json()["detail"], str)
        self.history.fetch.assert_not_called()

    def test_empty_history_and_upstream_failure(self):
        self.history.fetch.return_value = ()
        self.assertEqual(self.client.post("/api/simulate", json=self.payload).status_code, 404)
        self.history.fetch.side_effect = SimulationError("upstream timeout", 504)
        result = self.client.post("/api/simulate", json=self.payload)
        self.assertEqual(result.status_code, 504)
        self.assertNotIn("rows", result.json())


if __name__ == "__main__":
    unittest.main()
