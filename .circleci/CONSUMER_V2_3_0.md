# yamllint Orb v2.3.0 の利用側検証（#5570・#5572）

#5570 は公開前の設定と判定処理を準備する。#5574 でこれらを含む最終 RC の Git SHA と CI の artifact を記録し、#5572 で公開版を呼び出す。#5561 で確定した件数は成功8件・意図した失敗3件。K7 は実施対象外。

## 対象の11ジョブ

| ケース | CircleCI ジョブ | 期待する状態と照合内容 |
| --- | --- | --- |
| K0 | minimal | 成功。既定の install と execute、実際に入った版、minimal/minimal.json |
| K0 | boolean-acceptance-1.37.1、boolean-acceptance-1.38.0 | 各成功。boolean-runtime/results.json の10入力ごとの実引数、終了値、標準出力・エラー出力 |
| K0 | output-file-acceptance-1.37.1、output-file-acceptance-1.38.0 | 各成功。output-file-runtime の10入力、入出力の接続、reference と保存対象の saved のバイト列 |
| K0 | d08-failed-lint-artifact | 失敗。yamllint 1.38.0 の版表示、lint の終了値1、保存した診断と d08-check.json |
| K1 | k1-venv | 成功。Ubuntu 24.04 の R2。1.38.0 の lint・listing、別環境の python3 を使った保存、続く PATH の1.37.1 |
| K2 | k2-lint-error | 失敗。Ubuntu 24.04 の R2。選択した1.38.0の本体が lint error で1。表示、本体の起動記録、保存した診断が一致 |
| K3 | k3-base | 成功。Ubuntu 22.04 の非管理基底に1.38.0を導入。基底の表示・lint・listing と保存内容 |
| K4 | k4-managed | 失敗。Ubuntu 24.04 の管理基底を install が終了値2で拒否。標識、基底での読み込み可否、対象・囮の起動、pip の観測区間 |
| K5 | k5-execute-only | 成功。既定 executor で利用者が用意した1.38.0の R3 と、PATH 上の1.37.1の R0e の両方を確認 |

## 公開前に使う資産

ソース側の通常の CI は、その revision の packed Orb を作業用の consumer 設定に展開し、setup でジョブ・step・引数伝達・記録様式を検査する。Python 3.14 の yamllint 1.37.1／1.38.0 の両ジョブで次の2 suite が動く。ローカル再実行には Git、Bash、同じ Python、PyYAML と該当版の yamllint を使う。

~~~sh
python .circleci/test-consumer-template.py -v
python .circleci/test-consumer-routes.py -v
~~~

前者は18件、後者は14件。後者には同じ起動記録を有効・無効にして終了値、標準出力、エラー出力、保存内容を比較する対照がある。route-observer.py と k4-pip-observer.py の SHA-256 は .circleci/compatibility-contract.json の feature_suite_sha256 にある。最終 RC は setup の phase5-config/identity.json と contract-result.json、Python 3.14 両ジョブの compatibility/results.json、E04 の route-verification を保存する。Git SHA、固定値、試験件数を同じ revision で追跡できる。

## 公開後の設定と記録

リリース対象 SHA のチェックアウトで、同一リポジトリの専用ブランチ verify/yamllint-v2.3.0 を作る。次のコマンドに完全なリリース SHA を渡す。

~~~sh
python .circleci/prepare-consumer.py generate --release-commit "$RELEASE" --output .circleci/config.yml
~~~

このファイルだけを新しい1コミットに含める。各ジョブの checkout 検査は、専用ブランチ、リポジトリ、唯一の親、生成物との一致を検査する。公開用設定は orbss/yamllint@2.3.0 を直接参照する。setup で作る consumer-inline.yml は公開前の構造確認用。

各ジョブの artifact を取得し、保存先名から下のディレクトリ構成を保つ。次の例の ARTIFACTS は minimal、boolean-runtime、output-file-runtime、consumer-route などが入るジョブごとの親ディレクトリとする。D08 では yamllint-d08-results と yamllint-d08-evidence の両方を置く。結果は1ジョブずつ確認する。端末に出る PASS はそのジョブの期待結果を確認できたことを表す。

~~~sh
python .circleci/judge-consumer.py --job "$JOB" --job-status success \
  --job-url "$JOB_URL" --release "$RELEASE" --consumer "$CONSUMER" --artifacts "$ARTIFACTS"
~~~

失敗3件では、.circleci/consumer/ 内の対応する空の様式を別の場所にコピーする。D08 は d08-record.template.json、K2 は k2-lint-error-record.template.json、K4 は k4-managed-record.template.json。元の様式は空欄のまま保つ。実行者は UI に表示された順で全 step の状態を記録し、直前の step、失敗 step の終了値、診断全文（終了値を通知する CircleCI の末尾行を除く）、always の確認、artifact の取得方法、確認者・タイムゾーン付き時刻を記入する。予期しない skip も表示どおり記録する。ジョブ URL は artifact の identity が示す CircleCI ジョブを開いて照合する。

D08 の version_output は Show yamllint version の出力1行。K2 は版表示と選択環境の本体の版、K4 は準備 step に表示される **導入要求版** を記録する。K4 で基底が yamllint を読み込めないことは base-before.json と base-after.json で確認する。K2・K4 の runtime の残りは準備 step の image、OS、Python の完全版、対象 Python の絶対パスを写す。

~~~sh
python .circleci/judge-consumer.py --job "$JOB" --job-status failed \
  --job-url "$JOB_URL" --release "$RELEASE" --consumer "$CONSUMER" \
  --artifacts "$ARTIFACTS" --record "$UI_RECORD"
~~~

K4 の pip 判定は次の3種類。直接観測も独立した裏付けも成立しない場合、コマンドは UNCONFIRMED と終了値1を返す。実際の pip 起動、他の必須証拠の欠落、ジョブや版の取り違えは合格にならない。

| pip 判定 | 必要な証拠 |
| --- | --- |
| direct | 同じジョブの公開版 install の直前・直後で動かした観測器のハッシュ、有効な開始・終了対照、検査プロセスを含む生ログ、pip 起動0件 |
| supported by final RC | 直接観測が未確認のとき、同じコマンドに --rc-artifacts を追加し、最終 RC の別ジョブ route-e04-r2 から取得した route-verification ディレクトリを渡す。SHA、実行環境、観測器、L4 件数、拒否と pip 起動・停止の対照を照合する |
| unconfirmed | 直接観測が成立せず、独立した最終 RC の裏付けも未確認 |

K4 の consumer-route には両観測ファイル、identity.json、base-before.json、base-after.json、対象・囮の launches.jsonl、結果ファイル一覧、pip-collection.json、取得できた pip 配下の記録、check.json が含まれる。空ログを起動0件の証明には使わない。公開版による実行結果と人間の UI 記録を #5572 に残す。
