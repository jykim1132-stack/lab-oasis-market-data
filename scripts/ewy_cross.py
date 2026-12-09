"""EWY MACD(12,26,9) 크로스 감지 (GitHub Actions, 미국장 동안 매시간).

- 골든크로스: MACD선(12EMA-26EMA)이 시그널선(MACD의 9EMA)을 아래에서 위로 뚫을 때
- 데드크로스: MACD선이 시그널선을 위에서 아래로 뚫을 때
- 봉: 1시간, 4시간(09:30~13:30, 13:30~16:00 ET), 일, 주
- 마감된 봉끼리만 비교한다(진행 중인 봉은 쓰지 않음). 같은 크로스는 한 번만 알린다.
- 데이터: Yahoo Finance(yfinance). 알림: ntfy 앱(무료), 텔레그램 봇(Secrets가 있으면).
- 읽기 전용. 주문 기능은 없다. 사실(크로스 발생)만 알리며 매매 권유가 아니다.
"""
import json, os, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
KST = ZoneInfo("Asia/Seoul")
SYMBOL = "EWY"
FAST, SLOW, SIG = 12, 26, 9
MODE = "macd_12_26_9"
STATE_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "ewy_cross.json")
TF_NAME = {"1h": "1시간봉", "4h": "4시간봉", "1d": "일봉", "1w": "주봉"}


def sma(vals, n):
    return sum(vals[-n:]) / n


def rsi14(closes):
    if len(closes) < 15:
        return None
    g = [max(closes[i] - closes[i - 1], 0) for i in range(len(closes) - 14, len(closes))]
    l = [max(closes[i - 1] - closes[i], 0) for i in range(len(closes) - 14, len(closes))]
    ag, al = sum(g) / 14, sum(l) / 14
    return 100.0 if al == 0 else round(100 - 100 / (1 + ag / al), 1)


def ema(vals, n):
    a, out = 2 / (n + 1), [vals[0]]
    for v in vals[1:]:
        out.append(a * v + (1 - a) * out[-1])
    return out


def cross_state(closes):
    """마감 봉 종가 목록(오래된 것부터)으로 MACD와 시그널의 위치를 돌려준다."""
    if len(closes) < SLOW + SIG + 10:
        return None
    f, s_ = ema(closes, FAST), ema(closes, SLOW)
    macd = [a - b for a, b in zip(f, s_)]
    sig = ema(macd, SIG)
    now = "above" if macd[-1] > sig[-1] else "below"
    return {"state": now, "macd": round(macd[-1], 4), "signal": round(sig[-1], 4),
            "hist": round(macd[-1] - sig[-1], 4), "zero": "0선 위" if macd[-1] > 0 else "0선 아래",
            "close": round(closes[-1], 3), "rsi14": rsi14(closes)}


def bars(now_et):
    """각 봉의 (시작 시각 ET, 종가) 목록 — 마감된 봉만."""
    import yfinance as yf
    t = yf.Ticker(SYMBOL)
    out = {}

    h = t.history(period="60d", interval="1h", prepost=False, auto_adjust=False)
    hourly = []
    for ts, row in h.iterrows():
        start = ts.tz_convert(ET).to_pydatetime()
        end = min(start + timedelta(hours=1), start.replace(hour=16, minute=0))
        if end <= now_et:
            hourly.append((start, float(row["Close"])))
    out["1h"] = hourly

    four, cur_key, cur = [], None, None
    for start, close in hourly:
        seg = 0 if (start.hour, start.minute) < (13, 30) else 1
        key = (start.date(), seg)
        if key != cur_key:
            if cur:
                four.append(cur)
            seg_start = start.replace(hour=9 if seg == 0 else 13, minute=30)
            cur_key, cur = key, [seg_start, close]
        else:
            cur[1] = close
    if cur:
        seg_end = cur[0].replace(hour=13, minute=30) if cur[0].hour == 9 else cur[0].replace(hour=16, minute=0)
        if seg_end <= now_et:
            four.append(cur)
    out["4h"] = [tuple(x) for x in four]

    d = t.history(period="2y", interval="1d", auto_adjust=False)
    daily = []
    for ts, row in d.iterrows():
        day = ts.tz_convert(ET).date() if ts.tzinfo else ts.date()
        close_at = datetime(day.year, day.month, day.day, 16, 0, tzinfo=ET)
        if close_at <= now_et:
            daily.append((close_at, float(row["Close"])))
    out["1d"] = daily

    weekly, wk_key = [], None
    for close_at, close in daily:
        key = close_at.isocalendar()[:2]
        if key != wk_key:
            weekly.append([close_at, close])
            wk_key = key
        else:
            weekly[-1] = [close_at, close]
    # 마지막 주는 금요일 장 마감(또는 그 주 마지막 거래일 이후 주말)이 지나야 마감으로 본다
    if weekly:
        last_day = weekly[-1][0]
        week_end = last_day + timedelta(days=(4 - last_day.weekday()))
        if week_end > now_et:
            weekly = weekly[:-1]
    out["1w"] = [tuple(x) for x in weekly]
    return out


def notify(text):
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        try:
            req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=text.encode("utf-8"),
                                         headers={"Title": "EWY MACD cross", "Tags": "chart_with_upwards_trend"})
            urllib.request.urlopen(req, timeout=20)
        except Exception as e:
            print("ntfy 실패:", e)
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if tok and chat:
        try:
            body = json.dumps({"chat_id": chat, "text": text}).encode("utf-8")
            req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=body,
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=20)
        except Exception as e:
            print("텔레그램 실패:", e)


def main():
    now_et = datetime.now(ET)
    try:
        state = json.load(open(STATE_FILE, encoding="utf-8"))
    except Exception:
        state = {}
    first_run = state.get("mode") != MODE or not state.get("tf")
    if first_run:
        state = {"mode": MODE}
    state.setdefault("tf", {})
    data = bars(now_et)
    alerts = []
    for tf in ("1h", "4h", "1d", "1w"):
        seq = data.get(tf, [])
        cs = cross_state([c for _, c in seq])
        if not cs:
            print(tf, "데이터 부족")
            continue
        bar_time = seq[-1][0].astimezone(KST).strftime("%m/%d %H:%M KST")
        old = state["tf"].get(tf, {})
        crossed = old.get("state") and old.get("state") != cs["state"] and old.get("bar") != bar_time
        entry = {**cs, "bar": bar_time, "last_cross": old.get("last_cross")}
        if crossed and not first_run:
            kind = "골든크로스" if cs["state"] == "above" else "데드크로스"
            entry["last_cross"] = f"{kind} {bar_time}"
            alerts.append(f"EWY {TF_NAME[tf]} MACD {kind}(MACD {cs['macd']} / 시그널 {cs['signal']}, {cs['zero']}) · 종가 {cs['close']} · RSI14 {cs['rsi14']} · 봉 {bar_time}")
        state["tf"][tf] = entry
    state["checked_day"] = datetime.now(KST).strftime("%Y-%m-%d")  # 60일 무활동 정지 방지용(하루 1번 바뀜)
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    json.dump(state, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for a in alerts:
        print("알림:", a)
        notify(a + "\n(사실 알림이며 매매 권유가 아닙니다)")
    if not alerts:
        print("새 크로스 없음:", {k: v["state"] for k, v in state["tf"].items()})


if __name__ == "__main__":
    main()
