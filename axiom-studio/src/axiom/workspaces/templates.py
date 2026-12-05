"""Starter templates. RB-1 sizes and parts are placeholders until the user confirms wheel size, battery and sensors."""  # module purpose

from __future__ import annotations  # allow modern type hints

from ..core.model import Part, PinAssignment, RobotJoint, RobotLink, Signal  # model records
from ..core.project import Project  # projects
from ..robotics.inertia import box_inertia, cylinder_inertia  # inertia from shape and mass

BUGGY_PARTS = [  # designator, value, footprint
    ("U1", "STM32F411CEU6", "Package_DFN_QFN:QFN-48-1EP_7x7mm_P0.5mm_EP5.6x5.6mm"),  # MCU
    ("U2", "DRV8833", "Package_SO:HTSSOP-16-1EP_4.4x5mm_P0.65mm_EP3.4x5mm"),  # left motor driver
    ("U3", "DRV8833", "Package_SO:HTSSOP-16-1EP_4.4x5mm_P0.65mm_EP3.4x5mm"),  # right motor driver
    ("U4", "VL53L1X", "Sensor_Distance:ST_VL53L1x"),  # distance sensor
    ("U5", "ICM-42688-P", "Package_LGA:LGA-14_3x2.5mm_P0.5mm"),  # IMU
    ("U6", "TCRT5000", "OptoDevice:Vishay_TCRT5000"),  # left line sensor
    ("U7", "TCRT5000", "OptoDevice:Vishay_TCRT5000"),  # right line sensor
    ("U8", "AP2112K-3.3", "Package_TO_SOT_SMD:SOT-23-5"),  # 3.3 V regulator
    ("M1", "N20 gear motor with encoder", "Connector_JST:JST_PH_B6B-PH-K_1x06_P2.00mm_Vertical"),  # left motor
    ("M2", "N20 gear motor with encoder", "Connector_JST:JST_PH_B6B-PH-K_1x06_P2.00mm_Vertical"),  # right motor
    ("J1", "Battery 2S Li-ion", "Connector_JST:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical"),  # battery input
]  # end parts

BUGGY_PINS = [  # signal, kind, MCU pin, function
    ("MOTOR_L_IN1", "digital", "PA6", "TIM3_CH1"),  # left motor PWM A
    ("MOTOR_L_IN2", "digital", "PA7", "TIM3_CH2"),  # left motor PWM B
    ("MOTOR_R_IN1", "digital", "PB0", "TIM3_CH3"),  # right motor PWM A
    ("MOTOR_R_IN2", "digital", "PB1", "TIM3_CH4"),  # right motor PWM B
    ("ENC_L_A", "digital", "PA0", "TIM2_CH1"),  # left encoder A
    ("ENC_L_B", "digital", "PA1", "TIM2_CH2"),  # left encoder B
    ("ENC_R_A", "digital", "PB6", "TIM4_CH1"),  # right encoder A
    ("ENC_R_B", "digital", "PB7", "TIM4_CH2"),  # right encoder B
    ("I2C1_SCL", "bus", "PB8", "I2C1_SCL"),  # sensor bus clock
    ("I2C1_SDA", "bus", "PB9", "I2C1_SDA"),  # sensor bus data
    ("LINE_L", "analog", "PA4", "ADC1_IN4"),  # left line sensor
    ("LINE_R", "analog", "PA5", "ADC1_IN5"),  # right line sensor
    ("UART2_TX", "digital", "PA2", "USART2_TX"),  # debug serial out
    ("UART2_RX", "digital", "PA3", "USART2_RX"),  # debug serial in
    ("USB_DM", "bus", "PA11", "USB_OTG_FS_DM"),  # USB data minus
    ("USB_DP", "bus", "PA12", "USB_OTG_FS_DP"),  # USB data plus
    ("SWDIO", "digital", "PA13", "SYS_JTMS-SWDIO"),  # debug data
    ("SWCLK", "digital", "PA14", "SYS_JTCK-SWCLK"),  # debug clock
]  # end pins

POWER_SIGNALS = [("VBAT", "power"), ("+3V3", "power"), ("GND", "power")]  # power nets


def load_robot_buggy(project: Project) -> None:  # fill a project with RB-1 starter data
    m = project.model  # short name
    if m.part_by_designator("U1"):  # already loaded
        return  # do not duplicate
    project.undo.begin_macro("Load Robot buggy RB-1 template")  # one undo step
    try:  # always close the macro
        if not m.brief:  # no brief yet
            m.brief = "Robot buggy RB-1: small wheeled robot car, own PCB (STM32, two motor drivers, power), two N20 gear motors with encoders, distance, line and IMU sensors, ROS 2 over micro-ROS."  # starter brief
        for designator, value, footprint in BUGGY_PARTS:  # each part
            project.cmd_add_part(Part(f"part-{designator.lower()}", designator, value, footprint))  # undoable add
        for name, kind in POWER_SIGNALS:  # power nets
            m.add_signal(Signal(f"sig-{name.lower().replace('+', 'p')}", name, kind))  # add
        for name, kind, pin, function in BUGGY_PINS:  # MCU signals
            m.add_signal(Signal(f"sig-{name.lower()}", name, kind))  # add signal
            m.assign_pin(PinAssignment(f"sig-{name.lower()}", "part-u1", pin, function))  # put it on the pin
        chassis = (0.15, 0.10, 0.04)  # chassis box in metres (placeholder size)
        m.add_robot_link(RobotLink("base_link", 0.6, box_inertia(0.6, *chassis), box=chassis))  # chassis body
        wheel_r, wheel_w, wheel_m = 0.0215, 0.012, 0.02  # 43 mm wheel (placeholder) and mass
        for side, y in (("left", 0.06), ("right", -0.06)):  # two drive wheels
            m.add_robot_link(RobotLink(f"{side}_wheel", wheel_m, cylinder_inertia(wheel_m, wheel_r, wheel_w), cylinder=(wheel_r, wheel_w)))  # wheel body
            m.add_robot_joint(RobotJoint(f"{side}_wheel_joint", "base_link", f"{side}_wheel", "continuous", (0.04, y, -0.01), (-1.5708, 0.0, 0.0), (0.0, 0.0, 1.0), effort=0.3, velocity=30.0))  # wheel axle
        caster = (0.02, 0.02, 0.02)  # caster block size
        m.add_robot_link(RobotLink("caster", 0.01, box_inertia(0.01, *caster), box=caster))  # caster body
        m.add_robot_joint(RobotJoint("caster_joint", "base_link", "caster", "fixed", (-0.06, 0.0, -0.025)))  # fixed caster
        for name, xyz in (("tof_link", (0.075, 0.0, 0.0)), ("imu_link", (0.0, 0.0, 0.02))):  # sensor frames
            m.add_robot_link(RobotLink(name, 0.001, (1e-7, 0, 0, 1e-7, 0, 1e-7), box=(0.005, 0.005, 0.002)))  # tiny body
            m.add_robot_joint(RobotJoint(f"{name}_joint", "base_link", name, "fixed", xyz))  # fixed frame
    finally:  # always
        project.undo.end_macro()  # close the undo step
