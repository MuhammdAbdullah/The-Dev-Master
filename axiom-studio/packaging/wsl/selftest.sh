#!/bin/bash
# Check that every engine in the WSL root file system starts (run in CI with: docker run --rm <image> /opt/axiom/selftest.sh)
fail=0  # number of failed checks
check() {  # check <name> <expected text> <command...>
  name="$1"; expect="$2"; shift 2  # name, expected output, then the command
  out=$(/opt/axiom/run "$@" 2>&1 | head -c 20000)  # run through the same launcher Windows uses (keep the first 20 kB)
  if echo "$out" | grep -Eq "$expect"; then echo "OK      $name"; else echo "FAILED  $name"; echo "$out" | tail -5; fail=$((fail+1)); fi  # report
}  # end check
check "ROS 2 Jazzy" "/opt/ros/jazzy" ros2 pkg prefix rclpy  # ROS 2 core
check "Gazebo Harmonic" "8\." gz sim --versions  # Gazebo
check "MoveIt 2" "/opt/ros/jazzy" ros2 pkg prefix moveit_ros_planning  # MoveIt
check "ros_gz bridge" "/opt/ros/jazzy" ros2 pkg prefix ros_gz_bridge  # Gazebo bridge
check "OpenFOAM simpleFoam" "Usage" simpleFoam -help  # CFD
check "OpenFOAM blockMesh" "Usage" blockMesh -help  # CFD mesher
check "CalculiX" "[Vv]ersion" ccx -v  # FEM
check "Gmsh" "[0-9]+\.[0-9]+" gmsh -version  # mesher
check "sigrok-cli" "sigrok-cli" sigrok-cli --version  # logic decoders
check "URDF checker" "check_urdf|Usage|URDF xml" check_urdf  # URDF tool (with no file it prints "Expect URDF xml file to parse")
check "openEMS (Python)" "AXIOM_OK" python3 -c "import openEMS, CSXCAD; print('AXIOM_OK')"  # field solver Python modules
check "openEMS program" "openEMS" openEMS --help  # field solver engine
check "Elmer solver" "Version" ElmerSolver -v  # heat and multiphysics FEM
check "ElmerGrid" "ElmerGrid" ElmerGrid  # Elmer mesh tool
check "SU2" "SU2 v" SU2_CFD --help  # second CFD engine
check "FastHenry2" "FastHenry" fasthenry  # inductance
cat /opt/solvers/VERSIONS.txt  # solver versions built from source
echo "failed: $fail"  # summary
exit $fail  # non-zero if anything failed
