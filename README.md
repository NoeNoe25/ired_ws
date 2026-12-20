# ired_ws: autonomous mobile robot for a RefBox logistics field (ROS 2)

ROS 2 workspace for a four-wheel omnidirectional mobile robot that drives itself around a competition field, finds the "machines" on the field by their ArUco markers, and reports them to a referee box (RefBox) that scores the run.

Team project for the **Mobile Robot** course, Robotics and AI Engineering, KMITL. The course TA provided part of the base setup. Our team built most of the remaining parts.

**Team:** Hsu Myat Noe, Hein Htet Soe, Su Sandi Linn, Pann Angel, Hsu Inzaly

<p align="center">
  <img src="docs/robot_side.jpg" alt="Side view of the robot: three round decks, four omni wheels and the front webcam" height="380">
  &nbsp;
  <img src="docs/robot_top.jpg" alt="Top deck of the robot with the battery holders and power wiring" height="380">
</p>

🎥 **[Demo video](https://drive.google.com/file/d/1QKQoUe1MkaiHO6KOeq8qENqYSslqU0MM/view)**

---

## What the robot does

The RefBox runs a game in phases, and the robot has a node for each challenge:

| Challenge | What the robot does | Node |
|---|---|---|
| **Navigation** | Reads a route of zones from the RefBox and drives through every zone with Nav2, waiting in each zone until the RefBox confirms it. Skips zones the RefBox already counted, tries fallback points when a zone centre is blocked, and stops and resumes when the game is paused. | `challenge_navigation_ex` |
| **Exploration** | Drives a snake path over the field, turns 360° in 90° steps at each waypoint so the camera gets sharp frames, and holds still when it sees an unreported machine until it is confirmed. Stops when both machines are reported. | `challenge_exploration_ex` |
| **Machine reporting** | Detects ArUco markers on the machines, works out each machine's position and zone from the robot pose and the camera, and reports each machine once to the RefBox over MQTT. | `ired_aruco` package |

## System overview

```mermaid
flowchart LR
    CAM[Logitech C270 camera] --> DET[aruco_detect]
    LIDAR[RPLIDAR A1] --> NAV[Nav2 + AMCL]
    DET -- /aruco/detections --> ZONE[pose_zone]
    NAV -- /amcl_pose --> ZONE
    ZONE -- /pose_zone --> REP[aruco_report]
    DET -- /aruco/detections --> REP
    REP -- MQTT report --> RB[(RefBox)]
    RB -- game state, phase, routes --> CH[challenge nodes]
    REP -- /aruco/reported --> CH
    CH -- goals --> NAV
    NAV -- /cmd_vel --> IK[inverse_kinematics]
    IK --> MB[modbus_serial] --> MOT[wheel motors]
    MOT --> FK[forward_kinematics] --> ODOM[odom_node]
    IMU[imu_node] --> ODOM
```

## Packages

| Package | Purpose | Origin |
|---|---|---|
| `ired_aruco` | ArUco detection (`aruco_detect`), robot pose → field zone and box angle (`pose_zone`), machine reports to the RefBox over MQTT with confirmation and retry (`aruco_report`) | Our team |
| `ired_movetogoal` | Nav2 goal sending and the challenge nodes (navigation, exploration, production) | Course base, extended by our team. Exploration node and most of the navigation node written by us |
| `ired_bringup` | Motor control over Modbus serial, four-wheel omni forward / inverse kinematics (x, y and rotation), odometry, IMU, robot description launch | Course base, extended by our team |
| `ired_msgs` | Custom messages for motor data, motor speed and IMU | Course base |
| `ired_navigation` | Nav2 parameters, Cartographer SLAM config, map / navigation launch files | Course base |
| `ired_rviz` | RViz, SLAM and navigation launch files | Course base |
| `ired_refbox`, `refbox_msgs` | RefBox MQTT bridge and its message types | Course base |
| `ired_teleop` | Keyboard teleoperation | Course base |
| `rplidar_ros` | RPLIDAR driver (Slamtec, BSD licence) | Third party, with our launch and udev-rule changes |

The course base packages are maintained by T. Thepsit (iRED, RAI KMITL) and are included here so the workspace builds as a whole.

## Topics used by our nodes

| Topic | Type | Content |
|---|---|---|
| `/aruco/detections` | `std_msgs/String` (JSON) | every marker seen in a frame: id, machine, side, yaw, position relative to the camera |
| `/aruco/image_view/compressed` | `sensor_msgs/CompressedImage` | camera view with markers drawn (only encoded while something subscribes) |
| `/pose_zone` | `std_msgs/String` (JSON) | robot x, y, field zone, yaw and box angle |
| `/aruco/reported` | `std_msgs/String` (JSON) | machines already reported, read by the exploration node |
| `TEAM_<color>/report` | MQTT | machine report to the RefBox: `{"machine", "x", "y", "yaw"}` |

## Build

Requirements: Ubuntu 24.04, ROS 2 Jazzy, Nav2, Cartographer, `laser_filters`, OpenCV with the ArUco module, and `paho-mqtt`.

```bash
cd ired_ws
sudo apt install -y ros-jazzy-navigation2 ros-jazzy-nav2-bringup ros-jazzy-cartographer-ros ros-jazzy-laser-filters
rosdep install --from-paths src --ignore-src -y
pip install paho-mqtt opencv-contrib-python
colcon build --symlink-install
source install/setup.bash
```

## Run

```bash
# 1. Robot base: motors, kinematics, odometry, IMU, lidar filter, RefBox bridge
ros2 launch ired_bringup bringup.launch.py

# 2. First time only: build a map of the field with Cartographer, then save it
ros2 launch ired_navigation slam.launch.xml
ros2 launch ired_navigation savemap.launch.xml

# 3. Localisation and navigation with Nav2, plus RViz
#    (then set the start pose with "2D Pose Estimate" in RViz)
ros2 launch ired_navigation navigation.launch.xml
ros2 launch ired_rviz navigation.launch.py

# 4. Marker detection and RefBox reporting (dry_run:=true prints reports without sending)
ros2 launch ired_aruco aruco.launch.py team:=CYAN

# 5. The challenge for the current phase
ros2 run ired_movetogoal challenge_exploration_ex
ros2 run ired_movetogoal challenge_navigation_ex --ros-args -p zone_offset:=0.15
```

The saved map is not included in this repository, so step 2 is needed on a new field.

The default RefBox broker and robot IP in `aruco.launch.py` are for the course lab network. Change `broker:=` and `robot_ip:=` for another setup.

Camera calibration files are in `.ros/camera_info/`. `aruco_detect` reads `~/.ros/camera_info/default_cam.yaml` by default (parameter `calib`).

## Hardware

- Four-wheel omnidirectional base: omni wheels mounted at 45°, 135°, 225° and 315°, so the robot can move sideways and rotate while driving (holonomic). Wheel motors controlled over Modbus serial, plus an IMU
- RPLIDAR A1 2D lidar
- Logitech C270 HD webcam
