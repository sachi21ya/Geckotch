# Geckotch を試してくれる人へ（rc18）

## 何をする道具か

- Godot 4 のゲームで、AI がゲームを読んでテストを書く（最初に 1 回、60 分ほど）。テストは答えを決めず、ゲームの中の値を出すだけ。
- コミットのたびに、最後のコミットとその 1 つ前でそのテストを回し、値の変わった所を一覧にする。あなたはテストもテストの答えも書かなくてよい。
- 前の方法（テストを使わず、ゲームを同じ手順で動かして比べる）も残してある。録った遊びを両方の版で再生し、途中から別の進み方をした所も知らせる。
- 変わったのが意図どおりかは、あなたが決める（バグだと言い切る道具ではない）。

## 入れる（Windows、PowerShell で 1 行）

先に、サインインした Claude Code（https://claude.com/claude-code）を用意する。無いと、入れる台本がそう言って止まる。

ゲームのフォルダ（`project.godot` のある所か、その上のリポジトリ）を付けて、次の 1 行を回す。zip をホームに展開して入れる：
`Expand-Archive <geckotch-xxxxxxx.zip のパス> -DestinationPath $HOME -Force; powershell -ExecutionPolicy Bypass -File $HOME\geckotch\install.ps1 <ゲームのフォルダ>`
   - uv が無ければ、入れてよいか 1 回だけ聞く。Godot 4 の console 版が見つからなければ止まる。そのときは console 版の exe の場所を 2 つ目の引数に付けて、同じ 1 行を回し直す：`… install.ps1 <ゲームのフォルダ> <Godot の console 版の exe>`。見つけた物か渡した物を設定に書く。
   - Claude Code に MCP の `geckotch` を足す。終わると PowerShell に戻る。Claude Code を起動し直して「最新のコミットを Geckotch で確かめて」と頼む。
   - 画面は、ゲームのフォルダで `uv run --no-dev --project $HOME\geckotch nightplay ui` で開く（Ctrl+C で止める）。
   - 言葉：英語の Windows（か `NIGHTPLAY_LANG=en`）では、Geckotch の出す文をすべて英語で出す（画面、報告の表、確かめの文とログ、setup、doctor、設定のファイルの誤り）。`NIGHTPLAY_LANG=ja` で日本語のまま。
   - 新しい版を入れるときも同じ 1 行。何度回しても壊れない（足した物を置き換える）。版ごとの変わった所は、zip の中の `CHANGES.md` にある。

## お願い

1. **最初に 1 回「テストを作る」を押す。** 60 分ほど。AI（Claude Code の claude -p、opus）がゲームを読んでテストを書き、門で確かめる。門を通ったテストだけが `nightplay\ai_tests` に入る。ゲームが大きく変わったら、また押してよい（前のテストは横に残る）。
   - 押す前に、画面の「AI のテストの見つけの仕分け」で同意してほしい。見つけが変更の狙いどおりかを AI に 2 回聞いて、狙いどおりの物を落とす。同意が無いと聞かず、誤報が増える。
2. **コミットのたびに「最後のコミットを確かめる」を押す。** 作ったテストで、ひとつ前のコミットと今を比べる。15〜30 分。ゲームの窓は出ない。終わると、いちばん新しい確かめが開き、変わった値が報告に出る。
   - テストがまだ無いと「先にテストを作る」と出る。
   - 「前の方法で確かめる」は、テストを使わない前の確かめ（1〜15 分）。下の見方は、こちらの結果のもの。
   - 見出しの「N 件（値 K 個）」が、説明のつかない変化の数。隣の「説明のつく違い」は、コミットの説明どおりらしい物と、数値の調整らしい物。数えた行が 0 の時は、説明のつく行を開いて出す。
   - 0 件の下に「変えた所は通っていない」と出たら、その 0 件は「変わっていない」という意味ではない。変えた所を通るように遊んで、テープを録ってほしい（下の 3）。
3. **遊びを 2〜3 本録る。** 画面の「遊びを録る」を押すと、ゲームが開く。メニューを抜けて、ゲームの中まで遊んでから窓を閉じる（3 分ほど）。窓を最大化したり大きさを変えたりしない。違う遊び方で何本か録ると、届く所が増える。
   - 画面の「録った遊び」に、録ったテープ（長さ・通った場面・同じ版で揃うか）と、次に録るとよい場面が出る。「録り直して」と出たテープは録り直す。要らないテープは「消す」で `nightplay\tapes\deleted` に移せる。
4. **FB を送る。** 確かめの値の上にある 2 問に答える（いちばん知りたいこと）：
   - 「この中に、知らなかった変化はあった？ それを見て何をした？」：直した／確かめた／放っておいた／知らなかった変化は無かった
   - 「次に確かめるコミットはいつ？」：日付（空でもよい）
   変わった値ごとに「本当のバグ／意図した変更／分からない」を付け、役に立った度（1〜5）とひとことを入れて、**「FB を残す」**を押す。送るときは「FB を書き出す」→ 中身を見て「この中身で書き出す」→ できた zip（ゲームの `nightplay\feedback\` の中）を DM で送ってほしい。

## 確かめを速める（してもしなくてもよい、既定は切）

- テスト 1 回が長いゲームでは、Godot を速めて回すと（`--fixed-fps 60 --disable-vsync`）確かめが短くなることがある。私たちが試したゲームでは次のとおり。
  - 1 回が長いゲーム：比べ 1 組にかかる時間が 424 秒 → 225 秒。
  - 別のゲーム：テスト 1 回が 198 秒 → 109 秒。ただし 19871 個の値のうち 1 個が、速めると違ったので、切のまま。
  - 1 回が 40 秒ほどのゲームでは、速めてもほとんど変わらなかった。
- 速めると値が変わるゲームがあるので、使う前に確かめる。ゲームのフォルダで `uv run --no-dev --project $HOME\geckotch nightplay fast-check`。
  - 最後のコミットで、普通の速さで 2 回、速めて 4 回、1 回ずつ回す。上の 2 つ目のゲームで 14 分。結果は出力と画面の一覧に出る。
  - 「速めても同じ」と出た時だけ、`nightplay\nightplay.yaml` の `godot:` の下に `fast: true` と書く。Geckotch はこのファイルを書き換えない。
  - 「速めると違う」と出たら、違った値の名前（先頭 5 個と「ほか N 個」）が一緒に出る。時刻から作る値なのか、速めるとゲームの動きが変わるのかを見て、あなたが決める。迷ったら書かない（既定は切のまま）。
  - 「決められない」（普通の速さの 2 回が揃わない、記録が残らない）の時も書かない。

## 外に送る物

- 送り先は 1 つ：この PC の Claude Code（claude -p）が、いつも送っている Anthropic。あなたの Claude の枠を使う。送るのは次の 2 つの時だけ。
  - 「テストを作る」を押した時：書き手が読んだゲームの木（その版のコードと素材のうち、書き手が開いた物）。
  - 確かめで見つけが出た時（仕分けに同意した時だけ）：2 つの版の差分、違った値、その値を出したテストの中身。
- ほかは送らない。画面はこの PC の中（127.0.0.1）だけで動く。確かめの結果もこの PC に残る。FB の zip も、あなたが DM で送るまで PC から出ない。
- 仕分けをやめるときは、NightPlay の作業フォルダ（`%LOCALAPPDATA%\NightPlay\` の下）の `triage-consent.json` を消す。
- zip に入るのは、確かめの日時、コミットの短い印、変わった値の名前（場面やノードの名前、ゲームの画面の文字を含むことがある）、仕分けの答え、回し直して何回中何回出たかの数、あなたの見立て、2 問の答え、役に立った度とひとことだけ。前後の値、コード、ファイルのパスは入らない。書き出す前に、中身がそのまま画面に出る。

## 困ったとき

- まず `nightplay doctor`：ゲームのフォルダで `uv run --no-dev --project $HOME\geckotch nightplay doctor`（画面なら「この PC を確かめる」）。邪魔になっている物が ✗ で、直し方と一緒に 1 行ずつ出る。困ったら、出た行をそのまま DM に貼ってほしい（ホームのフォルダは ~ に替えてあり、どこにも送らない）。
- 画面の上に「つなぎ直している」と出たら、少し待つ。戻ればボタンがまた使える。nightplay ui を開き直したときは、前のタブが自分で読み直す（ひとことの欄に残していない文字がある時だけ、写してから F5 で読み直す）。
- 入れる途中で止まった：理由は止まった行に出る。同じ理由が `<ゲームのフォルダ>\nightplay\setup-last.txt` にも残る（ゲームが見つからなかったときは `$HOME\geckotch\setup-last.txt`）。その中身を DM で。設定のファイルを手で直して止まったときは、どこの下に書くかが 1 行で出る。
- 確かめが止まった：画面に理由とログの場所が出て、一覧に「止まった」と残る。そのログを DM で。
- 消すとき：`<ゲームのフォルダ>\nightplay\`、`%LOCALAPPDATA%\NightPlay\`、`$HOME\geckotch` の 3 つを消す。ゲームのファイル、ブランチ、履歴は変えていない。

初めての PC（uv も Python も入っていない PC）で入れた報告は、特に歓迎する。どこで何秒かかったか、何を聞かれたかを教えてほしい。

## ライセンス

- Geckotch のライセンスは Apache License 2.0（zip の `LICENSE`）。入れる部品は、それぞれのライセンスのまま（`THIRD-PARTY.md`）。

---

# For people trying Geckotch (rc18)

## What it does

- For a Godot 4 game, an AI reads the game and writes tests (once at first, about 60 minutes). The tests decide no answers; they only print values from inside the game.
- After each commit, it runs those tests on your last commit and the one before it and lists the values that changed. You write no tests and no expected answers.
- The old way is kept too (no tests: it runs the game the same way on both and compares). It plays your recorded plays on both versions and tells you where the new one went another way.
- Whether a change was intended is yours to say: it does not claim to find bugs.

## Install (Windows, one line in PowerShell)

First have Claude Code, signed in (https://claude.com/claude-code). Without it the installer says so and stops.

Run this one line with your game folder (the one with `project.godot`, or the repository above it). It unzips into your home folder and installs:
`Expand-Archive <path to geckotch-xxxxxxx.zip> -DestinationPath $HOME -Force; powershell -ExecutionPolicy Bypass -File $HOME\geckotch\install.ps1 <your game folder>`
   - If uv is missing, it asks once whether to install it. If it cannot find Godot 4's console build, it stops: run the same line again with the console exe as a second word: `... install.ps1 <your game folder> <Godot's console exe>`. The Godot found or given is written in the settings.
   - It adds the MCP server `geckotch` to Claude Code, and PowerShell comes back. Restart Claude Code and ask it to "check the latest commit with Geckotch".
   - The page opens with `uv run --no-dev --project $HOME\geckotch nightplay ui` in your game folder (Ctrl+C stops it).
   - Language: on a Windows set to English (or with `NIGHTPLAY_LANG=en`), everything Geckotch says is in English: the page, the report table, the check's messages and logs, setup, doctor and the settings files' errors. `NIGHTPLAY_LANG=ja` keeps Japanese. If the page comes up in Japanese, run `setx NIGHTPLAY_LANG en` in PowerShell, then open a new PowerShell window. On an English page the buttons read "Make the tests", "Check the last commit", "Check the old way", "Record a play", "Keep feedback" and "Export feedback".
   - A newer version installs with the same line. Running it again breaks nothing: it replaces what it added. What changed in each version is in `CHANGES.md` in the zip (in Japanese).

## What we ask

1. **Press 「テストを作る」 (make the tests) once, first.** About 60 minutes. An AI (Claude Code's claude -p, opus) reads the game and writes tests, and a gate checks them. Only tests that pass the gate go into `nightplay\ai_tests`. Press it again when the game has changed a lot (the tests before are kept beside them).
   - Before you press it, please say yes under "Sorting the AI tests' finds" on the page. A find is then asked of the AI twice, whether the change meant it, and the meant ones are dropped. Without your yes nothing is asked, and there are more false alarms.
2. **Press 「最後のコミットを確かめる」 (check the last commit) after each commit.** It compares the commit before with now, with the tests made. 15–30 minutes, no game window. The newest check opens when it ends, with the values that changed in its report.
   - With no tests yet, it says to make them first.
   - 「前の方法で確かめる」 (check the old way) is the check without tests (1–15 minutes). What follows is about its results.
   - The count on top, "N 件（値 K 個）", is the changes nothing explains (N rows, K values). Beside it, 「説明のつく違い」 (explained differences) counts those the commit itself explains or that move with numbers it tuned; when nothing is counted, they are shown open.
   - When 「変えた所は通っていない」 (the changed code was not reached) shows under 0 件, that 0 does not mean nothing changed. Play through what you changed and record a play there (step 3).
3. **Record 2–3 plays.** Press 「遊びを録る」 (record a play): the game opens. Get past the menu and play inside the game, then close the window (about 3 minutes). Do not maximise or resize the window. Several plays, played differently, reach more of the game.
   - The page's 「録った遊び」 (recorded plays) lists your tapes (length, scenes they went through, whether they replay the same) and the scenes to record next. Record again a tape marked 「録り直して」 (record again). 「消す」 (delete) moves a tape to `nightplay\tapes\deleted`.
4. **Send feedback.** Answer the two questions above the check's values (what we most want to know):
   - "Was there a change here you did not know of? What did you do about it?": fixed it / checked it / left it / there was none
   - "When will you check a commit next?": a date (may be empty)
   Mark each changed value (a real bug, an intended change, cannot tell), rate the report 1–5, add a remark, and press **「FB を残す」** (keep the feedback). To send it, press 「FB を書き出す」, look at the contents, press 「この中身で書き出す」 and send us the zip (in your game's `nightplay\feedback\`) by DM.

## Speeding the checks up (optional, off by default)

- For a game whose test run is long, running Godot sped up (`--fixed-fps 60 --disable-vsync`) can make checks shorter. On the games we tried:
  - A game with long runs: one comparison took 424 seconds → 225 seconds.
  - Another game: one test run took 198 seconds → 109 seconds. But 1 of its 19871 values differed sped up, so it stays off.
  - A game whose runs take about 40 seconds hardly changed.
- Some games show other values sped up, so check first. In your game folder: `uv run --no-dev --project $HOME\geckotch nightplay fast-check`.
  - On your last commit, it runs the tests twice at normal speed and 4 times sped up, one at a time. 14 minutes on the second game above. The result shows in the output and in the page's list.
  - Only when it says "The same sped up", write `fast: true` under `godot:` in `nightplay\nightplay.yaml`. Geckotch never edits that file.
  - When it says "Different sped up", it names the values that differed (the first 5, then how many more). Look at them and decide yourself: a value made from the clock, or a game that plays differently sped up. When in doubt, do not write it (it stays off by default).
  - When it says "Cannot decide" (the 2 normal runs differ, or a run left no log), do not write it either.

## What leaves your PC

- One place only: Anthropic, where this PC's Claude Code (claude -p) always sends. It uses your Claude plan. Only at two times:
  - When you press 「テストを作る」: the game's tree the writer reads (the code and assets of that version the writer opens).
  - When a check finds something (only once you said yes to triage): the two versions' difference, the values that changed, and the tests that printed them.
- Nothing else. The page runs on this PC only (127.0.0.1), and the checks' results stay on it. The feedback zip stays on your PC until you send it.
- To stop the triage, delete `triage-consent.json` in NightPlay's work folder (under `%LOCALAPPDATA%\NightPlay\`).
- The zip holds the check's time, short commit ids, the names of changed values (scene and node names, sometimes text your game shows), the answers, how many of the reruns showed each value again, your marks, your two answers, rating and remark. No values, no code, no paths. You see its exact contents before it is written.

## If something goes wrong

- First `nightplay doctor`: in your game folder, `uv run --no-dev --project $HOME\geckotch nightplay doctor` (on the page, 「この PC を確かめる」). Whatever is in the way shows as ✗, one line each, with how to put it right. If you are stuck, paste the lines into a DM as they are (your home folder shows as ~; nothing is sent anywhere).
- The page says it is reconnecting (「つなぎ直している」) at the top: wait a moment; its buttons come back. When you open nightplay ui again, an old tab reads itself anew (unless the remark box holds text not kept yet: copy it, then press F5).
- The install stopped: the reason is on the line where it stopped, and kept in `<your game folder>\nightplay\setup-last.txt` (`$HOME\geckotch\setup-last.txt` when no game was found). Send us that file. If a settings file you edited by hand stops it, one line says under which key to write the setting.
- A check stopped: the page shows why and where its log is, and the list keeps it as stopped. Send us that log.
- To remove it: delete `<your game folder>\nightplay\`, `%LOCALAPPDATA%\NightPlay\` and `$HOME\geckotch`. Your game's files, branches and history are not changed.

Reports from a first install on a PC with neither uv nor Python are especially welcome: where it took how long, and what it asked.

## Licence

- Geckotch is licensed under the Apache License 2.0 (`LICENSE` in the zip). The packages it installs keep their own licences (`THIRD-PARTY.md`).
