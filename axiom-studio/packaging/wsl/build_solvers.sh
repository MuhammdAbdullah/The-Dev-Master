#!/bin/bash
# Build the solvers Ubuntu 24.04 does not package into /opt/solvers: openEMS + CSXCAD (with Python), Elmer, FastHenry2, SU2
# Run inside the Docker build (packaging/wsl/Dockerfile, stage "solvers"); each solver is pinned to a release tag
set -euxo pipefail  # stop on any error and show each command
OPENEMS_TAG=v0.37.0  # openEMS-Project release (solvers thread tested 0.37)
ELMER_TAG=release-26.2.1  # Elmer release (9.0 does not compile with gfortran 13)
FASTHENRY_COMMIT=master  # FastHenry2 has no release tags; the commit used is written to VERSIONS.txt
SU2_VERSION=8.3.0  # SU2 prebuilt Linux release (serial build)
SU2_SHA256=7fabe31817f42eb2b96ffe540d0693b7087b31fcc0547033e2a6db3a64360424  # checksum of SU2-v8.3.0-linux64.zip
PREFIX=/opt/solvers  # everything goes here
JOBS=$(nproc)  # parallel build
mkdir -p "$PREFIX" /tmp/src  # folders
cd /tmp/src  # work folder

# openEMS and CSXCAD (FDTD field solver) with their Python modules, installed into the system Python
git clone --recursive --depth 1 --branch "$OPENEMS_TAG" https://github.com/thliebig/openEMS-Project.git openEMS-Project  # sources with submodules
cmake -S openEMS-Project -B build-openems -DCMAKE_INSTALL_PREFIX="$PREFIX/openEMS" -DCMAKE_BUILD_TYPE=Release -DBUILD_APPCSXCAD=NO  # configure (super-build of fparser, CSXCAD, openEMS; no GUI viewer)
cmake --build build-openems -j "$JOBS"  # build
cmake --install build-openems || true  # super-build installs during the build; install step may be empty
for mod in CSXCAD openEMS; do  # Python bindings for both
  (cd "openEMS-Project/$mod/python" && OPENEMS_INSTALL_PATH="$PREFIX/openEMS" CSXCAD_INSTALL_PATH="$PREFIX/openEMS" pip3 install --break-system-packages --no-build-isolation .)  # build against the installed libraries
done  # end Python bindings
echo "openEMS $OPENEMS_TAG" >> "$PREFIX/VERSIONS.txt"  # record

# Elmer FEM (heat and multiphysics), no MPI, no GUI
git clone --depth 1 --branch "$ELMER_TAG" https://github.com/ElmerCSC/elmerfem.git elmerfem  # sources
cmake -S elmerfem -B build-elmer -DCMAKE_INSTALL_PREFIX="$PREFIX/elmer" -DCMAKE_BUILD_TYPE=Release -DWITH_MPI=OFF -DWITH_ELMERGUI=OFF -DWITH_OpenMP=ON  # configure
cmake --build build-elmer -j "$JOBS"  # build
cmake --install build-elmer  # install ElmerSolver, ElmerGrid
echo "Elmer $ELMER_TAG" >> "$PREFIX/VERSIONS.txt"  # record

# FastHenry2 (inductance), old C code that needs -fcommon with GCC 10 and later
git clone --depth 1 --branch "$FASTHENRY_COMMIT" https://github.com/ediloren/FastHenry2.git FastHenry2  # sources
make -C FastHenry2 fasthenry CFLAGS="-O2 -fcommon" || make -C FastHenry2/src/fasthenry fasthenry CFLAGS="-O2 -fcommon"  # build (top-level or source makefile)
mkdir -p "$PREFIX/fasthenry/bin"  # install folder
cp "$(find FastHenry2 -type f -name fasthenry -perm -u+x | head -1)" "$PREFIX/fasthenry/bin/fasthenry"  # the program
echo "FastHenry2 $(git -C FastHenry2 rev-parse --short HEAD)" >> "$PREFIX/VERSIONS.txt"  # record

# SU2 (CFD), official serial Linux build, checksum verified
curl -fsSL -o su2.zip "https://github.com/su2code/SU2/releases/download/v${SU2_VERSION}/SU2-v${SU2_VERSION}-linux64.zip"  # download
echo "$SU2_SHA256  su2.zip" | sha256sum -c -  # verify
unzip -q su2.zip && unzip -q linux64.zip -d su2  # outer zip holds linux64.zip
mkdir -p "$PREFIX/su2" && cp -r "$(dirname "$(find su2 -type f -name SU2_CFD | head -1)")" "$PREFIX/su2/bin"  # the bin folder with SU2_CFD
echo "SU2 $SU2_VERSION" >> "$PREFIX/VERSIONS.txt"  # record

# Environment file sourced by /opt/axiom/run
cat > "$PREFIX/env.sh" <<'ENV'
# Paths for the solvers built from source (sourced by /opt/axiom/run)
export PATH="/opt/solvers/openEMS/bin:/opt/solvers/elmer/bin:/opt/solvers/fasthenry/bin:/opt/solvers/su2/bin:$PATH"  # programs
export LD_LIBRARY_PATH="/opt/solvers/openEMS/lib:/opt/solvers/elmer/lib:/opt/solvers/elmer/lib/elmersolver:${LD_LIBRARY_PATH:-}"  # libraries
export ELMER_HOME=/opt/solvers/elmer  # Elmer finds its solver modules here
ENV
cat "$PREFIX/VERSIONS.txt"  # show in the build log
rm -rf /tmp/src  # sources are not shipped (their tags are in VERSIONS.txt)
