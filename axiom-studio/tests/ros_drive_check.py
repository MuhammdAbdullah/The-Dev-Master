"""Helper run by test_solvers.py with ROS 2's own Python: drive the simulated robot and print how far odometry says it went.

Usage: python ros_drive_check.py <speed m/s> <seconds>. Prints "MOVED <dx> <dy>" or "NO_ODOM" (exit code 2).
"""  # module purpose

import sys  # arguments and exit code
import time  # wall-clock timing

import rclpy  # ROS 2 Python client
from geometry_msgs.msg import Twist  # velocity command message
from nav_msgs.msg import Odometry  # odometry message


def main() -> int:  # run the check
    speed, seconds = float(sys.argv[1]), float(sys.argv[2])  # forward speed and drive time
    rclpy.init()  # start ROS 2
    node = rclpy.create_node("axiom_drive_check")  # our node
    pose: dict[str, float] = {}  # latest position from odometry
    node.create_subscription(Odometry, "/odom", lambda m: pose.update(x=m.pose.pose.position.x, y=m.pose.pose.position.y), 10)  # odometry in
    pub = node.create_publisher(Twist, "/cmd_vel", 10)  # velocity commands out
    deadline = time.time() + 60  # Gazebo can take a while to start on a cold runner
    while "x" not in pose and time.time() < deadline:  # wait for the first odometry message
        rclpy.spin_once(node, timeout_sec=0.1)  # handle callbacks
    if "x" not in pose:  # nothing arrived
        print("NO_ODOM")  # tell the test
        return 2  # failure code
    x0 = pose["x"]  # start position
    cmd = Twist()  # command message
    cmd.linear.x = speed  # straight ahead
    t0 = time.time()  # start time
    while time.time() - t0 < seconds:  # drive for the given time
        pub.publish(cmd)  # keep commanding (the diff drive stops without commands)
        rclpy.spin_once(node, timeout_sec=0.05)  # handle odometry
    pub.publish(Twist())  # stop
    t1 = time.time()  # stop time
    while time.time() - t1 < 1.0:  # let the last odometry arrive
        rclpy.spin_once(node, timeout_sec=0.05)  # handle odometry
    print(f"MOVED {pose['x'] - x0:.4f} {pose['y']:.4f}")  # result line read by the test
    node.destroy_node()  # tidy up
    rclpy.shutdown()  # stop ROS 2
    return 0  # success


if __name__ == "__main__":  # run as a script
    sys.exit(main())  # exit with the check's code
