"""심화 아침 보고용 시장 데이터 수집 (GitHub Actions, 화~토 07:07 KST).
미국·지표: Yahoo Finance(yfinance) / 한국: 네이버 금융 차트 데이터 / 수급: 네이버 금융 투자자별 매매동향.
결과: data/market.json (전체), data/market.md (사람용 요약). 사실·계산만 담는다."""
import json, math, re, urllib.request
from datetime import datetime, timezone, timedelta
import yfinance as yf
import tv_rating as tvr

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
# 트레이딩뷰식 기술적 분석 요약: 1일은 전 종목, 1주·4시간은 아래 종목만
TV_CORE = ["^GSPC", "^NDX"] + GROUPS["us_index"] + GROUPS["semis_ai"]  # S&P500·나스닥100 지수 포함
TV_KR_YF = {"069500": "069500.KS", "005930": "005930.KS", "000660": "000660.KS", "KOSPI": "^KS11"}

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


def ema(s, n):
    k = 2 / (n + 1); e = s[0]; out = []
    for x in s:
        e = x * k + e * (1 - k); out.append(e)
    return out

def rsi_series(c, p):
    g = [max(c[i] - c[i - 1], 0) for i in range(1, len(c))]
    l = [max(c[i - 1] - c[i], 0) for i in range(1, len(c))]
    ag, al = sum(g[:p]) / p, sum(l[:p]) / p
    out = [None] * p
    out.append(100 - 100 / (1 + ag / al) if al else 100.0)
    for i in range(p, len(g)):
        ag = (ag * (p - 1) + g[i]) / p; al = (al * (p - 1) + l[i]) / p
        out.append(100 - 100 / (1 + ag / al) if al else 100.0)
    return out

def macd_pack(c):
    m = [a - b for a, b in zip(ema(c, 12), ema(c, 26))]; s = ema(m, 9)
    h = [a - b for a, b in zip(m, s)]
    return {"macd": round(m[-1], 3), "signal": round(s[-1], 3), "hist": round(h[-1], 3),
            "hist_last3": [round(x, 3) for x in h[-3:]]}

def rsi_pack(c):
    r14 = rsi_series(c, 14); valid = [x for x in r14[-14:] if x is not None]
    return {"rsi14": round(r14[-1], 2), "rsi14_ma14": round(sum(valid) / len(valid), 2),
            "rsi7": round(rsi_series(c, 7)[-1], 2)}

def vpvr(highs, lows, vols, rows=100, va=0.70):
    """1년 일봉으로 만든 가격대별 거래량(트레이딩뷰 VPVR 근사). 봉의 거래량을 고가~저가에 고르게 나눈다."""
    lo, hi = min(lows), max(highs); step = (hi - lo) / rows; bins = [0.0] * rows
    for h, l, v in zip(highs, lows, vols):
        a = int((l - lo) / step); b = min(int((h - lo) / step), rows - 1)
        for i in range(a, b + 1): bins[i] += v / (b - a + 1)
    poc = max(range(rows), key=lambda i: bins[i]); tot = sum(bins); acc = bins[poc]; up = dn = poc
    while acc < tot * va:
        nu = bins[up + 1] if up + 1 < rows else -1; nd = bins[dn - 1] if dn > 0 else -1
        if nu >= nd: up += 1; acc += nu
        else: dn -= 1; acc += nd
    mid = lambda i: lo + (i + 0.5) * step
    return {"poc": round(mid(poc), 2), "vah": round(lo + (up + 1) * step, 2), "val": round(lo + dn * step, 2)}

def indicators(dates, o, h, l, c, v):
    n = len(c); out = {}
    for k in (20, 60, 120, 200):
        if n >= k: out[f"sma{k}"] = round(sum(c[-k:]) / k, 3)
    m20 = sum(c[-20:]) / 20; sd = (sum((x - m20) ** 2 for x in c[-20:]) / 20) ** 0.5
    out["bb_upper"], out["bb_lower"] = round(m20 + 2 * sd, 3), round(m20 - 2 * sd, 3)
    out["daily"] = {**macd_pack(c), **rsi_pack(c)}
    wk = {}; 
    for d, x in zip(dates, c): wk[datetime.strptime(d, "%Y-%m-%d").strftime("%G-%V")] = x
    wc = list(wk.values())
    if len(wc) >= 40: out["weekly"] = {**macd_pack(wc), **rsi_pack(wc)}
    tr = [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, n)]
    out["atr14"] = round(sum(tr[-14:]) / 14, 3)
    if v and sum(v[-250:]) > 0:
        out["vpvr_1y"] = vpvr(h[-250:], l[-250:], v[-250:])
    return out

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
            if m:
                try:
                    m["ind"] = indicators(dates, [float(x) for x in d["Open"]], [float(x) for x in d["High"]],
                                          [float(x) for x in d["Low"]], [float(x) for x in d["Close"]],
                                          [float(x) for x in d["Volume"]])
                except Exception as e:
                    m["ind_error"] = str(e)
                out[t] = m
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
    m = metrics(dates, [float(r[4]) for r in rows], [float(r[2]) for r in rows])
    m["ind"] = indicators(dates, [float(r[1]) for r in rows], [float(r[2]) for r in rows], [float(r[3]) for r in rows],
                          [float(r[4]) for r in rows], [float(r[5]) for r in rows])
    return m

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

def _rate_df(d):
    d = d.dropna(subset=["Close"])
    col = lambda k: [float(x) for x in d[k]]
    vol = col("Volume") if "Volume" in d else []
    return tvr.rate(col("Open"), col("High"), col("Low"), col("Close"), vol)

def _slim(r):
    return {k: {x: y for x, y in v.items() if x != "detail"} | ({"detail": v["detail"]} if "detail" in v else {}) for k, v in r.items()}

def tv_ratings(data):
    """트레이딩뷰 '기술적 분석 요약' 재현값. 2026-12-08 EWY 1일봉으로 화면과 일치 확인(9·9·8 / 1·8·2 / 8·1·6)."""
    out, errs = {}, []
    all_t = ["^GSPC", "^NDX"] + [t for g in GROUPS.values() for t in g]
    try:
        dd = yf.download(all_t, period="14mo", interval="1d", auto_adjust=False, group_by="ticker", progress=False, threads=True)
        for t in all_t:
            try: out.setdefault(t, {})["1D"] = _slim(_rate_df(dd[t]))
            except Exception as e: errs.append(f"tv1D:{t}:{e.__class__.__name__}")
    except Exception as e: errs.append(f"tv1D:{e}")
    core = TV_CORE + list(TV_KR_YF.values()); back = {v: k for k, v in TV_KR_YF.items()}
    # 종목을 하나씩 받는다(여러 거래소를 한 번에 받으면 한국 종목 값이 섞이는 문제가 있었음, 2026-12-09)
    for t in core:
        key = back.get(t, t)
        try:
            wk = yf.download(t, period="6y", interval="1wk", auto_adjust=False, progress=False, multi_level_index=False)
            out.setdefault(key, {})["1W"] = _slim(_rate_df(wk))
        except Exception as e: errs.append(f"tv1W:{t}:{e.__class__.__name__}")
        try:
            d = yf.download(t, period="730d", interval="1h", auto_adjust=False, progress=False, multi_level_index=False).dropna(subset=["Close"])
            out.setdefault(key, {})["1H"] = _slim(_rate_df(d))  # 1시간봉: 받은 그대로
            kr = t.endswith(".KS") or t == "^KS11"
            idx = d.index.tz_convert("Asia/Seoul" if kr else "America/New_York")
            split = (13, 0) if kr else (13, 30)  # 트레이딩뷰 4시간봉: 개장~4시간, 나머지
            rows = [((x.date(), (x.hour, x.minute) >= split), float(a), float(b), float(c_), float(e), float(f) if f == f else 0.0)
                    for x, a, b, c_, e, f in zip(idx, d["Open"], d["High"], d["Low"], d["Close"], d["Volume"])]
            bars = tvr.resample(rows, lambda k: k)
            cols = list(zip(*[b[1:] for b in bars]))
            out.setdefault(key, {})["4H"] = _slim(tvr.rate(*[list(x) for x in cols]))
        except Exception as e: errs.append(f"tv4H:{t}:{e.__class__.__name__}")
    g = lambda k: (out.get(k, {}).get("4H") or {}).get("detail")
    if g("000660") and g("000660") == g("069500"):
        errs.append("tv:KR_4H_same_as_KODEX(check)")
    for code in KR:
        try:
            u = f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count=300&requestType=0"
            raw = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20).read().decode("euc-kr", "replace")
            rows = [r.split("|") for r in re.findall(r'data="([^"]+)"', raw)]
            if rows and rows[-1][0] == NOW.strftime("%Y%m%d") and (NOW.hour, NOW.minute) < (15, 40): rows = rows[:-1]
            cols = [[float(r[i]) for r in rows] for i in range(1, 6)]
            out.setdefault(code, {})["1D"] = _slim(tvr.rate(*cols))
        except Exception as e: errs.append(f"tv1D:{code}:{e.__class__.__name__}")
    data["tv_rating"] = out; data["errors"] += errs
    return out

def tv_lines(data):
    em = {"적극 매수": "🔵🔵", "매수": "🔵", "중립": "⚪", "매도": "🔴", "적극 매도": "🔴🔴"}
    cell = lambda r: f"{em[r['label']]} {r['label']} ({r['sell']}·{r['neutral']}·{r['buy']})"
    lines = ["", "## 기술적 분석 요약 (트레이딩뷰 방식 재현, 괄호 = 매도·중립·매수 개수)", "",
             "| 종목 | 기간 | 요약 | 오실레이터 | 이동평균 |", "|---|---|---|---|---|"]
    names = {**{c: KR[c] for c in KR}, "^GSPC": "S&P 500", "^NDX": "나스닥 100"}
    for t, tf in data.get("tv_rating", {}).items():
        for k in ("1H", "4H", "1D", "1W"):
            if k in tf:
                r = tf[k]; kn = {"1H": "1시간", "1D": "1일", "4H": "4시간", "1W": "1주"}[k]
                lines.append(f"| {names.get(t, t)} | {kn} | {cell(r['summary'])} | {cell(r['oscillators'])} | {cell(r['moving_averages'])} |")
    return lines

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
    try:
        tv_ratings(data)
    except Exception as e:
        data["errors"].append(f"tv:{e}")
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
    lines += tv_lines(data)
    lines += ["", f"오류: {', '.join(data['errors']) or '없음'}"]
    with open("data/market.md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines[:8])); print("errors:", data["errors"]); print("flows:", data["kospi_flows_100m_krw"])

if __name__ == "__main__":
    main()
