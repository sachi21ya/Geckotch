> This is the manual shipped inside the rc19-d4 zip, unchanged below this note except for the wording of in-house numbers, the red values and how to remove the Claude Code tools. Where it says to unzip into your home folder, `git clone https://github.com/sachi21ya/geckotch $HOME\geckotch` does the same; then run `install.ps1` as shown. Where it says a held-out measurement is running: it has finished, and the result is in the [README](../README.md). Where it asks you to send feedback by DM, an issue on this repository works too.

# Geckotch (preview)

For each change to your Godot 4 game, Geckotch plays the version before and the version after in the same way, and lists the places where the behaviour changed. You write no tests and no expected answers. Whether a change was meant is for you to decide: the list is not a verdict on bugs.

日本語は下にある（[日本語](#日本語)）。

## First report (Windows, about 30 minutes)

### What you need

- Windows 10 or 11.
- A Godot 4 game kept in git, with at least two commits. Geckotch compares commits; it does not see changes you have not committed.
- The **console** build of Godot 4 (`Godot_v4.x-stable_win64_console.exe`, in the same download as the normal one).
- git on the PATH.
- Claude Code, signed in (https://claude.com/claude-code): Geckotch is used from it, and its AI is Claude Code's `claude -p`. The installer stops and says so when Claude Code is missing.
- Nothing else: step 1 installs uv (Python and the packages) with its official installer when it is missing.

### One line, then one step and one recommended

1. In PowerShell, this one line unzips Geckotch into your home folder and runs its installer with your game's folder (the one with `project.godot`, or the repository above it):

   ```powershell
   Expand-Archive <path to geckotch-xxxxxxx.zip> -DestinationPath $HOME -Force; powershell -ExecutionPolicy Bypass -File $HOME\geckotch\install.ps1 <your game folder>
   ```

   What it downloads: uv from astral.sh (only when uv is missing, and only after you answer y), then Python 3.12 and the packages from PyPI through uv. Nothing else is fetched.

   It installs uv if it is missing, then the packages (first time 1–5 minutes), finds Godot 4 (the console build; if it cannot find one, it stops and says to run the line again with the console exe as a second word: `... install.ps1 <your game folder> <Godot's console exe>`; the Godot found or given is written in the settings), adds the MCP server `geckotch` to Claude Code for this game (for your user, in every folder), writes `nightplay\nightplay.yaml`, `nightplay\geckotch.yaml` and `nightplay\.gitignore` beside `project.godot` (you need not commit them), and comes back with two lines: ask Claude Code, or open the page. `-ExecutionPolicy Bypass` is for that one run only. The same line installs a newer version, and can be run again at any time: it replaces what it added. Run it with another game's folder to point Claude Code's `geckotch` at that game.

2. To use the page, run `uv run --no-dev --project $HOME\geckotch nightplay ui` in your game folder (Ctrl+C stops it). On the page, press **最後のコミットを確かめる** (check the last commit). It compares your last commit with the one before it: 1–15 minutes, depending on the game (measured: 1 minute 30 on a small 3D game, 6 minutes on a horror game, 10 on its first run), Godot runs without a window. The page then lists the values that changed, each with what Geckotch made of it:
   - **説明のない変化** (a change nothing explains): the rows to look at. Compare each with what you changed.
   - **コミットの説明どおりらしい** (as the commit says) and **数値の調整らしい** (numbers tuned): differences the change itself explains.
   - **数値の調整らしい（逆に動かした版でも同じ所が動く）** (Geckotch turned the changed number the other way, and the same value moved): what touching that number does.
   The count on top is the first kind only, with how many values its rows are (one value in each of 12 runs is 12 rows); beside it, **説明のつく違い** counts the others. When nothing is counted they are shown open, so a change of your own is in view.
   When **変えた所は通っていない** (the changed code was not reached) is shown, no run went through the functions you changed, or through the lines you changed in them: 0 then does not mean nothing changed. Record a play that goes there (step 3).

   Your feedback helps: mark each changed value (a real bug, an intended change, cannot tell), rate the report 1–5, then press **FB を書き出す**. The page first shows exactly what will be written: the value names (these include your game's scene and node names, e.g. `menu/credits/CreditsLabel`, and sometimes text your game shows on screen) your marks and your answers to two questions (whether you met a change you did not know of and what you did; when you will check next), with no values, no code and no paths. If you are fine with it, press **この中身で書き出す**: it writes one zip in your game's `nightplay\feedback\`; send it to us by DM. Nothing is sent by itself.

3. Recommended: press **遊びを録る** (record a play) once. Your game opens on your screen from its start; get past the menu and play inside the game for about 3 minutes as a player would, without maximising or resizing the window, then close it. Record two or three plays, played differently: each reaches other parts of the game. Geckotch then plays your recording once more on the same version (a few minutes, no window) and keeps it only if it goes the same way. From then on, the button also plays every kept recording on the old and the new version and lists, as **再生でずれた** (left the recording), where the new version went another way. A recording the old version cannot follow any more is not used and the page asks you to record it again.

### By hand (optional)

- Compare any two commits: `uv run --no-dev --project $HOME\geckotch nightplay twin --base HEAD~1` in your game folder (`--base` takes anything git understands). It ends with the path of a table file. If the table says the count cannot be trusted, the play stayed on a loading screen or a menu, and "no difference" then does not mean nothing changed.
- From Claude Code (step 1 added `geckotch` to it): restart Claude Code and ask "check what changed in the last commit with Geckotch". It runs D (below). The tools of this page's check (`check_start`, `check_status` and the others) are not offered by default; to have them too, set `GECKOTCH_LEGACY_TOOLS=1` (for example `setx GECKOTCH_LEGACY_TOOLS 1`, then restart Claude Code).
- Language: on a Windows set to English (or with `NIGHTPLAY_LANG=en`), everything Geckotch says is in English: the page, the report table, the check's messages and logs, setup, doctor and the settings files' errors. `NIGHTPLAY_LANG=ja` keeps Japanese. If the page comes up in Japanese, run `setx NIGHTPLAY_LANG en` in PowerShell, then open a new PowerShell window.

### What it writes, and where

| Where | What | Remove with |
| --- | --- | --- |
| `<your game folder>\nightplay\` | settings (`nightplay.yaml`, `geckotch.yaml`, `.gitignore`), your recordings (`tapes\`) and feedback; with Claude Code's `observe`, also `ai_tests\` | delete the folder |
| `%LOCALAPPDATA%\NightPlay\twin\<repo>-<8 characters>\` | a private clone of your repository, two working copies, the reports, the logs. About 2–3 times your game's size | delete the folder |
| `$HOME\geckotch\.venv\` | Python and the packages | delete `$HOME\geckotch` |
| Claude Code's user settings | the MCP server `geckotch` | `claude mcp remove -s user geckotch` |

- Your game's own files, branches and git history are not changed. The add-on (`addons\nightplay\`) is copied only into the working copies, not into your game folder.
- Each Godot run gets its own `user://`: `APPDATA` and `LOCALAPPDATA` point into the work folder, so your real saves and settings under `%APPDATA%` are not read or written.

### What is sent to an LLM

- The page and `nightplay twin` send nothing anywhere; the page is served on this PC only (127.0.0.1). It reads your diff on your PC to explain differences.
- Through Claude Code, the tools' answers (at most 20 lines: the verdict, the names and values that changed, file paths) become part of your Claude Code conversation and go to Anthropic under your Claude Code account, as any tool output does. Claude Code may also read your code, as it does anyway.
- `nightplay classify` (not part of the first report) sends a found failure and quotes from your game's documents to the Claude API with your `ANTHROPIC_API_KEY`.

### Licence

Geckotch is licensed under the Apache License 2.0 (see `LICENSE`). The packages it installs keep their own licences (`THIRD-PARTY.md`).

### Limits

- Windows only for now. Tested with Godot 4.7 on one horror game; other games may need settings (the play may not get past a menu).
- It lists behaviour that changed between two commits on one PC. It does not catch problems that depend on the device, the controller or the CPU.

### Try D (preview): an AI writes tests for each change

`uv run --no-dev --project $HOME\geckotch nightplay diff HEAD~1 HEAD` in your game folder (after step 1). An AI (Claude Code's `claude -p`, Opus) reads the diff between the two commits and writes 2–5 tests on the older version that print the values the change touches; a gate keeps them only if they run on the older version, print at least one value and touch no game file; they run on both versions (headless) and the report lists the values that differ. It ends with the path of `report.md`.

- From Claude Code: ask it to check the last commit with Geckotch's D. The tools `diff_start`, `diff_status` and `diff_result` run the same `nightplay diff` in the background and give back the verdict, the values that changed (the first 5) and where `report.md` is. Claude Code is told the cost and what is sent, and to ask you before it starts. The old way's tools are not offered by default (`GECKOTCH_LEGACY_TOOLS=1` brings them back).
- Write twice (optional): `nightplay diff --twice HEAD~1 HEAD` (from Claude Code: ask for the careful check). Two AI writers write and run apart, and a change is told when either of them tells one; the report says which try told it. The report's body is the answering try's: the other try's failures and missing reports are in its `try-<n>/report.md`. It takes about twice the cost and the time: the 3 USD and 15 minute stops apply to each try. Once stays the default.
- Write again when the gate fails (optional): `nightplay diff --retry-on-gate-fail HEAD~1 HEAD` (from Claude Code: `retry_on_gate_fail` of `diff_start`). Only when the gate does not pass the first tests does a second AI writer write them once more, with the same 3 USD and 15 minute stops. The cost grows only for those commits, and a writer that wrote no tests is not asked again. An estimate on one set: about half of `--twice`'s gain in finds, for about 7% more cost (about 6% of what `--twice` adds).
- **This is a preview.** In our in-house trial (real commits of about 15 games), D found 82 of 95 real bugs where the current check found 30. That is a number from our in-house trial only; a measurement on a held-out set is running and may change it.
- What it cannot say yet: how many of your bugs it finds; that it is quiet (it also reports changes you meant, so you read more than with the page's check); bugs that show only on screen; changes far from the diff (the tests look near the diff). A game that quits by itself as it starts (for example without Steam) loses tests: the report lists the runs under **報告の欠け** (missing reports), also on the console, and then says **undecided**, not "nothing changed". SCRIPT ERRORs that only the new version shows are listed apart, also when the tests pass.
- Cost per commit, as measured: the AI about 0.7–0.8 USD (up to about 1.4 USD at most) on the Claude login of your Claude Code (stopped at 3 USD and 15 minutes; an `ANTHROPIC_API_KEY` you have set is not used), Godot 4–5 minutes. Needs Claude Code installed and signed in. It was measured with Godot 4.7.2, and the AI is told the game is a Godot 4.7.2 project.
- **Sent to an LLM:** the AI reads every committed file of your older version (a copy in Geckotch's work folder: a secret you committed is in it) and the diff, through your Claude Code login. Your repository folder itself is refused to it. Nothing else.
- Everything goes to `%LOCALAPPDATA%\NightPlay\twin\<repo>-<8 characters>\diff\<date>\` (the tests, the logs, `report.md`). The copies of your game made for the AI and the runs are removed at the end. Your game folder and git history are only read.
- Git LFS: when a version's LFS contents are not on this PC (a clone without `git lfs pull`), D makes that version's copy with the LFS files left as their pointer text and measures it, and says so on the console, at the head of `report.md` and in `report.json` (`lfs_pointers`). Results that read those assets (an image's size, a sound's length) may then differ: run `git lfs pull` and check again. With the contents there, nothing changes.
- How it ends: 0 changed or nothing changed, 1 the tests did not pass the gate, 2 a ref or folder that cannot be used, 3 git, Godot or Claude Code could not start, 4 undecided (a run lost tests, a run of either version did not finish, no `func test_…` could be counted, or the runs of the old version agreed on no value to compare; the report says how many runs of the old version were lost and how), 5 the AI wrote no tests (it says what Claude Code said last: often "not signed in").
- Known weak points: the copies stay if you stop it with Ctrl+C, and a Godot left running may keep some files; a before/after given in the wrong order is not noticed; a file name with non-ASCII letters reaches the AI in git's quoted form (`"\346..."`), as in the measurement; an `apiKeyHelper` or another account in your Claude Code settings is used as Claude Code uses it (the environment variables `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` and `CLAUDE_CODE_USE_*` are removed); a run cut by its 6-minute limit is read from the log it left.

### How to read D's alerts

- When D tells you "changed", the values that differ almost always point at the part your commit changed: 102 of 103 alerts in our in-house trial.
- D also alerts on a little over 20% of changes that have no bug. Most of those (77%) are the change doing what it was meant to do. So read an alert as a prompt to check one thing: is this change the one you meant?
- Values of a kind where bugs are common (out of range, an order of magnitude, appeared or gone, true <-> false) are marked red and listed first in a "changed" report, with how many there are. Look at those first.
- These numbers come from our in-house trial, before the measurement on a held-out set. They may change.

### Advanced: recordings from your own checkpoints

By default a recording starts as your game starts and each snapshot holds what every game has: the current scene, the camera in use and the number of nodes. If your game has checkpoints and state you can read from code, write your own `nightplay\geckotch.yaml` (`starts:` names your checkpoints, `states:` and `watch:` the values to compare) and a `nightplay\states.gd`; setup keeps your file. Ask us for the format.

---

## 日本語

Godot 4 のゲームの変更のたびに、変更の前と後の版を同じ手順で動かし、振る舞いの変わった所を一覧にする。テストも、テストの答えも書かない。変わったのが意図どおりかは、使う人が決める（一覧はバグかどうかを決めるものではない）。

### 最初の報告まで（Windows、30 分ほど）

**用意する物**

- Windows 10 か 11。
- git で管理している Godot 4 のゲーム（コミットが 2 つ以上）。比べるのはコミットどうしで、コミットしていない変更は見ない。
- Godot 4 の **console 版**（`Godot_v4.x-stable_win64_console.exe`。普通の版と同じ zip に入っている）。
- PATH の通った git。
- サインインした Claude Code（https://claude.com/claude-code）。Geckotch は Claude Code から使い、AI は Claude Code の `claude -p`。無いと、入れる台本がそう言って止まる。
- ほかは要らない。uv（Python と部品を入れる）が無ければ、1 が公式の入れ方で入れる。

**1 行と、1 手と、勧めの 1 手（PowerShell）**

1. 次の 1 行で、Geckotch の zip をホームのフォルダに展開し、ゲームのフォルダ（`project.godot` のある所か、その上のリポジトリ）を付けて入れる台本を回す：
   `Expand-Archive <geckotch-xxxxxxx.zip のパス> -DestinationPath $HOME -Force; powershell -ExecutionPolicy Bypass -File $HOME\geckotch\install.ps1 <ゲームのフォルダ>`
   外から取る物：uv（astral.sh から。uv が無いときに、y と答えたときだけ）、そのあと uv が Python 3.12 と部品を PyPI から。ほかには何も取らない。
   uv が無ければ入れ、部品を入れ（初回 1〜5 分）、Godot 4 の console 版を探し（見つからなければ止まって、console 版の exe を 2 つ目の引数に付けて回し直すよう言う：`… install.ps1 <ゲームのフォルダ> <Godot の console 版の exe>`。見つけた物か渡した物を設定に書く）、Claude Code に MCP の `geckotch` をこのゲーム向けに足し（この人の分、どのフォルダでも使える）、`project.godot` の隣に `nightplay\nightplay.yaml`・`nightplay\geckotch.yaml`・`nightplay\.gitignore` を書き（コミットしなくてよい）、Claude Code に頼むか画面を開くかの 2 行を出して戻る。`-ExecutionPolicy Bypass` はその 1 回の起動だけに効く。新しい版も同じ 1 行で入る。何度回してもよい（足した物を置き換える）。別のゲームのフォルダで回すと、Claude Code の `geckotch` はそのゲームを向く。
2. 画面を使うときは、ゲームのフォルダで `uv run --no-dev --project $HOME\geckotch nightplay ui`（Ctrl+C で止める）。画面の **「最後のコミットを確かめる」** を押す。最後のコミットと 1 つ前を比べる（1〜15 分、ゲームによる。測った例：小さな 3D ゲームで 1 分半、ホラーゲームで 6 分、その初回は 10 分。Godot は窓を出さない）。終わると、変わった値が仕分けの答えと一緒に並ぶ。
   - **説明のない変化**：見る行。変えた中身と照らす。
   - **コミットの説明どおりらしい**・**数値の調整らしい**：差分が自分で言っている違い。
   - **数値の調整らしい（逆に動かした版でも同じ所が動く）**：変えた数を Geckotch が逆向きに動かしても、同じ値が動いた。その数を触ると動く所。
   上の数は「説明のない変化」だけを数え、それが値いくつ分かを添える（1 つの値が 12 回とも変わると 12 行）。隣の「説明のつく違い」がほかの行の数。数えた行が 0 のときは、それらを開いて出す（自分で変えた値が見えるように）。
   **「変えた所は通っていない」**と出たら、変えた関数か、その中の変えた行を、どの回も通っていない。そのときの 0 件は、変わっていないという意味ではない。そこを通る遊びを録る（3）。
   FB をもらえると助かる：変わった値ごとに見立て（本当のバグ／意図した変更／分からない）と役に立った度（1〜5）を付け、**「FB を書き出す」**を押す。まず書き出す中身がそのまま画面に出る。入るのは値の名前（ゲームの場面やノードの名前を含む。例：`menu/credits/CreditsLabel`。ゲームの画面の文字が入ることもある）と見立て、2 問の答え（知らなかった変化を見て何をしたか、次に確かめる日）だけで、値・コード・パスは入らない。よければ「この中身で書き出す」を押すと、ゲームの `nightplay\feedback\` に zip が 1 つできる。それを DM で送って。勝手には送らない。
3. 勧め：**「遊びを録る」**を 1 回押す。ゲームが始まりから画面に開く。メニューを抜けて、ゲームの中を遊ぶ人のように 3 分ほど遊び、窓を最大化したり大きさを変えたりせずに閉じる。違う遊び方で 2〜3 本録ると、届く所が増える。そのあと Geckotch が、録った遊びを同じ版でもう 1 回再生し（数分、窓は出ない）、同じに進んだときだけ残す。次からボタンは、残した遊びを前と今の版で再生し、今の版が途中から別に進んだ所を **「再生でずれた」** として並べる。前の版でももう同じに進まない遊びは使わず、録り直してと出す。

**手で回すとき（任意）**

- 好きな 2 つのコミットを比べる：ゲームのフォルダで `uv run --no-dev --project $HOME\geckotch nightplay twin --base HEAD~1`。最後の行に表のファイルが出る。「見つけた数は当てにならない」と出たら、遊びが読み込みやメニューから出ていない（そのときの「違いなし」は、変更がないという意味ではない）。
- Claude Code から（1 で `geckotch` を足してある）：Claude Code を起動し直し、「最新のコミットで振る舞いが変わった所を Geckotch で確かめて」と頼む。回るのは D（下）。画面の確かめの道具（`check_start`・`check_status` ほか）は既定では出さない。使うときは、環境変数 `GECKOTCH_LEGACY_TOOLS` を `1` にしてから Claude Code を起動し直す。

**何をどこに書くか**

- `<ゲームのフォルダ>\nightplay\`：設定（`nightplay.yaml`、`geckotch.yaml`、`.gitignore`）、録った遊び（`tapes\`）、FB。Claude Code の observe を使うと `ai_tests\` も。
- `%LOCALAPPDATA%\NightPlay\twin\<リポジトリ名>-<8 文字>\`：リポジトリの私用の複製、2 つの作業コピー、報告、ログ。ゲームの 2〜3 倍の大きさ。
- `$HOME\geckotch\.venv\`：Python と部品。
- 消すときは、この 3 つのフォルダを消し、`claude mcp remove -s user geckotch` を回す。ゲームのファイル、ブランチ、履歴は変えない。アドオン（`addons\nightplay\`）は作業コピーにだけ写し、ゲームのフォルダには入れない。
- Godot は実行ごとに別の `user://` で動く（`APPDATA` と `LOCALAPPDATA` を作業フォルダの中に向ける）。本物の `%APPDATA%` のセーブや設定は読まないし書かない。

**LLM に送るもの**

- 画面と `nightplay twin` は、どこにも何も送らない（画面はこの PC の中、127.0.0.1 だけ）。違いの説明のために差分を読むのは、手元の PC の中だけ。
- Claude Code から使うと、道具の答え（20 行まで。判定、変わった名前と値、ファイルのパス）が Claude Code の会話に入り、ほかの道具の出力と同じく、その Claude Code のアカウントで Anthropic に送られる。Claude Code がコードを読むことも、ふだんと同じにある。
- `nightplay classify`（最初の報告には使わない）は、見つけた失敗とゲームの文書からの引用を、`ANTHROPIC_API_KEY` で Claude API に送る。

**言葉**

言葉：英語の Windows（か `NIGHTPLAY_LANG=en`）では、Geckotch の出す文をすべて英語で出す（画面、報告の表、確かめの文とログ、setup、doctor、設定のファイルの誤り）。`NIGHTPLAY_LANG=ja` で日本語のまま。

**ライセンス**

ライセンスは Apache License 2.0（`LICENSE`）。入れる部品は、それぞれのライセンスのまま（`THIRD-PARTY.md`）。

**限界**

- 今は Windows だけ。確かめたのは Godot 4.7 とホラーゲーム 1 本。ほかのゲームでは設定が要ることがある（遊びがメニューから出ないなど）。
- 1 台の PC で 2 つのコミットの振る舞いの違いを並べるだけ。端末、コントローラー、CPU で変わる不具合は拾えない。

**D を試す（試験版）：変更ごとに AI がテストを書く**

手順 1 のあと、ゲームのフォルダで `uv run --no-dev --project $HOME\geckotch nightplay diff HEAD~1 HEAD`。AI（Claude Code の `claude -p`、Opus）が 2 つのコミットの差分を読み、変更が触る所の値を出すテストを古い版に 2〜5 本書く。門は、古い版で回り、値を 1 つ以上出し、ゲームのファイルを変えないテストだけを残す。テストを両方の版で（画面を出さずに）回し、違った値を報告に並べる。最後の行に `report.md` の場所が出る。

- Claude Code から：Geckotch の D で最後のコミットを確かめて、と頼む。道具の `diff_start`・`diff_status`・`diff_result` が、同じ `nightplay diff` を裏で回し、判定・変わった値（最初の 5 個）・`report.md` の場所を返す。Claude Code には、費用と送る物と、始める前にあなたに確かめる事を伝えてある。前の方法の道具は既定では出さない（`GECKOTCH_LEGACY_TOOLS=1` で出る）。
- 念入りに 2 回書く（任意）：`nightplay diff --twice HEAD~1 HEAD`（Claude Code からは「念入りに」と頼む）。AI の書き手が別々に 2 回書いて回し、どちらかが知らせたら知らせる。どちらの回が知らせたかは報告に残る。上の報告の中身は答えを出した回の物で、もう 1 回の失敗や欠けは `try-<n>/report.md` にある。費用と時間は約 2 倍（10〜40 分ほど）。3 ドル・15 分の止め線は 1 回ごとにかかる。既定は 1 回のまま。
- 門で落ちたら書き直す（任意）：`nightplay diff --retry-on-gate-fail HEAD~1 HEAD`（Claude Code からは `diff_start` の `retry_on_gate_fail`）。1 回目のテストが門を通らなかった時だけ、AI の書き手がもう 1 回書く（1 回まで。3 ドル・15 分の止め線も同じ）。費用が増えるのは門で落ちたコミットだけで、書き手が 1 本も書かなかった時は書き直さない。1 つの集合での見積もり：拾いの増えは `--twice` の増えの半分、費用は約 7% 増える（`--twice` の増えの約 6%）。
- **試験版。** 社内での試行（15 ゲーム前後の実際のコミット）では、本物のバグ 95 件のうち D は 82 件、今の確かめは 30 件を拾った。これは社内での試行の数で、別に取っておいた集合での測りが進んでいる。結果しだいで変わる。
- まだ言えない事：あなたのゲームのバグを何割見つけるか。誤報が少ないこと（狙った変更も知らせるので、画面の確かめより読む量は多い）。画面だけのバグ。差分から離れた所の変化（テストは差分の近くしか見ない）。起動時に自分で終わるゲーム（Steam につながらないと終わる物など）ではテストが欠ける。欠けた回は報告の「報告の欠け」と画面に出し、判じは「同じ」でなく「決められない」にする。新しい版だけに出た SCRIPT ERROR は、テストが PASS でも別欄に出す。
- 1 コミットの費用（測った値）：AI が Claude Code のサインインしたアカウントで 0.7〜0.8 ドルほど、多い時 1.4 ドル程度（3 ドルと 15 分で止める。`ANTHROPIC_API_KEY` を設定していても使わない）、Godot が 4〜5 分。Claude Code を入れてサインインしておくこと。測ったのは Godot 4.7.2 で、AI には「Godot 4.7.2 のプロジェクト」と伝える。
- **LLM に送るもの：** AI は、古い版のコミット済みのファイル全部（Geckotch の作業フォルダに出した写し。コミットした秘密も入る）と差分を、あなたの Claude Code のアカウントで読む。リポジトリのフォルダそのものは読ませない。ほかは送らない。
- 置き場は `%LOCALAPPDATA%\NightPlay\twin\<リポジトリ名>-<8 文字>\diff\<日時>\`（テスト、ログ、`report.md`）。AI と回しのために作ったゲームの写しは、終わりに消す。ゲームのフォルダと git の履歴は読むだけ。
- git LFS：版の LFS の実体がこの PC に無い時（`git lfs pull` をしていない clone など）は、その版の写しを、LFS のファイルを pointer の文のまま作って測り、そう言う（コンソール、`report.md` の頭、`report.json` の `lfs_pointers`）。その資産を読む所の結果（画像の大きさ、音の長さなど）は違い得るので、`git lfs pull` で実体を取り寄せてから測り直して確かめて。実体がある時の動きは変わらない。
- 終わりの番号：0 は「変わった」か「同じ」、1 はテストが門を通らなかった、2 は使えない ref やフォルダ、3 は git・Godot・Claude Code が始まらなかった、4 は決められない（テストが欠けた回、前の版か後の版で最後まで動かなかった回がある、`func test_…` を 1 本も数えられなかった、前の版の回で揃った値が 1 つも無く比べられなかった。前の版で何回落ちたかと、起動で終わったか時間切れかを報告に出す）、5 は AI がテストを書かなかった（Claude Code の最後の言葉を出す。サインインしていない時が多い）。
- 分かっている弱い所：Ctrl+C で止めると写しが残る。残った Godot がファイルをつかむと消し残す。前と後を逆に渡しても気づかない。英字でないファイル名は、測った時と同じく git の引用の形（`"\346..."`）で AI に渡る。Claude Code の設定の `apiKeyHelper` や別のアカウントは、Claude Code のとおりに使われる（環境変数の `ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN`・`ANTHROPIC_BASE_URL`・`CLAUDE_CODE_USE_*` は外す）。6 分の上限で切れた回は、残ったログで判じる。

**D の知らせの読み方**

- D が「変わった」と知らせた時、違った値はほぼ必ず、コミットで変えた所を指す（社内での試行で、知らせ 103 件のうち 102 件）。
- 不具合の無い変更でも、2 割強で知らせが出る。その多く（77%）は、変更が狙いどおりに効いたための変化。だから知らせは、「この変化は狙いどおりか」を人が確かめる合図として読む。
- バグの多い型の値（範囲外、桁違い、出た・消えた、真偽の反転）は、「変わった」の報告で赤の印を付けて先頭に並べ、その数も出す。まずそこから見る。
- 数は社内での試行の物で、別に取っておいた集合での確かめの前。変わることがある。

**上級：自分のチェックポイントから録る**

既定では、録る遊びはゲームの始まりから始まり、比べる値はどのゲームにもある物（今の場面、使っているカメラ、ノードの数）。チェックポイントや、コードから読める状態があるゲームなら、`nightplay\geckotch.yaml`（`starts:` にチェックポイント、`states:`・`watch:` に比べる値）と `nightplay\states.gd` を自分で書ける。setup は書いたファイルを残す。書き方は聞いて。
