"""ROS 2 link for the RB-1 buggy: either the micro-ROS agent (board runs micro-ROS) or Axiom's serial bridge (board speaks the motor test protocol).

Serial bridge: /cmd_vel (geometry_msgs/Twist) -> wheel duties through the motor bench (ramp, limits and STOP ALL still apply);
telemetry -> /rb1/wheel_ticks (std_msgs/Int32MultiArray) and /odom (nav_msgs/Odometry, published as a plain dict on the fake bus).
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # kinematics
import shutil  # find the agent
from dataclasses import dataclass  # simple record
from typing import Any, Callable  # bus types

from .motor_bench import MotorBench  # where wheel commands go

LIMITS = ("Odometry comes from encoder ticks only (no IMU fusion), so it drifts with wheel slip. cmd_vel is turned into duty with an open-loop "  # part 1
          "speed estimate (no PID on the PC); closed-loop speed control belongs in the firmware. Topic rates follow the board's 20 Hz telemetry.")  # part 2


@dataclass  # plain record
class DriveGeometry:  # numbers that turn wheel ticks into metres
    wheel_radius_m: float = 0.0215  # RB-1 placeholder (43 mm wheel), still to be confirmed by the user
    track_m: float = 0.12  # distance between the wheels (left at +0.06 m, right at -0.06 m)
    ticks_per_rev: int = 1400  # encoder counts per wheel revolution (placeholder)
    no_load_rpm: float = 300.0  # wheel speed at 100 % duty, used for the open-loop duty estimate

    @property  # read-only helper
    def max_speed_mps(self) -> float:  # wheel surface speed at 100 % duty
        return self.no_load_rpm / 60.0 * 2 * math.pi * self.wheel_radius_m  # m/s


def geometry_from_model(model) -> DriveGeometry:  # read wheel radius and track from the robot model when present
    g = DriveGeometry()  # defaults
    links = getattr(model, "robot_links", {}) or {}  # robot links
    joints = getattr(model, "robot_joints", {}) or {}  # robot joints
    wheel = links.get("left_wheel") if isinstance(links, dict) else None  # left wheel link
    if wheel is not None and getattr(wheel, "cylinder", None):  # has a cylinder shape
        g.wheel_radius_m = float(wheel.cylinder[0])  # radius
    ys = [j.xyz[1] for j in (joints.values() if isinstance(joints, dict) else joints) if getattr(j, "child", "").endswith("_wheel")]  # wheel y positions
    if len(ys) >= 2:  # both wheels
        g.track_m = max(ys) - min(ys)  # separation
    return g  # geometry


def twist_to_wheels(v: float, w: float, g: DriveGeometry) -> tuple[float, float]:  # (linear m/s, angular rad/s) -> (left, right) m/s
    return v - w * g.track_m / 2.0, v + w * g.track_m / 2.0  # differential drive


def wheel_speed_to_duty(speed_mps: float, g: DriveGeometry) -> float:  # open-loop duty estimate
    return max(-100.0, min(100.0, 100.0 * speed_mps / g.max_speed_mps))  # proportional, clamped


class Odometry:  # integrates wheel ticks into x, y, heading
    def __init__(self, g: DriveGeometry) -> None:  # start at the origin
        self.g = g  # geometry
        self.x = self.y = self.theta = 0.0  # pose
        self.v = self.w = 0.0  # last speeds
        self._last: tuple[int, int] | None = None  # previous ticks

    def update(self, left_ticks: int, right_ticks: int, dt: float) -> None:  # new encoder counts
        if self._last is None:  # first reading only sets the reference
            self._last = (left_ticks, right_ticks)  # remember
            return  # no motion yet
        per_tick = 2 * math.pi * self.g.wheel_radius_m / self.g.ticks_per_rev  # metres per tick
        dl = (left_ticks - self._last[0]) * per_tick  # left distance
        dr = (right_ticks - self._last[1]) * per_tick  # right distance
        self._last = (left_ticks, right_ticks)  # remember
        ds, dth = (dl + dr) / 2.0, (dr - dl) / self.g.track_m  # forward distance and turn
        self.x += ds * math.cos(self.theta + dth / 2.0)  # midpoint integration
        self.y += ds * math.sin(self.theta + dth / 2.0)  # midpoint integration
        self.theta = math.atan2(math.sin(self.theta + dth), math.cos(self.theta + dth))  # wrap to -pi..pi
        if dt > 0:  # speeds
            self.v, self.w = ds / dt, dth / dt  # m/s and rad/s


class FakeRosBus:  # in-process publish/subscribe, used when ROS 2 is not installed (tests and preview)
    def __init__(self) -> None:  # empty bus
        self.subs: dict[str, list[Callable[[Any], None]]] = {}  # topic -> callbacks
        self.last: dict[str, Any] = {}  # topic -> last message
        self.counts: dict[str, int] = {}  # topic -> messages published

    def publish(self, topic: str, msg: Any) -> None:  # send
        self.last[topic] = msg  # keep
        self.counts[topic] = self.counts.get(topic, 0) + 1  # count
        for cb in self.subs.get(topic, []):  # each subscriber
            cb(msg)  # deliver

    def subscribe(self, topic: str, cb: Callable[[Any], None]) -> None:  # listen
        self.subs.setdefault(topic, []).append(cb)  # register

    def spin_once(self) -> None:  # nothing to do in-process
        pass  # messages are delivered at once

    def close(self) -> None:  # nothing to release
        pass  # fake


class RclpyBus:  # the same interface on real ROS 2 (rclpy); messages are converted to and from dicts
    def __init__(self, node_name: str = "axiom_rb1_bridge") -> None:  # start a node
        import rclpy  # ROS 2 Python client (only inside a ROS 2 environment)
        from geometry_msgs.msg import Twist  # cmd_vel type
        from nav_msgs.msg import Odometry as OdomMsg  # odom type
        from std_msgs.msg import Int32MultiArray  # ticks type
        if not rclpy.ok():  # not initialised yet
            rclpy.init()  # initialise
        self.rclpy = rclpy  # keep module
        self.node = rclpy.create_node(node_name)  # node
        self.types = {"/cmd_vel": Twist, "/odom": OdomMsg, "/rb1/wheel_ticks": Int32MultiArray}  # topic types
        self.pubs: dict[str, Any] = {}  # publishers

    def publish(self, topic: str, msg: Any) -> None:  # dict -> ROS message
        if topic not in self.pubs:  # first time
            self.pubs[topic] = self.node.create_publisher(self.types[topic], topic, 10)  # publisher
        m = self.types[topic]()  # empty message
        if topic == "/rb1/wheel_ticks":  # ticks
            m.data = [int(v) for v in msg["data"]]  # two counts
        elif topic == "/odom":  # odometry
            m.header.frame_id, m.child_frame_id = "odom", "base_link"  # frames
            m.pose.pose.position.x, m.pose.pose.position.y = msg["x"], msg["y"]  # position
            m.pose.pose.orientation.z, m.pose.pose.orientation.w = math.sin(msg["theta"] / 2), math.cos(msg["theta"] / 2)  # heading as a quaternion
            m.twist.twist.linear.x, m.twist.twist.angular.z = msg["v"], msg["w"]  # speeds
        self.pubs[topic].publish(m)  # send

    def subscribe(self, topic: str, cb: Callable[[Any], None]) -> None:  # ROS message -> dict
        def conv(m):  # converter
            cb({"linear_x": m.linear.x, "angular_z": m.angular.z})  # Twist as a dict
        self.node.create_subscription(self.types[topic], topic, conv, 10)  # subscription

    def spin_once(self) -> None:  # handle waiting callbacks
        self.rclpy.spin_once(self.node, timeout_sec=0)  # do not block the UI

    def close(self) -> None:  # stop the node
        self.node.destroy_node()  # release


class SerialRosBridge:  # ties the motor bench to ROS 2 topics
    def __init__(self, bench: MotorBench, bus, g: DriveGeometry | None = None, cmd_timeout_s: float = 0.5) -> None:  # wire it
        self.bench = bench  # motors
        self.bus = bus  # ROS 2 or fake bus
        self.g = g or DriveGeometry()  # geometry
        self.odom = Odometry(self.g)  # pose
        self.cmd_timeout_s = cmd_timeout_s  # stop wheels if cmd_vel goes quiet
        self._last_cmd_t = -1e9  # time of the last cmd_vel
        self.ignored = 0  # cmd_vel messages ignored because the bench was not armed
        self.bus.subscribe("/cmd_vel", self._on_cmd)  # listen

    def _on_cmd(self, msg: dict) -> None:  # new velocity command
        if not self.bench.armed:  # motors not armed by the user
            self.ignored += 1  # count it
            return  # ROS can never arm the motors by itself
        left, right = twist_to_wheels(msg.get("linear_x", 0.0), msg.get("angular_z", 0.0), self.g)  # wheel speeds
        self.bench.set_target("left", wheel_speed_to_duty(left, self.g))  # left duty (bench clamps to its cap)
        self.bench.set_target("right", wheel_speed_to_duty(right, self.g))  # right duty
        self._last_cmd_t = self.bench.t  # remember

    def tick(self, dt: float) -> None:  # call after bench.tick from the same timer
        self.bus.spin_once()  # deliver waiting commands
        if self.bench.armed and self.bench.t - self._last_cmd_t > self.cmd_timeout_s:  # command stream stopped
            for ch in self.bench.channels.values():  # each motor
                ch.target = 0.0  # ramp down to stop
        left, right = self.bench.channels["left"].ticks, self.bench.channels["right"].ticks  # encoder counts
        self.odom.update(left, right, dt)  # integrate
        self.bus.publish("/rb1/wheel_ticks", {"data": [left, right]})  # ticks
        self.bus.publish("/odom", {"x": self.odom.x, "y": self.odom.y, "theta": self.odom.theta, "v": self.odom.v, "w": self.odom.w})  # pose


def micro_ros_agent_command(port: str, baud: int = 115200) -> list[str]:  # command that starts the micro-ROS agent for a board on a serial port
    exe = shutil.which("micro_ros_agent")  # stand-alone agent
    if exe:  # installed directly
        return [exe, "serial", "--dev", port, "-b", str(baud)]  # direct
    return ["ros2", "run", "micro_ros_agent", "micro_ros_agent", "serial", "--dev", port, "-b", str(baud)]  # through ros2 run


def ros2_available() -> bool:  # is rclpy importable here
    try:  # ROS 2 Python packages
        import rclpy  # noqa: F401  # client library
        return True  # yes
    except ImportError:  # not in this Python
        return False  # no
