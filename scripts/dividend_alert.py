"""월배당 ETF 분배 일정 알림 (엄마 계좌용, 2종목).

- 498400 KODEX 200타겟위클리커버드콜: 월중배당, 기준일 매월 15일(휴장이면 직전 영업일)
- 0219E0 KODEX 200커버드콜액티브: 월말배당, 기준일 매월 마지막 영업일
- 규칙(삼성자산운용 안내): 분배락일 = 기준일 전 영업일, 마지막 매수일 = 분배락일 전 영업일,
  지급 = 기준일 다음 영업일~7영업일 이내(보통 2영업일 뒤라 그날을 '예정'으로 표시)
- 분배금 액수는 삼성자산운용 Kodex 공지사항('YY.M월_월중배당/월말배당 분배금 공지)에서 읽는다.
- 알림: 배당 전용 텔레그램 봇(Secrets TELEGRAM_DIVIDEND_BOT_TOKEN). 봇에게 /start를 보낸 사람 모두에게 보낸다.
- 사실 안내만 한다. 매매 권유가 아니다.
"""
import json, os, re, urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import holidays

KST = ZoneInfo("Asia/Seoul")
STATE_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "dividend_state.json")
ETFS = [
    {"code": "498400", "name": "KODEX 200타겟위클리커버드콜", "kind": "월중배당"},
    {"code": "0219E0", "name": "KODEX 200커버드콜액티브", "kind": "월말배당"},
]
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"}
WD = "월화수목금토일"
_HOL = holidays.financial_holidays("XKRX", years=range(2025, 2031))


def holdings():
    """Secrets DIVIDEND_HOLDINGS(예: 498400:476,0219E0:1206)에서 보유 수량을 읽는다. 공개 저장소라 파일에 적지 않는다."""
    out = {}
    for part in (os.environ.get("DIVIDEND_HOLDINGS") or "").split(","):
        if ":" in part:
            k, v = part.split(":", 1)
            try:
                out[k.strip()] = int(v.strip())
            except ValueError:
                pass
    return out


def est_amount(code, y, m, amounts):
    """이번 달 공지 금액, 없으면 직전 달 금액(추정)."""
    a = amounts.get(f"{y}-{m:02d}-{code}")
    if a:
        return int(a["amount"].replace(",", "")), False
    py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    a = amounts.get(f"{py}-{pm:02d}-{code}")
    return (int(a["amount"].replace(",", "")), True) if a else (None, None)


def expected_line(code, y, m, amounts):
    qty = holdings().get(code)
    if not qty:
        return None
    per, guess = est_amount(code, y, m, amounts)
    if per is None:
        return f"· 보유 {qty:,}주 — 예상 금액은 분배금 공지 후 계산"
    gross = per * qty
    tag = f"직전 달 {per}원 기준 추정" if guess else f"공지 {per}원 확정"
    return f"· 보유 {qty:,}주 → 예상 입금 {gross:,}원(세전, {tag}) · 전액 과세여도 {int(gross * 0.846):,}원 이상"


def is_bd(d):
    return d.weekday() < 5 and d not in _HOL


def prev_bd(d, n=1):
    while n:
        d -= timedelta(days=1)
        if is_bd(d):
            n -= 1
    return d


def next_bd(d, n=1):
    while n:
        d += timedelta(days=1)
        if is_bd(d):
            n -= 1
    return d


def record_date(kind, y, m):
    if kind == "월중배당":
        d = date(y, m, 15)
    else:
        d = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    while not is_bd(d):
        d -= timedelta(days=1)
    return d


def schedule(etf, y, m):
    rec = record_date(etf["kind"], y, m)
    ex = prev_bd(rec)
    return {"last_buy": prev_bd(ex), "ex": ex, "record": rec, "pay": next_bd(rec, 2)}


def f(d):
    return f"{d.month}/{d.day}({WD[d.weekday()]})"


def month_text(y, m, amounts):
    lines = [f"📅 {m}월 배당 일정"]
    for e in ETFS:
        s = schedule(e, y, m)
        amt = amounts.get(f"{y}-{m:02d}-{e['code']}")
        lines += ["", f"▶ {e['name']} ({e['code']}, {e['kind']})",
                  f"· 마지막 매수일: {f(s['last_buy'])} — 이날까지 사서 갖고 있으면 이번 달 배당 받음",
                  f"· 분배락일: {f(s['ex'])} — 이날 사면 이번 달 배당 없음",
                  f"· 입금 예정: {f(s['pay'])} 무렵 (늦으면 기준일 {f(s['record'])} 후 7영업일 안)",
                  f"· 1주당 분배금: {amt['amount']}원 (분배율 {amt['rate']}%)" if amt else "· 1주당 분배금: 운용사 공지 전 (공지 나오면 알려 드림)"]
        el = expected_line(e["code"], y, m, amounts)
        if el:
            lines.append(el)
    tot, any_guess = 0, False
    for e in ETFS:
        q = holdings().get(e["code"])
        per, guess = est_amount(e["code"], y, m, amounts)
        if q and per:
            tot += q * per
            any_guess = any_guess or guess
    if tot:
        lines.append(f"\n💰 이번 달 예상 합계: {tot:,}원(세전{', 일부 추정' if any_guess else ''})")
    lines.append("\n(일정 안내이며 매매 권유가 아닙니다. 분배금 중 옵션 프리미엄 부분은 비과세라 실제 세금은 15.4%보다 적을 수 있습니다)")
    return "\n".join(lines)


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read().decode("utf-8", "ignore")


def fetch_amounts(y, m, amounts):
    """Kodex 공지사항에서 이번 달 분배금 공지를 찾아 종목별 분배금을 읽는다."""
    found = []
    try:
        import html as _h
        html = _h.unescape(get("https://www.samsungfund.com/etf/lounge/notice.do"))
    except Exception as e:
        print("공지 목록 읽기 실패:", e)
        return found
    tag = f"{y % 100}.{m}월_"  # 제목 앞 따옴표는 HTML에서 &#39; 등으로 바뀌어 있을 수 있어 뺀다
    for e in ETFS:
        key = f"{y}-{m:02d}-{e['code']}"
        if key in amounts:
            continue
        want = tag + e["kind"]
        m_ = None
        for mm in re.finditer(r'notice-view\.do\?no=(\d+)"[^>]*>\s*<h3[^>]*>([^<]+)</h3>', html):
            if want in mm.group(2) and "분배금 공지" in mm.group(2):
                m_ = mm.group(1)
                break
        if os.environ.get("TEST_YM"):
            i = html.find(want)
            print("목록:", len(html), want, i, re.sub(r"\s+", " ", html[max(0, i - 300): i + 200]) if i >= 0 else "", "→ no", m_)
        if not m_:
            continue
        try:
            page = re.sub(r"<[^>]+>", " ", get(f"https://www.samsungfund.com/etf/lounge/notice-view.do?no={m_}"))
            page = re.sub(r"\s+", " ", page)
            r = re.search(re.escape(e["code"]) + r"\s+\S.{0,80}?\s(\d+\.\d+)\s+([\d,]+)\b", page)
            if os.environ.get("TEST_YM"):
                j = page.find(e["code"])
                print("본문:", e["code"], page[j - 50: j + 150] if j >= 0 else "코드 없음")
            if r:
                amounts[key] = {"rate": r.group(1), "amount": r.group(2), "notice": m_}
                found.append(e)
        except Exception as ex:
            print("공지 읽기 실패:", ex)
    return found


def tg(tok, method, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/{method}", data=data,
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=20))


def main():
    tok = os.environ.get("TELEGRAM_DIVIDEND_BOT_TOKEN")
    try:
        st = json.load(open(STATE_FILE, encoding="utf-8"))
    except Exception:
        st = {}
    st.setdefault("chats", [])
    st.setdefault("sent", [])
    st.setdefault("amounts", {})
    today = datetime.now(KST).date()
    y, m = today.year, today.month
    msgs = []  # (대상, 문구) 대상 None이면 전체

    # 새로 /start 한 사람 등록
    new_chats = []
    if tok:
        try:
            for u in tg(tok, "getUpdates").get("result", []):
                msg = u.get("message") or {}
                c = msg.get("chat", {})
                if c.get("type") == "private" and c["id"] not in st["chats"]:
                    st["chats"].append(c["id"])
                    new_chats.append(c["id"])
            if new_chats:
                last = max(u["update_id"] for u in tg(tok, "getUpdates")["result"])
                tg(tok, "getUpdates", {"offset": last + 1})
        except Exception as e:
            print("텔레그램 업데이트 실패:", e)

    if os.environ.get("TEST_YM"):  # 공지 읽기 점검용: 예) 2026-11 → 저장·전송 없이 결과만 출력
        ty, tm = map(int, os.environ["TEST_YM"].split("-"))
        tmp = {}
        fetch_amounts(ty, tm, tmp)
        print("공지 점검:", tmp)
        return
    py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    fetch_amounts(py, pm, st["amounts"])
    fetch_amounts(y, m, st["amounts"])

    def once(key, text):
        if key not in st["sent"]:
            msgs.append((None, text))
            st["sent"].append(key)

    for c in new_chats:
        msgs.append((c, "✅ 월배당 알림이 연결됐습니다.\n498400·0219E0 두 종목의 마지막 매수일·분배금·입금 예정일을 알려 드립니다.\n\n" + month_text(y, m, st["amounts"])))

    if is_bd(today):
        first_bd = next_bd(date(y, m, 1) - timedelta(days=1))
        if today == first_bd:
            once(f"{y}-{m:02d}-month", month_text(y, m, st["amounts"]))
        for e in ETFS:
            s = schedule(e, y, m)
            k = f"{y}-{m:02d}-{e['code']}"
            amt = st["amounts"].get(k)
            amt_t = f"1주당 {amt['amount']}원" if amt else "분배금은 운용사 공지 전"
            if today == prev_bd(s["last_buy"]):
                once(k + "-d1", f"🔔 내일 {f(s['last_buy'])}이 {e['name']} 이번 달 배당 마지막 매수일입니다.\n({amt_t}, 입금 {f(s['pay'])} 무렵 예정)")
            if today == s["last_buy"]:
                once(k + "-d0", f"🔔 오늘 {f(s['last_buy'])}이 {e['name']} 마지막 매수일입니다. 오늘 장 마감까지 갖고 있으면 이번 달 배당을 받습니다.\n({amt_t})")
            if amt and today <= s["pay"]:
                once(k + "-amt", f"💰 {e['name']} {m}월 분배금이 공지됐습니다: 1주당 {amt['amount']}원 (분배율 {amt['rate']}%)\n입금 {f(s['pay'])} 무렵 예정" + ("\n" + expected_line(e["code"], y, m, st["amounts"]) if expected_line(e["code"], y, m, st["amounts"]) else ""))
            if today == s["pay"]:
                once(k + "-pay", f"💵 오늘 {f(s['pay'])} {e['name']} 분배금 입금 예정일입니다. ({amt_t})" + ("\n" + expected_line(e["code"], y, m, st["amounts"]) if expected_line(e["code"], y, m, st["amounts"]) else "") + f"\n오늘 안 들어오면 며칠 더 걸릴 수 있어요(기준일 후 7영업일 안).")

    if os.environ.get("SEND_PREVIEW") == "true":
        msgs.append((None, month_text(y, m, st["amounts"])))

    for target, text in msgs:
        print("알림:", text.replace("\n", " / ")[:200])
        if not tok:
            continue
        for c in ([target] if target else st["chats"]):
            if target is None and c in new_chats and text.startswith("📅"):
                continue
            try:
                tg(tok, "sendMessage", {"chat_id": c, "text": text})
            except Exception as e:
                print("전송 실패:", e)
    st["sent"] = st["sent"][-200:]
    st["checked"] = today.isoformat()
    json.dump(st, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if not st["chats"]:
        print("아직 봇에게 /start 보낸 사람이 없습니다")


if __name__ == "__main__":
    main()
