# Geckotch Observe

A small helper for Unity tests that do not assert. A test prints the values it looks at, and
[Geckotch](https://github.com/sachi21ya/Geckotch) runs the same test on the game before and after
a change, then says which values changed. No expected value is written anywhere.

```csharp
using Geckotch;
using NUnit.Framework;

public class PlayerValues
{
    [Test]
    public void Health()
    {
        var player = new Player();
        Observe.Value("player.health", player.Health);
    }
}
```

Each value is one line in the log: `OBSERVE<TAB>name<TAB>JSON`.

- Lists and dictionaries are written one line per item (`name[0]`, `name/key`), with their size.
- Vectors are written one line per axis (`name.x`, `name.y`, ...).
- Floats are rounded to 4 decimals.
- A name used again in the same test gets `#2`, `#3`, ...

## Install

Unity 2021.3 or later.

With the [OpenUPM CLI](https://openupm.com/docs/getting-started-cli.html):

```
openupm add com.geckotch.observe
```

Or from Git: in Unity, open Window > Package Manager > + > Add package from git URL, and enter

```
https://github.com/sachi21ya/Geckotch.git?path=/unity_package/com.geckotch.observe
```

Then import the sample "Observe test" from the package's page in the Package Manager. It puts
one EditMode test under `Assets/Samples`. Its assembly references `Geckotch.Observe` and the
Unity Test Framework.

## With Geckotch

Geckotch writes tests that call `Observe.Value`, runs them with `-runTests` on both commits,
and compares the `OBSERVE` lines. When this package is in the game's `Packages/manifest.json`,
Geckotch uses it and does not copy its own `Observe.cs` into the tests.

## License

Apache-2.0. See [LICENSE](LICENSE).
