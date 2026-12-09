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
    out = []
    for v in re.findall(r"treedepth\.value\s*=\s*'([^']*)'", page):
        if v not in out:
            out.append(v)
    return out


def day_links(page):
    out, seen = [], set()
    for fn, inner in re.findall(r"fileName=([A-Za-z0-9_]+)&(?:amp;)?startPos=0[\"'][^>]*>(.*?)</A>", page, re.S | re.I):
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

    # 3. 会議の木(年 → 会議 → 会議日)
    rep("")
    rep("## 3. 年・会議・会議日の一覧")
    # まず、トップページの「会議録の閲覧」と同じ形(GET)で開く。だめなら POST で開く
    root, info = request(CGI + "See.exe?Code=" + CODE)
    rep("- 会議録の閲覧(GET): %s" % info)
    if root is not None:
        save_html("see_get.html", root, 150000)
    depths = treedepths(root or "")
    if not depths:
        rep("- GETでは treedepth が取れませんでした(先頭200字: %s)。POSTで試します" % re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", root or ""))[:200])
        root = see_post("")
        if root is None:
            finish(0)
        save_html("see_root.html", root, 150000)
        depths = treedepths(root)
    rep("- 最初の画面の treedepth の値(最大60): %s" % depths[:60])
    years = sorted([v for v in depths if label_key(v)], key=label_key, reverse=True)
    rep("- 年のタブ(新しい順): %s" % years)
    if not years:
        guess = ["令和 7年", "令和 6年", "令和 5年"]
        rep("- 年のタブが見つかりません。推測した表記で試します: %s" % guess)
        years = guess
    target = args.year.strip() or (years[1] if len(years) > 1 else years[0])
    rep("- 調べる年: %s" % target)
    page = see_post(target)
    if page is None:
        finish(0)
    save_html("see_year.html", page, 150000)
    sessions = [v for v in treedepths(page) if v.startswith(target) and len(v.strip()) > len(target)]
    rep("- この年の会議の数: %d" % len(sessions))
    for s in sessions[:40]:
        rep("  - %s" % s)
    if not sessions:
        rep("- 会議が取れません。see_year.html を見て、年の開き方を確認する必要があります")
        finish(0)

    # 4. 各会議の会議日(最大12会議)
    rep("")
    rep("### 会議ごとの会議日(最大12会議)")
    days_by_session = {}
    for i, s in enumerate(sessions[:12]):
        sp = see_post(s)
        if sp is None:
            continue
        if i == 0:
            save_html("see_session.html", sp, 150000)
        dl = day_links(sp)
        days_by_session[s] = dl
        rep("- %s -> 会議日 %d: %s" % (s.strip(), len(dl), [d[0] for d in dl[:8]]))
    if not any(days_by_session.values()):
        rep("- 会議日のリンクが取れません。see_session.html を見て、リンクの形を確認する必要があります")
        # fileName の形を手がかりとして出す
        rep("- 参考: fileName= の出現: %s" % re.findall(r"fileName=([^&\"' ]+)", page)[:10])
        finish(0)

    # 5. 会議日のテスト取得(本会議1日・委員会1日)
    rep("")
    rep("## 4. 会議日の取得テスト")
    honkaigi = next((s for s in days_by_session if re.search(r"(定例会|臨時会)", s) and "委員会" not in s and days_by_session[s]), None)
    iinkai = next((s for s in days_by_session if "委員会" in s and days_by_session[s]), None)
    first_pos = None
    first_fn = None
    for tag, s in (("honkaigi", honkaigi), ("iinkai", iinkai)):
        if not s:
            rep("- %s: 該当する会議が見つかりませんでした" % tag)
            continue
        fn = days_by_session[s][0][0]
        rep("- %s のテスト: 会議=%s / 会議日=%s" % (tag, s.strip(), days_by_session[s][0]))
        try:
            pos = probe_day(fn, tag)
        except Exception:
            rep("```\n" + traceback.format_exc() + "\n```")
            pos = None
        if pos and first_pos is None:
            first_pos, first_fn = pos, fn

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
