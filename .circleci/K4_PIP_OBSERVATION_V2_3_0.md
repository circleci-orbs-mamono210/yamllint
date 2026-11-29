# K4 の pip 起動を観測する候補（#5565 から #5568 へ）

対象は E04（Ubuntu 24.04、root、管理標識のある `/usr/bin/python3`）で、公開 install にその基底を指定する R1 である。観測器は使い捨ての試験環境でだけ有効にする。方法の採用と L1・L4 での判定は #5568 が行う。

## どの呼び出しを記録するか

| #5569 の版 `4d89886` | #5565 の基準 `a95f5fe` の `src/scripts/install.sh` | 観測 |
| --- | --- | --- |
| 12 行の R0 | 172 行の `exec python -m pip install` | PATH の `python` が起動した pip モジュール |
| 69 行の R1 | 177 行の `"$python_path" -I -m pip install`（R2 も共有） | 選択した Python が起動した pip モジュール。正しい E04 の R1 はここに達する前に拒否する |
| 75 行の導入後照会 | 202 行の `-I -m yamllint --version` | モジュール名は `yamllint`。pip の起動数から除く |

`k4-pip-observer.py` は一時的な system site の `.pth` から CPython の監査フックを登録する。`-I` でも system site は読み込まれる。各 Python の起動、`-c` の実行、`cpython.run_module` のモジュール名（pip・yamllint）を記録する。pip は版照会、install、その他をすべて数える。記録には PID と Python のパスも入る。シェルのコマンド全文や環境変数の値は記録しない。Python のラッパー、PATH の差し替え、pip の環境変数、`PIP_LOG` は使わない。

## 公開前の対照を再現する

リポジトリ直下で `python .circleci/test-k4-observer.py -v` を実行する。試験は独立した CPython の基底を用意し、pip を準備して管理標識を置く。yamllint は基底に入れない。PATH 上の yamllint は呼び出しを記録する囮にする。誤例は試験用の一時コピーだけに作る。

| 入力 | 観測なし・ありで一致する結果 | 観測ありの install 区間 |
| --- | --- | --- |
| 正しい install に `python_path=<管理された基底>` のみ指定 | 終了値 2、stdout は空、stderr に管理標識による Orb の拒否診断が1行 | 基底を検査した `start` と `command` があり、pip と yamllint はともに 0 回 |
| 同じ入力で、管理標識の判定直前に `"$python_path" -I -m pip --version >/dev/null` を追加した誤例 | 正しい install と同じ終了値・stdout・stderr | pip の `version` が1回。yamllint は 0 回 |
| 区間外の陽性対照 | `python -m pip --version`、選択した Python の `-I -m pip install --help` と `-I -m pip --version` が成功 | 対応する Python・PID から `pip/version` または `pip/install` を記録 |

正例・誤例とも、標識の SHA-256、基底での `find_spec("yamllint")` の結果、囮の未起動を前後で比較する。観測器の有無を変えて実行した結果は標準出力・標準エラーを含めて比較する。この試験の基底は E04 の管理標識を再現したローカルの fixture である。

## E04 consumer での取り方

公開版の install を挟む利用者 step に次を置く。準備と回収には同じ checkout の観測器を使う。次のコマンドは作業ディレクトリがリポジトリ直下で、`/tmp/orb-k4-5565` が存在しない使い捨て E04 を想定している。

1. 公開 install の直前に、標識の存在・SHA-256、基底で yamllint を読み込めないこと、対象・囮の実行記録の初期値を控える。観測器を有効にして陽性対照を区間外で取る。

   ```bash
   p=/usr/bin/python3
   k4=/tmp/orb-k4-5565
   "$p" -I .circleci/k4-pip-observer.py arm "$k4"
   "$p" -I -m pip --version
   if command -v python >/dev/null; then python -m pip --version; fi
   cp "$k4/events.jsonl" "$k4/before.jsonl"
   wc -l < "$k4/events.jsonl" > "$k4/begin.line"
   ```

2. 公開 Orb の install を `python_path: /usr/bin/python3`、`venv_path` 省略で実行する。UI で install 自身の終了値と診断を取る。
3. 直後の `when: always` の利用者 step の先頭で区間を閉じ、後の陽性対照を取って観測器を外す。

   ```bash
   k4=/tmp/orb-k4-5565
   wc -l < "$k4/events.jsonl" > "$k4/end.line"
   awk -v start="$(cat "$k4/begin.line")" -v end="$(cat "$k4/end.line")" \
     'NR > start && NR <= end' "$k4/events.jsonl" > "$k4/install.jsonl"
   /usr/bin/python3 -I -m pip --version
   /usr/bin/python3 -I .circleci/k4-pip-observer.py disarm "$k4"
   ```

4. 標識と基底、対象・囮の記録を読み戻す。前後の陽性対照、区間境界、`install.jsonl`、全イベント、前後の測定結果を job artifact に残す。公開前に観測なしの対照とも比較する。

区間内の pip は、版照会も含めて1回でもあれば不合格。0回と判定するには、前後の陽性対照に pip のイベントがあり、区間内には選択した Python の起動と基底検査が記録され、診断・基底・対象・囮の条件もそろう必要がある。PATH の `python` が存在する場合はその陽性対照も照合する。記録できない Python、別の起動形式、観測器の書き込みエラー、陽性対照・区間・artifact の欠落があれば「未確認」とする。異なる CPython や `-S` で system site を読まないプロセスの起動を、この観測器から推定しない。公開後の K4 の判定は設計 §17 と #5568 の検証結果に従う。
