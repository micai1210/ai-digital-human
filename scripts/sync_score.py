#!/usr/bin/env python3
"""同步度评测：在一段未参与训练的视频上，用人脸解析逐帧量出口腔面积，
计算它与声音能量的相关系数。用于自动对比不同 UNet 检查点，不必每次请人看片。

用法：
    python scripts/sync_score.py --video assets/offline_out/xianhu_v1_audio_0.mp4
    python scripts/sync_score.py --video out.mp4 --audio cloned.wav --json

口径：
    - 口腔面积 = BiSeNet 人脸解析中标签 11（口腔/嘴内部）的像素数，
      标签 12/13 是上/下唇，单独记为 lip_area 供参考；
    - 声音能量 = 每帧对应时间窗内 16k 单声道 wav 的 RMS；
    - 同步度 = 面积序列与能量序列的 Pearson 相关系数；
    - 额外给出 voiced_r（只统计有声帧，避免静音段把相关性抬上去）、
      best_lag（在 ±10 帧内做互相关，音画错位时应接近 0）。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
import soundfile as sf
import torch
from PIL import Image
from torchvision.transforms import Compose, Normalize, ToTensor

ROOT = Path(__file__).resolve().parents[1]
MUSE_DIR = Path(os.getenv('MUSE_DIR', ROOT / 'MuseTalk'))
WEIGHTS_DIR = Path(os.getenv('FACE_PARSING_DIR', MUSE_DIR / 'models' / 'face-parse-bisent'))


def load_parser(device: str):
    sys.path.insert(0, str(MUSE_DIR))
    from musetalk.utils.face_parsing.model import BiSeNet

    net = BiSeNet(str(WEIGHTS_DIR / 'resnet18-5c106cde.pth'))
    net.load_state_dict(torch.load(str(WEIGHTS_DIR / '79999_iter.pth'),
                                   map_location='cpu', weights_only=False))
    net.to(device).eval()
    return net


def extract_audio(video: Path, wav: Path):
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(video),
                    '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', str(wav)],
                   check=True)


def face_box(first_bgr: np.ndarray):
    """人脸解析要吃人脸裁块（与 genavatar.py 的 get_crop_box(expand) 一致），
    整帧缩到 512 时脸太小会一个嘴部标签都出不来。人物基本静止，用首帧定一次框。"""
    import face_recognition
    small = cv2.resize(first_bgr, (0, 0), fx=0.5, fy=0.5)
    locs = face_recognition.face_locations(cv2.cvtColor(small, cv2.COLOR_BGR2RGB),
                                          model='hog')
    if not locs:
        return None
    top, right, bottom, left = [v * 2 for v in locs[0]]
    w, h = right - left, bottom - top
    cx, cy = (left + right) // 2, (top + bottom) // 2
    side = int(max(w, h) * 1.8)
    H, W = first_bgr.shape[:2]
    return (max(0, cx - side // 2), max(0, cy - side // 2),
            min(W, cx + side // 2), min(H, cy + side // 2))


def mouth_areas(video: Path, net, device: str, fps_limit: int = 0):
    preprocess = Compose([ToTensor(), Normalize((0.485, 0.456, 0.406),
                                                (0.229, 0.224, 0.225))])
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    box, areas, lips, frames = None, [], [], 0
    with torch.no_grad():
        while True:
            ok, bgr = cap.read()
            if not ok:
                break
            if box is None:
                box = face_box(bgr)
            crop = bgr[box[1]:box[3], box[0]:box[2]] if box else bgr
            img = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)).resize((512, 512),
                                                                                Image.BILINEAR)
            x = preprocess(img).unsqueeze(0).to(device)
            parsing = net(x)[0][0].argmax(0).cpu().numpy()
            areas.append(int((parsing == 11).sum()))
            lips.append(int(np.isin(parsing, [12, 13]).sum()))
            frames += 1
            if fps_limit and frames >= fps_limit:
                break
    cap.release()
    return np.asarray(areas, dtype=float), np.asarray(lips, dtype=float), fps


def frame_energy(wav: Path, n_frames: int, fps: float):
    audio, sr = sf.read(str(wav), dtype='float32')
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    step = sr / fps
    out = np.zeros(n_frames, dtype=float)
    for i in range(n_frames):
        a, b = int(i * step), max(int((i + 1) * step), int(i * step) + 1)
        seg = audio[a:min(b, len(audio))]
        if len(seg):
            out[i] = np.sqrt(np.mean(seg ** 2))
    return out


def pearson(a: np.ndarray, b: np.ndarray) -> float:
    if len(a) < 3 or np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def lag_scan(a: np.ndarray, b: np.ndarray, max_lag: int = 10):
    # 按 |r| 取最优：相关为负也可能是真错位（音画反相），不能只看正相关
    best = (0.0, 0)
    for lag in range(-max_lag, max_lag + 1):
        if lag < 0:
            x, y = a[-lag:], b[:len(b) + lag]
        elif lag > 0:
            x, y = a[:len(a) - lag], b[lag:]
        else:
            x, y = a, b
        r = pearson(x, y)
        if abs(r) > abs(best[0]):
            best = (r, lag)
    return best


def score(video: Path, audio: Path | None, device: str, max_frames: int = 0) -> dict:
    net = load_parser(device)
    areas, lips, fps = mouth_areas(video, net, device, max_frames)
    tmp = None
    if audio is None:
        tmp = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
        tmp.close()
        audio = Path(tmp.name)
        extract_audio(video, audio)
    energy = frame_energy(audio, len(areas), fps)
    if tmp is not None:
        os.unlink(tmp.name)
    n = min(len(areas), len(energy))
    areas, lips, energy = areas[:n], lips[:n], energy[:n]
    voiced = energy > np.percentile(energy, 40)
    r_lag, lag = lag_scan(areas, energy)
    return {
        'video': str(video),
        'frames': int(n), 'fps': float(fps),
        'sync_score': round(pearson(areas, energy), 4),
        'voiced_sync_score': round(pearson(areas[voiced], energy[voiced]), 4) if voiced.sum() > 3 else 0.0,
        'lip_energy_corr': round(pearson(lips, energy), 4),
        'best_lag_frames': lag, 'best_lag_corr': round(r_lag, 4),
        'mean_mouth_area_px': round(float(areas.mean()), 1),
        'mouth_area_std_px': round(float(areas.std()), 1),
    }


def main():
    ap = argparse.ArgumentParser(description='口型-声音同步度自动评测')
    ap.add_argument('--video', required=True, type=Path)
    ap.add_argument('--audio', type=Path, help='不传则从视频中抽取音轨')
    ap.add_argument('--device', default='cuda' if torch.cuda.is_available() else 'cpu')
    ap.add_argument('--max-frames', type=int, default=0)
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()
    result = score(args.video, args.audio, args.device, args.max_frames)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print('同步度:', result['sync_score'], '| 有声帧:', result['voiced_sync_score'],
              '| 最佳错位(帧):', result['best_lag_frames'],
              '| 帧数:', result['frames'], '@', round(result['fps'], 1), 'fps')
        print('口腔面积均值/标准差(px):', result['mean_mouth_area_px'], '/', result['mouth_area_std_px'])


if __name__ == '__main__':
    main()
