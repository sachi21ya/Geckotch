// Geckotch's observe helper for tests that do not assert (Unity's twin of np_observe.gd).
// A test prints the values it looks at; Geckotch compares them with the same test's values on
// the game before the change, so no expected value is written anywhere.
//
//   Observe.Value("player.health", player.Health);
//
// Each value is one line: OBSERVE<TAB>name<TAB>JSON. A list and a dictionary are written one
// line per item (name[i], name/key) with name/<size>; a vector one line per axis (name.x).
// A name used again gets "#2", "#3", ... Floats are rounded to 4 decimals. Unity's stack lines
// are left out of these logs. Nothing here knows a game.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using UnityEngine;

namespace Geckotch
{
    public static class Observe
    {
        const int MaxDepth = 6;
        const int MaxItems = 200;
        static readonly Dictionary<string, int> Seen = new Dictionary<string, int>();

        /// <summary>Prints <paramref name="value"/> under <paramref name="name"/>.</summary>
        public static void Value(string name, object value)
        {
            var key = name.Replace("\t", " ").Replace("\n", " ");
            Seen.TryGetValue(key, out var count);
            Seen[key] = ++count;
            if (count > 1) key += "#" + count;
            Emit(key, value, 0);
        }

        static void Emit(string key, object value, int depth)
        {
            if (depth > MaxDepth) { Line(key, Text("<deep>")); return; }
            switch (value)
            {
                case null: Line(key, "null"); return;
                case bool b: Line(key, b ? "true" : "false"); return;
                case string s: Line(key, Text(s)); return;
                case float f: Line(key, Number(f)); return;
                case double d: Line(key, Number(d)); return;
                case decimal m: Line(key, Number((double)m)); return;
                case Enum e: Line(key, Text(e.ToString())); return;
                case IConvertible c when IsInteger(c): Line(key, Convert.ToString(c, CultureInfo.InvariantCulture)); return;
                case Vector2 v: Emit(key + ".x", v.x, depth + 1); Emit(key + ".y", v.y, depth + 1); return;
                case Vector3 v: Emit(key + ".x", v.x, depth + 1); Emit(key + ".y", v.y, depth + 1); Emit(key + ".z", v.z, depth + 1); return;
                case Vector2Int v: Emit(key + ".x", v.x, depth + 1); Emit(key + ".y", v.y, depth + 1); return;
                case Vector3Int v: Emit(key + ".x", v.x, depth + 1); Emit(key + ".y", v.y, depth + 1); Emit(key + ".z", v.z, depth + 1); return;
                case Color c: Line(key, Text("#" + ColorUtility.ToHtmlStringRGBA(c))); return;
                case UnityEngine.Object o: Line(key, Text(o == null ? "<destroyed>" : o.GetType().Name + ":" + o.name)); return;
                case IDictionary map:
                    var keys = map.Keys.Cast<object>().OrderBy(k => Convert.ToString(k, CultureInfo.InvariantCulture), StringComparer.Ordinal).ToList();
                    if (keys.Count == 0) Line(key, "{}");
                    foreach (var k in keys.Take(MaxItems)) Emit(key + "/" + Convert.ToString(k, CultureInfo.InvariantCulture), map[k], depth + 1);
                    if (keys.Count > MaxItems) Line(key + "/<size>", keys.Count.ToString(CultureInfo.InvariantCulture));
                    return;
                case IEnumerable list:
                    var items = list.Cast<object>().ToList();
                    Line(key + "/<size>", items.Count.ToString(CultureInfo.InvariantCulture));
                    for (var i = 0; i < Math.Min(items.Count, MaxItems); i++) Emit(key + "[" + i + "]", items[i], depth + 1);
                    return;
                default: Line(key, Text(Convert.ToString(value, CultureInfo.InvariantCulture))); return;
            }
        }

        static bool IsInteger(IConvertible c)
        {
            switch (c.GetTypeCode())
            {
                case TypeCode.Byte: case TypeCode.SByte: case TypeCode.Int16: case TypeCode.UInt16:
                case TypeCode.Int32: case TypeCode.UInt32: case TypeCode.Int64: case TypeCode.UInt64:
                    return true;
                default: return false;
            }
        }

        static string Number(double d)
        {
            if (double.IsNaN(d) || double.IsInfinity(d)) return Text(d.ToString(CultureInfo.InvariantCulture));
            return Math.Round(d, 4).ToString("0.####", CultureInfo.InvariantCulture);
        }

        static string Text(string s)
        {
            var sb = new System.Text.StringBuilder("\"");
            foreach (var ch in s)
            {
                switch (ch)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (ch < ' ') sb.Append("\\u").Append(((int)ch).ToString("x4"));
                        else sb.Append(ch);
                        break;
                }
            }
            return sb.Append('"').ToString();
        }

        static void Line(string key, string json)
        {
            var was = Application.GetStackTraceLogType(LogType.Log);
            Application.SetStackTraceLogType(LogType.Log, StackTraceLogType.None);
            Debug.Log("OBSERVE\t" + key + "\t" + json);
            Application.SetStackTraceLogType(LogType.Log, was);
        }
    }
}
