# 参照元・UA・Cookie の切り分け
実行: 2026-12-10 06:58 UTC / 本文は保存していません
- 試すURL(空の項目を - にしたもの): https://www.kensakusystem.jp/hyogopref/cgi-bin3/GetText3.exe?rpo2cq1zucjm5gwgk4/R070225A/7655/10/1/-/0/0
- 試すURL(空の項目のまま): https://www.kensakusystem.jp/hyogopref/cgi-bin3/GetText3.exe?rpo2cq1zucjm5gwgk4/R070225A/7655/10/1//0/0

- A 基準: 参照元あり・UA=識別用: HTTP 200 / 表示される文字 545文字 / エラー表示: False
- B 参照元なし・UA=識別用: HTTP 200 / 表示される文字 545文字 / エラー表示: False
- C 参照元なし・UA=ブラウザ風: HTTP 200 / 表示される文字 545文字 / エラー表示: False
- D 参照元あり・UA=ブラウザ風: HTTP 200 / 表示される文字 545文字 / エラー表示: False
- E 参照元なし・UA=識別用・空の項目のまま(//): HTTP 200 / 表示される文字 545文字 / エラー表示: False
- F 参照元なし・UA=ブラウザ風・Accept付き: HTTP 200 / 表示される文字 545文字 / エラー表示: False
- Cookie の名前(値は記録しない): ['name', 'name']
- G 画面を開いて Cookie を持った状態・参照元なし: HTTP 200 / 表示される文字 545文字 / エラー表示: False

## 読み方
- 参照元・UAが無くても通ります。AIの読み取り側の別の事情(URLの書き換えなど)で失敗している可能性があります。
結果(通ったか): {'A': True, 'B': True, 'C': True, 'D': True, 'E': True, 'F': True, 'G': True}
