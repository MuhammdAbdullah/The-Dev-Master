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
check "URDF checker" "Successfully Parsed XML" bash -c 'echo "<robot name=\"t\"><link name=\"a\"/></robot>" | check_urdf -'  # URDF tool: parse a tiny robot from stdin (bare check_urdf only prints a usage line that matches nothing)
check "openEMS (Python, optional)" "AXIOM_OK|No module" python3 -c "import openEMS, CSXCAD; print('AXIOM_OK')"  # field solver (optional: missing module is reported, not failed)
cat /opt/axiom/optional.txt  # which optional packages were installed
echo "failed: $fail"  # summary
exit $fail  # non-zero if anything failed
