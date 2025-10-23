#!/usr/bin/env python3
"""
RTSP → Amazon IVS streamer + AI Fire Detection
- Pushes CCTV feed directly to Amazon IVS (video-only, no audio)
- Periodically sends frames to AI endpoint for fire detection
"""

import cv2
import threading
import time
import signal
import sys
import requests
import json
import subprocess
from datetime import datetime

# ════════════════════════════════════════════════
# CONFIGURATION
# ════════════════════════════════════════════════

# Camera
CAMERA_IP   = "192.168.1.201"
USERNAME    = "admin"
PASSWORD    = "CCTVCheck@123"
CAMERA_ID   = "rtsp_camera_1"

RTSP_URL = f"rtsp://{USERNAME}:{PASSWORD}@{CAMERA_IP}:554/h264Preview_01_main"

# Amazon IVS
IVS_RTMP_URL   = "rtmps://6bfff16de201.global-contribute.live-video.net:443/app/"
IVS_STREAM_KEY = "sk_us-east-1_SlAsmXIuNtAc_lO6rUHLhxGUyewDKmojFNDroYGsQ92"
IVS_PLAYBACK   = "https://6bfff16de201.us-east-1.playback.live-video.net/api/video/v1/us-east-1.185329004895.channel.gaE8x14Q37MG.m3u8"

# AI Fire Detection API
API_ENDPOINT        = "https://2cwzmjzkx4.execute-api.us-east-1.amazonaws.com/default/fire-frame-receiver"
FIRE_CHECK_INTERVAL = 5   # seconds between AI checks

# ════════════════════════════════════════════════
# FIRE DETECTION WORKER
# ════════════════════════════════════════════════
def fire_detection_worker(rtsp_url):
    cap = cv2.VideoCapture(rtsp_url)
    if not cap.isOpened():
        print("❌ Could not open RTSP stream for fire detection")
        return

    print(f"🔥 Fire detection worker started (every {FIRE_CHECK_INTERVAL}s)")
    while True:
        ret, frame = cap.read()
        if not ret:
            print("⚠️ Failed to grab frame from RTSP")
            time.sleep(2)
            continue

        try:
            # Encode frame as JPEG
            ret, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if not ret:
                continue

            # Send to AI API
            res = requests.post(
                API_ENDPOINT,
                data=buffer.tobytes(),
                headers={"Content-Type": "image/jpeg", "camera-id": CAMERA_ID},
                timeout=10
            )

            if res.status_code == 200:
                try:
                    data = json.loads(res.text)
                    if data.get("fire_detected", False):
                        print(f"🚨 FIRE DETECTED! ({datetime.now().strftime('%H:%M:%S')})")
                    else:
                        print(f"[{datetime.now().strftime('%H:%M:%S')}] No fire")
                except json.JSONDecodeError:
                    print(f"⚠️ AI response not JSON: {res.text}")
            else:
                print(f"⚠️ AI API error {res.status_code}: {res.text}")

        except Exception as e:
            print(f"❌ Fire detection error: {e}")

        time.sleep(FIRE_CHECK_INTERVAL)

# ════════════════════════════════════════════════
# AMAZON IVS STREAMER
# ════════════════════════════════════════════════
def start_ivs_stream(rtsp_url):
    """Stream RTSP → IVS (video only, no audio)"""
    full_rtmp_url = IVS_RTMP_URL + IVS_STREAM_KEY
    cmd = [
        "ffmpeg",
        "-rtsp_transport", "tcp",
        "-i", rtsp_url,
        "-an",                # 🚫 no audio
        "-c:v", "copy",       # copy H.264 directly
        "-f", "flv",
        full_rtmp_url
    ]
    print("🚀 Starting stream to Amazon IVS...")
    print(f"   RTMP URL: {full_rtmp_url}")
    print(f"🌍 Playback: {IVS_PLAYBACK}")
    return subprocess.Popen(cmd)

# ════════════════════════════════════════════════
# MAIN
# ════════════════════════════════════════════════
def main():
    print("🤖 RTSP → IVS + AI Fire Detection")
    print("=" * 60)
    print(f"📡 Camera: {RTSP_URL}")
    print(f"🌍 IVS Playback: {IVS_PLAYBACK}")
    print(f"🤖 AI Endpoint: {API_ENDPOINT}")
    print("=" * 60)

    # Start fire detection worker
    threading.Thread(target=fire_detection_worker, args=(RTSP_URL,), daemon=True).start()

    # Start IVS streaming
    ffmpeg_proc = start_ivs_stream(RTSP_URL)

    # Keep alive until Ctrl+C
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n🛑 Stopping...")
        ffmpeg_proc.terminate()
        sys.exit(0)

# ════════════════════════════════════════════════
if __name__ == "__main__":
    main()
