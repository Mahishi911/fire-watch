#!/usr/bin/env python3
"""
Multi-Camera + Stock Video Fire Detection System
- CCTV (RTSP via OpenCV, 5s sampling)
- iPhone/iPad (RTMP via FFmpeg, 5s sampling)
- Stock videos (processed fully each cycle, 5s sampling)
- Round-robin cycle: each camera/video runs for 30s max (or 10s timeout if no frames)
- Stock videos always run to completion
"""

import cv2
import subprocess
import numpy as np
import time
import os
import requests
import json
import socket
from datetime import datetime

# ════════════════════════════════════════════════
# CONFIGURATION
# ════════════════════════════════════════════════
def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        return "127.0.0.1"

LOCAL_IP = get_local_ip()

RTMP_PORT  = 1936
APP_NAME   = "live"
HLS_PORT   = 8081

PER_CAMERA      = 30   # max slot time when frames are received
SAMPLE_INTERVAL = 5    # check fire every 5s
CONNECT_TIMEOUT = 10   # bail out if no frames within 10s

CAMERAS = {
    "cctv_1": f"rtsp://admin:CCTVCheck@123@192.168.1.201:554/h264Preview_01_main",
    "iphone": f"rtmp://127.0.0.1:{RTMP_PORT}/{APP_NAME}/iphone",
    "ipad":   f"rtmp://127.0.0.1:{RTMP_PORT}/{APP_NAME}/ipad",
    "stock_1": "fire_sample1.mp4",
    "stock_2": "fire_sample2.mp4",
}

API_ENDPOINT = "https://2cwzmjzkx4.execute-api.us-east-1.amazonaws.com/default/fire-frame-receiver"
FRAME_DIR    = "frames"
os.makedirs(FRAME_DIR, exist_ok=True)

# ════════════════════════════════════════════════
# RTMP SERVER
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
                path = os.path.join(FRAME_DIR, f"{camera_id}_{int(time.time())}.jpg")
                cv2.imwrite(path, frame)
                print(f"🚨🔥 FIRE DETECTED on {camera_id}! Saved {path}")
                return True
            else:
                print(f"[{datetime.now().strftime('%H:%M:%S')}] ✅ No fire on {camera_id}")
        else:
            print(f"⚠️ API error {res.status_code} for {camera_id}")
    except Exception as e:
        print(f"❌ Fire detection error for {camera_id}: {e}")
    return False

# ════════════════════════════════════════════════
# FRAME HANDLERS
# ════════════════════════════════════════════════
def handle_cctv(camera_id, url, duration):
    print(f"🎥 CCTV handler started for {camera_id}")
    cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    if not cap.isOpened():
        print(f"❌ Could not open CCTV {camera_id}, skipping...")
        return

    start_time = time.time()
    last_check = 0
    got_first_frame = False
    frame_received_time = None

    while True:
        current_time = time.time()
        
        # Check if we should timeout (no frames received within CONNECT_TIMEOUT)
        if not got_first_frame and (current_time - start_time) >= CONNECT_TIMEOUT:
            print(f"⏰ CCTV {camera_id} timeout after {CONNECT_TIMEOUT}s - no frames received, skipping...")
            break
        
        # Check if we should end slot (30s since first frame received)
        if got_first_frame and frame_received_time and (current_time - frame_received_time) >= duration:
            print(f"⏰ CCTV {camera_id} completed {duration}s slot")
            break
        
        ret, frame = cap.read()
        if ret and frame is not None:
            if not got_first_frame:
                got_first_frame = True
                frame_received_time = current_time
                print(f"✅ CCTV {camera_id} first frame received, running for {duration}s...")
            
            if current_time - last_check >= SAMPLE_INTERVAL:
                detect_fire(camera_id, frame)
                last_check = current_time
        
        time.sleep(0.2)

    cap.release()
    print(f"✅ Finished CCTV slot for {camera_id}")

def handle_rtmp(camera_id, url, duration):
    print(f"📱 RTMP handler started for {camera_id}")
    cmd = [
        "ffmpeg", "-i", url,
        "-f", "rawvideo", "-pix_fmt", "bgr24",
        "-vf", "scale=640:360", "-"
    ]
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, bufsize=10**8)

    start_time = time.time()
    last_check = 0
    got_first_frame = False
    frame_received_time = None
    consecutive_no_frames = 0
    last_frame_time = start_time

    while True:
        current_time = time.time()
        
        # Check if we should timeout (no frames received within CONNECT_TIMEOUT)
        if not got_first_frame and (current_time - start_time) >= CONNECT_TIMEOUT:
            print(f"⏰ RTMP {camera_id} timeout after {CONNECT_TIMEOUT}s - no frames received, skipping...")
            process.kill()
            return
        
        # Check if we should end slot (30s since first frame received)
        if got_first_frame and frame_received_time and (current_time - frame_received_time) >= duration:
            print(f"⏰ RTMP {camera_id} completed {duration}s slot")
            break
        
        # Check for consecutive frame failures (every 5 seconds)
        if got_first_frame and (current_time - last_frame_time) >= SAMPLE_INTERVAL:
            consecutive_no_frames += 1
            print(f"⚠️ RTMP {camera_id} no frames for {consecutive_no_frames * SAMPLE_INTERVAL}s")
            if consecutive_no_frames >= 2:  # 2 consecutive 5s periods = 10s no frames
                print(f"⏰ RTMP {camera_id} - 2 consecutive frame failures, skipping...")
                process.kill()
                return
            last_frame_time = current_time
        
        try:
            # Set a timeout for reading frames
            process.stdout.settimeout(1.0) if hasattr(process.stdout, 'settimeout') else None
            raw = process.stdout.read(640*360*3)
        except:
            raw = None
        
        if not raw or len(raw) != 640*360*3:
            time.sleep(0.1)  # Brief pause before retry
            continue
        
        # Got a valid frame
        consecutive_no_frames = 0  # Reset failure counter
        last_frame_time = current_time
        
        if not got_first_frame:
            got_first_frame = True
            frame_received_time = current_time
            print(f"✅ RTMP {camera_id} first frame received, running for {duration}s...")
        
        frame = np.frombuffer(raw, np.uint8).reshape((360, 640, 3))
        if current_time - last_check >= SAMPLE_INTERVAL:
            detect_fire(camera_id, frame)
            last_check = current_time

    process.kill()
    print(f"✅ Finished RTMP slot for {camera_id}")

def handle_video(camera_id, path):
    print(f"🎞️ Processing stock video {camera_id} (full video, 5s sampling)")
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        print(f"❌ Could not open stock video {path}")
        return
    
    last_check = 0
    frame_count = 0
    fire_detected_count = 0
    
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        
        frame_count += 1
        current_time = time.time()
        
        if current_time - last_check >= SAMPLE_INTERVAL:
            if detect_fire(camera_id, frame):
                fire_detected_count += 1
            last_check = current_time
    
    cap.release()
    
    # Report summary for stock video
    if fire_detected_count > 0:
        print(f"🔥 Stock video {camera_id} completed: FIRE DETECTED in {fire_detected_count} samples out of {frame_count} total frames")
    else:
        print(f"✅ Stock video {camera_id} completed: NO FIRE DETECTED in {frame_count} frames")
    
    print(f"✅ Finished processing complete stock video {camera_id}")

# ════════════════════════════════════════════════
# CYCLER
# ════════════════════════════════════════════════
def cycle_all():
    cycle_count = 0
    while True:
        cycle_count += 1
        print(f"\n{'='*60}")
        print(f"🔄 Starting cycle #{cycle_count} at {datetime.now().strftime('%H:%M:%S')}")
        print(f"{'='*60}")
        
        for cam_id, url in CAMERAS.items():
            print(f"\n🔄 Switching to {cam_id} at {datetime.now().strftime('%H:%M:%S')}")
            
            if cam_id.startswith("cctv"):
                handle_cctv(cam_id, url, PER_CAMERA)
            elif cam_id in ["iphone", "ipad"]:
                handle_rtmp(cam_id, url, PER_CAMERA)
            elif cam_id.startswith("stock"):
                handle_video(cam_id, url)
            
            # Small pause between devices
            time.sleep(1)

# ════════════════════════════════════════════════
# MAIN
# ════════════════════════════════════════════════
def main():
    print("🤖 Multi-Camera + Stock Video Fire Detection System")
    print("=" * 60)
    print(f"⚙️ Configuration:")
    print(f"   - Camera/RTMP slot duration: {PER_CAMERA}s (after first frame)")
    print(f"   - Connection timeout: {CONNECT_TIMEOUT}s (if no frames)")
    print(f"   - Fire detection sampling: every {SAMPLE_INTERVAL}s")
    print(f"   - Stock videos: always run to completion")
    print("=" * 60)
    
    start_rtmp_server()
    cycle_all()

if __name__ == "__main__":
    main()