"""트레이딩뷰 '기술적 분석 요약'(Technical Ratings) 재현.
오실레이터 11개 + 이동평균 15개가 각각 매수(+1)·중립(0)·매도(-1)를 내고,
이동평균 점수 = (매수-매도)/개수, 오실레이터 점수도 같은 방식, 요약 = 두 점수의 평균.
라벨: > 0.5 적극 매수, > 0.1 매수, -0.1~0.1 중립, < -0.1 매도, < -0.5 적극 매도.
공식이 일부 비공개라 트레이딩뷰 화면과 한두 개 차이가 날 수 있다."""
import math


def sma(s, n):
    out = [None] * len(s)
    for i in range(n - 1, len(s)):
        out[i] = sum(s[i - n + 1:i + 1]) / n
    return out


def ema(s, n):
    out = [None] * len(s)
    if len(s) < n:
        return out
    e = sum(s[:n]) / n; out[n - 1] = e; k = 2 / (n + 1)
    for i in range(n, len(s)):
        e = s[i] * k + e * (1 - k); out[i] = e
    return out


def rma(s, n):
    """Wilder 평활 (None 앞부분 건너뜀)."""
    out = [None] * len(s); idx = [i for i, x in enumerate(s) if x is not None]
    if len(idx) < n:
        return out
    st = idx[0]; e = sum(s[st:st + n]) / n; out[st + n - 1] = e
    for i in range(st + n, len(s)):
        e = (e * (n - 1) + s[i]) / n; out[i] = e
    return out


def wma(s, n):
    out = [None] * len(s); w = n * (n + 1) / 2
    for i in range(n - 1, len(s)):
        win = s[i - n + 1:i + 1]
        if None in win:
            continue
        out[i] = sum(x * (j + 1) for j, x in enumerate(win)) / w
    return out


def rsi(c, n=14):
    g = [None] + [max(c[i] - c[i - 1], 0) for i in range(1, len(c))]
    l = [None] + [max(c[i - 1] - c[i], 0) for i in range(1, len(c))]
    ag, al = rma(g, n), rma(l, n)
    return [None if a is None else (100.0 if b == 0 else 100 - 100 / (1 + a / b)) for a, b in zip(ag, al)]


def stoch_k(src_h, src_l, src_c, n):
    out = [None] * len(src_c)
    for i in range(n - 1, len(src_c)):
        wh, wl = src_h[i - n + 1:i + 1], src_l[i - n + 1:i + 1]
        if None in wh or None in wl or src_c[i] is None:
            continue
        hh, ll = max(wh), min(wl)
        out[i] = 50.0 if hh == ll else (src_c[i] - ll) / (hh - ll) * 100
    return out


def sma_n(s, n):
    """None을 건너뛰는 SMA."""
    out = [None] * len(s)
    for i in range(len(s)):
        win = s[max(0, i - n + 1):i + 1]
        if len(win) == n and None not in win:
            out[i] = sum(win) / n
    return out


def _sig(buy, sell):
    return 1 if buy else (-1 if sell else 0)


def rate(o, h, l, c, v):
    """마지막 봉 기준 등급. 봉이 부족한 지표는 빼고 센다."""
    n = len(c); last = c[-1]; ma_sig, osc_sig = {}, {}
    # ---- 이동평균 15개
    for k in (10, 20, 30, 50, 100, 200):
        for name, f in (("SMA", sma), ("EMA", ema)):
            x = f(c, k)[-1]
            if x is not None:
                ma_sig[f"{name}{k}"] = _sig(x < last, x > last)
    if n >= 78:
        hh = lambda k, i: max(h[i - k + 1:i + 1]); ll = lambda k, i: min(l[i - k + 1:i + 1])
        conv = (hh(9, n - 1) + ll(9, n - 1)) / 2; base = (hh(26, n - 1) + ll(26, n - 1)) / 2
        j = n - 1 - 25  # 26봉 앞으로 그려진 선행스팬의 현재값
        la = ((hh(9, j) + ll(9, j)) / 2 + (hh(26, j) + ll(26, j)) / 2) / 2
        lb = (hh(52, j) + ll(52, j)) / 2
        ma_sig["Ichimoku"] = _sig(la > lb and base < last and conv > base and last > la,
                                  la < lb and base > last and conv < base and last < la)
    if v and sum(v[-20:]) > 0:
        vw = sum(a * b for a, b in zip(c[-20:], v[-20:])) / sum(v[-20:])
        ma_sig["VWMA20"] = _sig(vw < last, vw > last)
    hm = wma([None if a is None or b is None else 2 * a - b for a, b in zip(wma(c, 4), wma(c, 9))], 3)[-1]
    if hm is not None:
        ma_sig["HMA9"] = _sig(hm < last, hm > last)
    # ---- 오실레이터 11개
    s50 = sma(c, 50)[-1]; up = s50 is not None and last > s50; dn = s50 is not None and last < s50
    r = rsi(c, 14)
    if r[-2] is not None:
        osc_sig["RSI14"] = _sig(r[-1] < 30 and r[-1] > r[-2], r[-1] > 70 and r[-1] < r[-2])
    k = sma_n(stoch_k(h, l, c, 14), 3); d = sma_n(k, 3)
    if d[-1] is not None:
        xu = k[-1] > d[-1] and k[-2] <= d[-2]; xd = k[-1] < d[-1] and k[-2] >= d[-2]  # 교차한 봉에서만 신호
        osc_sig["Stoch"] = _sig(k[-1] < 20 and d[-1] < 20 and xu, k[-1] > 80 and d[-1] > 80 and xd)
    tp = [(a + b + x) / 3 for a, b, x in zip(h, l, c)]
    def cci(i):
        w = tp[i - 19:i + 1]; m = sum(w) / 20; md = sum(abs(x - m) for x in w) / 20
        return 0 if md == 0 else (tp[i] - m) / (0.015 * md)
    if n >= 21:
        c0, c1 = cci(n - 1), cci(n - 2)
        osc_sig["CCI20"] = _sig(c0 < -100 and c0 > c1, c0 > 100 and c0 < c1)
    if n >= 40:
        tr = [None] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, n)]
        pdm = [None] + [(h[i] - h[i - 1]) if (h[i] - h[i - 1]) > (l[i - 1] - l[i]) and (h[i] - h[i - 1]) > 0 else 0 for i in range(1, n)]
        ndm = [None] + [(l[i - 1] - l[i]) if (l[i - 1] - l[i]) > (h[i] - h[i - 1]) and (l[i - 1] - l[i]) > 0 else 0 for i in range(1, n)]
        atr, sp, sn = rma(tr, 14), rma(pdm, 14), rma(ndm, 14)
        pdi = [None if a is None or not t else 100 * a / t for a, t in zip(sp, atr)]
        ndi = [None if a is None or not t else 100 * a / t for a, t in zip(sn, atr)]
        dx = [None if a is None or (a + b) == 0 else 100 * abs(a - b) / (a + b) for a, b in zip(pdi, ndi)]
        adx = rma(dx, 14)
        if adx[-1] is not None:
            osc_sig["ADX14"] = _sig(adx[-1] > 20 and pdi[-2] < ndi[-2] and pdi[-1] > ndi[-1],
                                    adx[-1] > 20 and pdi[-2] > ndi[-2] and pdi[-1] < ndi[-1])
    med = [(a + b) / 2 for a, b in zip(h, l)]
    ao = [None if a is None or b is None else a - b for a, b in zip(sma(med, 5), sma(med, 34))]
    if ao[-3] is not None:
        a0, a1, a2 = ao[-1], ao[-2], ao[-3]
        osc_sig["AO"] = _sig((a0 > 0 and a1 < 0) or (a0 > 0 and a1 > 0 and a0 > a1 and a2 > a1),
                             (a0 < 0 and a1 > 0) or (a0 < 0 and a1 < 0 and a0 < a1 and a2 < a1))
    if n >= 12:
        m0, m1 = c[-1] - c[-11], c[-2] - c[-12]
        osc_sig["Mom10"] = _sig(m0 > m1, m0 < m1)
    e12, e26 = ema(c, 12), ema(c, 26)
    mac = [None if a is None or b is None else a - b for a, b in zip(e12, e26)]
    sg = ema([x for x in mac if x is not None], 9)
    if sg and sg[-1] is not None:
        osc_sig["MACD"] = _sig(mac[-1] > sg[-1], mac[-1] < sg[-1])
    sk = sma_n(stoch_k(r, r, r, 14), 3); sd = sma_n(sk, 3)
    if sd[-1] is not None:
        xu = sk[-1] > sd[-1] and sk[-2] <= sd[-2]; xd = sk[-1] < sd[-1] and sk[-2] >= sd[-2]
        osc_sig["StochRSI"] = _sig(dn and sk[-1] < 20 and sd[-1] < 20 and xu, up and sk[-1] > 80 and sd[-1] > 80 and xd)
    if n >= 15:
        def wr(i):
            hh_, ll_ = max(h[i - 13:i + 1]), min(l[i - 13:i + 1])
            return -50 if hh_ == ll_ else (hh_ - c[i]) / (hh_ - ll_) * -100
        w0, w1 = wr(n - 1), wr(n - 2)
        osc_sig["W%R14"] = _sig(w0 < -80 and w0 > w1, w0 > -20 and w0 < w1)
    e13 = ema(c, 13)
    if e13[-2] is not None:
        bear0, bear1 = l[-1] - e13[-1], l[-2] - e13[-2]; bull0, bull1 = h[-1] - e13[-1], h[-2] - e13[-2]
        osc_sig["BBPower"] = _sig(up and bear0 < 0 and bear0 > bear1, dn and bull0 > 0 and bull0 < bull1)
    if n >= 30:
        bp = [None] + [c[i] - min(l[i], c[i - 1]) for i in range(1, n)]
        tr2 = [None] + [max(h[i], c[i - 1]) - min(l[i], c[i - 1]) for i in range(1, n)]
        av = lambda k: sum(bp[-k:]) / sum(tr2[-k:]) if sum(tr2[-k:]) else 0
        uo = 100 * (4 * av(7) + 2 * av(14) + av(28)) / 7
        osc_sig["UO"] = _sig(uo > 70, uo < 30)
    return summarize(ma_sig, osc_sig)


def label(x):
    return ("적극 매수" if x > 0.5 else "매수" if x > 0.1 else "적극 매도" if x < -0.5 else "매도" if x < -0.1 else "중립")


def counts(sig):
    vals = list(sig.values())
    return {"sell": vals.count(-1), "neutral": vals.count(0), "buy": vals.count(1)}


def score(sig):
    return 0 if not sig else sum(sig.values()) / len(sig)


def summarize(ma_sig, osc_sig):
    ms, os_ = score(ma_sig), score(osc_sig); tot = (ms + os_) / 2
    cm, co = counts(ma_sig), counts(osc_sig)
    return {"summary": {"label": label(tot), "score": round(tot, 3), **{k: cm[k] + co[k] for k in cm}},
            "oscillators": {"label": label(os_), "score": round(os_, 3), **co, "detail": osc_sig},
            "moving_averages": {"label": label(ms), "score": round(ms, 3), **cm, "detail": ma_sig}}


def resample(rows, key):
    """rows: [(stamp, o, h, l, c, v)] 시간순. key(stamp)가 같은 봉끼리 합친다."""
    out = []
    for st, o, h, l, c, v in rows:
        k = key(st)
        if out and out[-1][0] == k:
            _, oo, hh, ll, _, vv = out[-1]; out[-1] = (k, oo, max(hh, h), min(ll, l), c, vv + v)
        else:
            out.append((k, o, h, l, c, v))
    return out
