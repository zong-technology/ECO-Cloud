"""把已验签的 RC2-health.1 固定源码复制到新目录，再接入原有客户端。"""
import argparse
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent


def replace(path, anchor, value):
    source = path.read_text(encoding="utf-8")
    if source.count(anchor) != 1:
        raise ValueError(f"上游内容不匹配，停止适配 {path.name}")
    path.write_text(source.replace(anchor,value),encoding="utf-8")


def build(release, output):
    manifest = json.loads((release/"manifests/release.json").read_bytes())
    pins=json.loads((HERE.parent/"manifests/upstream.json").read_bytes())
    if (manifest.get("application_version")!="1.0.0-rc.2" or
            any(not manifest["sources"][name].get("included") or
                manifest["sources"][name]["commit"]!=pins[name]["commit"] for name in ("ECO","DeskBox"))):
        raise ValueError("请使用验签通过的 RC2-health.1")
    output.mkdir(parents=True,exist_ok=False)
    for product in ["ECO","DeskBox"]:
        shutil.copytree(release/"source"/product,output/product)
    eco,desk = output/"ECO",output/"DeskBox"
    shutil.copytree(HERE.parent/"packages/sdk-python/eco_cloud",eco/"eco_cloud",ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(HERE/"windows/eco_cloud_window.py",eco/"eco/cloud_window.py")
    win = eco/"packaging/windows"
    replace(win/"eco_entry.py",'    raise SystemExit(main(open_browser=True))','''    import sys
    if sys.argv[1:] == ["--cloud"]:
        from eco.cloud_window import main as cloud_main
        raise SystemExit(cloud_main())
    raise SystemExit(main(open_browser=True))''')
    replace(win/"eco.iss","[Icons]",'''[Icons]
Name: "{autoprograms}\\Aveia Cloud"; Filename: "{app}\\ECO.exe"; Parameters: "--cloud"; WorkingDir: "{app}"; Check: not WizardNoIcons''')
    replace(win/"eco.iss","59A5BA7B-F670-43B9-85A0-76D59D68C3DF","C2E511D5-B816-4882-8050-F0B79D3FB844")
    replace(win/"eco.iss","DefaultDirName={localappdata}\\Programs\\ECO","DefaultDirName={localappdata}\\Programs\\ECO-Cloud-RC")
    replace(win/"eco.iss",r'Name: "{autoprograms}\ECO";',r'Name: "{autoprograms}\ECO 本机 RC";')
    replace(win/"eco.spec",'    hiddenimports=[','    hiddenimports=[\n        *collect_submodules("websockets"),')
    with (eco/"requirements.txt").open("a") as f:
        f.write("\nwebsockets==16.0\n")
    cs = desk/"src/CloudV1"
    cs.mkdir()
    for file in (HERE/"windows").glob("*.cs"):
        (cs/file.name).write_text(file.read_text("utf-8"),encoding="utf-8-sig")
    # Candidate builds must never fall back to production or migrate its data.
    paths = desk/"src/Core/DataPaths.cs"
    replace(paths, "        public static string Resolve()", """        public static string ResolveCandidate()
        {
            var folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                      "DeskBox-P1A", "data");
            Directory.CreateDirectory(folder);
            if (!IsWritable(folder)) throw new IOException("候选版本数据目录不可写");
            Resolved = folder;
            return folder;
        }

        public static string Resolve()""")
    replace(desk/"src/Program.cs", "var dataDir = DeskBox.Core.DataPaths.Resolve();",
            "var dataDir = DeskBox.Core.DataPaths.ResolveCandidate();")
    replace(desk/"src/Program.cs", "DeskBox.Core.DataPaths.MigrateIfNeeded();",
            "// P1-A keeps existing installations isolated.")
    anchor="            if (args.Length != 0 && args[0] == DesktopIconTakeover.GuardArgument)"
    replace(desk/"src/Program.cs",anchor,"""            if (args.Length == 2 && args[0] == "--vault-worker")
            {
                Environment.ExitCode = CloudV1.VaultWorker.Run(args[1]);
                return;
            }
""" + anchor)
    settings = desk/"src/UI/Views/SettingsCenterView.cs"
    replace(settings,'new NavItem { Key = "voice",','new NavItem { Key = "eco-v1", Icon = "☁", Title = "工程云端" },\n                new NavItem { Key = "voice",')
    replace(settings,'case "voice": return PageVoice();','case "eco-v1": return new global::DeskBox.CloudV1.CloudPage();\n                case "voice": return PageVoice();')
    mobile=desk/"mobile/DeskBoxMobile"
    ios=mobile/"DeskBoxMobile"
    replace(ios/"DeskBoxMobileApp.swift",'Section("AI 与语音")', '''Section("工程云端") {
                    NavigationLink("Aveia Cloud · 项目与任务") { CloudWorkspace(engineering: true) }
                    Text("使用独立云端工作区，不会上传本机档案。").font(.footnote)
                }
                Section("AI 与语音")''')
    personal=eco/"mobile/ECOPhone"
    personal.mkdir(parents=True)
    for name in ["CloudWorkspace.swift","ECOCloudAPI.swift","CloudVoice.swift"]:
        shutil.copy2(HERE/"ios"/name,ios)
        shutil.copy2(HERE/"ios"/name,personal)
    shutil.copy2(HERE/"ios/ECOApp.swift",personal)
    pbx=(mobile/"DeskBoxMobile.xcodeproj/project.pbxproj").read_text("utf-8")
    pbx="\n".join(s for s in pbx.splitlines() if not s.startswith("BB"))
    pbx=re.sub(r"BB[0-9A-F]{22},","",pbx)
    pbx=pbx.replace('DeskBoxMobile','ECOPhone').replace('DeskBox Mobile','ECO').replace('com.deskbox.mobile','com.zongtechnology.ecophone')
    pbx=pbx.replace("INFOPLIST_FILE = Info.plist;","").replace("ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon;","")
    pbx=pbx.replace("GENERATE_INFOPLIST_FILE = YES;",'GENERATE_INFOPLIST_FILE = YES; INFOPLIST_KEY_NSMicrophoneUsageDescription = "仅在主动录音后，经确认发送给云端语音服务。";')
    pbx=pbx.replace("Discover and securely sync with your DeskBox workstation.","连接你指定的 Aveia Cloud 服务器。")
    if "BB000" in pbx or "DeskBox" in pbx:
        raise ValueError("ECO 独立目标仍引用 DeskBox")
    project=personal.parent/"ECOPhone.xcodeproj"
    project.mkdir()
    (project/"project.pbxproj").write_text(pbx+"\n",encoding="utf-8")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("release",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    build(args.release.resolve(),args.output.resolve())
