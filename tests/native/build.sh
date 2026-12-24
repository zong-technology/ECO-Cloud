#!/usr/bin/env bash
# 在仓库根目录运行，NATIVE 是隔离构建目录，MONO_PATH 指向 4.5 运行库。
set -eu
: "${NATIVE:?}" "${MONO_PATH:?}"
swift=${SWIFT_USR:-$NATIVE/swift/usr}
mono "$MONO_PATH/mcs.exe" -lib:"$MONO_PATH" -langversion:5 -r:System.Web.Extensions -out:"$NATIVE/WinProbe.exe" native/windows/CloudClient.cs tests/native/WinProbe.cs
"$swift/bin/swift-frontend" -emit-object -swift-version 5 -parse-as-library native/ios/ECOCloudAPI.swift tests/native/SwiftProbe.swift -o "$NATIVE/probe.o"
gcc -o "$NATIVE/SwiftProbe" "$NATIVE/probe.o" "$swift/lib/swift_static/linux/x86_64/swiftrt.o" -L"$swift/lib/swift/linux" -lFoundationEssentials -lFoundationNetworking -lFoundation -lswiftCore -lswift_Concurrency -lswiftSwiftOnoneSupport -lswiftGlibc -lswiftDispatch -ldispatch -lswift_StringProcessing -Wl,-rpath="$swift/lib/swift/linux"
echo 'PASS Swift FoundationNetworking and Mono probe compilation'
