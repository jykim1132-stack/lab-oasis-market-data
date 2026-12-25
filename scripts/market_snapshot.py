"""즉답용 시장 스냅샷 (GitHub Actions, EWY 알림 워크플로와 같이 30분마다).

질문이 오면 git pull 한 번 + data/snapshot.md 한 파일만 읽고 답할 수 있게 만든다.
- 데이터: Yahoo Finance(yfinance, 일봉은 16종목 한 번에 받음) + 한투 API로 쌓아 둔 EWY 주간거래 10분봉(data/ewy_daymarket.json)
  + 일정(data/events.json, 공식 출처 확인분만).
- 값마다 기준 시각(KST)·출처·장중/종가 여부를 적는다. 사실·계산만 담는다(매매 권유 아님). 주문 기능 없음.
"""
import json, math, os, sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
import yfinance as yf
import ewy_cross as ec
from kis_daymarket import is_day_session

ET, KST = ZoneInfo("America/New_York"), ZoneInfo("Asia/Seoul")
ROOT = os.path.join(os.path.dirname(__file__), "..", "data")
TICKERS = [  # (야후 코드, 이름, 시장)
    ("EWY", "EWY", "US"), ("KORU", "KORU(3배)", "US"), ("069500.KS", "KODEX 200", "KR"),
    ("^KS11", "코스피", "KR"), ("005930.KS", "삼성전자", "KR"), ("000660.KS", "SK하이닉스", "KR"),
    ("SPY", "SPY", "US"), ("QQQ", "QQQ", "US"), ("SOXX", "SOXX(반도체)", "US"),
    ("^VIX", "VIX", "IDX"), ("^TNX", "미 10년물(%)", "IDX"), ("DX-Y.NYB", "달러지수", "FX"),
    ("KRW=X", "원/달러", "FX"), ("GC=F", "금", "FX"), ("CL=F", "WTI", "FX"), ("BTC-USD", "비트코인", "FX"),
]


NAVER = {"069500.KS": "069500", "^KS11": "KOSPI", "005930.KS": "005930", "000660.KS": "000660"}


def naver_last(code):
    """네이버 금융 차트 데이터 일봉 최근 2개 (날짜, 종가, 전일 종가). 야후 한국 시세가 하루 늦을 때 보완."""
    import re, urllib.request
    u = f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count=3&requestType=0"
    raw = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=15).read().decode("euc-kr", "replace")
    rows = [r.split("|") for r in re.findall(r'data="([^"]+)"', raw)]
    d = rows[-1][0]
    return f"{d[:4]}-{d[4:6]}-{d[6:]}", float(rows[-1][4]), float(rows[-2][4])


def pct(a, b):
    return None if a is None or not b else round((a / b - 1) * 100, 2)


def ema(s, n):
    k, e, out = 2 / (n + 1), s[0], []
    for x in s:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def rsi14(c, p=14):
    if len(c) <= p:
        return None
    g = [max(c[i] - c[i - 1], 0) for i in range(1, len(c))]
    l = [max(c[i - 1] - c[i], 0) for i in range(1, len(c))]
    ag, al = sum(g[:p]) / p, sum(l[:p]) / p
    for i in range(p, len(g)):
        ag, al = (ag * (p - 1) + g[i]) / p, (al * (p - 1) + l[i]) / p
    return round(100.0 if al == 0 else 100 - 100 / (1 + ag / al), 1)


def tf_pack(times, closes):
    """MACD(12,26,9) 상태·히스토그램 방향·최근 크로스, RSI14. times는 봉 시작 KST 문자열."""
    if len(closes) < 45:
        return None
    m = [a - b for a, b in zip(ema(closes, 12), ema(closes, 26))]
    s = ema(m, 9)
    h = [a - b for a, b in zip(m, s)]
    cross = None
    for i in range(len(h) - 1, 0, -1):
        if (h[i] > 0) != (h[i - 1] > 0):
            cross = {"kind": "골든" if h[i] > 0 else "데드", "bar": times[i], "bars_ago": len(h) - 1 - i}
            break
    return {"state": "MACD>시그널" if h[-1] > 0 else "MACD<시그널", "macd": round(m[-1], 3),
            "signal": round(s[-1], 3), "hist": round(h[-1], 3),
            "hist_dir": "증가" if h[-1] > h[-2] else "감소", "zero": "0선 위" if m[-1] > 0 else "0선 아래",
            "last_cross": cross, "rsi14": rsi14(closes), "last_bar": times[-1], "close": round(closes[-1], 3)}


def weekly(dates, closes):
    wk = {}
    for d, c in zip(dates, closes):
        wk[datetime.strptime(d, "%Y-%m-%d").strftime("%G-%V")] = (d, c)
    return [v[0] for v in wk.values()], [v[1] for v in wk.values()]


def load_events():
    try:
        return json.load(open(os.path.join(ROOT, "events.json"), encoding="utf-8")).get("events", [])
    except Exception:
        return []


def load_blue_ocean_calendar():
    """공식 ATS 휴장일: 미국 동부시간의 야간 세션 시작일 기준."""
    try:
        with open(os.path.join(ROOT, "blue_ocean_holidays.json"), encoding="utf-8") as f:
            raw = json.load(f)
        first = date.fromisoformat(raw["coverage_start"])
        last = date.fromisoformat(raw["coverage_end"])
        closed = {date.fromisoformat(d) for d in raw["closed_session_starts"]}
        if first > last or not closed or any(d < first or d > last for d in closed):
            return None
        return first, last, closed
    except (OSError, ValueError, KeyError, TypeError):
        return None


def blue_ocean_open(ts, calendar):
    """True=정규 ATS 세션, False=휴장/장외, None=달력 미확인."""
    et = ts.astimezone(ET)
    if not is_day_session(et):
        return False
    start = et.date() if et.hour >= 20 else et.date() - timedelta(days=1)
    if calendar is None or not calendar[0] <= start <= calendar[1]:
        return None
    return start not in calendar[2]


def market_states(now, events, boat_calendar):
    hol = lambda t: {e["date"] for e in events if e.get("type") == t}
    et = now.astimezone(ET)
    t, d = et.hour + et.minute / 60, et.strftime("%Y-%m-%d")
    if et.weekday() < 5 and d not in hol("HOLIDAY_US"):
        early = d in hol("EARLY_CLOSE_US")
        close = 13 if early else 16
        us = ("프리마켓" if 4 <= t < 9.5 else "정규장" if 9.5 <= t < close else
              "애프터마켓" if close <= t < 20 else None)
    else:
        us = None
    if us is None:
        boats = blue_ocean_open(et, boat_calendar)
        us = ("주간거래(블루오션)" if boats is True else
              "주간거래 상태 미확인" if boats is None else "휴장/장외")
    k = now.astimezone(KST)
    kt = k.hour + k.minute / 60
    kr_open = k.weekday() < 5 and k.strftime("%Y-%m-%d") not in hol("HOLIDAY_KR") and 9 <= kt < 15.5
    return {"us": us, "kr": "장중" if kr_open else "마감/휴장", "kr_open": kr_open, "us_regular": us == "정규장"}


def daily_frame(df, sym):
    d = df[sym].dropna(subset=["Close"])
    dates = [x.strftime("%Y-%m-%d") for x in d.index]
    col = lambda c: [float(v) for v in d[c]]
    return dates, col("Open"), col("High"), col("Low"), col("Close")


def is_live(region, last_date, now, ms):
    if region == "KR":
        return ms["kr_open"] and last_date == now.astimezone(KST).strftime("%Y-%m-%d")
    if region == "US":
        return ms["us_regular"] and last_date == now.astimezone(ET).strftime("%Y-%m-%d")
    return None  # 24시간·지수류: 최근값


def daily_levels(dates, o, h, l, c, price, live):
    """일봉 기반 지표와 가격 지도. live면 마지막 행은 진행 중인 봉."""
    done = len(c) - 1 if live else len(c)  # 완성된 봉 개수
    ref = done - 1  # 직전 완성 세션
    sma = lambda k: sum(c[-k:]) / k if len(c) >= k else None
    m20 = sum(c[-20:]) / 20
    sd = (sum((x - m20) ** 2 for x in c[-20:]) / 20) ** 0.5
    bbu, bbl = m20 + 2 * sd, m20 - 2 * sd
    tr = [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
    atr = sum(tr[-14:]) / 14
    hi52, lo52 = max(h[-252:]), min(l[-252:])
    hd, ld = h[:done], l[:done]
    # 스윙 고/저: 최근 60개 완성 봉에서 좌우 3봉보다 높은 고점/낮은 저점
    sw_hi, sw_lo = [], []
    for i in range(max(3, done - 60), done - 3):
        if hd[i] == max(hd[i - 3:i + 4]):
            sw_hi.append((dates[i], hd[i]))
        if ld[i] == min(ld[i - 3:i + 4]):
            sw_lo.append((dates[i], ld[i]))
    lv = {f"직전세션 고가({dates[ref]})": h[ref], f"직전세션 저가({dates[ref]})": l[ref],
          f"직전세션 종가({dates[ref]})": c[ref], "20일 고가": max(hd[-20:]), "20일 저가": min(ld[-20:]),
          "20일선": sma(20), "50일선": sma(50), "200일선": sma(200), "볼린저 상단": bbu, "볼린저 하단": bbl}
    above_sw = [x for x in sw_hi if x[1] > price]
    below_sw = [x for x in sw_lo if x[1] < price]
    if above_sw:
        d_, v = min(above_sw, key=lambda x: x[1])
        lv[f"스윙 고점({d_})"] = v
    if below_sw:
        d_, v = max(below_sw, key=lambda x: x[1])
        lv[f"스윙 저점({d_})"] = v
    lv = {k: v for k, v in lv.items() if v}
    up = sorted([(v, k) for k, v in lv.items() if v > price])[:3]
    dn = sorted([(v, k) for k, v in lv.items() if v < price], reverse=True)[:3]
    fmt = lambda xs: [{"name": k, "price": round(v, 2), "dist_pct": pct(v, price)} for v, k in xs]
    return {
        "vs_sma20": pct(price, sma(20)), "vs_sma50": pct(price, sma(50)), "vs_sma200": pct(price, sma(200)),
        "sma20": round(sma(20), 2), "sma50": round(sma(50), 2), "sma200": round(sma(200), 2) if sma(200) else None,
        "bb_upper": round(bbu, 2), "bb_lower": round(bbl, 2),
        "bb_pctb": round((price - bbl) / (bbu - bbl) * 100, 1) if bbu > bbl else None,
        "atr14": round(atr, 3), "atr14_pct": round(atr / price * 100, 2),
        "stop_1_5atr": round(price - 1.5 * atr, 2), "stop_2atr": round(price - 2 * atr, 2),
        "high_52w": round(hi52, 2), "low_52w": round(lo52, 2),
        "vs_52w_high": pct(price, hi52), "vs_52w_low": pct(price, lo52),
        "ref_session": {"date": dates[ref], "high": round(h[ref], 2), "low": round(l[ref], 2), "close": round(c[ref], 2)},
        "levels_above": fmt(up), "levels_below": fmt(dn),
    }


def kodex_intraday(now):
    """KODEX 200 1시간·4시간봉(09:00~13:00, 13:00~15:30 KST), 마감된 봉만."""
    m = yf.download("069500.KS", period="60d", interval="60m", auto_adjust=False, progress=False)
    if hasattr(m.columns, "levels"):
        m.columns = m.columns.get_level_values(0)
    h1, h4 = [], []
    for ts, row in m.dropna(subset=["Close"]).iterrows():
        st = ts.tz_convert(KST).to_pydatetime() if ts.tzinfo else ts.replace(tzinfo=KST)
        end = min(st + timedelta(hours=1), st.replace(hour=15, minute=30))
        close = float(row["Close"])
        if end <= now:
            h1.append((st, close))
        b = st.replace(hour=9 if st.hour < 13 else 13, minute=0)
        bend = b.replace(hour=13) if b.hour == 9 else b.replace(hour=15, minute=30)
        if h4 and h4[-1][0] == b:
            h4[-1] = (b, close, bend)
        else:
            h4.append((b, close, bend))
    h4 = [(b, c) for b, c, e in h4 if e <= now]
    f = lambda xs: tf_pack([t.strftime("%m/%d %H:%M") for t, _ in xs], [c for _, c in xs])
    return {"1h": f(h1), "4h": f(h4)}


def ewy_intraday(now, events, boat_calendar):
    # Snapshot-only validation. Do not change the alert engine or its stored state.
    day = {}
    try:
        with open(os.path.join(ROOT, "ewy_daymarket.json"), encoding="utf-8") as f:
            store = json.load(f)
        for k, v in store.get("bars", {}).items():
            try:
                st = datetime.fromisoformat(k)
                if st.tzinfo is None or not math.isfinite(v) or v <= 0:
                    continue
                # KIS 저장 키는 봉 시작 ET. 완료된 실제 개장 세션의 봉만 사용.
                if st + timedelta(minutes=10) <= now and blue_ocean_open(st, boat_calendar) is True:
                    day[st] = v
            except (TypeError, ValueError):
                continue
    except (OSError, ValueError, AttributeError):
        pass
    data = ec.bars(now.astimezone(ET), day)
    out = {}
    for tf, hours in (("1h", 1), ("4h", 4)):
        seq = []
        for bar in data.get(tf, []):
            t = bar[0].astimezone(ET)
            if t + timedelta(hours=hours) > now:
                continue
            if t.hour >= 20 or t.hour < 4:
                # The alert engine may synthesize overnight bars. Exclude closed or
                # unknown ATS sessions from snapshot indicators only.
                if blue_ocean_open(t, boat_calendar) is not True:
                    continue
            elif market_states(t, events, boat_calendar)["us"] == "휴장/장외":
                continue
            seq.append(bar)
        out[tf] = tf_pack([t.astimezone(KST).strftime("%m/%d %H:%M") for t, _, _ in seq], [c for _, c, _ in seq])
        if out[tf]:
            out[tf]["approx_bars_last35"] = sum(1 for x in seq[-35:] if not x[2])
    cands = []
    if data.get("_last"):
        t, p = data["_last"]
        et = t.astimezone(ET)
        # Yahoo's time labels the start of a 30m bar; a current bar is indicative,
        # explicitly marked as potentially incomplete, never a future value.
        if (t <= now and 4 <= et.hour < 20 and math.isfinite(p) and p > 0 and
                market_states(t, events, boat_calendar)["us"] in ("프리마켓", "정규장", "애프터마켓")):
            cands.append((t, p, "Yahoo 30분봉(프리·정규·애프터, 봉 시작 시각·진행 중 포함)"))
    if day:
        t = max(day)
        cands.append((t + timedelta(minutes=10), day[t], "한투 API 주간거래 10분봉 마감(EXCD=BAA)"))
    last = max(cands, key=lambda x: x[0]) if cands else None
    return out, last


def ewy_display_price(now, dates, closes, live, ms, last, events):
    price = closes[-1]
    note = f"일봉 {dates[-1]} {'장중' if live else '종가'}, Yahoo"
    # Compare ET close (13:00 on early-close days), not the same date at 06:00 KST.
    end_hour = 13 if any(e.get("type") == "EARLY_CLOSE_US" and e["date"] == dates[-1]
                         for e in events) else 16
    baseline = datetime.strptime(dates[-1], "%Y-%m-%d").replace(
        hour=0 if live else end_hour, tzinfo=ET)
    if last and baseline < last[0] <= now:
        price = last[1]
        note = f"{ms['us']} · 최근 유효값 {last[0].astimezone(KST).strftime('%m/%d %H:%M')} KST, {last[2]}"
    return price, note


def fmt_tf(name, p):
    if not p:
        return f"| {name} | 데이터 부족 | | | |"
    lc = p["last_cross"]
    lcs = f"{lc['kind']} {lc['bar']} ({lc['bars_ago']}봉 전)" if lc else "-"
    arrow = "▲" if p["hist_dir"] == "증가" else "▼"
    return f"| {name} | {p['state']}·{p['zero']} | {p['hist']:+.3f} {arrow} | {lcs} | {p['rsi14']} |"


def section(title, info):
    L = [f"## {title} — {info['price']} ({info['price_note']})"]
    if info.get("krw"):
        k = info["krw"]
        L.append(f"직전 종가 대비 {k['ewy_pct']:+.2f}% · 원/달러 {k['usdkrw_ref']}→{k['usdkrw_now']} ({k['usdkrw_pct']:+.2f}%, EWY 직전 종가 시각 기준) → 원화 환산 {k['krw_pct']:+.2f}%")
    elif info.get("chg_pct") is not None:
        L.append(f"직전 종가 대비 {info['chg_pct']:+.2f}%")
    L += ["", "| 봉 | MACD(12,26,9) | 히스토 | 최근 크로스(KST) | RSI14 |", "|---|---|---|---|---|"]
    for k, n in (("1h", "1시간"), ("4h", "4시간"), ("1d", "일"), ("1w", "주")):
        L.append(fmt_tf(n, info["tf"].get(k)))
    d = info["daily"]
    L += ["", f"일봉: 20일선 {d['vs_sma20']:+.1f}% · 50일선 {d['vs_sma50']:+.1f}% · 200일선 "
          + (f"{d['vs_sma200']:+.1f}%" if d["vs_sma200"] is not None else "-")
          + f" · 볼린저 %B {d['bb_pctb']} · ATR14 {d['atr14']} ({d['atr14_pct']}%) · 52주 고점 {d['vs_52w_high']:+.1f}% / 저점 {d['vs_52w_low']:+.1f}%",
          "가격 지도(위): " + " · ".join(f"{x['name']} {x['price']} ({x['dist_pct']:+.2f}%)" for x in d["levels_above"]),
          "가격 지도(아래): " + " · ".join(f"{x['name']} {x['price']} ({x['dist_pct']:+.2f}%)" for x in d["levels_below"]),
          f"참고 손절선(계산): 1.5×ATR {d['stop_1_5atr']} · 2×ATR {d['stop_2atr']}", ""]
    return L


def main(now=None):
    now = now or datetime.now(KST)
    events = load_events()
    boat_calendar = load_blue_ocean_calendar()
    ms = market_states(now, events, boat_calendar)
    errors = []
    if ms["us"] == "주간거래 상태 미확인":
        errors.append("Blue Ocean ATS 휴장 달력 미확인")
    snap = {"generated_kst": now.strftime("%Y-%m-%d %H:%M"), "market_state": ms, "quotes": {}, "focus": {},
            "sources": {"daily": "Yahoo Finance 일봉(yfinance, 16종목 일괄)", "ewy_intraday": "Yahoo 30분봉 + 한투 API 주간거래 10분봉",
                        "kodex_intraday": "Yahoo 60분봉", "events": "data/events.json(공식 출처 확인분)"},
            "note": "사실·계산만. 매매 권유 아님."}
    df = yf.download([t for t, _, _ in TICKERS], period="2y", interval="1d", auto_adjust=False,
                     group_by="ticker", progress=False, threads=True)
    frames = {}
    for sym, name, region in TICKERS:
        try:
            dates, o, h, l, c = daily_frame(df, sym)
            frames[sym] = (dates, o, h, l, c)
            live = is_live(region, dates[-1], now, ms)
            status = "장중" if live else ("최근값" if live is None else "종가")
            q = {"name": name, "price": round(c[-1], 4), "date": dates[-1], "chg_pct": pct(c[-1], c[-2]),
                 "status": status, "prev_close": round(c[-2], 4), "source": "Yahoo"}
            if sym in NAVER:
                try:
                    nd, nc, npv = naver_last(NAVER[sym])
                    if nd >= dates[-1]:
                        live_n = ms["kr_open"] and nd == now.strftime("%Y-%m-%d")
                        q.update(price=nc, date=nd, chg_pct=pct(nc, npv), prev_close=npv,
                                 status="장중" if live_n else "종가", source="네이버 금융")
                except Exception as e:
                    errors.append(f"네이버 {sym}: {e.__class__.__name__}")
            snap["quotes"][sym] = q
        except Exception as e:
            errors.append(f"{sym}: {e.__class__.__name__}")

    # EWY
    try:
        intr, last = ewy_intraday(now, events, boat_calendar)
        dates, o, h, l, c = frames["EWY"]
        live = is_live("US", dates[-1], now, ms)
        price, note = ewy_display_price(now, dates, c, live, ms, last, events)
        ref_close = c[-2] if live else c[-1]
        dl = daily_levels(dates, o, h, l, c, price, live)
        wd, wc = weekly(dates, c)
        ewy_pct = pct(price, ref_close)
        k = None
        try:  # 원/달러: EWY 직전 종가 시각(16:00 ET)의 환율 → 지금 환율 (Yahoo KRW=X 60분봉)
            fx = yf.download("KRW=X", period="7d", interval="60m", auto_adjust=False, progress=False)["Close"].dropna()
            fx = fx.iloc[:, 0] if hasattr(fx, "columns") else fx
            ref_d = dates[-2] if live else dates[-1]
            ref_t = datetime.strptime(ref_d, "%Y-%m-%d").replace(hour=16, tzinfo=ET)
            before = fx[[t.to_pydatetime() <= ref_t for t in fx.index]]
            fx_ref, fx_now = float(before.iloc[-1]), float(fx.iloc[-1])
            fx_pct = pct(fx_now, fx_ref)
            k = {"ewy_pct": ewy_pct, "usdkrw_pct": fx_pct,
                 "krw_pct": round(((1 + ewy_pct / 100) * (1 + fx_pct / 100) - 1) * 100, 2),
                 "usdkrw_ref": round(fx_ref, 2), "usdkrw_now": round(fx_now, 2),
                 "note": f"원/달러는 EWY 직전 종가 시각({ref_d} 16:00 ET) 값 {fx_ref:.2f} → 최근 {fx_now:.2f} (Yahoo KRW=X 60분봉)"}
        except Exception as e:
            errors.append(f"원화 환산: {e.__class__.__name__}")
        snap["focus"]["EWY"] = {"price": round(price, 2), "price_note": note, "krw": k, "daily": dl,
                                "tf": {**intr, "1d": tf_pack(dates, c), "1w": tf_pack(wd, wc)},
                                "tf_note": "1h·4h는 마감된 봉(휴장/미확인 ATS 제외, 개장 주간거래는 한투 실데이터, 빈 구간은 직전가 근사). 일·주는 최신 일봉 포함(장중이면 진행 중 값)"}
    except Exception as e:
        errors.append(f"EWY 분석: {e.__class__.__name__}: {e}")

    # KODEX 200
    try:
        dates, o, h, l, c = frames["069500.KS"]
        live = is_live("KR", dates[-1], now, ms)
        price = c[-1]
        wd, wc = weekly(dates, c)
        intr = kodex_intraday(now)
        snap["focus"]["069500.KS"] = {
            "price": int(round(price)), "price_note": f"{'장중(Yahoo, 지연 가능)' if live else '종가'} {dates[-1]}, Yahoo",
            "chg_pct": pct(price, c[-2]), "daily": daily_levels(dates, o, h, l, c, price, live),
            "tf": {**intr, "1d": tf_pack(dates, c), "1w": tf_pack(wd, wc)},
            "tf_note": "1h·4h는 정규장 마감된 봉(4시간=09~13·13~15:30). 일·주는 최신 일봉 포함"}
    except Exception as e:
        errors.append(f"KODEX 분석: {e.__class__.__name__}: {e}")

    today = now.date()
    snap["events_7d"] = [e for e in events if 0 <= (datetime.strptime((e.get("kst") or e["date"])[:10], "%Y-%m-%d").date() - today).days <= 7]
    snap["errors"] = errors
    json.dump(snap, open(os.path.join(ROOT, "snapshot.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    L = [f"# 시장 스냅샷 {snap['generated_kst']} KST",
         f"장 상태: 미국 {ms['us']} · 한국 {ms['kr']}  (사실·계산만, 매매 권유 아님)", ""]
    if "EWY" in snap["focus"]:
        L += section("EWY", snap["focus"]["EWY"])
    if "069500.KS" in snap["focus"]:
        L += section("KODEX 200 (069500)", snap["focus"]["069500.KS"])
    L += ["## 시장 한눈에 (일봉 최신 행: 한국 4개는 네이버, 나머지 Yahoo)", "| 종목 | 값 | 직전 대비 | 상태(일자) |", "|---|---|---|---|"]
    for sym, name, _ in TICKERS:
        q = snap["quotes"].get(sym)
        if q:
            ch = f"{q['chg_pct']:+.2f}%" if q["chg_pct"] is not None else "-"
            L.append(f"| {name} | {q['price']:,.2f} | {ch} | {q['status']} {q['date'][5:]} |")
    L += ["", "## 앞으로 7일 일정 (KST)"]
    if snap["events_7d"]:
        for e in snap["events_7d"]:
            L.append(f"- {e.get('kst') or e['date']} {e['title']}")
    else:
        L.append("- 등록된 일정 없음(data/events.json 기준)")
    if errors:
        L += ["", "⚠️ 수집 오류: " + "; ".join(errors)]
    L += ["", "출처: Yahoo Finance(yfinance), 한국투자증권 Open API(EWY 주간거래), data/events.json. 상태 '최근값'은 24시간 시세의 수집 시점 값. 환율·지수류 '직전 대비'는 Yahoo 일봉 행 기준이라 다른 출처(예: Twelve Data)와 다를 수 있음."]
    open(os.path.join(ROOT, "snapshot.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L[:12]))


if __name__ == "__main__":
    main()
