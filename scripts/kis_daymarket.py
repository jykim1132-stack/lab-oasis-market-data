"""한국투자증권(KIS) Open API로 EWY 주간거래(블루오션, 20:00~04:00 ET) 10분봉을 받아 쌓는다.

- KIS는 해외 분봉을 하루치 정도만 주므로, 실행할 때마다 받아서 data/ewy_daymarket.json에 합쳐 둔다(최근 90일).
- 시세 조회만 한다. 주문·계좌 API는 쓰지 않는다.
- 접근토큰은 하루짜리라 매번 새로 받지 않고 Actions 캐시에 둔다. 캐시는 APP Secret으로 암호화해 둔다
  (공개 저장소라 포크 PR이 캐시를 읽을 수 있어도 Secret 없이는 못 푼다).
- 키(KIS_APP_KEY, KIS_APP_SECRET)는 GitHub Secrets에서만 읽는다. 로그에 찍지 않는다.
"""
import base64, hashlib, json, os, urllib.parse, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
KST = ZoneInfo("Asia/Seoul")
BASE = "https://openapi.koreainvestment.com:9443"
STORE = os.path.join(os.path.dirname(__file__), "..", "data", "ewy_daymarket.json")
TOKEN_FILE = os.path.expanduser(os.environ.get("KIS_TOKEN_FILE", "~/.cache/kis/token.enc"))


def _xor(data, secret):
    key = hashlib.sha256(secret.encode()).digest()
    stream, i = b"", 0
    while len(stream) < len(data):
        stream += hashlib.sha256(key + i.to_bytes(4, "big")).digest()
        i += 1
    return bytes(a ^ b for a, b in zip(data, stream))


def _post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json; charset=utf-8"})
    return json.load(urllib.request.urlopen(req, timeout=20))


def token(app_key, app_secret):
    """캐시된 토큰이 1시간 넘게 남았으면 그대로 쓰고, 아니면 새로 받는다. (토큰, 새로받음여부)"""
    try:
        raw = _xor(base64.b64decode(open(TOKEN_FILE, "rb").read()), app_secret)
        c = json.loads(raw)
        if c.get("key") == hashlib.sha256(app_key.encode()).hexdigest()[:12] and \
                datetime.fromisoformat(c["exp"]) - datetime.now(KST) > timedelta(hours=1):
            return c["token"], False
    except Exception:
        pass
    r = _post("/oauth2/tokenP", {"grant_type": "client_credentials", "appkey": app_key, "appsecret": app_secret})
    tok = r["access_token"]
    exp = datetime.strptime(r["access_token_token_expired"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    payload = json.dumps({"token": tok, "exp": exp.isoformat(),
                          "key": hashlib.sha256(app_key.encode()).hexdigest()[:12]}).encode()
    open(TOKEN_FILE, "wb").write(base64.b64encode(_xor(payload, app_secret)))
    return tok, True


def minute_bars(tok, app_key, app_secret, excd, symb="EWY", nmin=10):
    q = urllib.parse.urlencode({"AUTH": "", "EXCD": excd, "SYMB": symb, "NMIN": str(nmin), "PINC": "1",
                                "NEXT": "", "NREC": "120", "FILL": "", "KEYB": ""})
    req = urllib.request.Request(
        f"{BASE}/uapi/overseas-price/v1/quotations/inquire-time-itemchartprice?{q}",
        headers={"content-type": "application/json; charset=utf-8", "authorization": f"Bearer {tok}",
                 "appkey": app_key, "appsecret": app_secret, "tr_id": "HHDFS76950200", "custtype": "P"})
    r = json.load(urllib.request.urlopen(req, timeout=20))
    if r.get("rt_cd") != "0":
        raise RuntimeError(f"KIS {excd}: {r.get('msg_cd')} {r.get('msg1')}")
    out = []
    for b in r.get("output2") or []:
        try:
            ts = datetime.strptime(b["kymd"] + b["khms"], "%Y%m%d%H%M%S").replace(tzinfo=KST).astimezone(ET)
            out.append((ts, float(b["last"])))
        except (KeyError, ValueError):
            continue
    return out


def is_day_session(ts_et):
    """주간거래 시간(일~목 20:00 ET ~ 다음날 04:00 ET)인지."""
    h = ts_et.hour
    if h >= 20:
        return ts_et.weekday() in (6, 0, 1, 2, 3)  # 일~목 밤
    if h < 4:
        return ts_et.weekday() in (0, 1, 2, 3, 4)  # 월~금 새벽
    return False


def update():
    """KIS에서 받아 저장소에 합치고, {ET 시각: 종가} 사전을 돌려준다. 실패해도 쌓아 둔 데이터는 돌려준다."""
    try:
        store = json.load(open(STORE, encoding="utf-8"))
    except Exception:
        store = {"note": "EWY 주간거래(블루오션) 10분봉 종가, 키는 봉 시각(ET, KIS 표기 그대로)", "bars": {}}
    info = {"ok": False, "new_token": False, "added": 0}
    key, sec = os.environ.get("KIS_APP_KEY"), os.environ.get("KIS_APP_SECRET")
    if key and sec:
        try:
            tok, info["new_token"] = token(key, sec)
            rows, used = [], None
            for excd in ("BAA", "BAY"):  # 아멕스(NYSE Arca) 주간거래, 안 되면 뉴욕 주간거래
                rows = minute_bars(tok, key, sec, excd)
                if any(is_day_session(t) for t, _ in rows):
                    used = excd
                    break
            for t, c in rows:
                if is_day_session(t):
                    k = t.isoformat()
                    if k not in store["bars"]:
                        info["added"] += 1
                    store["bars"][k] = c
            info.update(ok=True, excd=used, fetched=len(rows))
            if rows:
                info["range"] = [min(rows)[0].astimezone(KST).strftime("%m/%d %H:%M"),
                                 max(rows)[0].astimezone(KST).strftime("%m/%d %H:%M")]
        except Exception as e:
            info["error"] = str(e)[:200]
    else:
        info["error"] = "KIS 키 없음"
    cutoff = datetime.now(ET) - timedelta(days=90)
    store["bars"] = {k: v for k, v in sorted(store["bars"].items()) if datetime.fromisoformat(k) >= cutoff}
    store["last_fetch"] = {**info, "at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")}
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    json.dump(store, open(STORE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        open(gh_out, "a").write(f"kis_new_token={'true' if info['new_token'] else 'false'}\n")
    print("KIS 주간거래:", {k: v for k, v in info.items() if k != "new_token"})
    return {datetime.fromisoformat(k): v for k, v in store["bars"].items()}, info


if __name__ == "__main__":
    update()
