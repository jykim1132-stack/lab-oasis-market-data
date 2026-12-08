"""심화 아침 보고용 시장 데이터 수집 (GitHub Actions, 화~토 07:07 KST).
미국·지표: Yahoo Finance(yfinance) / 한국: 네이버 금융 차트 데이터 / 수급: 네이버 금융 투자자별 매매동향.
결과: data/market.json (전체), data/market.md (사람용 요약). 사실·계산만 담는다."""
import json, math, re, urllib.request
from datetime import datetime, timezone, timedelta
import yfinance as yf

KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST)
UA = {"User-Agent": "Mozilla/5.0"}

GROUPS = {
    "us_index": ["SPY", "QQQ", "SOXX", "DIA", "IWM", "EWY"],
    "sectors": ["XLK", "XLC", "XLY", "XLF", "XLV", "XLI", "XLE", "XLB", "XLU", "XLRE", "XLP"],
    "semis_ai": ["NVDA", "AVGO", "MU", "TSM", "AMD", "ASML"],
    "macro": ["KRW=X", "^VIX", "^TNX", "^TYX", "DX-Y.NYB", "GC=F", "CL=F", "BTC-USD", "ETH-USD", "^SOX"],
}
KR = {"069500": "KODEX 200", "005930": "삼성전자", "000660": "SK하이닉스", "KOSPI": "코스피 지수"}
LEV = []  # 개인 종목은 공개 저장소에 두지 않는다

def pct(a, b):
    return None if (a is None or b in (None, 0)) else round((a / b - 1) * 100, 2)

def metrics(dates, closes, highs):
    n = len(closes)
    if n < 22:
        return None
    c = closes[-1]
    sma = lambda k: sum(closes[-k:]) / k if n >= k else None
    gains = [max(closes[i] - closes[i - 1], 0) for i in range(n - 14, n)]
    losses = [max(closes[i - 1] - closes[i], 0) for i in range(n - 14, n)]
    ag, al = sum(gains) / 14, sum(losses) / 14
    rsi = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(n - 20, n)]
    m = sum(rets) / 20
    vol = math.sqrt(sum((r - m) ** 2 for r in rets) / 19) * math.sqrt(252) * 100
    hi = max(highs[-250:])
    s50, s200 = sma(50), sma(200)
    return {"date": dates[-1], "close": round(c, 4), "d1": pct(c, closes[-2]), "d5": pct(c, closes[-6]),
            "d20": pct(c, closes[-21]), "d5_base": dates[-6], "d20_base": dates[-21],
            "vs_sma50": pct(c, s50), "vs_sma200": pct(c, s200), "high_52w": round(hi, 4),
            "vs_52w_high": pct(c, hi), "rsi14": round(rsi, 1), "vol20_ann": round(vol, 1),
            "low20": round(min(closes[-20:]), 4), "high20": round(max(closes[-20:]), 4)}

def yahoo_all():
    out, errors = {}, []
    tickers = [t for g in GROUPS.values() for t in g]
    df = yf.download(tickers, period="14mo", interval="1d", auto_adjust=False, group_by="ticker",
                     progress=False, threads=True)
    for t in tickers:
        try:
            d = df[t].dropna(subset=["Close"])
            dates = [x.strftime("%Y-%m-%d") for x in d.index]
            m = metrics(dates, [float(v) for v in d["Close"]], [float(v) for v in d["High"]])
            if m: out[t] = m
            else: errors.append(t)
        except Exception as e:
            errors.append(f"{t}:{e.__class__.__name__}")
    return out, errors

def naver_chart(code):
    u = f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count=260&requestType=0"
    raw = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20).read().decode("euc-kr", "replace")
    rows = [r.split("|") for r in re.findall(r'data="([^"]+)"', raw)]
    today = NOW.strftime("%Y%m%d")
    if rows and rows[-1][0] == today and (NOW.hour, NOW.minute) < (15, 40):
        rows = rows[:-1]  # 장중 미완성 봉 제외
    dates = [f"{r[0][:4]}-{r[0][4:6]}-{r[0][6:]}" for r in rows]
    return metrics(dates, [float(r[4]) for r in rows], [float(r[2]) for r in rows])

def naver_flows():
    """코스피 투자자별 순매수(억원), 최근 5거래일. 실패하면 None."""
    u = "https://finance.naver.com/sise/investorDealTrendDay.naver?bizdate=" + NOW.strftime("%Y%m%d") + "&sosok=01&page=1"
    html = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20).read().decode("euc-kr", "replace")
    out = []
    for tr in re.findall(r"<tr>(.*?)</tr>", html, re.S):
        cells = [re.sub(r"<[^>]+>|\s|&nbsp;", "", c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(cells) >= 4 and re.match(r"\d{2}\.\d{2}\.\d{2}", cells[0]):
            num = lambda s: int(s.replace(",", "")) if re.match(r"^-?[\d,]+$", s) else None
            out.append({"date": "20" + cells[0].replace(".", "-"), "individual": num(cells[1]),
                        "foreign": num(cells[2]), "institution": num(cells[3])})
    return out[:5] or None

def main():
    data = {"collected_at_kst": NOW.strftime("%Y-%m-%d %H:%M"), "groups": GROUPS, "errors": []}
    try:
        data["yahoo"], errs = yahoo_all(); data["errors"] += errs
    except Exception as e:
        data["yahoo"] = {}; data["errors"].append(f"yahoo:{e}")
    data["korea"] = {}
    for code, name in KR.items():
        try:
            m = naver_chart(code); m["name"] = name; data["korea"][code] = m
        except Exception as e:
            data["errors"].append(f"{code}:{e.__class__.__name__}")
    try:
        data["kospi_flows_100m_krw"] = naver_flows()
    except Exception as e:
        data["kospi_flows_100m_krw"] = None; data["errors"].append(f"flows:{e.__class__.__name__}")
    y = data["yahoo"]; lev = []
    for t, u, k in LEV:
        if t in y and u in y and y[u]["d1"] is not None:
            lev.append({"etf": t, "base": u, "x": k, "etf_d1": y[t]["d1"], "target_d1": round(y[u]["d1"] * k, 2),
                        "etf_d20": y[t]["d20"], "base_d20_x": round(y[u]["d20"] * k, 2) if y[u]["d20"] is not None else None})
    data["leverage_check"] = lev
    with open("data/market.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    lines = [f"# 시장 데이터 ({data['collected_at_kst']} KST 수집)", "",
             "| 종목 | 기준일 | 종가 | 하루 | 5일 | 20일 | 50일선 | 200일선 | 52주고점 | RSI | 변동성 |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    f = lambda v: "-" if v is None else f"{v:+.2f}%"
    for g, ts in GROUPS.items():
        for t in ts:
            if t in y:
                m = y[t]; lines.append(f"| {t} | {m['date']} | {m['close']:,.2f} | {f(m['d1'])} | {f(m['d5'])} | {f(m['d20'])} | {f(m['vs_sma50'])} | {f(m['vs_sma200'])} | {f(m['vs_52w_high'])} | {m['rsi14']} | {m['vol20_ann']}% |")
    for code, m in data["korea"].items():
        lines.append(f"| {m['name']} | {m['date']} | {m['close']:,.0f} | {f(m['d1'])} | {f(m['d5'])} | {f(m['d20'])} | {f(m['vs_sma50'])} | {f(m['vs_sma200'])} | {f(m['vs_52w_high'])} | {m['rsi14']} | {m['vol20_ann']}% |")
    lines += ["", f"오류: {', '.join(data['errors']) or '없음'}"]
    with open("data/market.md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines[:8])); print("errors:", data["errors"]); print("flows:", data["kospi_flows_100m_krw"])

if __name__ == "__main__":
    main()
