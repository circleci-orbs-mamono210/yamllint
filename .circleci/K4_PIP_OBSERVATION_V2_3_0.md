# Phase 4 の故障対照と K4 の観測方法（#5568 から #5561・#5570 へ）

K4 は E04（Ubuntu 24.04）の管理された基底 `/usr/bin/python3` に対する R1 の拒否を調べる。#5569 が確認した install の pip 起動箇所は、既存経路の `python -m pip` と、明示した Python の `-I -m pip` である。#5565 で試した system site の CPython 監査フックを使い、版照会も1回の起動として数える。

## 公開版を挟む利用者 step

使い捨ての E04 ジョブを使う。公開 install に渡すパラメーターは `python_path: /usr/bin/python3`、`venv_path` は省略する。準備と回収は同じ checkout、同じ基底 Python で実行する。

1. 管理標識のパス・SHA-256、基底で yamllint を読み込めるか、対象・PATH 上の囮の起動記録の初期値を控える。install の直前の利用者 step の末尾で次を実行する。観測ディレクトリはこのジョブで新規に作る。

   ```bash
   /usr/bin/python3 -I .circleci/k4-pip-observer.py begin /tmp/yamllint-k4
   ```

2. 公開 Orb の install step を実行する。UI でこの step 自身の終了値 2 と、管理標識を理由とする Orb の診断を記録する。
3. 直後の `when: always` の利用者 step の先頭で次を実行する。回収はデータを `/tmp/yamllint-k4/result.json` に書いてフックを外す。失敗時にもジョブの artifact に観測ディレクトリを保存する。

   ```bash
   /usr/bin/python3 -I .circleci/k4-pip-observer.py end /tmp/yamllint-k4
   ```

4. 管理標識と基底での yamllint の読み込み可否を再取得し、対象・囮が起動していないことを確認する。install の UI 記録、前後の状態、観測ファイル、観測結果を同じジョブに結び付ける。

| 回収結果 | 終了値 | #5570 での読み方 |
| --- | --- | --- |
| `zero` | 0 | 観測の有効性が成立し、install 区間の pip 起動は0回。UI の拒否診断・終了値と基底・対象・囮の条件がそろえば直接確認とする。 |
| `pip-started` | 1 | 区間内に pip 起動がある。版照会だけでも K4 は不合格。 |
| `unconfirmed`、または結果ファイルの欠落 | 2 または回収失敗 | 起動数は確定できない。最終 RC の公開前の別証拠による裏付けと、証拠がない場合の未確認を区別する。 |

`begin` は監査フックを有効にし、対象 Python の `-I -m pip --version` を陽性対照として実行する。PATH に `python` があるときは、もう一方の起動箇所も試す。各プロセスの PID、Python の実体、開始・モジュール起動の組、ここまでのイベント列の長さと SHA-256 を保存する。

`end` は冒頭の対照をイベント列から再照合する。install 区間では R1 の基底検査を実行した Python の記録を要求し、各開始を同じ PID の操作に対応付ける。回収側の起動を区別し、区間外の陽性対照をもう一度実行する。フックと観測コードのファイル同一性・変更時刻・ハッシュ、ログの同一性と先頭部分、書き込みエラーも照合する。観測停止、ファイル差し替え、区間や陽性対照の欠落があればゼロを確定できない。適用範囲はこの install が使う CPython の起動形式である。別のインタープリターや `-S` を導入した場合は、観測範囲を再検証する。

## 同じ候補で確認するテスト

| 追加 suite | 確認内容 | 割当先 |
| --- | --- | --- |
| `test-route-faults.py`（4件） | 表示・lint・版によって結果が変わる listing、表示だけ正しい誤例、指定なしと不在指定、保存用 Python の取り違え、分離・保存無効時の依存。実際の起動記録の有無で終了値・stdout・stderr・保存内容を比較する。 | E01〜E04 の R2、E01 の install なし R3・R0e |
| `test-install-faults.py`（6件） | pip・venv の失敗と終了値の握り潰し、残存 venv と明示した有効な旧環境での実 execute、標識・実体・prefix・読込元、pip 環境変数、依存欠落と導入後の版違い。 | E01〜E04 の R2、E03 の R1 |
| `test-k4-window.py`（5件） | 正しい拒否、通常の pip install をオフラインで試みた誤例、版照会のみの誤例、観測停止・フック変更、取得・陽性対照の欠落。各ケースで観測あり・なしの終了値・stdout・stderr、標識・基底・囮を照合する。 | E04 の R2 内で、実在する管理標識のある基底に対して実行 |

E01・E02 は分離なしで作業ディレクトリの `select.py` が読まれる対照を使う。E03・E04 は `select` が組み込みのため、起動時の isolated フラグと packed Orb・展開後の起動コマンドを照合する。E03・E04 の stage B 前の実 venv 作成失敗、別 run step 間での選択・PATH の伝達は、同じ候補の #5573 のジョブで確認する。

## #5561・#5570 が参照する成果物

各追加ジョブの `route-verification/l1-results.json` に checkout の完全な SHA、環境、割り当てた suite、期待件数と実件数、結果、観測ファイルの SHA-256 が入る。元の82件に延べ55件を追加し、6ジョブ合計137件を要求する。各 suite の個別条件は同名の `.log` に記録する。

`route-verification/observer-files/` に検証したファイルそのものを保存する。#5570 は同じ候補の `feature_suite_sha256` と照合して使用する。

| 引き継ぐファイル | 用途 | SHA-256 |
| --- | --- | --- |
| `.circleci/route-observer.py` | 表示・lint・listing・保存補助の起動記録 | `d2dd18318f8666d02349e2ff6642ec36906bdbab2882fc04cbc2bb3f475baadd` |
| `.circleci/k4-pip-observer.py` | E04 の R1 install 区間の pip 観測 | `9f7573452f13b8cce5d5a1fca80e28fcc7398da39e2272fa7128341fcacc8179` |

E04 の `route-verification/k4/<ケース>/` に `begin.json`、`events.jsonl`、`result.json`、`install.json` を保存する。記録欠落の対照では欠落した状態も結果に現れる。#5561 は同じ SHA の `runtime-result.json` と setup の契約検査を合わせて参照する。
