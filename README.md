# Geckotch

**A regression check for Godot 4 games, where an AI writes the tests.**
For one commit, Geckotch has an AI write a few tests on the version before the change, runs them on the version before and the version after, and lists the values that differ. You write no tests and no expected answers.

Preview (rc19-d14). Windows only. Works through Claude Code; AI tools other than Claude are not supported yet.

日本語は下にあります（[日本語](#日本語)）。

## What it does

1. Reads the diff between two commits (`HEAD~1` and `HEAD` by default).
2. An AI (Claude Code's `claude -p`) writes 2–5 tests on the older version. The tests assert nothing: they print the values the change touches.
3. A gate keeps a test only if it runs on the older version and changes no game file.
4. The older version is run twice. Only the values that came out the same both times are compared, so a value that wavers by itself is not reported as a change.
5. The same tests run on the newer version, headless. `report.md` lists the values that differ.

Whether a difference was meant or is a bug is for you to decide. The list is not a verdict on bugs: a change you intended shows up too.

## Quick start

You need:

- Windows 10 or 11
- A Godot 4 game kept in git, with at least two commits
- The console build of Godot 4 (`Godot_v4.x-stable_win64_console.exe`, in the same download as the normal one)
- git on the PATH
- Claude Code, signed in

```powershell
git clone https://github.com/sachi21ya/geckotch $HOME\geckotch
powershell -ExecutionPolicy Bypass -File $HOME\geckotch\install.ps1 <your game folder>
cd <your game folder>
uv run --no-dev --project $HOME\geckotch nightplay diff HEAD~1 HEAD
```

The last line it prints is the path of `report.md`.

- `install.ps1` stops and says so when Claude Code is missing. If uv is missing it asks before installing it from astral.sh; Python 3.12 and the packages then come from PyPI. The first time takes 1–5 minutes. It looks for the console build of Godot 4; if it cannot find one, it stops and says to run the line again with the console exe as a second word: `... install.ps1 <your game folder> <Godot's console exe>`.
- It adds an MCP server named `geckotch` to Claude Code, for your user. After restarting Claude Code you can also ask it "check what changed in the last commit with Geckotch".
- It writes `nightplay\nightplay.yaml`, `nightplay\geckotch.yaml` and `nightplay\.gitignore` beside your `project.godot`. Nothing else in your game folder or git history is changed.

### Or let Claude Code do it

Open Claude Code in your game folder and paste this:

```text
Please install Geckotch (a preview of a testing tool for Godot 4) for the game in this folder and run it once. Use Windows PowerShell.

Check first (if something is missing, stop and tell me):
- This folder is a Godot 4 project kept in git, with at least two commits
- git is on the PATH
- The console build of Godot 4 (for example Godot_v4.x-stable_win64_console.exe) is on this PC

Steps:
1. git clone https://github.com/sachi21ya/geckotch into $HOME\geckotch.
2. If uv is missing, ask me first, then install it the official way (https://astral.sh/uv/install.ps1). install.ps1 cannot ask from inside Claude Code and stops when uv is missing, so do this before it.
3. Run: powershell -ExecutionPolicy Bypass -File $HOME\geckotch\install.ps1 <this game folder>. If it stops because it cannot find Godot, run the same line again with the path of the console build as a second word.
4. Before the next step, check with me: an AI writes the tests, which costs about 0.7-0.8 USD (up to about 1.4) on my Claude account and takes 5-15 minutes. The committed files of the earlier version and the diff are sent to the AI.
5. In the game folder run: uv run --no-dev --project $HOME\geckotch nightplay diff HEAD~1 HEAD. It takes a while, so use a 20-minute timeout or run it in the background.
6. Read the report.md named on the last line. Compare each value marked as changed with what the HEAD commit did, sort them into looks intended / may be a bug / cannot tell, and report briefly. If the report has a "missing reports" section, say so too. Whether something is a bug is my call.

Rules:
- Do not change the game's code or git history.
- If the exit code is not 0, show me the output and the exit code as they are.
```

## What it costs

Measured per commit:

- AI: about 0.7–0.8 USD, up to about 1.4 USD, on the Claude account your Claude Code is signed in to. It stops at 3 USD or 15 minutes. An `ANTHROPIC_API_KEY` you have set is not used.
- Godot: 4–5 minutes.

Not measured: how many commits a flat-rate Claude plan covers, and the cost on a large game.

## How well it works

These are our own measurements. Your game may differ.

| What | Result | Where it was measured |
| --- | --- | --- |
| Real bugs found | 47 of 60 | A held-out set: real commits of 15 public Godot games, one set. The pass line was fixed before measuring. |
| Real bugs found | 82 of 95 | Our in-house trial set (the set the method was developed on) |
| Rename-only commits reported as a change | 1 of 30 | In-house trial |
| Verdict changed when the AI wrote the tests again | 2 of 40 | In-house trial. Both were bugs; one was found the first time and missed the second. |
| Same tests run again, same verdict | 215 of 215 | In-house trial |

### How to read the alerts

- When Geckotch reports "changed", the values that differ almost always point at the part your commit changed: 102 of 103 alerts in our in-house trial.
- It also alerts on a little over 20% of changes that have no bug. Most of those (77%) are the change doing what it was meant to do. So read an alert as a prompt to check one thing: is this change the one you meant?
- Values of a kind where bugs are common (out of range, an order of magnitude, appeared or gone, true <-> false) are marked red and listed first. Look at those first.
- These numbers come from our in-house trial, before a measurement on a held-out set. They may change.

## What it does not do

- It does not say how many of *your* bugs it finds.
- It is not quiet: intended changes are reported too, so there is reading to do.
- Bugs that show only on screen are not seen.
- Changes far from the diff are not seen: the tests look near the diff.
- A test can pass while a script error is printed. Script errors that only the newer version shows are listed apart.
- A game that quits by itself as it starts (for example without Steam) loses tests, or does not pass the gate.
- Windows only. Measured with Godot 4.7.2.
- It compares commits. Changes you have not committed are not seen.

## What is sent to an AI

- The AI reads a copy of every committed file of the older version, and the diff between the two commits, through your Claude Code login. A secret you committed is in that copy: do not use Geckotch on a repository with committed secrets.
- We do not claim that nothing else can be read: your home folder is not in the deny list.
- Geckotch itself sends nothing anywhere. It has no telemetry and no update check.

## Where things go

| Where | What |
| --- | --- |
| `%LOCALAPPDATA%\NightPlay\twin\<repo>-<8 characters>\diff\<date>\` | the tests, the logs, `report.md` |
| `<your game folder>\nightplay\` | the settings files |
| `$HOME\geckotch\.venv\` | Python and the packages |

To remove Geckotch, delete these three folders and run `claude mcp remove -s user geckotch`. Stopping with Ctrl+C leaves the working copies behind.

## Exit codes

| Code | Meaning | What to do |
| --- | --- | --- |
| 0 | Changed, or nothing changed | Read `report.md`. If it has a "missing reports" section, "nothing found" does not mean "nothing changed". |
| 1 | The tests did not pass the gate | A game that quits as it starts stops here. |
| 2 | A ref or folder that cannot be used | Check that there are two commits and the names are right. |
| 3 | git, Godot or Claude Code could not start | git on the PATH; Claude Code signed in; `godot.executable` in `nightplay\nightplay.yaml` or `NIGHTPLAY_GODOT` pointing at the console build. |
| 4 | Undecided: a run lost tests or did not finish | Do not read it as "nothing changed". |
| 5 | The AI wrote no tests | Check that Claude Code is signed in and run again. |

## Questions

**Do I have to write tests?**
No. The AI writes them for each commit. The tests it wrote are kept beside `report.md`, so you can read them.

**Does it tell me whether a change is a bug?**
No. It tells you what changed between two commits. You compare that with what you meant to change.

**Does it work with Godot 3, C#, or other engines?**
It was built and measured on Godot 4 with GDScript. Nothing else has been tried.

**Does it work with AI tools other than Claude Code?**
Not yet.

**Does it work on macOS or Linux?**
Not yet. Windows only.

**Is there a hosted version?**
No. Everything runs on your PC; the only outside party is the AI you are signed in to.

## Unity games (alpha)

Geckotch's check also runs on a Unity game: the AI writes Unity Test Framework tests in C# (EditMode), and Unity runs them in batch mode on the version before and the version after.

Limits of this version:

- Unity 2022.3 and Unity 6 (6000.x). Checked with 2022.3.22f1 and 6000.7.1f1 only; other versions are not checked.
- Windows only.
- Needs Claude Code.
- One check takes a few minutes on a small game, and can take more than 10 minutes on a large one.
- A feature added by the change is hard to catch: the version before has no such value to compare with.
- Alpha: it may fail where the Godot version does not. When it does, the error text is ready to send to us.

What this version did in our measurement (internal, 2026-12):

- On 16 real commits chosen from the histories of 5 open-source Unity games (judged as the published alpha judges): of the 8 that change a value, it said "changed" for 5; of the 8 that change none, it said "same" for 7. By kind, it gave the expected answer for 4 of 4 bug fixes, 7 of 8 refactors and 1 of 4 new features.
- On 3 open-source Unity games, with 24 changes we injected ourselves (12 bugs, 6 refactors, 6 tunings): it said "changed" for 9 of the 12 bugs in each of 3 runs (10 with the previous version; the AI writes different tests each time), wrongly said "changed" for 0 of the 6 refactors, and gave the expected answer for 6 of the 6 tunings (it shows the value difference only, and does not count it as a change).
- The AI writer costs 0.1–0.6 USD per change, the larger the game, the more.
- Speed, against the previous version on the same 24 changes in 3 open-source games: the median time per change went from 425 to 238 seconds (−44%), and all 24 together from 227 to 114 minutes. The AI writer cost 8.55 USD for the 24, about the same as before.
- Unity 6 (6000.7.1f1), on 72 real commits from 2 open-source Unity 6 games: it answered 54 and gave no answer for 18. Of the 18, 6 were commits whose own code does not compile on this Unity version (the report now says so), 4 were Unity crashing before the tests (now retried once), 4 were the AI's tests using file paths (the AI is now told not to), and 4 were the AI's tests failing on the version before. We checked by hand the 39 it called "changed": 37 really changed behaviour, and 4 of those changes looked unintended (3 only in scenes for developers); 2 were false alarms. On 6 of the commits, not compiling again within one version cut the median time per commit from 4.3 to 2.7 minutes.

16 and 24 changes are few.

Values that change only in Play mode (in `Update`, in coroutines, or on objects placed in a scene): the AI may write a test that enters Play mode, loads a scene, fixes the frame length and the random seed, and counts frames, never real time. The check runs the version before twice and leaves out each value that differed between the two runs. When few values are left, it says "undecided" instead of "same", with how many were left. Physics, animation and tests across several scenes are not checked yet. Behaviour decided by key or touch input, or by the order of frames, is hard to see: the AI's tests do not feed input. Of the 3 bugs it missed in every run on our 24 injected changes, 2 were of this kind.

In our measurement of this version on 24 changes in 3 small games, it gave the expected answer for 22 of the 24, and the AI wrote a test that enters Play mode for 10 of them. The AI writer cost 8.43 USD for the 24, and the median time per change was 274.5 seconds. We measured only these 24 changes.

When the AI's first tests do not pass on the version before (the gate fails), a second AI writer writes them once more, and is told why the first tests failed. This is on by default for Unity games; turn it off with `--no-retry-on-gate-fail` (from Claude Code: `retry_on_gate_fail` false of `diff_start`). The cost grows only for those changes, and the 3 USD and 15 minute stops apply to each writer. In our measurement of this version: on 4 real commits from an open-source Unity 6 game that had stopped at the gate before, the first writer's tests passed on 1 this time and failed on 3; the second writer got an answer for 2 of those 3. The AI writers cost 4.18 USD for the 4 together. We did not measure the time against running without it.

To install, run the same installer with your Unity project's folder (the one with `Assets` and `ProjectSettings`). It writes `engine: unity` and checks that Unity Hub has the Editor of your project's version. You also need Unity Hub signed in (batch mode needs a licence) and every file under `Assets` committed with its `.meta`. The Unity Test Framework package is needed too; when your project does not list it, the check adds the one your Unity ships to its copies, and the installer says so. The package `com.geckotch.observe` (in `unity_package/`) is optional: tests use it when your game has it.

If it stops (doctor and the check say each of these with how to fix it):

- No licence: sign in with Unity Hub, and add a Personal licence (free) with Add under Licenses in Hub's settings.
- No Editor of your project's version: install that version from Installs in Unity Hub. A version Hub does not list is at https://unity.com/releases/editor/archive.
- Your project open in the Unity Editor: the check runs on copies, so it works with the Editor open. If a run says another Unity has the project open, close the Editor and run again.
- No Test Framework, and your Unity ships none (or you turned adding it off, see the last item): in Unity, Window > Package Manager > Unity Registry > Test Framework > Install, then commit `Packages/manifest.json` and `packages-lock.json`. In Unity 6, click the + (install) button in the toolbar of Window > Package Manager, choose Install package by name, enter `com.unity.test-framework`, click Install, and commit the same two files.
- Unity crashes on the first import: on some PCs, Unity crashes on its first import of a copy. The check then starts it again by itself. If it crashes twice in a row, the check deletes the copy's Library and starts it a third time. If that crashes too, the check says so, with the log to send.
- git LFS contents not fetched: when scenes or assets are still their LFS pointers and tests fail because Unity cannot load them, the check says "undecided" with the files it could not load. Run `git lfs pull` in your repository, then run the check again.
- A platform's Build Support missing: when an Editor script uses a platform this Unity has no Build Support for (such as `UnityEditor.OSXStandalone`), the version does not compile, and the report says which platform. Add it in Unity Hub (Installs, the gear of your version, Add modules), or run with that Editor script taken out.
- Code the players never get does not compile: when every compile error is in such code (files under a folder named `Editor`, or under a test asmdef), for example because a platform's Build Support is missing, the check takes those files and their `.meta` out of both copies, compiles again and goes on. The report names the files, and says so when the commit's diff touches them. Your project is not changed, and nothing is taken out when your game's own code has an error. Turn it off with `--no-drop-editor` (from Claude Code: `drop_editor` false of `diff_start`). In 5 real commits from 2 open-source games where this happened, all 5 got an answer (2 of them also needed the next item).
- Test Framework not in `Packages/manifest.json`: the check adds the version your Unity ships to its copies only, and the report says so. Nothing is fetched, and your project is not changed. Turn it off with `--no-add-test-framework` (from Claude Code: `add_test_framework` false of `diff_start`). With it, 2 real commits from an open-source game got an answer.

## More

- The full manual, including the browser page and recorded plays: [docs/GUIDE.md](docs/GUIDE.md)
- What changed in each version: [CHANGES.md](CHANGES.md)
- How it works, with a worked example (article in Japanese): https://zenn.dev/sachi21ya/articles/90ce50bbd509b9
- Landing page: https://geckotch.pages.dev/en
- Licences of the packages it installs: [THIRD-PARTY.md](THIRD-PARTY.md)

## Feedback

Please open an issue. Most useful: how many commits you checked, how many of the reported changes were real bugs, intended changes, or unclear, how long it took and what it cost, and where you got stuck. You do not need to attach `report.md`: it contains names from your game.

## Licence

Apache License 2.0. See [LICENSE](LICENSE).

---

## 日本語

**Godot 4 のゲーム向けの、AI がテストを書く回帰チェックです。**
コミット 1 つにつき、AI が変更前の版にテストを数本書き、変更前と変更後の両方で実行して、値が違った所を一覧にします。テストも、テストの答えも書きません。

試験版（rc19-d14）です。Windows のみ。Claude Code を通して動きます。Claude 以外の AI ツールは未対応です。

### 何をするか

1. 2 つのコミット（既定は `HEAD~1` と `HEAD`）の差分を読みます。
2. AI（Claude Code の `claude -p`）が、古い版にテストを 2〜5 本書きます。テストは合否を決めず、変更が触る所の値を出すだけです。
3. 古い版で動き、ゲームのファイルを変えないテストだけを残します。
4. 古い版を 2 回実行し、2 回とも同じだった値だけを比べます。ひとりでに揺れる値を「変化」と報告しないためです。
5. 同じテストを新しい版で（画面を出さずに）実行し、違った値を `report.md` に並べます。

違いが意図どおりか、バグかは、使う人が決めます。一覧はバグの判定ではありません。意図した変更も出ます。

### 始め方

用意する物：

- Windows 10 か 11
- git で管理している Godot 4 のゲーム（コミットが 2 つ以上）
- Godot 4 の console 版（`Godot_v4.x-stable_win64_console.exe`。通常版と同じダウンロードに入っています）
- PATH の通った git
- サインイン済みの Claude Code

```powershell
git clone https://github.com/sachi21ya/geckotch $HOME\geckotch
powershell -ExecutionPolicy Bypass -File $HOME\geckotch\install.ps1 <ゲームのフォルダ>
cd <ゲームのフォルダ>
uv run --no-dev --project $HOME\geckotch nightplay diff HEAD~1 HEAD
```

最後の行に `report.md` の場所が出ます。

- `install.ps1` は、Claude Code が無いとそう言って止まります。uv が無ければ、確認のうえ astral.sh から入れ、Python 3.12 と部品は PyPI から取ります。初回は 1〜5 分です。Godot 4 の console 版を探し、見つからなければ止まります。その時は console 版の exe の場所を 2 つ目の引数に付けて、同じ行を回し直します：`… install.ps1 <ゲームのフォルダ> <Godot の console 版の exe>`。
- Claude Code に、あなたのユーザーで MCP の `geckotch` を足します。Claude Code を起動し直せば、「最新のコミットを Geckotch で確かめて」と頼むこともできます。
- `project.godot` の隣に `nightplay\nightplay.yaml`、`nightplay\geckotch.yaml`、`nightplay\.gitignore` を書きます。ゲームのフォルダと git の履歴は、ほかには変えません。

Claude Code に任せる場合は、ゲームのフォルダで Claude Code を開き、上の英語の依頼文（[Or let Claude Code do it](#or-let-claude-code-do-it)）を貼り付けてください。日本語で「この文のとおりに進めて」と添えれば、日本語で報告します。

### 費用

1 コミットあたりの実測です。

- AI：0.7〜0.8 ドルほど、多い時で 1.4 ドルほど。Claude Code でサインインしているアカウントにかかります。3 ドルか 15 分で止まります。`ANTHROPIC_API_KEY` を設定していても使いません。
- Godot：4〜5 分。

測っていない事：定額の契約で何コミット回せるか。大きいゲームでの費用。

### どれだけ見つけるか

私たちが測った値です。あなたのゲームで同じになるとは限りません。

| 何を | 結果 | どこで測ったか |
| --- | --- | --- |
| 見つけた本物のバグ | 60 件中 47 件 | 別に取っておいたデータ（公開されている Godot ゲーム 15 本の実コミット、1 セット）。合格の線は測る前に決めました。 |
| 見つけた本物のバグ | 95 件中 82 件 | 社内での試行（方法を作るのに使ったデータ） |
| 名前の付け替えだけのコミットを「変化」と通知 | 30 件中 1 件 | 社内での試行 |
| AI がテストを書き直すと判定が変わった | 40 件中 2 件 | 社内での試行。どちらもバグで、1 件は 1 回目に見つけて 2 回目に見落としました。 |
| 同じテストを回し直して同じ判定 | 215 件中 215 件 | 社内での試行 |

### 知らせの読み方

- 「変わった」と知らせた時、違った値はほぼ必ず、コミットで変えた所を指します（社内での試行で、知らせ 103 件のうち 102 件）。
- 不具合の無い変更でも、2 割強で知らせが出ます。その多く（77%）は、変更が狙いどおりに効いたための変化です。だから知らせは、「この変化は狙いどおりか」を確かめる合図として読んでください。
- バグの多い型の値（範囲外、桁違い、出た・消えた、真偽の反転）は赤の印を付けて先頭に並べます。まずそこから見てください。
- 数は社内での試行の物で、別に取っておいたデータでの確かめの前です。変わる事があります。

### できない事

- あなたのゲームのバグを何割見つけるかは言えません。
- 静かではありません。意図した変更も通知するので、読む量があります。
- 画面にだけ出るバグは見えません。
- 差分から離れた所の変化は見えません（テストは差分の近くを見ます）。
- スクリプトのエラーが出てもテストが PASS する事があります。新しい版だけに出たエラーは別欄に出します。
- 起動時に自分で終わるゲーム（Steam につながらないと終わる物など）は、テストが欠けるか、検査を通りません。
- Windows のみ。測ったのは Godot 4.7.2 です。
- 比べるのはコミットどうしです。コミットしていない変更は見ません。

### AI に送られる物

- AI は、古い版のコミット済みファイル全部の写しと、2 つのコミットの差分を、あなたの Claude Code のアカウントで読みます。コミットした秘密（鍵、パスワードなど）もその写しに入ります。秘密をコミットしたリポジトリでは使わないでください。
- これ以外が読まれない事は言い切りません（ホームのフォルダは禁止の設定に入っていません）。
- Geckotch 自身はどこにも何も送りません。利用状況の送信も、更新の確認もありません。

### 置き場

- `%LOCALAPPDATA%\NightPlay\twin\<リポジトリ名>-<8 文字>\diff\<日時>\`：テスト、ログ、`report.md`
- `<ゲームのフォルダ>\nightplay\`：設定のファイル
- `$HOME\geckotch\.venv\`：Python と部品

消す時は、この 3 つのフォルダを消し、`claude mcp remove -s user geckotch` を回します。Ctrl+C で止めると、作業用の写しが残ります。

### 終了コード

| 番号 | 意味 | 次の手 |
| --- | --- | --- |
| 0 | 変わった、または同じ | `report.md` を読みます。「報告の欠け」があるなら、「見つからなかった」は「変わっていない」ではありません。 |
| 1 | テストが検査を通らなかった | 起動ですぐ終わるゲームはここで止まります。 |
| 2 | 使えない ref かフォルダ | コミットが 2 つ以上あるか、名前を確かめます。 |
| 3 | git、Godot、Claude Code のどれかが始まらなかった | git は PATH、Claude Code はサインイン、Godot は `nightplay\nightplay.yaml` の `godot.executable` か `NIGHTPLAY_GODOT` に console 版の場所を指します。 |
| 4 | 決められない（テストが欠けた回か、最後まで動かなかった回がある） | 「同じ」と読まないでください。 |
| 5 | AI がテストを書かなかった | サインインを確かめて回し直します。 |

### よくある質問

**テストを書く必要はありますか。**
ありません。コミットごとに AI が書きます。書かれたテストは `report.md` の隣に残るので、読めます。

**変化がバグかどうかを教えてくれますか。**
いいえ。2 つのコミットの間で何が変わったかを知らせます。意図した変更と照らすのは、使う人です。

**Godot 3、C#、ほかのエンジンで動きますか。**
作って測ったのは Godot 4 と GDScript です。ほかは試していません。

**Claude Code 以外の AI ツールで動きますか。**
まだです。

**macOS や Linux で動きますか。**
まだです。Windows のみです。

### Unity のゲーム（alpha）

Unity のゲームでも確かめられます。AI が Unity Test Framework の C# のテスト（EditMode）を書き、Unity が変更の前と後の版で batch mode で実行します。

この版の制限：

- 対応する版は Unity 2022.3 と Unity 6（6000.x）です。確かめたのは 2022.3.22f1 と 6000.7.1f1 だけで、ほかの版は確かめていません。
- Windows のみです。
- Claude Code が要ります。
- 1 回の確かめは、小さなゲームで数分、大きなゲームでは 10 分を超える事があります。
- 変更で新しく足した機能は見つけにくいです。前の版にその値が無く、比べられないためです。
- alpha です。Godot 版では起きない所で止まる事があります。その時は、そのまま送れる誤りの文が出ます。

この版の数（社内での測り、2026-12）：

- OSS の Unity のゲーム 5 本の履歴から選んだ本物のコミット 16 本（公開した alpha と同じ判じ方）で、値が変わる 8 本のうち 5 本を「変わった」、変わらない 8 本のうち 7 本を「同じ」と出しました。種類ごとに見ると、期待どおりだったのは、バグの直しが 4 本のうち 4 本、リファクタが 8 本のうち 7 本、機能の追加が 4 本のうち 1 本です。
- OSS の Unity のゲーム 3 本に私たちが入れた 24 の変更（バグ 12、リファクタ 6、数の調整 6）で、バグを「変わった」と出したのは、3 回測ってどれも 12 のうち 9（前の版では 10。AI が書くテストは毎回違います）、リファクタを誤って「変わった」と出したのは 6 のうち 0、数の調整で期待どおりだったのは 6 のうち 6 でした（数の調整は値の違いだけを出し、変わった所には数えません）。
- AI の書き手の費用は 1 変更 0.1〜0.6 USD で、ゲームが大きいほど高くなります。
- 速さ：OSS のゲーム 3 本の同じ 24 の変更で前の版と比べると、1 変更あたりの時間の中央値は 425 秒から 238 秒（−44%）、24 本すべてにかかった時間は 227 分から 114 分になりました。AI の書き手の費用は 24 本で 8.55 USD で、前とほぼ同じです。
- Unity 6（6000.7.1f1）：OSS の Unity 6 のゲーム 2 本の本物のコミット 72 本で、54 本に答え、18 本は答えずに止まりました。18 本のうち 6 本は、コミット自身のコードがこの Unity の版でコンパイルできない物（今は報告にそう出ます）、4 本はテストの前に Unity が落ちた物（今は 1 回やり直します）、4 本は AI のテストがファイルのパスを使った物（今は AI に使わないよう伝えます）、4 本は AI のテストが前の版で通らなかった物です。「変わった」と出した 39 本を手で確かめると、37 本は本当に振る舞いが変わっていて、そのうち 4 本は意図しない変化に見えました（3 本は開発者向けの場面だけ）。2 本は誤った警報でした。このうち 6 本では、同じ版の中でコンパイルし直さない事で、1 コミットの時間の中央値が 4.3 分から 2.7 分になりました。

16 本も 24 本も、数としては少ないです。

Play の間にしか変わらない値（`Update` やコルーチンで変わる値、シーンに置いた物の値）は、AI がテストの中で Play に入って確かめます。テストはシーンを読み、1 フレームの長さと乱数の種を固定し、実時間ではなくフレームを数えて進めます。確かめは前の版を 2 回実行し、2 回で違った値は、その値だけを比較から外します。残った値が少ない時は、「同じ」とは言わず、残った数を添えて「決められない」と言います。物理、アニメーション、複数のシーンにまたがるテストは、まだ確かめていません。キーやタッチの入力、フレームの順で決まる振る舞いは見えにくいです。AI のテストは入力を流さないためです。私たちが入れた 24 の変更で毎回見逃したバグ 3 つのうち、2 つがこの種類でした。

この版を小さなゲーム 3 本の 24 の変更で測ると、期待どおりの答えを出したのは 24 のうち 22 で、AI が Play に入るテストを書いたのは 24 のうち 10 でした。AI の書き手の費用は 24 本で 8.43 USD、1 変更あたりの時間の中央値は 274.5 秒です。測ったのは、この 24 の変更だけです。

AI の最初のテストが前の版で通らなかった時（門で落ちた時）は、AI の書き手がもう 1 回だけ書きます。2 人目の書き手には、最初のテストが通らなかった訳を伝えます。Unity のゲームでは既定で入っていて、`--no-retry-on-gate-fail` で切れます（Claude Code からは `diff_start` の `retry_on_gate_fail` を false に）。費用が増えるのは門で落ちた変更だけで、3 ドル・15 分の止め線は書き手 1 回ごとにかかります。この版の測り：OSS の Unity 6 のゲームで、前に門で止まった本物のコミット 4 本を回すと、今回 1 本は最初の書き手のテストが通り、3 本は門で落ちました。その 3 本のうち 2 本は、2 人目の書き手で答えが出ました。AI の書き手の費用は 4 本あわせて 4.18 ドルです。書き直しなしと比べた時間は測っていません。

入れ方は同じ台本に、Unity のプロジェクトのフォルダ（`Assets` と `ProjectSettings` がある所）を渡します。`engine: unity` を書き、プロジェクトの版の Editor が Unity Hub にあるかを確かめます。ほかに、Unity Hub へのサインイン（batch mode に利用許可が要ります）と、`Assets` の下のファイルを `.meta` ごとコミットしてある事が要ります。Unity Test Framework のパッケージも要りますが、プロジェクトに無ければ、確かめがその Unity に同梱の版を写しに足します。入れる時の台本も、その事を言います。パッケージ `com.geckotch.observe`（`unity_package/`）は無くても動きます。ゲームに入っていれば、テストはそれを使います。

止まった時の直し方（doctor と確かめは、どれも直し方と一緒に言います）：

- 利用許可が無い：Unity Hub でサインインし、Hub の設定の Licenses で「Add」から Personal の利用許可（無料）を足します。
- プロジェクトの版の Editor が無い：Unity Hub の「Installs」でその版を入れます。Hub の一覧に無い版は https://unity.com/releases/editor/archive から入れます。
- プロジェクトを Unity Editor で開いている：確かめは写しで実行するので、開いたままでも動きます。「別の Unity がプロジェクトを開いている」と言って止まった時は、Editor を閉じてから、もう一度実行します。
- Test Framework が無く、その Unity にも同梱が無い（または、足す動きを切った。最後の項目）：Unity で Window → Package Manager → Unity Registry の Test Framework を Install し、`Packages/manifest.json` と `packages-lock.json` を commit します。Unity 6 では、Window → Package Manager のツールバーの +（install）ボタンから Install package by name を選び、`com.unity.test-framework` と入れて Install し、同じ 2 つのファイルを commit します。
- Unity が最初の import でクラッシュする：PC によっては、写しの最初の import で Unity がクラッシュする事があります。その時は、確かめが自動で起動し直します。2 回続けてクラッシュした時は、写しの Library を消して 3 回目を起動します。それもクラッシュした時は、送ってほしいログと一緒に、クラッシュした事を言います。
- git LFS のファイルの中身が無い：場面やアセットが LFS の pointer のままで、Unity が読み込めずにテストが落ちた時は、読めなかったファイルを添えて「決められない」と言います。リポジトリで `git lfs pull` をしてから、もう一度実行します。
- 機種のビルド対応が無い：Editor スクリプトが、この Unity にビルド対応（Build Support）の無い機種（`UnityEditor.OSXStandalone` など）を使っていると、その版はコンパイルできず、報告にどの機種かが出ます。Unity Hub で足す（Installs で版の歯車から Add modules）か、その Editor スクリプトを外して実行します。
- 遊ぶ人に届かないコードがコンパイルできない：コンパイルの誤りが全部そうしたコード（名前が `Editor` のフォルダの下か、テスト用の asmdef の下のファイル）にある時は、機種のビルド対応が無い時などに、確かめがそのファイルを `.meta` ごと前後の写しから外し、コンパイルし直して先へ進みます。外したファイルは報告に出て、コミットの差分に入っていればその事も出ます。プロジェクトそのものは変えません。ゲームのコードに誤りが 1 つでもあれば外しません。`--no-drop-editor` で切れます（Claude Code からは `diff_start` の `drop_editor` を false に）。これが起きた 2 本の公開ゲームの本物のコミット 5 つで、5 つとも答えが出ました（うち 2 つは次の項目も要りました）。
- `Packages/manifest.json` に Test Framework が無い：確かめが、その Unity に同梱の版を写しにだけ足して実行し、足した事を報告に出します。ネットからは何も取らず、プロジェクトそのものは変えません。`--no-add-test-framework` で切れます（Claude Code からは `diff_start` の `add_test_framework` を false に）。これで、公開ゲームの本物のコミット 2 つに答えが出ました。

### もっと詳しく

- 全部の説明（ブラウザの画面、遊びの録りを含む）：[docs/GUIDE.md](docs/GUIDE.md)
- 版ごとの変更：[CHANGES.md](CHANGES.md)
- しくみと実例の解説（Zenn）：https://zenn.dev/sachi21ya/articles/90ce50bbd509b9
- 紹介ページ：https://geckotch.pages.dev/

### 感想・不具合

issue に書いてください。助かるのは、回したコミットの数、「変わった」と出た物のうち本当のバグ・意図した変更・分からない物の数、かかった時間と費用、困った所です。`report.md` は付けなくて構いません（ゲームの中の名前が入ります）。

### ライセンス

Apache License 2.0（[LICENSE](LICENSE)）。
