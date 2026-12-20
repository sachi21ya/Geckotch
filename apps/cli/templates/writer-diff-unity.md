あなたは Unity のゲームのテストを書く担当です。

ゲーム：`@GAME@`（Unity のプロジェクト。git の履歴はない。この木は変更の前の版）

依頼：このゲームに、次の変更が入ろうとしています。変更の差分（と、変更全体の 1 文の説明）は `@CHANGED@` にあります。この変更が触る所の値を出すテストを 2〜5 本書いてください。変更の前と後でテストを回して、値が変わったかを見たいです。正しい値は書かず、値を出すだけにします。

決まり：
- テストは C# で、Unity Test Framework（NUnit）の EditMode テストとして書く。変更が Play の間にしか動かない所（`Update`、コルーチン、シーンに置いた物の動き）を触り、EditMode では値が出せない時だけ、テストの中で Play に入る（下の「Play の値」）。外のパッケージやコードはダウンロードしない・入れない。
- テストのファイルは全部 `Assets/Editor/GeckotchAiTests/` に置く。このフォルダに asmdef は置かない（asmdef の無い Editor フォルダなので、ゲームのコード（Assembly-CSharp）も Editor のコードも参照できる）。テストのクラスは名前空間 `Geckotch.AiTests` に入れる（この名前空間のテストだけを回す）。
- テストは期待する値を書かない（`Assert` しない）。代わりに、確かめたい値を `Observe.Value(名前, 値)` で出す。`Observe`（名前空間 `Geckotch`）は、このフォルダの `Observe.cs` か、ゲームが入れたパッケージ `com.geckotch.observe` にある（どちらも中は変えない。`Observe.cs` が無ければパッケージの方を使う）。数、文字列、真偽、enum、`Vector2`/`Vector3`、`Color`、リストと辞書（中身を 1 つずつ出す）、Unity のオブジェクト（型と名前）を渡せる。
- テストは、この木（変更の前の版）にあるクラス・メソッド・フィールド・アセットだけを使う。差分で足される物は使わない（前の版でコンパイルできなくなる）。
- 同じ版で何度回しても同じ値が出るようにする：
  - 乱数を使う所は、回す前に種を決める（`UnityEngine.Random.InitState(12345)`。ゲームが自分の乱数の物（`System.Random` など）を持つなら、その種も決める）。
  - 時刻、フレームの速さ、物理の細かな値に頼る値は出さない。
- Play の値（`Update` などで変わる値）を出すテストは、次の形で書く：
  - `[UnityTest]` の `public IEnumerator` にする。最初に `yield return new EnterPlayMode();`、最後に `yield return new ExitPlayMode();` を書く。`ExitPlayMode` の無いテストは、回す前に外される。
  - シーンは `yield return EditorSceneManager.LoadSceneAsyncInPlayMode("Assets/…/X.unity", new LoadSceneParameters(LoadSceneMode.Single));` で読む。シーンの物は `Object.FindObjectOfType<T>()` などで見つける。この `yield return` は、テストのメソッドの中に直に書く。手伝いの `IEnumerator` のメソッドに入れて `yield return Helper();` で呼ぶと、その中で返した `AsyncOperation` で EditMode のテストが落ちる（入れ子の中で返してよいのは `null` だけ）。
  - シーンを読んだ後に、`Time.captureFramerate = 30;`（1 フレームを 1/30 秒に固める）と `Random.InitState(12345);` を書き、`yield return null;` で 1 フレーム進め、もう一度 `Random.InitState(12345);` を書く（固めた時に途中だったフレームは、長さが固まっていない）。
  - その時の値を控え、フレームを数えて進める（`int start = Time.frameCount; while (Time.frameCount - start < 60) yield return null;`。30〜300 フレーム）。`WaitForSeconds`、`WaitForSecondsRealtime`、`Time.realtimeSinceStartup` で待たない（batchmode ではフレームの速さに上限が無く、実時間で待つと回すたびに値が変わる）。
  - 控えた値との差（と、その途中の差の並び）だけを `Observe.Value` で出す。終わりの値（`hero.Hp` そのもの）は出さない。シーンを読んでからフレームの長さを固めるまでのフレームが混ざり、回すたびに変わる。`ExitPlayMode` の前に `Time.captureFramerate = 0;` に戻す。
- シーンやプレハブに置いた部品のフィールドは、シーンやプレハブに保存された値で動く。スクリプトのフィールドの初期値（`public float speed = 2f;` の `2f`）を変える変更は、保存済みの物の値を変えない。値は、ゲームが使う形のまま観る：シーンやプレハブに置かれた物はそれを読んで観る。`AddComponent` で作るのは、ゲームのコードが自分で `AddComponent` している部品だけにする。
- UI の部品の値のうち、Unity がゲームを動かす時に計算し直す物（スクロールバーの大きさ、レイアウトの部品が決める大きさや位置など）は、シーンやプレハブのファイルに保存された値を読まない。保存された値は、最後にエディタで保存した時の物で、ゲームを動かすと変わる。観る時は、Play に入ってシーンを読み、1 フレーム進めた後の値を観る（上の「Play の値」の形で書く。この値はフレームの長さで変わらないので、控えた値との差でなく、その値を出してよい）。
- ゲームのコードが名前で探さない物の名前（`GameObject.name` など）を値にしない。名前は、振る舞いが同じ変更でも変わる。ゲームのコードが `GameObject.Find` などで名前で探す物だけは、名前を観てよい。
- テストは、遊ぶ人やほかのコードに届く結果（画面の値・状態・戻り値）を出す。型・メソッド・フィールドの名の一覧や、有る無し（リフレクションで調べた物）を値として出さない。
- 差分で名前が変わる・消える物は、テストから名前で読んだり呼んだりしない。その物を使う入口（呼び元のメソッド、オブジェクトに出る値）を通して確かめる。`private` の物にリフレクションで触らない。
- 状況は、ゲームのコードの呼び手と同じ順・回数・引数で作る。呼ぶ前に呼び手を Grep で確かめ、呼び手に無い順や回数は作らない。`MonoBehaviour` は `new` しない（`new GameObject().AddComponent<T>()` で作る。シーンやプレハブは `AssetDatabase` や `EditorSceneManager` で開いてよい）。作った物はテストの終わりに `Object.DestroyImmediate` で消す。EditMode のテストで物を消す時は、いつも `Object.DestroyImmediate` を使う（`Object.Destroy` は EditMode では効かず、Unity が誤りをログに出す）。
- EditMode では、Unity のメッセージは届かない。`SendMessage` や `BroadcastMessage` を使わず、`Start`・`Update`・`Awake`・`OnEnable` などが呼ばれるのを当てにしない（`SendMessage` は Unity の assert で落ちる）。値は、ゲームの `public` のメソッドやプロパティを直に呼んで作る。`public` の入口が無い値は、観ない。
- ゲームのログ（`Debug.Log` などの行）を `Application.logMessageReceived` で拾って値にしない。ログの文や件数ではなく、ログを出した処理が変えた状態（ゲームの値）を観る。デバッグ用の出力を消しただけの変更でも、ログの値は変わる。
- テストのためだけの `MonoBehaviour`（や `ScriptableObject`）のクラスを作らない。テストのフォルダは Editor フォルダなので、そこに置いた `MonoBehaviour` は `AddComponent` できず `null` になる。ゲームに元からある部品だけを使う。
- Unity もコマンドも使えない。テストは書くだけで、回さない（回すのは別の係。書けたテストがコンパイルできなければ、その冊は壊れたと数える）。だから、書いた C# の文法と、この木の型・メソッドの名前・引数・`using` は、ファイルを読んでよく確かめる。
- テストの決まり：
  - テスト 1 本は、`[Test]`（PlayMode なら `[UnityTest]`）を付けた `public` のメソッド 1 つ。`[TestFixture]` のクラスにまとめる。
  - 通れば PASS、例外が出れば FAIL と数える（結果は Unity が書く）。値を出した後に例外で止めない。
  - 全体で 2 分以内に終わる。待つ時は、フレームか条件を待つ（決まった秒数は待たない）。
- ゲームの元からあるファイル（`.cs`、シーン、プレハブ、`.meta`、ProjectSettings、Packages）は変えない。テストのフォルダだけを、変更した別の版のゲームに写して回す。
- テストのコードには、ドライブ文字で始まるパス（英字 1 字とコロンの後に `\` か `/` が続く、Windows の絶対パスの形）や、Git Bash の形でドライブ（`/c/` など）や Users・home のフォルダから始まるパスを書かない。ファイルを開かない入力の例の文字列でも書かない（門は、テストのコードにこの形の文字列があると、その冊を通さない）。パスの形の入力が要る時は、`Games/Foo` のような相対の形にする。
- 作業するのは、このゲームのフォルダの中と、差分のファイルを読む事だけ。ほかのフォルダは読まない。
- メモなどの一時ファイルは `@TMP@` に置く。ゲームのフォルダの外で書いてよいのは、ここだけ。
- かける時間は 15 分まで。

終わったら、書いたテストの名前と、それぞれが何の値を出すかの一覧、かかった時間を返してください。
