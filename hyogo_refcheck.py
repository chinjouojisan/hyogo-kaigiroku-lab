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
    cases = [
        ("A 基準: 参照元あり・UA=識別用", dict(url=u_dash, referer=INDEX)),
        ("B 参照元なし・UA=識別用", dict(url=u_dash)),
        ("C 参照元なし・UA=ブラウザ風", dict(url=u_dash, ua=UA_BROWSER)),
        ("D 参照元あり・UA=ブラウザ風", dict(url=u_dash, ua=UA_BROWSER, referer=INDEX)),
        ("E 参照元なし・UA=識別用・空の項目のまま(//)", dict(url=u_dbl)),
        ("F 参照元なし・UA=ブラウザ風・Accept付き", dict(url=u_dash, ua=UA_BROWSER, extra={"Accept": "text/html,application/xhtml+xml", "Accept-Language": "ja"})),
    ]
    results = {}
    for name, kw in cases:
        t, msg = get(**kw)
        results[name[0]] = (t is not None) and (ERR not in visible(t)) and (ERR2 not in visible(t))
        rep("- %s: %s" % (name, msg))
    # G: 画面を先に開いて Cookie を受け取ってから、参照元なしで取る
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    get(INDEX, opener=op)
    get(SEE % CODE, opener=op, referer=INDEX)
    rep("- Cookie の名前(値は記録しない): %s" % [c.name for c in jar])
    t, msg = get(u_dash, opener=op)
    results["G"] = (t is not None) and (ERR not in visible(t)) and (ERR2 not in visible(t))
    rep("- G 画面を開いて Cookie を持った状態・参照元なし: %s" % msg)
    rep("")
    rep("## 読み方")
    if results.get("A") and not results.get("B"):
        rep("- 参照元(Referer)が無いと失敗します。AIの読み取りでは参照元を付けられないため、発言のURLを直接AIに読ませる方式は難しいと考えられます。")
    elif results.get("B") and not results.get("C"):
        rep("- UAの違いで結果が変わります(識別用UAは通り、ブラウザ風は通らない)。")
    elif results.get("B") and results.get("C") and results.get("F"):
        rep("- 参照元・UAが無くても通ります。AIの読み取り側の別の事情(URLの書き換えなど)で失敗している可能性があります。")
    elif not results.get("A"):
        rep("- 基準(A)が失敗しました。時間をおいて再実行してください。")
    else:
        rep("- 条件によって結果が割れています。上の各行を見て判断します。")
    rep("結果(通ったか): %s" % results)


try:
    main()
finally:
    (OUT / "refcheck.md").write_text("\n".join(LINES) + "\n", encoding="utf-8")
