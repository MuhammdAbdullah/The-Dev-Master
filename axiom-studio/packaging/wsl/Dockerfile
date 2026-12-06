# Axiom Studio's Linux engines for Windows: an Ubuntu 24.04 root file system that the installer imports as the WSL 2 distro "AxiomStudio"
# Built on the Linux CI runner, exported with "docker export", and shipped inside the Windows installer (see packaging/README.md)
# Stage 1: build the solvers Ubuntu 24.04 does not package (openEMS + CSXCAD, Elmer, FastHenry2, SU2) into /opt/solvers
FROM ubuntu:24.04 AS solvers
# No questions from apt during the build
ENV DEBIAN_FRONTEND=noninteractive
# Compilers and the libraries the solvers link against
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates build-essential cmake git gfortran curl unzip python3-dev python3-pip cython3 python3-setuptools libtinyxml-dev libhdf5-dev libboost-all-dev libcgal-dev libvtk9-dev libfparser-dev libopenblas-dev liblapack-dev libsuitesparse-dev python3-numpy python3-h5py python3-matplotlib && rm -rf /var/lib/apt/lists/*
# The pinned build recipe
COPY build_solvers.sh /tmp/build_solvers.sh
# Build and install (about 15 minutes)
RUN bash /tmp/build_solvers.sh

# Stage 2: the distro itself
FROM ubuntu:24.04
# No questions from apt during the build
ENV DEBIAN_FRONTEND=noninteractive
# UTF-8 everywhere (ROS 2 needs a UTF-8 locale)
ENV LANG=C.UTF-8
# Base tools, the universe component and the locale (apt checks every package signature)
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl gnupg locales software-properties-common sudo && add-apt-repository -y universe && rm -rf /var/lib/apt/lists/*
# ROS 2 apt source: the official ros2-apt-source package (installs the ROS signing key and the source list), latest release as in the ROS 2 Jazzy install guide
RUN ver=$(curl -fsSL https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest | grep -F '"tag_name"' | awk -F'"' '{print $4}') && curl -fsSL -o /tmp/ros2-apt-source.deb "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ver}/ros2-apt-source_${ver}.noble_all.deb" && apt-get install -y /tmp/ros2-apt-source.deb && rm /tmp/ros2-apt-source.deb
# ROS 2 Jazzy desktop, Gazebo Harmonic (ros_gz), MoveIt 2, ros2_control and build tools (required: the build fails if any is missing)
RUN apt-get update && apt-get install -y --no-install-recommends ros-jazzy-desktop ros-jazzy-ros-gz ros-jazzy-moveit ros-jazzy-xacro ros-jazzy-ros2-control ros-jazzy-ros2-controllers ros-jazzy-gz-ros2-control ros-jazzy-robot-state-publisher ros-jazzy-joint-state-publisher python3-colcon-common-extensions python3-rosdep liburdfdom-tools && rm -rf /var/lib/apt/lists/*
# Solvers from Ubuntu (required): OpenFOAM, CalculiX, Gmsh, sigrok-cli
RUN apt-get update && apt-get install -y --no-install-recommends openfoam calculix-ccx gmsh sigrok-cli && rm -rf /var/lib/apt/lists/*
# Runtime libraries for the solvers built in stage 1 (the -dev packages pull in the matching runtime libraries)
RUN apt-get update && apt-get install -y --no-install-recommends libgfortran5 libgomp1 libtinyxml-dev libhdf5-dev libboost-all-dev libcgal-dev libvtk9-dev libfparser-dev libopenblas-dev liblapack-dev libsuitesparse-dev python3-numpy python3-h5py python3-matplotlib && rm -rf /var/lib/apt/lists/*
# openEMS, Elmer, FastHenry2, SU2 programs and libraries
COPY --from=solvers /opt/solvers /opt/solvers
# openEMS and CSXCAD Python modules (installed by pip into the system Python in stage 1)
COPY --from=solvers /usr/local/lib/python3.12/dist-packages /usr/local/lib/python3.12/dist-packages
# Normal user "axiom" with password-less sudo (WSL logs in as this user, not root)
RUN useradd -m -s /bin/bash axiom && echo "axiom ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/axiom && chmod 0440 /etc/sudoers.d/axiom
# WSL settings: default user, no Windows PATH inside Linux (keeps tools fast and predictable), systemd off
COPY wsl.conf /etc/wsl.conf
# Launcher that the Windows .cmd wrappers call: loads ROS 2 and OpenFOAM, converts Windows paths, runs the tool
COPY axiom-run /opt/axiom/run
# Self-test run in CI before export
COPY selftest.sh /opt/axiom/selftest.sh
# Make both scripts executable
RUN chmod 0755 /opt/axiom/run /opt/axiom/selftest.sh
# Package list with versions for THIRD_PARTY_NOTICES (each package's licence text stays in /usr/share/doc/<package>/copyright)
RUN dpkg-query -W -f='${Package}\t${Version}\t${Homepage}\n' | sort > /opt/axiom/WSL_PACKAGES.txt
# Log in as the normal user
USER axiom
# Start in the user's home folder
WORKDIR /home/axiom
