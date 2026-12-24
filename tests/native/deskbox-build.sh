#!/usr/bin/env bash
set -eu
: "${NATIVE:?}" "${MONO_PATH:?}"
cd "$NATIVE/build/DeskBox"
REF=${NET48_REF:-$NATIVE/tools/usr/lib/mono/4.8-api}
R=()
for ref in mscorlib System System.Core System.Security System.Drawing System.Windows.Forms System.Web.Extensions System.IO.Compression System.IO.Compression.FileSystem System.Management Microsoft.VisualBasic System.Xml System.Xml.Linq; do R+=("-r:$REF/$ref.dll"); done
find src -name '*.cs' > "$NATIVE/compile.rsp"
mono "$MONO_PATH/mcs.exe" -noconfig -nostdlib -langversion:5 -target:winexe -out:"$NATIVE/DeskBox.exe" "${R[@]}" @"$NATIVE/compile.rsp" -win32icon:assets/deskbox.ico -resource:assets/engineering-factory.png,DeskBox.EngineeringFactory -resource:assets/workspace-alpine.png,DeskBox.Alpine -resource:public/assets/silverwing-avatar.png,DeskBox.Silverwing -resource:skills/documents/worker.py,DeskBox.DocumentWorker -resource:skills/documents/SKILL.md,DeskBox.DocumentSkill -resource:skills/documents/windows-ocr.ps1,DeskBox.DocumentOcr
echo "PASS DeskBox WinExe C#5 net48 $(wc -l < "$NATIVE/compile.rsp") files"
