# 兵庫県議会 試作: 定例会1回ぶんの「発言の索引」を作る(本文は保存しない)
# 使い方: python hyogo_pilot.py --year "令和 7年" --session "第370回定例会" [--max-days 20]
# 作るもの(pilot_out/<年>_<会議>/ の中):
#   speeches.csv  発言ごとの索引(日・No・ページ・位置・発言者・議題・文字数・原本のリンク)
#   members.csv   発言者ごとの発言回数と文字数(数え方は report.md に記載)
#   terms.csv     語索引(語・出る発言の数・出る発言のID)
#   report.md     件数・確認結果(発言一覧と本文の突き合わせ、リンクの形の確認)
# 守ること: 1件ごとに5秒空ける / 取得は最大150件 / 本文は保存しない(索引と集計だけ)
import argparse
import collections
import csv
import datetime
import html as htmllib
import math
import pathlib
import re
import sys
import time
import traceback
import urllib.request
from urllib.parse import urlencode, urljoin

BASE = "https://www.kensakusystem.jp/hyogopref/"
INDEX = BASE + "index.html"
CGI = BASE + "cgi-bin3/"
UA = "kaigiroku-lab-probe/1.0 (civic data research, low rate; https://github.com/chinjouojisan/hyogo-kaigiroku-lab)"
WAIT = 5
MAX_REQUESTS = 150
ERR = ("パラメータの形式が正しくありません", "議会名が登録されていません")

ap = argparse.ArgumentParser()
ap.add_argument("--year", default="令和 7年")
ap.add_argument("--session", default="第370回定例会")
ap.add_argument("--max-days", type=int, default=20)
args = ap.parse_args()

REQUESTS = 0
REPORT = []
CODE = ""


def rep(s=""):
    print(s, flush=True)
    REPORT.append(s)


def decode(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp932", errors="replace")


def request(url, data=None, referer=INDEX):
    global REQUESTS
    if REQUESTS >= MAX_REQUESTS:
        raise SystemExit("取得件数の上限に達したため停止")
    REQUESTS += 1
    time.sleep(WAIT)
    headers = {"User-Agent": UA, "Referer": referer}
    body = None
    if data is not None:
        body = urlencode(data, encoding="cp932").encode("ascii")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            raw = r.read()
    except Exception as e:
        rep("ERROR %s: %s" % (e, url))
        return None
    t = decode(raw)
    if "captcha" in t.lower():
        raise SystemExit("CAPTCHA らしき記述があるため停止")
    return t


def visible(t):
    t = re.sub(r"(?is)<(script|style).*?</\1>", "", t)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</tr>|</div>|</li>", "\n", t)
    return htmllib.unescape(re.sub(r"<[^>]+>", "", t))


def is_err(t):
    v = visible(t)
    return any(e in v for e in ERR)


def label_key(v):
    return re.fullmatch(r"(昭和|平成|令和)\s*(\d+|元)年", v.strip())


def treedepths(page):
    out = []
    for v in re.findall(r"treedepth\.value\s*=\s*'([^']*)'", page) + re.findall(r'data-depth="([^"]*)"', page):
        if v not in out:
            out.append(v)
    return out


def day_list(page):
    out, seen = [], set()
    for seg in re.findall(r"<OL>(.*?)</OL>", page, re.S | re.I):
        for fn, lab in re.findall(r"fileName=([A-Za-z0-9_.]+)&(?:amp;)?startPos=-?\d+[\"']>\s*(?:<IMG[^>]*>)?([^<]*)</A>", seg, re.I | re.S):
            if fn not in seen:
                seen.add(fn)
                out.append((fn, re.sub(r"\s+", " ", lab).strip()))
    return out


def see_post(depth):
    return request(CGI + "See.exe", data=[("Code", CODE), ("treedepth", depth), ("page", ""), ("fileName", "")], referer=CGI + "See.exe")


ENTRY_RE = re.compile(
    r'No\.(\d+)</font></td><td></td>\s*<td nowrap>\s*(?:<A HREF="r_PageFrame[^>]*><font class="TEXT5">(P\.\d+)</font></A>)?\s*</td>\s*<td nowrap>\s*<A HREF="[^"]*?/(\d+)/0//10/1/\d+//0/0/0"[^>]*><font class="TEXT5">([^<]*)<'
)


def split_speaker(label):
    """発言者の呼び名 → (氏名, 役割)。氏名が無い呼び名(部長・課長・見出し)は氏名を空にする。"""
    lab = htmllib.unescape(label).strip()
    if re.match(r"^[０-９0-9]", lab):
        return "", "見出し"
    m = re.fullmatch(r"(副議長|議長|副委員長|委員長)[（(](.+)[）)]", lab)
    if m:
        return m.group(2), m.group(1)
    m = re.fullmatch(r"(.+?)(副議長|議長|副委員長|委員長|議員|委員)", lab)
    if m:
        return m.group(1), m.group(2)
    return "", lab  # 知事・副知事・〇〇部長 など(説明員)


def segment(text):
    """本文を、行頭の ○ で発言に区切る。戻り値: [{'agenda':..., 'text':...}]、見出し(◎)は議題として持ち回る。"""
    speeches, agenda, cur = [], "", None
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith("◎"):
            agenda = re.sub(r"\s+", "", s[1:])[:80]
            cur = None
            continue
        if s.startswith("○"):
            cur = {"agenda": agenda, "text": s[1:]}
            speeches.append(cur)
            continue
        if cur is not None and s:
            cur["text"] += "\n" + s
    return speeches


TOK = re.compile(r"[一-龥々]{2,}|[ァ-ヶー]{2,}|[A-Za-z]{3,}")


def tokens(t):
    return TOK.findall(t)


def main():
    global CODE
    rep("# 兵庫県議会 試作レポート(%s %s)" % (args.year, args.session))
    rep("実行: %s UTC / 本文は保存していません(索引と集計のみ)" % datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"))
    idx = request(INDEX)
    m = re.search(r"Code=([A-Za-z0-9]+)", idx or "")
    if not m:
        raise SystemExit("Code が取れません")
    CODE = m.group(1)
    pg = see_post(args.year)
    items = [v for v in treedepths(pg or "") if not label_key(v)]
    target = next((v for v in items if args.session in v), None)
    if not target:
        rep("会議が見つかりません。この年の会議・委員会: %s" % [v.strip() for v in items])
        return
    sp = see_post(target)
    days = day_list(sp or "")
    if not days and sp is not None:
        sp = see_post(target.strip())
        days = day_list(sp or "")
    rep("- 対象: %s / 会議日 %d日: %s" % (target.strip(), len(days), days))
    days = days[: args.max_days]

    slug = re.sub(r"[^0-9A-Za-z一-龥ぁ-んァ-ヶー]+", "", args.year + "_" + args.session)
    out = pathlib.Path("pilot_out") / slug
    out.mkdir(parents=True, exist_ok=True)

    rows = []  # 発言の索引
    toks_by_speech = {}
    check = []
    for fn, dlabel in days:
        rep("")
        rep("## %s (%s)" % (fn, dlabel))
        fr = request(CGI + "ResultFrame.exe?Code=%s&fileName=%s&startPos=-1" % (CODE, fn))
        srcs = re.findall(r"""<FRAME[^>]+SRC=["']([^"']+)["']""", fr or "", re.I)
        spk_src = next((x for x in srcs if "r_Speakers" in x), None)
        if not spk_src:
            rep("- 発言者一覧の枠が見つかりません")
            continue
        spage = request(urljoin(CGI, spk_src))
        entries = ENTRY_RE.findall(spage or "")
        text_html = request(CGI + "GetText3.exe?%s/%s/-1/10/1//0/0" % (CODE, fn))
        if text_html is None or is_err(text_html):
            rep("- 本文の取得に失敗またはエラー表示")
            continue
        text = visible(text_html)
        sps = segment(text)
        rep("- 発言一覧 %d件 / 本文の○ %d件 / 本文 %d文字" % (len(entries), len(sps), len(text)))
        if len(entries) != len(sps):
            rep("- 注意: 件数が一致しません。少ないほうに合わせて対応づけます")
        for i in range(min(len(entries), len(sps))):
            no, page, pos, label = entries[i]
            name, role = split_speaker(label)
            body = re.sub(r"^[^\u3000\n]{1,40}[\u3000 ]+", "", sps[i]["text"], count=1)  # 先頭の「発言者名」を除く
            sid = "%s-%s" % (fn, no)
            rows.append({
                "id": sid, "day": fn, "day_label": dlabel, "no": no, "page": page, "pos": pos,
                "speaker_label": htmllib.unescape(label).strip(), "name": name, "role": role,
                "agenda": sps[i]["agenda"], "chars": len(re.sub(r"\s+", "", body)),
                "url": "%sGetText3.exe?Code=%s&fileName=%s&startPos=%s" % (CGI, CODE, fn, pos),
            })
            toks_by_speech[sid] = collections.Counter(tokens(body))
        if not check and len(entries) > 1:
            check.append((fn, entries[1], sps[1]["text"] if len(sps) > 1 else ""))

    # リンクの形の確認(項目名つきの形で、1発言だけか)
    rep("")
    rep("## リンクの形の確認")
    for fn, e, body in check:
        no, page, pos, label = e
        k = request("%sGetText3.exe?Code=%s&fileName=%s&startPos=%s" % (CGI, CODE, fn, pos))
        s2 = request("%sGetText3.exe?%s/%s/%s/10/1//0/0" % (CGI, CODE, fn, pos))
        kv = visible(k or "")
        sv = visible(s2 or "")
        rep("- 発言No.%s(%s): 全日取得から切り出した文字数(空白除く) %d / 項目名つきの形 %d / 従来の形 %d / 項目名つきの形に含まれる○の数 %d / 従来の形の○の数 %d" % (
            no, label, len(re.sub(r"\s+", "", body)), len(re.sub(r"\s+", "", kv)), len(re.sub(r"\s+", "", sv)), kv.count("○"), sv.count("○")))

    if not rows:
        rep("発言が1件も作れませんでした")
        return

    # speeches.csv
    cols = ["id", "day", "day_label", "no", "page", "pos", "speaker_label", "name", "role", "agenda", "chars", "url"]
    with open(out / "speeches.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)

    # members.csv(議員・委員・議長の氏名つきの発言)
    mem = collections.defaultdict(lambda: {"n": 0, "chars": 0, "roles": collections.Counter()})
    for r in rows:
        if r["name"]:
            m_ = mem[r["name"]]
            m_["n"] += 1
            m_["chars"] += r["chars"]
            m_["roles"][r["role"]] += 1
    with open(out / "members.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["name", "speeches", "chars", "roles"])
        for nm, v in sorted(mem.items(), key=lambda kv: -kv[1]["n"]):
            w.writerow([nm, v["n"], v["chars"], "/".join("%s%d" % (k, c) for k, c in v["roles"].most_common())])

    # terms.csv(語索引)
    N = len(rows)
    df = collections.Counter()
    for c in toks_by_speech.values():
        df.update(set(c))
    names = {r["name"] for r in rows if r["name"]}
    bad_end = ("君", "議員", "部長", "課長", "委員", "局長", "次長", "副知事", "知事")
    keep = [w for w, d in df.items() if d >= 2 and d <= N * 0.35 and w not in names and not w.endswith(bad_end)]
    by_term = {}
    for w in keep:
        occ = sorted(((c[w], sid) for sid, c in toks_by_speech.items() if w in c), reverse=True)
        by_term[w] = occ
    order = sorted(keep, key=lambda w: -df[w])[:6000]
    with open(out / "terms.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["term", "speeches", "total_count", "top_speech_ids(回数の多い順・最大30)"])
        for t in order:
            occ = by_term[t]
            w.writerow([t, df[t], sum(c for c, _ in occ), " ".join(sid for _, sid in occ[:30])])

    sizes = {p.name: p.stat().st_size for p in out.iterdir()}
    rep("")
    rep("## 出力の大きさ")
    rep("- 発言 %d件 / 発言者(氏名つき) %d人 / 語 %d語(出力 %d語)" % (N, len(mem), len(keep), len(order)))
    rep("- ファイルの大きさ(バイト): %s" % sizes)
    rep("- 発言者の呼び名の内訳(役割別の発言数): %s" % dict(collections.Counter(r["role"] for r in rows).most_common(15)))
    rep("- 数え方: 文字数は、発言1件の本文から空白・改行を除いた文字数。発言数は、会議録の行頭の「○」の数(発言一覧の行と突き合わせて対応づけ)。")
    rep("- 取得回数: %d" % REQUESTS)


try:
    main()
except SystemExit as e:
    rep(str(e))
except Exception:
    rep("```\n" + traceback.format_exc() + "\n```")
finally:
    p = pathlib.Path("pilot_out")
    p.mkdir(exist_ok=True)
    (p / "pilot_report.md").write_text("\n".join(REPORT) + "\n", encoding="utf-8")
