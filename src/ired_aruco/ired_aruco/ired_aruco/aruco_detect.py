#!/usr/bin/env python3
"""Lightweight ArUco detector node (no MQTT, no RefBox, no pose maths).

Publishes only:
  /aruco/image_view/compressed  sensor_msgs/CompressedImage  camera view with markers drawn
                                (only encoded while something subscribes)
  /aruco/detections             std_msgs/String, every frame with markers:
                                {"markers": [{"id": 101, "machine": "CS1", "side": "output",
                                              "marker_yaw": -12.3, "x": -0.05, "z": 0.62}]}
                                marker_yaw: + / - degrees, 0 = facing the camera straight on
                                x: metres right of the camera, z: metres in front of the camera

Logs the markers it sees once every 3 seconds.

Run:   ros2 run ired_aruco aruco_detect --ros-args -p size:=0.07
"""
import glob
import json
import os
import time

import cv2
import numpy as np
import yaml

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String

# Marker ID -> (machine, side), from the challenge rules
MACHINES = {
    102: ('CS1', 'input'),
    101: ('CS1', 'output'),
    122: ('BS', 'input'),
    121: ('BS', 'output'),
}
LOG_PERIOD = 3.0   # seconds between log lines


class ArucoNode(Node):
    def __init__(self):
        super().__init__('aruco_detect')
        P = self.declare_parameter
        self.size = float(P('size', 0.07).value)
        calib = P('calib', os.path.expanduser('~/.ros/camera_info/default_cam.yaml')).value
        device = P('device', '').value
        self.fps = float(P('fps', 10.0).value)
        cv2.setNumThreads(int(P('threads', 1).value))

        with open(calib) as f:
            cal = yaml.safe_load(f)
        self.K = np.array(cal['camera_matrix']['data'], dtype=np.float64).reshape(3, 3)
        self.D = np.array(cal['distortion_coefficients']['data'], dtype=np.float64)

        # ArUco detector: works with both old (<4.7) and new OpenCV APIs
        aruco = cv2.aruco
        dictionary = aruco.getPredefinedDictionary(aruco.DICT_ARUCO_ORIGINAL)
        params = aruco.DetectorParameters() if hasattr(aruco, 'ArucoDetector') \
            else aruco.DetectorParameters_create()
        params.cornerRefinementMethod = aruco.CORNER_REFINE_SUBPIX
        if hasattr(aruco, 'ArucoDetector'):
            det = aruco.ArucoDetector(dictionary, params)
            self.find_markers = det.detectMarkers
        else:
            self.find_markers = lambda g: aruco.detectMarkers(g, dictionary, parameters=params)
        s = self.size / 2
        # marker corners in marker frame, same order as detectMarkers (TL, TR, BR, BL)
        self.obj = np.array([[-s, s, 0], [s, s, 0], [s, -s, 0], [-s, -s, 0]], dtype=np.float64)

        # ---- publishers ----
        self.cimg_pub = self.create_publisher(CompressedImage, '/aruco/image_view/compressed', 1)
        self.det_pub = self.create_publisher(String, '/aruco/detections', 10)
        self.last_log = 0.0

        # ---- camera ----
        if not device:
            cams = sorted(glob.glob('/dev/v4l/by-id/*-video-index0'))
            if not cams:
                raise SystemExit('no USB webcam found (check lsusb / cable)')
            device = os.path.realpath(cams[0])
        self.get_logger().info(f'Using camera {device}, marker size {self.size} m, {self.fps:g} fps')
        self.cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
        if not self.cap.isOpened():
            raise SystemExit(f'cannot open {device} (in use? check: sudo fuser -v {device})')
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, cal['image_width'])    # keep calibration resolution
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cal['image_height'])
        self.cap.set(cv2.CAP_PROP_FPS, self.fps)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.create_timer(1.0 / self.fps, self.tick)

    def detect(self, frame, draw):
        """Returns a list of {id, machine, side, marker_yaw, x, z}. Draws on frame only if draw=True."""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        corners, ids, _ = self.find_markers(gray)
        if ids is None:
            return []
        if draw:
            cv2.aruco.drawDetectedMarkers(frame, corners, ids)
        found = []
        for c, mid in zip(corners, ids.ravel()):
            mid = int(mid)
            machine, side = MACHINES.get(mid, ('?', 'unknown'))
            okp, rvec, tvec = cv2.solvePnP(self.obj, c.reshape(4, 2), self.K, self.D,
                                           flags=cv2.SOLVEPNP_IPPE_SQUARE)
            if not okp:
                continue
            R, _ = cv2.Rodrigues(rvec)
            yaw = float(np.degrees(np.arctan2(R[0, 2], -R[2, 2])))
            x, _, z = tvec.ravel()
            found.append({'id': mid, 'machine': machine, 'side': side,
                          'marker_yaw': round(yaw, 1),
                          'x': round(float(x), 3), 'z': round(float(z), 3)})
            if draw:
                cv2.drawFrameAxes(frame, self.K, self.D, rvec, tvec, self.size * 0.5)
                pt = c.reshape(4, 2)[0].astype(int)
                cv2.putText(frame, f'{mid} {machine} {yaw:+.0f}deg',
                            (pt[0], max(pt[1] - 10, 20)), cv2.FONT_HERSHEY_SIMPLEX,
                            0.6, (0, 255, 0), 2)
        return found

    def tick(self):
        ok, frame = self.cap.read()
        if not ok:
            return
        want_jpg = self.cimg_pub.get_subscription_count() > 0
        found = self.detect(frame, draw=want_jpg)

        if found:
            self.det_pub.publish(String(data=json.dumps({'markers': found})))

        now = time.time()
        if now - self.last_log >= LOG_PERIOD:
            if found:
                self.get_logger().info(' | '.join(
                    f"{f['id']} {f['machine']} yaw={f['marker_yaw']:+.1f} "
                    f"x={f['x']:+.2f} z={f['z']:.2f}m" for f in found))
            else:
                self.get_logger().info('no markers')
            self.last_log = now

        if want_jpg:
            cimg = CompressedImage()
            cimg.header.stamp = self.get_clock().now().to_msg()
            cimg.header.frame_id = 'camera'
            cimg.format = 'jpeg'
            cimg.data = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 60])[1].tobytes()
            self.cimg_pub.publish(cimg)

    def close(self):
        self.cap.release()


def main(args=None):
    rclpy.init(args=args)
    node = ArucoNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.close()
    node.destroy_node()
    if rclpy.ok():
        rclpy.shutdown()


if __name__ == '__main__':
    main()