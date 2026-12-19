// One EditMode test that observes instead of asserting. Run it from Window > General > Test
// Runner: the Console shows one OBSERVE line per value. Geckotch runs tests like this on the
// game before and after a change and says which values changed.
using System.Collections.Generic;
using NUnit.Framework;
using UnityEngine;

namespace Geckotch.Samples
{
    public class ObserveSampleTests
    {
        [Test]
        public void Values()
        {
            Observe.Value("sample.health", 100);
            Observe.Value("sample.speed", 3.14159f);
            Observe.Value("sample.name", "Gecko");
            Observe.Value("sample.position", new Vector3(1f, 2f, 0f));
            Observe.Value("sample.items", new List<string> { "key", "map" });
        }
    }
}
