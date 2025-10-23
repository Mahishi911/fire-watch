#!/usr/bin/env python3
"""
iPhone RTMP Stream Reader (5-second sampling)
- Starts local RTMP server in Docker
- Accepts iPhone Larix push (rtmp://<host>:1936/live/iphone)
- Reads frames continuously using FFmpeg pipe (avoids OpenCV freeze on RTMP)
- Saves a frame every 5 seconds for testing/AI detection
"""

import os
import time
import subprocess
import cv2
import numpy as np

# Config
RTMP_PORT  = 1936       # avoid conflict with other services
APP_NAME   = "live"
STREAM_KEY = "iphone"
HLS_PORT   = 8081
FRAME_PATH = "iphone_frame.jpg"
FRAME_INTERVAL = 5      # seconds between saved frames

# Start RTMP server
def start_rtmp():
    print("📡 Starting RTMP server (Docker)...")
    subprocess.run(["docker", "rm", "-f", "rtmp-iphone"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([
        "docker", "run", "-d", "--name", "rtmp-iphone",
        "-p", f"{RTMP_PORT}:1935",
        "-p", f"{HLS_PORT}:80",
        "tiangolo/nginx-rtmp"
    ], check=True)
    print(f"✅ RTMP server ready at rtmp://<your-ip>:{RTMP_PORT}/{APP_NAME}/{STREAM_KEY}")

# Read frames with ffmpeg pipe (sample every 5s)
def read_stream():
    url = f"rtmp://127.0.0.1:{RTMP_PORT}/{APP_NAME}/{STREAM_KEY}"
    print(f"🎥 Connecting to {url} with FFmpeg...")

    cmd = [
        "ffmpeg",
        "-i", url,
        "-f", "rawvideo",
        "-pix_fmt", "bgr24",
        "-vf", "scale=640:360",  # resize for stability
        "-"
    ]

    last_saved = 0

    while True:
        try:
            process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=10**8)
            while True:
                raw_frame = process.stdout.read(640*360*3)
                if not raw_frame:
                    print("⚠️ No frame data, restarting ffmpeg in 2s...")
                    process.kill()
                    time.sleep(2)
                    break

                frame = np.frombuffer(raw_frame, np.uint8).reshape((360, 640, 3))

                # Save only every FRAME_INTERVAL seconds
                now = time.time()
                if now - last_saved >= FRAME_INTERVAL:
                    cv2.imwrite(FRAME_PATH, frame)
                    print(f"📸 Saved frame to {FRAME_PATH}")
                    last_saved = now

        except Exception as e:
            print(f"⚠️ Stream error: {e}, retrying in 3s...")
            time.sleep(3)

if __name__ == "__main__":
    start_rtmp()
    read_stream()
