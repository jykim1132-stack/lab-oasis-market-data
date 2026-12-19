"""EWY MACD(12,26,9) 크로스 감지 (GitHub Actions, 미국장 동안 매시간).

- 골든크로스: MACD선(12EMA-26EMA)이 시그널선(MACD의 9EMA)을 아래에서 위로 뚫을 때
- 데드크로스: MACD선이 시그널선을 위에서 아래로 뚫을 때
- 봉: 1시간·4시간(24시간: 프리·정규·애프터는 야후 + 주간거래 20:00~04:00 ET는 한투 API 실데이터, 없는 구간만 직전 가격 근사, 4시간은 20/00/04/08/12/16시 ET 시작), 일·주(정규장 종가)
- 마감된 봉끼리만 비교한다(진행 중인 봉은 쓰지 않음). 같은 크로스는 한 번만 알린다.
- 데이터: Yahoo Finance(yfinance). 알림: 텔레그램 봇(Secrets TELEGRAM_BOT_TOKEN). 채팅 ID는 봇에게 온 첫 메시지에서 자동으로 찾는다.
- 읽기 전용. 주문 기능은 없다. 사실(크로스 발생)만 알리며 매매 권유가 아니다.
"""
import json, os, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
KST = ZoneInfo("Asia/Seoul")
SYMBOL = "EWY"
FAST, SLOW, SIG = 12, 26, 9
MODE = "macd_12_26_9_24h_kis"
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


def bars(now_et, day_bars):
    """각 봉의 (시작 시각 ET, 종가) 목록 — 마감된 봉만."""
    import yfinance as yf
    t = yf.Ticker(SYMBOL)
    out = {}

    # 1시간·4시간봉: 프리마켓(04:00)~정규장~애프터마켓(20:00 ET) 통합. 30분봉을 받아 정시 기준으로 묶는다.
    m = t.history(period="60d", interval="30m", prepost=True, auto_adjust=False)
    if len(m):  # 스냅샷용: 진행 중 봉 포함 마지막 가격(시각 ET, 가격)
        out["_last"] = (m.index[-1].tz_convert(ET).to_pydatetime(), float(m["Close"].iloc[-1]))
    day_items = sorted(day_bars.items())
    def group(hours):
        res, key, cur = [], None, None
        for ts, row in m.iterrows():
            st = ts.tz_convert(ET).to_pydatetime()
            if not (4 <= st.hour < 20):
                continue
            h0 = 4 + ((st.hour - 4) // hours) * hours
            k = (st.date(), h0)
            if k != key:
                if cur:
                    res.append(cur)
                key, cur = k, [st.replace(hour=h0, minute=0, second=0, microsecond=0), float(row["Close"])]
            else:
                cur[1] = float(row["Close"])
        if cur:
            res.append(cur)
        # 주간거래(블루오션, 20:00~04:00 ET) 자리: 한투 API로 쌓아 둔 실제 10분봉이 있으면 그 종가,
        # 없으면 직전 가격으로 채운다(근사). 증권플러스·트레이딩뷰처럼 하루 24시간을 봉으로 그리기 위함.
        full, prev_close, prev_day = [], None, None
        def night(start, close):
            t = start
            while t < start + timedelta(hours=8):
                inside = [c for ts, c in day_items if t <= ts < t + timedelta(hours=hours)]
                if inside:
                    close = inside[-1]
                full.append((t, close, bool(inside)))
                t += timedelta(hours=hours)
            return close
        for st, close in res:
            d = st.date()
            if prev_day is not None and d != prev_day:
                # 다음 거래일 04:00 직전 8시간(전날 20:00 ET부터)
                night(st.replace(hour=4, minute=0) - timedelta(hours=8), prev_close)
            full.append((st, close, True))
            prev_close, prev_day = close, d
        if res and res[-1][0].weekday() != 4:  # 금요일 밤엔 주간거래가 없다
            last = res[-1][0]
            night(last.replace(hour=20, minute=0), prev_close)
        return [x for x in full if x[0] + timedelta(hours=hours) <= now_et]
    out["1h"] = group(1)
    out["4h"] = group(4)  # 20-24, 00-04(주간거래), 04-08, 08-12, 12-16, 16-20 ET

    d = t.history(period="2y", interval="1d", auto_adjust=False)
    daily = []
    for ts, row in d.iterrows():
        day = ts.tz_convert(ET).date() if ts.tzinfo else ts.date()
        close_at = datetime(day.year, day.month, day.day, 16, 0, tzinfo=ET)
        if close_at <= now_et:
            daily.append((close_at, float(row["Close"]), True))
    out["1d"] = daily

    weekly, wk_key = [], None
    for close_at, close, _ in daily:
        key = close_at.isocalendar()[:2]
        if key != wk_key:
            weekly.append([close_at, close, True])
            wk_key = key
        else:
            weekly[-1] = [close_at, close, True]
    # 마지막 주는 금요일 장 마감(또는 그 주 마지막 거래일 이후 주말)이 지나야 마감으로 본다
    if weekly:
        last_day = weekly[-1][0]
        week_end = last_day + timedelta(days=(4 - last_day.weekday()))
        if week_end > now_et:
            weekly = weekly[:-1]
    out["1w"] = [tuple(x) for x in weekly]
    return out


def tg_api(tok, method, payload=None):
    url = f"https://api.telegram.org/bot{tok}/{method}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=20))


def telegram_chat(tok, state):
    """Secrets의 채팅 ID가 없으면, 사장님이 봇에게 보낸 마지막 메시지에서 찾아 상태 파일에 저장한다."""
    chat = os.environ.get("TELEGRAM_CHAT_ID") or state.get("telegram_chat_id")
    if chat:
        return chat, False
    try:
        upd = tg_api(tok, "getUpdates").get("result", [])
        for u in reversed(upd):
            msg = u.get("message") or u.get("edited_message")
            if msg and msg.get("chat", {}).get("type") == "private":
                state["telegram_chat_id"] = msg["chat"]["id"]
                return state["telegram_chat_id"], True
    except Exception as e:
        print("텔레그램 채팅 찾기 실패:", e)
    print("텔레그램: 봇에게 아무 메시지나 먼저 보내 주세요")
    return None, False


def notify(texts, state):
    tok = os.environ.get("TELEGRAM_BOT_TOKEN")
    if tok:
        chat, new = telegram_chat(tok, state)
        if chat:
            if new:
                texts = ["✅ EWY MACD 크로스 알림이 연결됐습니다. 새 크로스가 나오면 여기로 보내 드립니다."] + texts
            for t in texts:
                try:
                    tg_api(tok, "sendMessage", {"chat_id": chat, "text": t})
                except Exception as e:
                    print("텔레그램 전송 실패:", e)
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        for t in texts:
            try:
                req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=t.encode("utf-8"),
                                             headers={"Title": "EWY MACD cross"})
                urllib.request.urlopen(req, timeout=20)
            except Exception as e:
                print("ntfy 실패:", e)



def _num(v):
    # MACD·시그널은 읽기 쉽게: 1 이상이면 소수 둘째, 그보다 작으면 셋째 자리까지
    return f"{v:.2f}" if abs(v) >= 1 else f"{v:.3f}"


def format_alert(tf, kind, cs, start, end, now_k, approx=0):
    """한눈에 보이는 4줄 알림(사장님 승인 2026-12-19): 색·신호 / 가격·RSI / 시간 / MACD 세부"""
    icon = "🟢" if kind == "골든크로스" else "🔴"
    s, e = start.astimezone(KST), end.astimezone(KST)
    if tf in ("1h", "4h"):
        when = f"{s.strftime('%m/%d %H')}~{e.strftime('%H')}시 봉 ({now_k.strftime('%H:%M')} 발송)"
    else:
        when = f"{e.strftime('%m/%d')} {TF_NAME[tf]} 마감 ({now_k.strftime('%H:%M')} 발송)"
    tail = " · 주간거래 일부 추정" if approx and tf in ("1h", "4h") else ""
    return (f"{icon} EWY {TF_NAME[tf]} · {kind}\n"
            f"종가 {cs['close']:.2f} · RSI {cs['rsi14']}\n"
            f"⏱ {when}\n"
            f"MACD {_num(cs['macd'])} / 시그널 {_num(cs['signal'])} · {cs['zero']}{tail}")

def main():
    now_et = datetime.now(ET)
    try:
        state = json.load(open(STATE_FILE, encoding="utf-8"))
    except Exception:
        state = {}
    first_run = state.get("mode") != MODE or not state.get("tf")
    if first_run:
        state = {"mode": MODE, "telegram_chat_id": state.get("telegram_chat_id")}
    state.setdefault("tf", {})
    import kis_daymarket
    day_bars, kis_info = kis_daymarket.update()
    data = bars(now_et, day_bars)
    alerts = []
    for tf in ("1h", "4h", "1d", "1w"):
        seq = data.get(tf, [])
        cs = cross_state([x[1] for x in seq])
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
            # 최근 35봉 중 주간거래 실데이터가 없어 직전가로 채운 봉이 있으면 표시
            approx = sum(1 for x in seq[-35:] if not x[2])
            start = seq[-1][0]
            end = start + {"1h": timedelta(hours=1), "4h": timedelta(hours=4)}.get(tf, timedelta(0))
            alerts.append(format_alert(tf, kind, cs, start, end, datetime.now(KST), approx))
        state["tf"][tf] = entry
    # 점검용: 최근 4시간봉 30개(시작 KST, 종가)
    state["debug_4h"] = [[t.astimezone(KST).strftime("%m/%d %H:%M"), round(c, 2), "실" if r else "근사"] for t, c, r in data.get("4h", [])[-30:]]
    state["kis"] = kis_info.get("error") or f"OK {kis_info.get('excd')} {kis_info.get('fetched')}개"
    state["debug_4h_count"] = len(data.get("4h", []))
    state["checked_day"] = datetime.now(KST).strftime("%Y-%m-%d")  # 60일 무활동 정지 방지용(하루 1번 바뀜)
    if os.environ.get("SEND_STATUS") == "true":
        name = {"above": "MACD > 시그널", "below": "MACD < 시그널"}
        lines = ["📊 EWY MACD 알림 설정",
                 "· 지표: MACD(12,26,9) — MACD선이 시그널선을 위로 뚫으면 골든, 아래로 뚫으면 데드크로스",
                 "· 봉: 1시간·4시간(24시간 — 프리·정규·애프터는 야후, 주간거래는 한투 API 실데이터를 매일 쌓아 씀 / 4시간은 KST 10·14·18·22·02·06시 시작), 일·주(정규장 종가)",
                 "· 확인: 평일 15분마다, 마감된 봉만 판정, 새 크로스만 알림",
                 "· 모든 알림은 사실 알림이며 매매 권유가 아닙니다",
                 f"· 한투 주간거래 데이터: {state['kis']} · 최근 1시간봉 35개 중 근사 {sum(1 for x in data.get('1h', [])[-35:] if not x[2])}개",
                 "", "현재 상태"]
        for tf in ("1h", "4h", "1d", "1w"):
            e = state["tf"].get(tf)
            if e:
                lines.append(f"· {TF_NAME[tf]}: {name[e['state']]} ({e['macd']} / {e['signal']}, {e['zero']}) RSI {e['rsi14']} · 봉 {e['bar']}")
        alerts_status = ["\n".join(lines)]
        e1 = state["tf"].get("1h")
        if e1:
            st = datetime.now(KST).replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
            alerts_status.append("[새 형식 미리보기]\n" + format_alert("1h", "골든크로스" if e1["state"] == "above" else "데드크로스", e1, st, st + timedelta(hours=1), datetime.now(KST)))
    else:
        alerts_status = []
    for a in alerts:
        print("알림:", a)
    notify(alerts_status + alerts, state)
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    json.dump(state, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if not alerts:
        print("새 크로스 없음:", {k: v["state"] for k, v in state["tf"].items()})


if __name__ == "__main__":
    main()
