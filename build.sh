#!/bin/bash
# Build the C++ part of the tools (vrpn_stream and mocap_record). Needs g++, make and git; no sudo.
# The VRPN library is built from source in build/vrpn. If $VRPN_SRC points to a
# VRPN source checkout, that one is used instead of a new download.
# If cmake is missing, it is installed with pip into build/cmake_venv.
# Run from the root of this repository:  bash build.sh
set -e
ROOT=$(cd "$(dirname "$0")" && pwd)
B="$ROOT/build"
mkdir -p "$B"

SRC=${VRPN_SRC:-$B/vrpn}
[ -d "$SRC" ] || git clone --depth 1 https://github.com/vrpn/vrpn.git "$SRC"

CMAKE=$(command -v cmake || true)
if [ -z "$CMAKE" ]; then
  [ -x "$B/cmake_venv/bin/cmake" ] || { python3 -m venv "$B/cmake_venv" && "$B/cmake_venv/bin/pip" -q install cmake; }
  CMAKE="$B/cmake_venv/bin/cmake"
fi

mkdir -p "$B/vrpn_build"
cd "$B/vrpn_build"
"$CMAKE" "$SRC" -DCMAKE_BUILD_TYPE=Release -DVRPN_BUILD_CLIENTS=OFF -DVRPN_BUILD_SERVERS=OFF \
  -DVRPN_BUILD_JAVA=OFF -DVRPN_BUILD_PYTHON=OFF -DVRPN_BUILD_PYTHON_HANDCODED_3X=OFF > /dev/null
make -j4 vrpn quat > /dev/null
QUAT=$(find "$B/vrpn_build" -name libquat.a | head -1)

g++ -O2 -o "$B/vrpn_stream" "$ROOT/mocap_rate_tracking/vrpn_stream.cpp" -I "$SRC" -I "$B/vrpn_build" \
  "$B/vrpn_build/libvrpn.a" "$QUAT" -lpthread
g++ -O2 -o "$B/mocap_record" "$ROOT/mocap_record/mocap_record.cpp" -I "$SRC" -I "$B/vrpn_build" \
  "$B/vrpn_build/libvrpn.a" "$QUAT" -lpthread
echo "Built $B/vrpn_stream and $B/mocap_record"
