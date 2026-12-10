# 兵庫県 会議録検索システム: 「参照元(Referer)・User-Agent・Cookie が無いと発言のURLが開けないか」の確認用(読むだけ・本文は保存しない)
# 背景: AIの読み取り経路では、発言のURLが「ERROR:パラメータの形式が正しくありません。」になる。原因の切り分けをする。
# 守ること: 1件ごとに5秒空ける / 取得は十数件 / 本文は保存しない
import datetime
import html as htmllib
import http.cookiejar
import pathlib
import re
import sys
import time
import urllib.request

BASE = "https://www.kensakusystem.jp/hyogopref/"
INDEX = BASE + "index.html"
SEE = BASE + "cgi-bin3/See.exe?Code=%s"
CODE = "rpo2cq1zucjm5gwgk4"
UA_ID = "kaigiroku-lab-probe/1.0 (civic data research, low rate; https://github.com/chinjouojisan/hyogo-kaigiroku-lab)"
UA_BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
ERR = "パラメータの形式が正しくありません"
ERR2 = "議会名が登録されていません"
OUT = pathlib.Path("probe_out")
OUT.mkdir(exist_ok=True)
LINES = []


def rep(s=""):
    print(s, flush=True)
    LINES.append(s)


def visible(t):
    return htmllib.unescape(re.sub(r"<[^>]+>", "", t))


def get(url, ua=UA_ID, referer=None, opener=None, extra=None):
    time.sleep(5)
    headers = {"User-Agent": ua}
    if referer:
        headers["Referer"] = referer
    if extra:
        headers.update(extra)
    req = urllib.request.Request(url, headers=headers)
    try:
        r = (opener.open(req, timeout=120) if opener else urllib.request.urlopen(req, timeout=120))
        raw = r.read()
        status = r.status
    except Exception as e:
        return None, "失敗: %s" % e
    try:
        t = raw.decode("utf-8")
    except UnicodeDecodeError:
        t = raw.decode("cp932", errors="replace")
    v = visible(t)
    bad = ERR in v or ERR2 in v
    msg = "HTTP %s / 表示される文字 %d文字 / エラー表示: %s" % (status, len(v), bad)
    if len(v) < 120:
        msg += " / 表示: " + v.strip()[:80]
    return t, msg


def main():
    rep("# 参照元・UA・Cookie の切り分け")
    rep("実行: %s UTC / 本文は保存していません" % datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"))
    day, pos = "R070225A", "7655"
    u_dash = BASE + "cgi-bin3/GetText3.exe?%s/%s/%s/10/1/-/0/0" % (CODE, day, pos)
    u_dbl = BASE + "cgi-bin3/GetText3.exe?%s/%s/%s/10/1//0/0" % (CODE, day, pos)
    rep("- 試すURL(空の項目を - にしたもの): " + u_dash)
    rep("- 試すURL(空の項目のまま): " + u_dbl)
    rep("")
    base, q = u_dash.split("?", 1)
    q_enc = q.replace("/", "%2F")
    cases = [
        ("A 基準(そのままの形)", dict(url=u_dash)),
        ("E 空の項目のまま(//)", dict(url=u_dbl)),
        ("H スラッシュを %2F にした形", dict(url=base + "?" + q_enc)),
        ("I スラッシュを %2F にして、末尾に = を付けた形", dict(url=base + "?" + q_enc + "=")),
        ("J そのままの形の末尾に = を付けた形", dict(url=u_dash + "=")),
        ("K 項目名つきの形(Code=…&fileName=…&startPos=…)", dict(url=base + "?Code=%s&fileName=%s&startPos=%s" % (CODE, day, pos))),
    ]
    results = {}
    for name, kw in cases:
        t, msg = get(**kw)
        results[name[0]] = (t is not None) and (ERR not in visible(t)) and (ERR2 not in visible(t))
        rep("- %s: %s" % (name, msg))
    rep("")
    rep("## 読み方")
    if results.get("A") and not results.get("H") and not results.get("I"):
        rep("- 県のシステムは、スラッシュが %2F に変えられた形を受け付けません。URLを組み立て直す(クエリとして再構成する)読み取りの道具は、この形を作ってしまい、失敗します。これが、Claude側の失敗の原因である可能性が高いです。")
    elif results.get("H") or results.get("I"):
        rep("- %2F の形でも通ります。Claude側の失敗は、別の原因です(別の書き換えなど)。")
    else:
        rep("- 基準(A)が失敗しました。時間をおいて再実行してください。")
    if results.get("K"):
        rep("- 項目名つきの形(K)で通ります。この形なら、読み取りの道具を通る可能性があります。")
    rep("結果(通ったか): %s" % results)


try:
    main()
finally:
    (OUT / "refcheck.md").write_text("\n".join(LINES) + "\n", encoding="utf-8")
