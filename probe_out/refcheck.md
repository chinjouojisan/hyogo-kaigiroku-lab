# 参照元・UA・Cookie の切り分け
実行: 2026-12-10 07:25 UTC / 本文は保存していません
- 試すURL(空の項目を - にしたもの): https://www.kensakusystem.jp/hyogopref/cgi-bin3/GetText3.exe?rpo2cq1zucjm5gwgk4/R070225A/7655/10/1/-/0/0
- 試すURL(空の項目のまま): https://www.kensakusystem.jp/hyogopref/cgi-bin3/GetText3.exe?rpo2cq1zucjm5gwgk4/R070225A/7655/10/1//0/0

- A 基準(そのままの形): HTTP 200 / 表示される文字 545文字 / エラー表示: False
- E 空の項目のまま(//): HTTP 200 / 表示される文字 545文字 / エラー表示: False
- H スラッシュを %2F にした形: HTTP 200 / 表示される文字 99文字 / エラー表示: True / 表示: ERROR:パラメータの形式が正しくありません。rpo2cq1zucjm5gwgk4%2FR070225A%2F7655%2F10%2F1%2F-%2F0%2F
- I スラッシュを %2F にして、末尾に = を付けた形: HTTP 200 / 表示される文字 100文字 / エラー表示: True / 表示: ERROR:パラメータの形式が正しくありません。rpo2cq1zucjm5gwgk4%2FR070225A%2F7655%2F10%2F1%2F-%2F0%2F
- J そのままの形の末尾に = を付けた形: HTTP 200 / 表示される文字 545文字 / エラー表示: False
- K 項目名つきの形(Code=…&fileName=…&startPos=…): HTTP 200 / 表示される文字 625文字 / エラー表示: False

## 読み方
- 県のシステムは、スラッシュが %2F に変えられた形を受け付けません。URLを組み立て直す(クエリとして再構成する)読み取りの道具は、この形を作ってしまい、失敗します。これが、Claude側の失敗の原因である可能性が高いです。
- 項目名つきの形(K)で通ります。この形なら、読み取りの道具を通る可能性があります。
結果(通ったか): {'A': True, 'E': True, 'H': False, 'I': False, 'J': True, 'K': True}
