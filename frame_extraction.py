#!/usr/bin/env python3
"""
Multi-Camera Fire Detection System (Cycled)
- Cycles through CCTV, iPhone, iPad (every 30s total, ~10s per device)
- Extracts frames only during its turn in the cycle
- Calls AI Fire Detection API
- Saves only frames where fire is detected
- Suppresses repeated "No frame available" logs
"""

import cv2
import time
import requests
import json
import os
import subprocess
import numpy as np
import socket
from datetime import datetime

# ════════════════════════════════════════════════
# CONFIGURATION
# ════════════════════════════════════════════════
def get_local_ip():
    try:
        import socket as s
        sock = s.socket(s.AF_INET, s.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except:
        return "127.0.0.1"

LOCAL_IP = get_local_ip()

RTMP_PORT  = 1936
APP_NAME   = "live"
HLS_PORT   = 8081
FRAME_DIR  = "frames"
os.makedirs(FRAME_DIR, exist_ok=True)

CAMERAS = {
    "cctv_1": f"rtsp://admin:CCTVCheck@123@192.168.1.201:554/h264Preview_01_main",
    "iphone": f"rtmp://127.0.0.1:{RTMP_PORT}/{APP_NAME}/iphone",
    "ipad":   f"rtmp://127.0.0.1:{RTMP_PORT}/{APP_NAME}/ipad",
}

API_ENDPOINT = "https://2cwzmjzkx4.execute-api.us-east-1.amazonaws.com/default/fire-frame-receiver"

CYCLE_TIME = 30     # total cycle = 30s
PER_CAMERA = 10     # ~10s per camera slot
NOFRAME_LIMIT = 2   # suppress "no frame" log after 2 misses

# ════════════════════════════════════════════════
# RTMP SERVER START
# ════════════════════════════════════════════════
def start_rtmp_server():
    print("📡 Starting RTMP server (Docker)...")
    subprocess.run(["docker", "rm", "-f", "rtmp-server"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([
        "docker", "run", "-d", "--name", "rtmp-server",
        "-p", f"{RTMP_PORT}:1935",
        "-p", f"{HLS_PORT}:80",
        "tiangolo/nginx-rtmp"
    ], check=True)
    print(f"✅ RTMP server ready at rtmp://{LOCAL_IP}:{RTMP_PORT}/{APP_NAME}/<stream-key>")

# ════════════════════════════════════════════════
# FRAME CAPTURE HELPERS
# ════════════════════════════════════════════════
def grab_frame_cctv(url):
    cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    if not cap.isOpened():
        return None
    ret, frame = cap.read()
    cap.release()
    return frame if ret and frame is not None else None

def grab_frame_rtmp(url):
    cmd = [
        "ffmpeg", "-i", url,
        "-f", "rawvideo", "-pix_fmt", "bgr24",
        "-vframes", "1",  # grab a single frame
        "-"
    ]
    try:
        raw_frame = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=8)
        if len(raw_frame) == 0:
            return None
        frame = np.frombuffer(raw_frame, np.uint8).reshape((-1, 3))
        side = int(np.sqrt(len(frame)))
        frame = frame.reshape((side, side, 3))  # try square reshape fallback
        return frame
    except Exception:
        return None

# ════════════════════════════════════════════════
# FIRE DETECTION
# ════════════════════════════════════════════════
def detect_fire(camera_id, frame):
    try:
        ret, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ret:
            return False

        res = requests.post(
            API_ENDPOINT,
            data=buffer.tobytes(),
            headers={"Content-Type": "image/jpeg", "camera-id": camera_id},
            timeout=10
        )

        if res.status_code == 200:
            data = json.loads(res.text)
            if data.get("fire_detected", False):
                print(f"🚨🔥 FIRE DETECTED on {camera_id}! ({datetime.now().strftime('%H:%M:%S')})")
                frame_path = os.path.join(FRAME_DIR, f"{camera_id}_{datetime.now().strftime('%H%M%S')}.jpg")
                cv2.imwrite(frame_path, frame)
                return True
            else:
                print(f"[{datetime.now().strftime('%H:%M:%S')}] ✅ No fire on {camera_id}")
        else:
            print(f"⚠️ API error {res.status_code} for {camera_id}")
    except Exception as e:
        print(f"❌ Fire detection error on {camera_id}: {e}")
    return False

# ════════════════════════════════════════════════
# CYCLIC LOOP
# ════════════════════════════════════════════════
def cycle_loop():
    no_frame_counts = {cam: 0 for cam in CAMERAS}

    while True:
        for cam_id, url in CAMERAS.items():
            print(f"\n▶️ Processing {cam_id.upper()} for {PER_CAMERA}s...")

            start_time = time.time()
            while time.time() - start_time < PER_CAMERA:
                # capture
                frame = None
                if cam_id.startswith("cctv"):
                    frame = grab_frame_cctv(url)
                else:
                    frame = grab_frame_rtmp(url)

                if frame is None:
                    no_frame_counts[cam_id] += 1
                    if no_frame_counts[cam_id] <= NOFRAME_LIMIT:
                        print(f"⚠️ No frame available from {cam_id}")
                    time.sleep(2)
                    continue

                # reset no-frame counter when good frame arrives
                no_frame_counts[cam_id] = 0

                # detect fire
                detect_fire(cam_id, frame)

                # wait a bit before next attempt
                time.sleep(5)

        print("\n🔄 Cycle complete, restarting...\n")

# ════════════════════════════════════════════════
# MAIN
# ════════════════════════════════════════════════
def main():
    print("🤖 Multi-Camera Fire Detection (Cyclic Mode)")
    print("=" * 60)
    start_rtmp_server()
    cycle_loop()

if __name__ == "__main__":
    main()