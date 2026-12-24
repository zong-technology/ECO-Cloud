#!/bin/bash
set -eu
: "${NATIVE:?}" "${MONO_PATH:?}"
export DISPLAY=${LAB_DISPLAY:-:189}
Xvfb "$DISPLAY" -screen 0 1360x900x24 -nolisten tcp >"$NATIVE/worker-display.log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
mono "$MONO_PATH/mcs.exe" -lib:"$MONO_PATH" -langversion:5 -r:System.Web.Extensions -r:System.Security -r:System.Drawing -r:System.Windows.Forms -r:System.Xml.Linq -out:"$NATIVE/Unattended.exe" native/windows/*.cs tests/native/Unattended.cs
mono "$NATIVE/Unattended.exe" calendar
python -u -m tests.p1a_unattended
