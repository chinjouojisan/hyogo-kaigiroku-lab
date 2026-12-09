# 兵庫県議会 会議録検索システムの調査用スクリプト(読むだけ・本文は保存しない)
# 使い方: python hyogo_probe.py [--year "令和 7年"]
# 調べること: robots.txt / 画面の構造(年・会議・会議日) / 1日ぶんの発言の取れ方 /
#             文字コード / 発言者の呼び名 / リンクの安定性(Codeが変わるか、発言位置で開けるか)
# 守ること: 1件ごとに5秒空ける / 取得は最大80件 / robots.txtで禁止なら停止 / CAPTCHAがあれば停止 / 3回続けて失敗したら停止
# 保存するもの: probe_out/report.md(構造の記録)と、画面の骨組み(議事録ではない部分)のHTML。会議録の本文は保存しない。
import argparse
import datetime
import pathlib
import re
import sys
import time
import traceback
import urllib.request
from collections import Counter
from urllib.parse import urlencode, urljoin
from urllib.robotparser import RobotFileParser

HOST = "https://www.kensakusystem.jp/"
BASE = HOST + "hyogopref/"
INDEX = BASE + "index.html"
ROBOTS = HOST + "robots.txt"
UA = "kaigiroku-lab-probe/1.0 (civic data research, low rate; https://github.com/chinjouojisan/hyogo-kaigiroku-lab)"
WAIT = 5
MAX_REQUESTS = 80

ap = argparse.ArgumentParser()
ap.add_argument("--year", default="", help="調べる年の表記(例: 令和 7年)。空なら自動")
args = ap.parse_args()

OUT = pathlib.Path("probe_out")
OUT.mkdir(exist_ok=True)
REPORT = []
REQUESTS = 0
ERRORS_IN_ROW = 0
CGI = BASE + "cgi-bin3/"
CODE = ""


def rep(s=""):
    print(s, flush=True)
    REPORT.append(s)


def finish(code):
    (OUT / "report.md").write_text("\n".join(REPORT) + "\n", encoding="utf-8")
    sys.exit(code)


def decode(data):
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp932", errors="replace"), "cp932"


rp = RobotFileParser()


def request(url, data=None, referer=INDEX):
    """成功すれば (本文, 情報) 、失敗すれば (None, 情報)。"""
    global REQUESTS, ERRORS_IN_ROW
    if REQUESTS >= MAX_REQUESTS:
        rep("取得件数の上限に達したため、ここで終了します")
        finish(0)
    if rp.mtime() and not rp.can_fetch(UA, url):
        rep("robots.txt で禁止されているため停止: " + url)
        finish(1)
    REQUESTS += 1
    time.sleep(WAIT)
    headers = {"User-Agent": UA, "Referer": referer}
    body = None
    if data is not None:
        body = urlencode(data, encoding="cp932").encode("ascii")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=headers)
    info = {"url": url}
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            raw = r.read()
            info["status"] = r.status
            info["final_url"] = r.geturl()
            info["content_type"] = r.headers.get("Content-Type", "")
    except Exception as e:
        ERRORS_IN_ROW += 1
        rep("ERROR %s: %s" % (e, url))
        info["error"] = str(e)
        if ERRORS_IN_ROW >= 3:
            rep("3回続けて失敗したため停止")
            finish(1)
        return None, info
    ERRORS_IN_ROW = 0
    text, enc = decode(raw)
    info["encoding"] = enc
    info["bytes"] = len(raw)
    if "captcha" in text.lower():
        rep("CAPTCHA らしき記述があるため停止")
        finish(1)
    return text, info


def save_html(name, text, limit=300000):
    (OUT / name).write_text(text[:limit], encoding="utf-8")


def treedepths(page):
    """画面の中の「開く先」の名前を、重複なしで順に返す。加古川の形(treedepth.value=)と、兵庫県の形(data-depth=)の両方。"""
    out = []
    for v in re.findall(r"treedepth\.value\s*=\s*'([^']*)'", page) + re.findall(r'data-depth="([^"]*)"', page):
        if v not in out:
            out.append(v)
    return out


def day_links(page):
    """会議日・書類へのリンク(fileName と表示名)。startPos=0 が付く形(加古川)も、付かない形(兵庫県)も拾う。"""
    out, seen = [], set()
    for fn, inner in re.findall(r"fileName=([A-Za-z0-9_.]+?)(?:&(?:amp;)?startPos=0)?[\"'][^>]*>(.*?)</A>", page, re.S | re.I):
        if fn in seen:
            continue
        seen.add(fn)
        out.append((fn, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", inner)).strip()))
    return out


def see_post(depth):
    t, _ = request(CGI + "See.exe", data=[("Code", CODE), ("treedepth", depth), ("page", ""), ("fileName", "")], referer=CGI + "See.exe")
    return t


ERA = {"昭和": 0, "平成": 1, "令和": 2}


def label_key(v):
    m = re.fullmatch(r"(昭和|平成|令和)\s*(\d+|元)年", v.strip())
    if not m:
        return None
    return (ERA[m.group(1)], 1 if m.group(2) == "元" else int(m.group(2)))


def count_speeches(text):
    return len(re.findall(r"^○", text, re.M))


def probe_day(fn, tag):
    """1日ぶんを取得して、構造の記録だけを残す(本文は保存しない)。"""
    rep("")
    rep("### 会議日の取得テスト: %s (%s)" % (fn, tag))
    frame, info = request(CGI + "ResultFrame.exe?Code=%s&fileName=%s&startPos=0" % (CODE, fn))
    rep("- ResultFrame: %s" % info)
    if frame is None:
        return
    save_html("frame_%s.html" % tag, frame, 50000)
    srcs = re.findall(r"""<FRAME[^>]+SRC=["']([^"']+)["']""", frame, re.I)
    rep("- フレームのURL: %s" % srcs)
    sp = next((s for s in srcs if "r_Speakers" in s), None)
    if not sp:
        rep("- 発言者一覧のフレームが見つかりません(構造が加古川と違う可能性)")
        return
    page, info = request(urljoin(CGI, sp))
    rep("- 発言者一覧: %s" % info)
    if page is None:
        return
    save_html("speakers_%s.html" % tag, page, 80000)
    pos = re.findall(r"""name=["']?downloadPos["']?\s+value=["']?(\d+)["']?""", page, re.I)
    rep("- 発言位置(downloadPos)の数: %d" % len(pos))
    if not pos:
        return

    def post(chunk):
        return request(CGI + "GetPerson.exe", data=[("Code", CODE), ("fileName", fn)] + [("downloadPos", p) for p in chunk])

    text, info = post(pos)
    rep("- GetPerson(まとめて): %s" % info)
    if text is None or count_speeches(text) < 0.7 * len(pos):
        rep("- まとめての取得が不十分(%s/%d)。60件ずつに分けます" % (count_speeches(text) if text else "失敗", len(pos)))
        parts = []
        for i in range(0, len(pos), 60):
            t, _ = post(pos[i:i + 60])
            if t is None:
                return
            parts.append(t)
        text = "\n".join(parts)
    n = count_speeches(text)
    rep("- 本文: %d文字 / 「○」の発言 %d件 / 発言位置 %d件" % (len(text), n, len(pos)))
    lines = text.split("\n")
    rep("- 先頭の2行(開催日・会議名の見出し): %s" % [l[:60] for l in lines[:2]])
    labels = Counter()
    for m in re.finditer(r"^○([^（(　 \n]{1,20})", text, re.M):
        labels[m.group(1)] += 1
    rep("- 発言者の呼び名の種類(先頭の語・件数、上位25): %s" % labels.most_common(25))
    marks = Counter(re.findall(r"^([○◎◆●◇△▲□■]+)", text, re.M))
    rep("- 行頭の記号の種類: %s" % dict(marks))
    return pos


def main():
    global CODE, CGI
    rep("# 兵庫県議会 会議録検索システム 調査レポート")
    rep("実行: %s UTC / 本文は保存していません" % datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"))

    # 1. robots.txt
    rep("")
    rep("## 1. robots.txt")
    rtxt, info = request(ROBOTS)
    rep("- 取得: %s" % info)
    if rtxt is not None:
        rep("```")
        rep(rtxt[:3000])
        rep("```")
        rp.parse(rtxt.splitlines())
        rp.modified()
    else:
        rep("- 取得できませんでした。許可として扱います(404などの場合)")
        rp.allow_all = True
        rp.modified()
    for u in (INDEX, BASE + "cgi-bin3/See.exe"):
        rep("- can_fetch(%s): %s" % (u, rp.can_fetch(UA, u)))
        if not rp.can_fetch(UA, u):
            rep("robots.txt で禁止されているため停止")
            finish(1)

    # 2. トップページ
    rep("")
    rep("## 2. トップページ")
    idx, info = request(INDEX)
    rep("- %s" % info)
    if idx is None:
        finish(1)
    save_html("index.html", idx)
    links = re.findall(r"""(?:href|src|action)\s*=\s*["']([^"']+)["']""", idx, re.I)
    rep("- リンク・フレーム・フォームの先(最大40): %s" % links[:40])
    cg = re.findall(r"(cgi-bin\d*/)", idx)
    if cg:
        CGI = BASE + Counter(cg).most_common(1)[0][0]
    rep("- CGIの場所: %s" % CGI)
    mc = re.search(r"Code=([A-Za-z0-9]+)", idx)
    if not mc:
        rep("- トップページに Code が見つかりません。画面の構造が加古川と違います。index.html を見て確認が必要です")
        finish(0)
    CODE = mc.group(1)
    rep("- Code(最初の取得): %s" % CODE)

    # 3. 会議の木(タブ → 会議 → 会議日 / 書類)
    rep("")
    rep("## 3. 年・会議・会議日の一覧")
    root, info = request(CGI + "See.exe?Code=" + CODE)
    rep("- 会議録の閲覧(GET): %s" % info)
    if root is None:
        finish(0)
    save_html("see_get.html", root, 150000)
    depths = treedepths(root)
    tabs = [v for v in depths if label_key(v)]
    items = [v for v in depths if not label_key(v)]
    docs = day_links(root)
    rep("- タブ(開く先): %s" % tabs)
    rep("- この画面に出ている会議・委員会(%d件): %s" % (len(items), [v.strip() for v in items]))
    rep("- この画面に出ている書類へのリンク %d件。種類(fileNameの末尾の文字): %s" % (
        len(docs), dict(Counter(re.sub(r"^[A-Z]\d+", "", d[0]).replace(".html", "") for d in docs))))
    if not tabs:
        rep("- タブが見つかりません。see_get.html を見て、構造を確認する必要があります")
        finish(0)

    # 別のタブを開いてみる(上2つ)
    tab_items = {}
    for i, tb in enumerate(tabs[:2]):
        pg = see_post(tb)
        if pg is None:
            continue
        save_html("see_tab%d.html" % i, pg, 150000)
        its = [v for v in treedepths(pg) if not label_key(v)]
        dl = day_links(pg)
        yrs = sorted(set(re.findall(r"(?:令和|平成|昭和)\s*(?:\d+|元)年", " ".join(its + [d[1] for d in dl]))))
        tab_items[tb] = its
        rep("- タブ「%s」を開く: 会議・委員会 %d件 / 書類リンク %d件 / 出てくる年の表記: %s" % (tb, len(its), len(dl), yrs))
        rep("  - 会議・委員会(最大40): %s" % [v.strip() for v in its[:40]])

    # 4. 調べる会議の選び方
    rep("")
    rep("### 会議ごとの会議日")
    pool = tab_items.get(tabs[0]) or items
    target = args.year.strip() or "令和 7年"

    def pick(cond):
        for v in pool:
            if v.startswith(target) and cond(v):
                return v
        for v in pool:
            if cond(v):
                return v
        return None

    honkaigi = pick(lambda v: "定例会" in v and "速報" not in v)
    iinkai = pick(lambda v: "常任委員会" in v)
    unei = pick(lambda v: "議会運営委員会" in v)
    chosen = [("honkaigi", honkaigi), ("iinkai", iinkai), ("unei", unei)]
    rep("- 調べる会議: %s" % [(t, v.strip() if v else None) for t, v in chosen])
    days_by_session = {}
    for tag, v in chosen:
        if not v:
            continue
        sp = see_post(v)
        if sp is not None and not day_links(sp):
            # 末尾の空白を取って開き直す
            sp2 = see_post(v.strip())
            if sp2 is not None and day_links(sp2):
                rep("- 注意: 末尾の空白を取らないと開けませんでした: %r" % v)
                sp = sp2
        if sp is None:
            continue
        save_html("see_session_%s.html" % tag, sp, 150000)
        dl = day_links(sp)
        sub = [x for x in treedepths(sp) if not label_key(x) and x not in pool]
        days_by_session[tag] = dl
        rep("- %s -> 会議日・書類 %d件: %s" % (v.strip(), len(dl), dl[:10]))
        if sub:
            rep("  - さらに下の階層の開く先(最大10): %s" % [x.strip() for x in sub[:10]])

    # 5. 会議日のテスト取得(本会議・委員会・議会運営委員会)
    rep("")
    rep("## 4. 会議日の取得テスト")
    first_pos = None
    first_fn = None
    for tag in ("honkaigi", "iinkai", "unei"):
        dl = days_by_session.get(tag) or []
        if not dl:
            rep("- %s: 会議日が取れていません" % tag)
            continue
        fn = dl[0][0]
        rep("- %s のテスト: 会議日=%s" % (tag, dl[0]))
        try:
            pos = probe_day(fn, tag)
        except Exception:
            rep("```\n" + traceback.format_exc() + "\n```")
            pos = None
        if pos and first_pos is None:
            first_pos, first_fn = pos, fn

    # 請願などの書類を1件
    sei = next((d for d in docs if "SEIG" in d[0]), None)
    if sei:
        rep("")
        rep("### 書類(請願)の取得テスト: %s" % (sei,))
        fr, info = request(CGI + "ResultFrame.exe?Code=%s&fileName=%s" % (CODE, sei[0]))
        rep("- %s" % info)
        if fr is not None:
            srcs = re.findall(r"""<FRAME[^>]+SRC=["']([^"']+)["']""", fr, re.I)
            rep("- フレームのURL: %s / ページの大きさ: %d文字" % (srcs, len(fr)))
            save_html("frame_seigan.html", fr, 50000)

    # 6. リンクの安定性
    rep("")
    rep("## 5. リンクの安定性(AIに渡すURLが使えるか)")
    if first_fn:
        idx2, info = request(INDEX)
        mc2 = re.search(r"Code=([A-Za-z0-9]+)", idx2 or "")
        code2 = mc2.group(1) if mc2 else None
        rep("- Code(2回目の取得): %s / 1回目と同じか: %s" % (code2, code2 == CODE))
        if code2:
            fr, info = request(CGI + "ResultFrame.exe?Code=%s&fileName=%s&startPos=0" % (code2, first_fn))
            rep("- 2回目のCodeで会議日を開く: %s / フレームあり: %s" % (info, bool(fr and re.search(r"<FRAME", fr, re.I))))
        if first_pos and len(first_pos) > 3:
            p = first_pos[3]
            fr, info = request(CGI + "ResultFrame.exe?Code=%s&fileName=%s&startPos=%s" % (CODE, first_fn, p))
            srcs = re.findall(r"""<FRAME[^>]+SRC=["']([^"']+)["']""", fr or "", re.I)
            rep("- 発言位置 startPos=%s で開く: %s / フレームのURL: %s" % (p, info, srcs))
    else:
        rep("- 会議日が取得できなかったため、テストしていません")

    rep("")
    rep("取得回数: %d / 完了" % REQUESTS)
    finish(0)


try:
    main()
except SystemExit:
    raise
except Exception:
    rep("```\n" + traceback.format_exc() + "\n```")
    finish(1)
