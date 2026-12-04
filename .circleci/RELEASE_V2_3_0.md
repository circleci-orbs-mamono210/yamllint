## yamllint Orb v2.3.0 の公開手順

対象は Git タグ `v2.3.0` と Orb Registry の `orbss/yamllint@2.3.0`。#5571 で比較手順と試験を準備し、#5574 で最終 RC の決定・公開・実物の照合を行う。公開後の利用側検証は #5572 が担当する。[検証計画 §6.4](VERIFICATION_PLAN_V2_3_0.md#64-全内容比較と最終-rc-前の資産準備)

### 1. #5571 から #5574 へ渡す記録

#5571 の変更が入った `main` の完全な SHA と、その revision の setup ジョブ URL を記録する。setup の `phase5-config/contract-result.json` で `identity.commit`、`inherited_verification.feature_suite_sha256` の比較ツール・試験・本手順の SHA-256、`release_target`、`discovered_release_tests`、`scheduled_suites` を確認できる。#5570 の consumer 資産の revision も併記する。

| 照合対象 | #5574 の最終 RC でも確認する値 |
| --- | --- |
| 比較試験 | 4つの compatibility ジョブすべての `compatibility/results.json` に `test-compare-orbs.py` が1回ずつあり、各15件・終了値0・`passed: true`。対応する試験ログの実件数とも一致 |
| consumer 試験 | Python 3.14 の2ジョブで `test-consumer-template.py` 18件と `test-consumer-routes.py` 14件がすべて合格 |
| 判定能力 | 同一内容は PASS。RC・タグ CI・公開版のどれか1入力だけの変更は MISMATCH。3入力とも同じ旧版の利用例、旧版指定、取得元に別版を記した記録は FAIL |

### 2. 最終 RC を固定する

1. Phase 1〜5 の必須条件と #5570・#5571 の反映を確認する。`CHANGELOG.md` の対象見出しを `## [2.3.0] - YYYY-MM-DD` とし、予定公開日を日本時間で確定する。`[2.3.0]` は `v2.2.0...v2.3.0`、`[Unreleased]` は `v2.3.0...HEAD` の比較リンクを指す。
2. この内容を含む `main` の完全な Git SHA を最終 RC として記録する。以後に公開日を含む変更が入った場合は新しい RC を固定し、その SHA でこの節の確認をやり直す。
3. 同じ SHA で setup の `lint-pack` 5ジョブ（lint、pack、review、shellcheck、continue）、下流 `test-deploy` の pack が要求する展開後25ジョブ（既存11＋compatibility 4＋output-file 4＋追加経路6）、続く pack の成功を確認する。
4. setup の `phase5-config/orb.yml`、`contract-result.json`、`contract-negative-controls.log`、consumer の設定・展開結果を確保する。4つの compatibility 結果と試験ログ、output-file・boolean の結果、および #5573・#5568 の追加6ジョブの `route-verification` を SHA・ジョブに対応付ける。L1〜L4 の実行環境・suite・件数、別 run step の観測と K7 の判断根拠を #5561 と照合する。#5561 の判定は K0〜K5、成功8件・意図した失敗3件。最終 RC の結果を #5572 に渡す。

| 版の確認 | いつ、どの証拠で確認するか |
| --- | --- |
| 完全な版参照 | 最終 RC の setup 結果の `readme_references` で README の本文中の全参照と完全な設定例の import を行単位で、`example_references` で `src/examples/` の各例を個別に確認する。すべて `orbss/yamllint@2.3.0`。setup は packed Orb の利用例の一覧と各 import も照合する。 |
| RC011 の major | タグ CI の `orb-tools/review` ログで RC011 の実行・合格を確認する。この検査は各利用例の major とタグの major（2）を照合する。同じ major の `2.2.0` はこの条件を満たす。ブランチ上の skip はタグでの合格に数えない。 |

### 3. 公開直前の確認と承認

| 確認項目 | 記録する内容 |
| --- | --- |
| Git の権限とタグ | 対象リポジトリにタグを作成・push できる担当者を確認する。対象 remote で `git ls-remote --exit-code --tags origin refs/tags/v2.3.0` を実行する。終了値2だけが該当タグなし。0なら既存、その他の失敗は未確認。 |
| Registry の版 | `circleci orb get orbss/yamllint`（CLI 1.11.0）または Registry の版一覧で namespace と Orb 名を確認し、一覧に完全な `2.3.0` がないことを確認する。最新1件、取得エラー、不完全な一覧では未確認。 |
| 公開権限 | タグのパイプラインが Context `CIRCLECI_ORBS` を利用でき、既存の production publish に使う主体が `orbss` の namespace を所有する組織の owner であることを管理者と確認する。記録は確認者・時刻・結果に限る。[CircleCI の production Orb 公開権限](https://circleci.com/docs/orbs/use/orb-concepts/#production-registry-orbs) |
| 公開承認 | 上記の確認日時・結果、完全な RC SHA、タグ `v2.3.0`、公開先 `orbss/yamllint@2.3.0`、対象 CI を提示し、人間がこの組み合わせの公開を明示的に承認した記録を残す。既存・確認不能・権限不足があれば停止する。 |

承認後、対象 remote と SHA を照合した checkout から、承認された RC に軽量タグを作り、そのタグ1本を通常の push で送る。下記の `RC_SHA` は承認された40桁の SHA。

~~~sh
git tag v2.3.0 "${RC_SHA:?承認された RC SHA が必要}" &&
  git push origin refs/tags/v2.3.0:refs/tags/v2.3.0
~~~

remote のタグが指す実際の commit を確認する。タグパイプラインで RC011、全必須ジョブ、下流 pack、Context を使う `orb-tools/publish`（`pub_type: production`）の成功を順に記録する。タグターゲット、パイプライン・ジョブの URL、Registry で観測した公開日時（UTC・JST）を控える。

**通信切断・中断時**は、通常の push や公開を再実行する前に remote タグの有無・指す SHA、既存タグパイプラインの状態、Registry の対象版を再取得する。タグが正しい SHA にあれば、起動済みのパイプラインと結果を追う。版が存在すれば、その公開物を取得して照合する。タグの SHA が違う、版だけがある、公開失敗、結果不明などは観測値を保存し #5574 で人間に戻す。タグの強制更新・削除・再作成、別版の選択、直接 publish は行わない。

### 4. 3つの実物を全内容で比較する

ローカルの保存先を入力ごとに分け、3つとも個別に取得する。安定したジョブ URL を使い、認証情報・署名付きダウンロード URL を記録へ入れない。

| 役割 | 個別に取得する入力 | 記録する出所と revision |
| --- | --- | --- |
| `rc` | 最終 RC の `orb-tools/continue` の artifact `phase5-config/orb.yml` | main の完全な RC SHA、RC パイプライン番号・ジョブ URL・artifact 名 |
| `tag-ci` | タグ CI の `orb-tools/continue` の artifact `phase5-config/orb.yml` | remote で確認したタグの commit、タグのパイプライン番号・ジョブ URL・artifact 名 |
| `published` | `circleci orb source orbss/yamllint@2.3.0` の出力 | 完全な Registry 参照、取得コマンド・CLI 版・取得時刻。下流 pack の出力は production publish が受け取り、独立したダウンロード用 artifact はない。 |

以下は最終 RC のクリーンな checkout で実行する。環境変数には上表の実測値を渡す。`TAG_COMMIT` は remote で観測したターゲット、`PUBLISHED_AT` は UTC offset 付きの実際の公開日時、`EVIDENCE` は今回の3入力を保存したディレクトリ。

~~~sh
python .circleci/compare-orbs.py \
  --rc "${EVIDENCE:?}/rc.yml" --tag-ci "$EVIDENCE/tag-ci.yml" --published "$EVIDENCE/published.yml" \
  --source "rc=phase5-config/orb.yml, RC pipeline ${RC_PIPELINE:?}, job ${RC_JOB_URL:?}" \
  --source "tag-ci=phase5-config/orb.yml, tag pipeline ${TAG_PIPELINE:?}, job ${TAG_JOB_URL:?}" \
  --source "published=circleci orb source orbss/yamllint@2.3.0 (CLI ${CLI_VERSION:?}, ${FETCHED_AT:?})" \
  --version 2.3.0 --rc-commit "${RC_SHA:?}" --tag v2.3.0 --tag-commit "${TAG_COMMIT:?}" \
  --tag-pipeline "${TAG_PIPELINE_URL:?}" --published-at "${PUBLISHED_AT:?}" \
  --checked-by "${CHECKED_BY:?}" --output "$EVIDENCE/compare-report-v2.3.0.json"
~~~

終了値0かつ `result=PASS` を要求する。全キー・配列順・スカラーの型と文字列（スクリプト内の空白・改行を含む）を照合する。YAML のコメント、表示上の引用、マッピングの順序は一致判定に影響しない。報告には入力別の取得元・宣言した revision・ファイル名・生バイトと正規化後の SHA-256、差分の位置、実行ツールの固定値・checkout SHA・確認者・日時が残る。3入力が同じでも、版やタグ、JST の CHANGELOG 日付などに矛盾があれば FAIL になる。

#5574 は3入力と報告の保管先を記録し、#5572 へ引き渡す。失敗した報告も保持し、再照合時は新しい出力名を使う。公開後に比較または consumer 検証が失敗した場合は、公開済みの版と未解決の検証をそれぞれ記録する。[公開版 consumer の手順](CONSUMER_V2_3_0.md)
