# 兵庫県議会 会議録検索システムの調査用スクリプト(読むだけ・本文は保存しない)
# 使い方: python hyogo_probe.py [--year "令和 7年"]
# 調べること: robots.txt / 画面の構造(年・会議・会議日) / 1日ぶんの発言の取れ方 /
#             文字コード / 発言者の呼び名 / リンクの安定性(Codeが変わるか、発言位置で開けるか)
# 守ること: 1件ごとに5秒空ける / 取得は最大110件 / robots.txtで禁止なら停止 / CAPTCHAがあれば停止 / 3回続けて失敗したら停止
# 保存するもの: probe_out/report.md(構造の記録)と、画面の骨組み(議事録ではない部分)のHTML。会議録の本文は保存しない。
import argparse
import datetime
import html as htmllib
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
MAX_REQUESTS = 110

ap = argparse.ArgumentParser()
ap.add_argument("--year", default="", help="調べる年の表記(例: 令和 7年)。空なら自動")
args = ap.parse_args()

OUT = pathlib.Path("probe_out")
OUT.mkdir(exist_ok=True)
REPORT = []
REQUESTS = 0
ERRORS_IN_ROW = 0
SAMPLE = {}
VARIANT_DONE = []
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
            info["set_cookie"] = bool(r.headers.get("Set-Cookie"))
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
    for fn, inner in re.findall(r"fileName=([A-Za-z0-9_.]+?)(?:&(?:amp;)?startPos=-?\d+)?[\"'][^>]*>(.*?)</A>", page, re.S | re.I):
        if fn in seen:
            continue
        seen.add(fn)
        out.append((fn, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", inner)).strip()))
    return out


def day_list(page):
    """展開された会議の <OL> の中の会議日(fileName, 表示名)。兵庫県は ...&startPos=-1 の形のリンク。"""
    out, seen = [], set()
    for seg in re.findall(r"<OL>(.*?)</OL>", page, re.S | re.I):
        for fn, lab in re.findall(r"fileName=([A-Za-z0-9_.]+)&(?:amp;)?startPos=-?\d+[\"']>\s*(?:<IMG[^>]*>)?([^<]*)</A>", seg, re.I | re.S):
            if fn in seen:
                continue
            seen.add(fn)
            out.append((fn, re.sub(r"\s+", " ", lab).strip()))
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


def visible(t):
    return htmllib.unescape(re.sub(r"<[^>]+>", "", t))


def fetch_deep(url, label, tag, max_depth=3):
    """r_TextFrame は枠(フレーム)だけを返すので、中の枠をたどって本文の大きさを調べる。本文は保存しない(枠の骨組みだけ保存)。
    戻り値: (表示される文字数, 本文のHTML or None, エラー表示の有無)"""
    cur = url
    last = None
    for depth in range(max_depth):
        fetch_deep.last_url = cur
        t, info = request(urljoin(CGI, cur))
        if t is None:
            return None, None, False
        v = visible(t)
        err = "議会名が登録されていません" in v
        frames = re.findall(r"""<FRAME[^>]+SRC=["']([^"']+)["']""", t, re.I)
        rep("  - [%s] %d段目: HTML %d文字 / 表示される文字 %d文字 / エラー表示: %s / 枠: %s" % (
            label, depth + 1, len(t), len(v), err, [f[:100] for f in frames]))
        if len(t) < 3000 and depth == 0:
            save_html("textframe_%s.html" % tag, t, 5000)
        last = (len(v), t, err)
        if err or not frames:
            return last
        cur = frames[-1]
        # 本文の枠(GetText)を最優先。次に Text / Body を含む枠(参照一覧の r_TextRefs は除く)
        pref = [f for f in frames if "GetText" in f] or [f for f in frames if re.search(r"(?i)text|body|honbun|contents", f) and "Speakers" not in f and "TextRefs" not in f]
        if pref:
            cur = pref[0]
        cur = cur.split("#")[0]
    return last


def probe_text(fn, tag, srcs, page, page_url=None):
    """兵庫県の形: 発言者一覧に「No・ページ・発言者・発言ごとのリンク」があり、本文は r_TextFrame の中の枠で取る。本文は保存しない。"""
    ents = re.findall(r'No\.(\d+)</font></td><td></td>\s*<td nowrap>\s*(?:<A HREF="r_PageFrame[^>]*><font class="TEXT5">(P\.\d+)</font></A>)?\s*</td>\s*<td nowrap>\s*<A HREF="([^"]*?/(\d+)/0//10/1/\d+//0/0/0)"[^>]*><font class="TEXT5">([^<]*)<', page)
    rep("- 発言一覧の行: %d件" % len(ents))
    if not ents:
        return None
    roles = Counter(re.sub(r"[（(].*", "", e[4]) for e in ents)
    rep("- 発言者の呼び名(先頭の語・件数、上位25): %s" % roles.most_common(25))
    rep("- 最初の5件(No・ページ・位置・呼び名): %s" % [(e[0], e[1], e[3], e[4]) for e in ents[:5]])
    tf = next((x for x in srcs if "r_TextFrame" in x), None)
    if tf:
        n, html_, err = fetch_deep(tf, "会議日まるごと", tag)
        if html_ is not None:
            v = visible(html_)
            marks = Counter(re.findall(r"^\s*([○◎◆●◇△▲□■])", v, re.M))
            rep("- 会議日まるごと: 表示される文字 %d文字 / エラー表示: %s / 行頭の記号: %s / 「○」の総数: %d / HTMLの <A NAME 数: %d" % (n, err, dict(marks), v.count("○"), len(re.findall(r"<A\s+NAME", html_, re.I))))
            if not err:
                SAMPLE[tag] = n
    # 発言ごとのリンクで、1発言だけ取れるか(1件)
    if len(ents) > 1:
        e = ents[1]
        n2, h2, err2 = fetch_deep(e[2], "発言No.%s(%s)" % (e[0], e[4]), tag + "_sp")
        rep("- 発言No.%s の取得: 表示される文字 %s文字 / エラー表示: %s / URL: %s" % (e[0], n2, err2, e[2]))
        if not VARIANT_DONE and getattr(fetch_deep, "last_url", None):
            VARIANT_DONE.append(1)
            u = urljoin(CGI, fetch_deep.last_url)
            rep("- 本文の枠のURL(発言1件): %s" % u)
            if "?" in u and "//" in u.split("?", 1)[1]:
                base, q = u.split("?", 1)
                rep("- AIの読み取りは `//` を `/` に潰してエラーになるため、空の項目を別の文字にしても取れるか試します")
                for lab, sub in (("%20", "/%20/"), ("-", "/-/"), ("0", "/0/"), ("x", "/x/")):
                    u2 = base + "?" + q.replace("//", sub)
                    t5, _ = request(u2)
                    if t5 is None:
                        rep("  - 空の項目=%s: 取得失敗" % lab)
                        continue
                    v5 = visible(t5)
                    rep("  - 空の項目=%s: 表示される文字 %d文字%s / URL: %s" % (lab, len(v5), (" / 表示: " + v5.strip()[:80]) if len(v5) < 120 else "", u2))
    return [e[3] for e in ents]


def probe_day(fn, tag):
    """1日ぶんを取得して、構造の記録だけを残す(本文は保存しない)。"""
    rep("")
    rep("### 会議日の取得テスト: %s (%s)" % (fn, tag))
    frame, info = request(CGI + "ResultFrame.exe?Code=%s&fileName=%s&startPos=-1" % (CODE, fn))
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
        return probe_text(fn, tag, srcs, page, urljoin(CGI, sp))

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
    SAMPLE[tag] = len(text)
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

    # 3. 会議の木(グループのタブ → 年 → 会議・委員会 → 会議日)
    rep("")
    rep("## 3. 年・会議・会議日の一覧")
    root, info = request(CGI + "See.exe?Code=" + CODE)
    rep("- 会議録の閲覧(GET): %s" % info)
    if root is None:
        finish(0)
    save_html("see_get.html", root, 150000)
    depths = treedepths(root)
    tabs = [v for v in depths if label_key(v)]
    docs = day_links(root)
    rep("- グループのタブ(開く先): %s" % tabs)
    if not tabs:
        rep("- タブが見つかりません。see_get.html を見て、構造を確認する必要があります")
        finish(0)
    year_tabs = []
    for tb in tabs:
        pg = see_post(tb)
        if pg is None:
            continue
        subs = [v for v in treedepths(pg) if label_key(v) and v not in tabs]
        its = [v for v in treedepths(pg) if not label_key(v)]
        rep("- タブ「%s」: 年の表記(%d): %s / 会議・委員会 %d件 / 書類リンク %d件" % (tb, len(subs) + 1, [tb] + subs, len(its), len(day_links(pg))))
        for y in [tb] + subs:
            if y not in year_tabs:
                year_tabs.append(y)
    rep("- 年の一覧(%d年分): %s" % (len(year_tabs), year_tabs))

    # 4. 1年ぶんの全会議の会議日を数える(量の見積もりのため)
    rep("")
    target = args.year.strip() or "令和 7年"
    if target not in year_tabs:
        target = year_tabs[1] if len(year_tabs) > 1 else year_tabs[0]
    rep("### 「%s」の全会議・委員会と会議日の数" % target)
    pg = see_post(target)
    if pg is None:
        finish(0)
    save_html("see_year.html", pg, 150000)
    items = [v for v in treedepths(pg) if not label_key(v)]
    rep("- 会議・委員会 %d件 / 書類リンク %d件 (種類: %s)" % (
        len(items), len(day_links(pg)), dict(Counter(re.sub(r"^[A-Z]\d+", "", d[0]).replace(".html", "") for d in day_links(pg)))))
    year_days = {}
    for v in items[:30]:
        sp = see_post(v)
        if sp is not None and not day_list(sp):
            sp2 = see_post(v.strip())
            if sp2 is not None and day_list(sp2):
                rep("- 注意: 末尾の空白を取らないと開けませんでした: %r" % v)
                sp = sp2
        if sp is None:
            continue
        dl = day_list(sp)
        year_days[v] = dl
        codes = sorted(set(re.sub(r"^[A-Z]\d{6}", "", d[0]) for d in dl))
        rep("- %s -> 会議日 %d日 (fileNameの末尾: %s) 例: %s" % (v.strip(), len(dl), codes, [d[0] for d in dl[:3]]))
    n_hon = sum(len(d) for k, d in year_days.items() if "定例会" in k or "臨時会" in k)
    n_com = sum(len(d) for k, d in year_days.items() if not ("定例会" in k or "臨時会" in k))
    rep("- この年の会議日の合計: 本会議 %d日 / 委員会など %d日" % (n_hon, n_com))

    # 5. 会議日のテスト取得
    rep("")
    rep("## 4. 会議日の取得テスト")

    def first_item(cond):
        return next((k for k in year_days if cond(k) and year_days[k]), None)

    hon = first_item(lambda k: "定例会" in k)
    sj = first_item(lambda k: "常任委員会" in k)
    un = first_item(lambda k: "議会運営委員会" in k)
    plan = []
    if hon:
        plan.append(("honkaigi1", year_days[hon][0][0]))
        if len(year_days[hon]) > 2:
            plan.append(("honkaigi2", year_days[hon][2][0]))
    if sj:
        plan.append(("iinkai", year_days[sj][0][0]))
    if un:
        plan.append(("unei", year_days[un][0][0]))
    first_pos = None
    first_fn = None
    for tag, fn in plan:
        try:
            pos = probe_day(fn, tag)
        except Exception:
            rep("```\n" + traceback.format_exc() + "\n```")
            pos = None
        if pos and first_pos is None:
            first_pos, first_fn = pos, fn
    if SAMPLE:
        hs = [v for k, v in SAMPLE.items() if k.startswith("honkaigi")]
        cs = [v for k, v in SAMPLE.items() if not k.startswith("honkaigi")]
        rep("")
        rep("### 量の粗い概算(サンプルは少数。本会議と委員会の平均を日数にかけただけ)")
        rep("- 取得できたサンプルの文字数: %s" % SAMPLE)
        est = 0
        if hs:
            est += n_hon * sum(hs) / len(hs)
        if cs:
            est += n_com * sum(cs) / len(cs)
        rep("- %s 1年ぶんの本文の概算: 約 %.1f MB (UTF-8だと日本語は約3倍のバイト数: 約 %.1f MB)" % (target, est / 1e6, est * 3 / 1e6))

    # 請願などの書類を1件
    sei = next((d for d in docs if "SEIG" in d[0]), None)
    if sei:
        rep("")
        rep("### 書類(請願)の取得テスト: %s" % (sei,))
        fr, info = request(CGI + "ResultFrame.exe?Code=%s&fileName=%s" % (CODE, sei[0]))
        rep("- %s" % info)
        if fr is not None:
            srcs = re.findall(r"""<FRAME[^>]+SRC=["']([^"']+)["']""", fr, re.I)
            rep("- フレームのURL: %s" % srcs)
            tf = next((x for x in srcs if "r_TextFrame" in x), None)
            if tf:
                tx, info2 = request(urljoin(CGI, tf))
                rep("- 本文フレーム: %s / %d文字" % (info2, len(tx or "")))

    # 6. リンクの安定性
    rep("")
    rep("## 5. リンクの安定性(AIに渡すURLが使えるか)")
    if first_fn:
        idx2, info = request(INDEX)
        mc2 = re.search(r"Code=([A-Za-z0-9]+)", idx2 or "")
        code2 = mc2.group(1) if mc2 else None
        rep("- Code(2回目の取得): %s / 1回目と同じか: %s" % (code2, code2 == CODE))
        if code2:
            fr, info = request(CGI + "ResultFrame.exe?Code=%s&fileName=%s&startPos=-1" % (code2, first_fn))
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
