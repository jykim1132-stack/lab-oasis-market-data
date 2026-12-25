"""Offline replay: no market API, notification or trading calls."""
import json
import sys
import tempfile
import types
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
# All market calls in this suite are mocked, even if yfinance is installed.
sys.modules.setdefault("yfinance", types.ModuleType("yfinance"))
import market_snapshot as ms

def local(value):
    return datetime.fromisoformat(value).replace(tzinfo=ms.KST)

def et(value):
    return datetime.fromisoformat(value).replace(tzinfo=ms.ET)

class SnapshotSessions(unittest.TestCase):
    def setUp(self):
        self.cal = ms.load_blue_ocean_calendar()
        self.events = ms.load_events()
        self.assertIsNotNone(self.cal)

    def test_holiday_session_both_sides_of_midnight(self):
        for ts in ("2026-12-25T11:34", "2026-12-25T13:34",
                   "2026-12-25T14:10", "2027-01-01T11:34", "2027-01-01T15:00"):
            with self.subTest(ts=ts):
                self.assertEqual(ms.market_states(local(ts), self.events, self.cal)["us"], "휴장/장외")

    def test_normal_sessions_and_dst(self):
        for ts in ("2026-12-24T11:34", "2027-07-07T09:15", "2027-07-07T13:30"):
            with self.subTest(ts=ts):
                self.assertEqual(ms.market_states(local(ts), self.events, self.cal)["us"], "주간거래(블루오션)")
        for value, expected in (("2026-12-23T10:00", "정규장"),
                                ("2026-12-23T08:00", "프리마켓"),
                                ("2026-12-23T17:00", "애프터마켓"),
                                ("2026-12-26T00:00", "휴장/장외")):
            self.assertEqual(ms.market_states(et(value), self.events, self.cal)["us"], expected)

    def test_missing_or_expired_calendar_not_open(self):
        self.assertEqual(ms.market_states(local("2026-12-24T11:34"), self.events, None)["us"],
                         "주간거래 상태 미확인")
        self.assertEqual(ms.market_states(local("2028-01-04T11:34"), self.events, self.cal)["us"],
                         "주간거래 상태 미확인")
        self.assertEqual(ms.market_states(et("2026-12-23T10:00"), self.events, None)["us"], "정규장")

    def fixture_bars(self, now, store, yahoo_last, seq=None):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "ewy_daymarket.json").write_text(json.dumps({"bars": store}), encoding="utf-8")
            with patch.object(ms, "ROOT", tmp), patch.object(ms.ec, "bars", return_value={
                "_last": yahoo_last, "1h": seq or [], "4h": []}) as call:
                with patch.object(ms, "tf_pack", return_value={} ) as tf:
                    out, last = ms.ewy_intraday(now, self.events, self.cal)
                return call.call_args.args[1], last, tf.call_args_list

    def test_closed_future_and_unfinished_bars_rejected(self):
        good = et("2026-12-23T20:30")
        bad = et("2026-12-24T23:30") # KIS close 13:40 KST
        now = local("2026-12-25T13:34")
        raw = {good.isoformat(): 125.0, bad.isoformat(): 126.49, et("2026-12-24T21:00").isoformat(): 126.4}
        passed, last, _ = self.fixture_bars(now, raw, (local("2026-12-25T14:00"), 199))
        self.assertEqual(passed, {good:125.0})
        self.assertEqual(last[:2], (good + timedelta(minutes=10),125.0))
        # Same bad input is already in the past after 13:40, but still on a closed venue.
        passed, _, _ = self.fixture_bars(local("2026-12-25T14:00"), raw, None)
        self.assertEqual(passed, {good:125.0})

    def test_normal_kis_bar_timestamp_boundary_and_yahoo(self):
        now = local("2026-12-24T11:34")
        good = local("2026-12-24T11:20").astimezone(ms.ET)
        incomplete = local("2026-12-24T11:30").astimezone(ms.ET)
        passed, last, _ = self.fixture_bars(now, {good.isoformat():123.0,incomplete.isoformat():124.0}, None)
        self.assertEqual(passed, {good:123.0})
        self.assertEqual(last[:2], (good+timedelta(minutes=10),123.0))
        future_yahoo = (et("2026-12-23T10:30"), 222.0)
        now_day = et("2026-12-23T10:05")
        passed, last, _ = self.fixture_bars(now_day, {}, future_yahoo)
        self.assertIsNone(last)
        _, last, _ = self.fixture_bars(now_day, {}, (et("2026-12-23T10:00"), 124))
        self.assertEqual(last[1], 124)
        self.assertIn("진행 중", last[2])

    def test_synthetic_closed_snapshot_bars_filtered_not_alert_engine(self):
        now = local("2026-12-25T13:34")
        good = et("2026-12-23T20:00")
        closed = et("2026-12-24T20:00")
        regular = et("2026-12-24T10:00")
        seq = [(good,100,False),(regular,101,True),(closed,102,False)]
        _, _, calls = self.fixture_bars(now, {}, None, seq)
        self.assertEqual(calls[0].args[1], [100,101])

    def test_display_fallback_and_actual_early_close(self):
        now = local("2026-12-25T13:34")
        state = ms.market_states(now, self.events, self.cal)
        old = (et("2026-12-24T12:00"), 129, "old")
        future = (local("2026-12-25T13:40"), 126.49, "future")
        for candidate in (None, old, future):
            self.assertEqual(ms.ewy_display_price(now, ["2026-12-24"],[126.69],False,state,candidate,self.events)[0],126.69)
        valid = (et("2026-12-24T14:00"),126.5,"Yahoo")
        price, note = ms.ewy_display_price(now, ["2026-12-24"],[126.69],False,state,valid,self.events)
        self.assertEqual(price,126.5)
        self.assertIn("휴장/장외 · 최근 유효값", note)

    def test_offline_main_writes_correct_snapshot_files(self):
        now = local("2026-12-25T11:34")
        # Enough artificial history to exercise unmodified daily statistics and markdown rendering.
        dates = [(date(2026,12,24)-timedelta(days=i)).isoformat() for i in range(279,-1,-1)]
        closes = [100.0 + i/10 for i in range(len(dates))]
        closes[-1] = 126.69
        high = [v+1.0 for v in closes]
        low = [v-1.0 for v in closes]
        fixture = (dates,closes,high,low,closes)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            for name in ("blue_ocean_holidays.json","events.json"):
                (p/name).write_bytes((ROOT/"data"/name).read_bytes())
            future = et("2026-12-24T23:30")
            (p/"ewy_daymarket.json").write_text(json.dumps({"bars":{future.isoformat():126.49}}),encoding="utf-8")
            with patch.object(ms,"ROOT",tmp), \
                 patch.object(ms.yf,"download",side_effect=lambda symbols,**kw: object() if isinstance(symbols,list) else (_ for _ in ()).throw(RuntimeError("offline")),create=True), \
                 patch.object(ms,"daily_frame",return_value=fixture), \
                 patch.object(ms,"naver_last",side_effect=RuntimeError("offline")), \
                 patch.object(ms.ec,"bars",return_value={"_last":(local("2026-12-25T13:40"),126.49),"1h":[],"4h":[]}), \
                 patch.object(ms,"kodex_intraday",return_value={}), patch("builtins.print"):
                ms.main(now)
            snap = json.loads((p/"snapshot.json").read_text(encoding="utf-8"))
            md = (p/"snapshot.md").read_text(encoding="utf-8")
            self.assertEqual(snap["market_state"]["us"],"휴장/장외")
            self.assertEqual(snap["focus"]["EWY"]["price"],126.69)
            self.assertIn("## EWY — 126.69",md)
            self.assertNotIn("13:40 KST",md)
            self.assertNotIn("미국 주간거래(블루오션)",md)

if __name__ == "__main__":
    unittest.main()
