"""KODEX 200(069500) 일봉을 네이버 금융 차트 데이터에서 받아 data/에 저장한다.
랩오아시스 '주식 동향 아침 보고'가 07:51에 이 파일을 읽는다."""
import json, re, sys, urllib.request
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
CODE = "069500"
URL = f"https://fchart.stock.naver.com/sise.nhn?symbol={CODE}&timeframe=day&count=260&requestType=0"

def main():
    now = datetime.now(KST)
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    raw = urllib.request.urlopen(req, timeout=20).read().decode("euc-kr", "replace")
    rows = re.findall(r'data="([^"]+)"', raw)
    if len(rows) < 30:
        print("rows too few:", len(rows)); sys.exit(1)
    bars = []
    for r in rows:
        d, o, h, l, c, v = r.split("|")
        bars.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "open": float(o), "high": float(h),
                     "low": float(l), "close": float(c), "volume": int(v)})
    # 한국장(09:00~15:30) 중이면 오늘 봉은 미완성이므로 뺀다
    today = now.strftime("%Y-%m-%d")
    intraday = bars[-1]["date"] == today and (now.hour, now.minute) < (15, 40)
    done = bars[:-1] if intraday else bars
    closes = [b["close"] for b in done]
    last, prev = done[-1], done[-2]
    pct = lambda a, b: round((a / b - 1) * 100, 2)
    sma = lambda n: round(sum(closes[-n:]) / n, 1) if len(closes) >= n else None
    hi52 = max(b["high"] for b in done[-250:])
    out = {
        "code": CODE, "name": "KODEX 200", "source": "네이버 금융 차트 데이터(fchart.stock.naver.com)",
        "collected_at_kst": now.strftime("%Y-%m-%d %H:%M"),
        "base_date": last["date"], "close": last["close"],
        "prev_date": prev["date"], "prev_close": prev["close"],
        "change": round(last["close"] - prev["close"], 1), "change_pct": pct(last["close"], prev["close"]),
        "chg_5d_pct": pct(closes[-1], closes[-6]), "chg_5d_base": done[-6]["date"],
        "chg_20d_pct": pct(closes[-1], closes[-21]), "chg_20d_base": done[-21]["date"],
        "sma50": sma(50), "sma200": sma(200),
        "vs_sma50_pct": pct(last["close"], sma(50)) if sma(50) else None,
        "vs_sma200_pct": pct(last["close"], sma(200)) if sma(200) else None,
        "high_52w": hi52, "vs_52w_high_pct": pct(last["close"], hi52),
        "bars_used": len(done), "intraday_bar_dropped": intraday,
    }
    with open("data/kodex200.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    md = f"""# KODEX 200 (069500) 아침 데이터

- 수집 시각(KST): {out['collected_at_kst']}
- 기준일(직전 거래일 종가): {out['base_date']}
- 종가: {out['close']:,.0f}원 · 하루 {out['change']:+,.0f}원 ({out['change_pct']:+.2f}%, 전일 {out['prev_date']} {out['prev_close']:,.0f}원)
- 5거래일: {out['chg_5d_pct']:+.2f}% ({out['chg_5d_base']} 대비) · 20거래일: {out['chg_20d_pct']:+.2f}% ({out['chg_20d_base']} 대비)
- 50일선 {out['sma50']:,.0f}원 ({out['vs_sma50_pct']:+.2f}%) · 200일선 {out['sma200']:,.0f}원 ({out['vs_sma200_pct']:+.2f}%)
- 52주 최고가 {out['high_52w']:,.0f}원 대비 {out['vs_52w_high_pct']:+.2f}%
- 출처: {out['source']} · 사용한 일봉 {out['bars_used']}개{' · 장중 미완성 봉 제외함' if intraday else ''}
"""
    with open("data/kodex200.md", "w", encoding="utf-8") as f:
        f.write(md)
    print(md)

if __name__ == "__main__":
    main()
