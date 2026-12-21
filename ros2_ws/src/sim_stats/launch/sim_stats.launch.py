"""Simulation and camera rates, published for the page.                        (SIM-55)

    ros2 launch sim_stats sim_stats.launch.py

Runs on the SIMULATOR side, where the camera topics are. It counts the compressed topics --
the same payloads web_video_server already takes -- so it is one more local subscriber rather
than a new stream crossing to the ground station.
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description() -> LaunchDescription:
    args = [
        DeclareLaunchArgument("chase_cap_hz", default_value="30.0",
                              description="What chase_camera's chase_fps is set to, so a rate "
                                          "that looks low can be told from one that IS low."),
        DeclareLaunchArgument("depth_cap_hz", default_value="30.0"),
        DeclareLaunchArgument("use_sim_time", default_value="false",
                              description="MUST stay false: rates are measured against WALL "
                                          "time. Measuring against the simulator's own clock "
                                          "would report 10 Hz for a sim running at half speed."),
    ]
    return LaunchDescription(args + [
        Node(package="sim_stats", executable="sim_stats", name="sim_stats", output="screen",
             parameters=[{
                 "chase_cap_hz": ParameterValue(LaunchConfiguration("chase_cap_hz"), value_type=float),
                 "depth_cap_hz": ParameterValue(LaunchConfiguration("depth_cap_hz"), value_type=float),
                 "use_sim_time": ParameterValue(LaunchConfiguration("use_sim_time"), value_type=bool),
             }]),
    ])
