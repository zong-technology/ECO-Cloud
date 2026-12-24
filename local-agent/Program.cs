using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Threading;
using DeskBox.Domain;
using DeskBox.Engineering.Tia;
using DeskBox.Integration;

namespace DeskBox.Cloud.Reader
{
    // One bounded, read-only invocation. The web service only sends bytes over stdin.
    internal static class Program
    {
        private const int MaxBytes = 2 * 1024 * 1024;
        private const int SampleLimit = 16;
        private static readonly JsonSerializerOptions JsonOptions = new JsonSerializerOptions {
            Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
        };

        private sealed record ObjectRow(string key, string kind, string name, string location, string fingerprint);
        private sealed record Diagnostic(string location, string message, bool blocking);
        private sealed record Reading(string parser, string sha256, List<ObjectRow> rows, List<Diagnostic> issues);

        private static string Short(string value, int length)
        {
            return value.Length <= length ? value : value.Substring(0, length);
        }

        private static byte[] ReadBounded(Stream input, int limit)
        {
            using var saved = new MemoryStream();
            var buffer = new byte[32768];
            int n;
            while ((n = input.Read(buffer, 0, buffer.Length)) > 0)
            {
                if (saved.Length + n > limit) throw new InvalidDataException("单份工程导出超出解析限额");
                saved.Write(buffer, 0, n);
            }
            return saved.ToArray();
        }

        private static Reading Read(string name, byte[] bytes, CancellationToken cancellation)
        {
            var extension = Path.GetExtension(name).ToLowerInvariant();
            if (Path.GetFileName(name) != name || name.IndexOfAny(new[]{'/', '\\', ':'}) >= 0 ||
                name.Length > 150 || name.Any(char.IsControl)) throw new InvalidDataException("需要单一文件名");
            var hash = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
            using var stream = new MemoryStream(bytes, writable:false);
            var rows = new List<ObjectRow>();
            var issues = new List<Diagnostic>();
            if (extension == ".fhx")
            {
                var doc = new EngineeringDocument();
                using var text = new StreamReader(stream, new UTF8Encoding(false, true), true);
                FhxParser.Read(text, doc, cancellation);
                foreach (var item in doc.Records)
                {
                    var ordered = item.Fields.OrderBy(x => x.Key, StringComparer.Ordinal);
                    var fingerprint = PlcEngineering.Hash(JsonSerializer.Serialize(ordered));
                    rows.Add(new ObjectRow(item.Key, item.Kind, item.Name, item.Location, fingerprint));
                }
                issues.AddRange(doc.Issues.Select(x => new Diagnostic(x.Location, x.Message, x.Blocking)));
                return new Reading("DeltaV FHX", hash, rows, issues);
            }
            var plc = new PlcSnapshot { Name = name };
            PlcEngineering.ReadExport(stream, name, plc, cancellation);
            if (plc.Objects.Count == 0) throw new InvalidDataException("导出中没有可识别的 PLC 对象");
            foreach (var item in plc.Objects)
                rows.Add(new ObjectRow(item.Identity, item.Kind, item.Name, item.Source,
                    PlcEngineering.Hash(JsonSerializer.Serialize(new[] { item.Fingerprint, item.Content, item.Address,
                        item.DataType, item.Signal, item.OrderNumber, item.HardwareType, item.Firmware, item.Slot }))));
            issues.AddRange(plc.Diagnostics.Select(x => new Diagnostic(x.Source + ":" + x.Line, x.Message, x.Severity == "Error")));
            issues.AddRange(plc.Notes.Concat(PlcEngineering.Check(plc)).Select(x => new Diagnostic("", x, false)));
            return new Reading("Siemens PLC 离线导出", hash, rows, issues);
        }

        private static object Report(Reading reading)
        {
            return new {
                reading.parser, reading.sha256, core_commit = "900076410c65c41a239c45f76cb0d4f81a5c2d2a",
                record_count = reading.rows.Count, diagnostic_count = reading.issues.Count,
                blocking_count = reading.issues.Count(x => x.blocking),
                records = reading.rows.Take(SampleLimit).Select(x => new { key = Short(x.key, 96),
                    name = Short(x.name, 80), kind = Short(x.kind, 24), location = Short(x.location, 80) }),
                diagnostics = reading.issues.Take(8).Select(x => new { location = Short(x.location, 80),
                    message = Short(x.message, 160), x.blocking }),
                truncated = reading.rows.Count > SampleLimit || reading.issues.Count > 8
            };
        }

        private static byte[] ReadPart(Stream input)
        {
            Span<byte> size = stackalloc byte[4];
            input.ReadExactly(size);
            var n = BinaryPrimitives.ReadInt32BigEndian(size);
            if (n < 1 || n > MaxBytes) throw new InvalidDataException("工程导出大小无效");
            var bytes = new byte[n];
            input.ReadExactly(bytes);
            return bytes;
        }

        private static object Compare(Reading before, Reading after)
        {
            if (before.parser != after.parser) throw new InvalidDataException("比较要求同类工程导出");
            var left = before.rows.ToLookup(x => x.key, StringComparer.Ordinal);
            var right = after.rows.ToLookup(x => x.key, StringComparer.Ordinal);
            var changes = new List<object>();
            var counts = new Dictionary<string,int> {{"added",0},{"removed",0},{"modified",0},{"ambiguous",0}};
            foreach (var key in left.Select(g => g.Key).Union(right.Select(g => g.Key), StringComparer.Ordinal).OrderBy(x => x, StringComparer.Ordinal))
            {
                var a = left[key].ToList();
                var b = right[key].ToList();
                var type = a.Count > 1 || b.Count > 1 ? "ambiguous" : a.Count == 0 ? "added" :
                    b.Count == 0 ? "removed" : a[0].fingerprint != b[0].fingerprint ? "modified" : "";
                if (type.Length == 0) continue;
                counts[type]++;
                if (changes.Count < SampleLimit) changes.Add(new { key = Short(key, 130), type,
                    before = Short(a.FirstOrDefault()?.location ?? "", 80), after = Short(b.FirstOrDefault()?.location ?? "", 80) });
            }
            return new { parser=before.parser, before_sha256=before.sha256, after_sha256=after.sha256, counts, changes,
                truncated = counts.Values.Sum() > changes.Count, before_diagnostics=before.issues.Count, after_diagnostics=after.issues.Count };
        }

        internal static int Main(string[] args)
        {
            try
            {
                using var cancel = new CancellationTokenSource(TimeSpan.FromSeconds(12));
                object result;
                if (args.Length == 3 && args[0] == "--compare-stdin")
                {
                    using var input = Console.OpenStandardInput();
                    var before = Read(args[1], ReadPart(input), cancel.Token);
                    var after = Read(args[2], ReadPart(input), cancel.Token);
                    if (input.ReadByte() != -1) throw new InvalidDataException("多余的输入");
                    result = Compare(before, after);
                }
                else if (args.Length == 2 && args[0] == "--stdin")
                {
                    using var input = Console.OpenStandardInput();
                    result = Report(Read(args[1], ReadBounded(input, MaxBytes), cancel.Token));
                }
                else if (args.Length == 2 && args[0] == "--file")
                {
                    var path = PlcEngineering.FullLocalPath(args[1]);
                    using var input = File.OpenRead(path);
                    result = Report(Read(Path.GetFileName(path), ReadBounded(input, MaxBytes), cancel.Token));
                }
                else
                {
                    Console.Error.WriteLine("指定本机选定文件 --file PATH 或向 --stdin NAME 输入已授权数据");
                    return 2;
                }
                Console.WriteLine(JsonSerializer.Serialize(result, JsonOptions));
                return 0;
            }
            catch (Exception e) when (e is not OutOfMemoryException)
            {
                // Error text from source formats can contain project data and file paths.
                Console.Error.WriteLine("工程导出读取失败，请核对格式、文件授权与限额");
                return 3;
            }
        }
    }
}
