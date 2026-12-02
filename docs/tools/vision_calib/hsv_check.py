#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
==============================================================================
hsv_check.py  -  블록 색 범위(HSV) 재기, 확인, 새 범위 제안
==============================================================================
셀 조명에서 찍은 블록 윗면의 HSV 분포를 색마다 뽑아 vision.yaml의 색 범위를 맞춘다(D13 6.3).
- grab:   D435 컬러 영상을 보며 Space로 사진을 저장한다(ROS 2 필요).
- mark:   사진 위에 블록 윗면과 배경을 마우스로 네모 쳐서 색 이름을 붙인다.
- report: 색마다 분포를 뽑고, 지금 범위로 맞게 판정되는지 보고, 새 범위를 제안한다.

[연결]
  읽음: kitting_bringup/config/vision.yaml의 colors, block.color_min_share (없으면 D08 시작값)
  씀:   사진 폴더의 labels.json, hsv_report.txt, hsv_suggest.yaml, preview/ (선택)
  판정 규칙은 D08 4.1과 같다: 윗면 영역을 가장자리에서 3픽셀 안으로 줄이고,
  가장 많은 색이 60% 이상이면 그 색, 아니면 모름("").

[순서]  (D13 6.3과 같은 번호)
  1) 노출과 화이트밸런스를 먼저 고정한다(D13 6.2). 바꾸면 색 범위를 다시 잰다.
  2) 6색 블록을 보관 판과 상자에 놓고 SLOT_VIEW, BOX_VIEW 자세에서 각각 10장 이상 찍는다 (grab).
  3) 사진마다 블록 윗면을 네모 치고 색 키를 누른다. 보관 판, 상자, 작업대, 그림자도 'k'(배경)로 몇 개 친다 (mark).
  4) report로 분포와 판정 결과를 보고, hsv_suggest.yaml을 vision.yaml에 옮긴다. measured_on에 날짜를 적고 VT-1을 돌린다.

[사용]
  python3 hsv_check.py grab --out hsv/2026-11-23 --prefix SLOT_VIEW    # ROS 2 환경에서
  python3 hsv_check.py mark hsv/2026-11-23
  python3 hsv_check.py report hsv/2026-11-23 --vision-yaml ~/ws/src/kitting_bringup/config/vision.yaml --who 문강호 --preview
  python3 hsv_check.py selftest                                          # 합성 사진으로 report 점검

[mark 화면 키]
  마우스 끌기: 네모 치기  →  색 키: r 빨강, o 주황, y 노랑, g 초록, b 파랑, p 보라, k 배경
  z: 이 사진의 마지막 네모 지우기   Esc: 막 친 네모 취소
  Space 또는 n: 다음 사진   Backspace: 앞 사진   q: 저장하고 끝내기  (네모를 칠 때마다 labels.json에 바로 저장)

[주의]
  - 네모는 블록 윗면 안쪽에만 친다. 옆면이 들어가면 그림자 때문에 범위가 넓어진다.
  - 이 스크립트는 vision.yaml을 직접 고치지 않는다. 제안 파일을 보고 사람이 옮기며 [이력] 줄을 남긴다.
  - H는 OpenCV 기준 0~179다. 빨강은 0 근처와 179 근처 두 구간으로 둔다(D13 6.3 2번).

[!] OpenCV putText는 한글을 못 그려서 화면 글자는 영어로 쓴다.

[설계서와의 차이]
  * D13 6.3은 분포를 뽑고 범위를 확인하는 작은 도구라고만 적는다. 범위 제안(H 전체를 가장 가까운 색에 나누기)과
    배경 검사 기준(--bg-max-share, 기본 10%)은 이 스크립트가 정한 제안 값이다.

의존성: Python 3.8 이상, numpy, OpenCV, PyYAML. grab만 ROS 2 Humble(rclpy, sensor_msgs)이 필요하다.
작성: 11-23 (A 파트 도구, 제안). 저장소에 넣을 때는 kitting_bringup/scripts/hsv_check.py (D13 6.3).
"""

import argparse
import datetime as dt
import glob
import json
import os
import sys
import tempfile
import threading
import time

import numpy as np
import cv2

try:
    import yaml
except ImportError:
    yaml = None


# ---------------------------------------------------------------------------
# 기본값                                                         (D08 4.1, 8절)
# ---------------------------------------------------------------------------
#: 색 이름과 mark 화면 키. 'background'는 블록이 아닌 곳(배경 검사용)
LABEL_KEYS = {"r": "red", "o": "orange", "y": "yellow", "g": "green", "b": "blue", "p": "purple",
              "k": "background"}
#: 색 순서 (보고서와 제안 파일에 이 순서로 적는다, vision.yaml과 같음)
COLOR_ORDER = ["red", "orange", "yellow", "green", "blue", "purple"]
#: 화면과 미리보기에서 쓰는 BGR 표시색
DRAW_BGR = {"red": (40, 40, 230), "orange": (0, 140, 255), "yellow": (0, 230, 255), "green": (60, 180, 60),
            "blue": (230, 120, 30), "purple": (200, 60, 160), "background": (160, 160, 160)}

#: vision.yaml이 없을 때 쓰는 D08 시작값 (vision.yaml colors와 같은 형식)
DEFAULT_COLORS = {
    "red": {"h": [[0, 8], [170, 179]], "s_min": 100, "v_min": 70},
    "orange": {"h": [[9, 20]], "s_min": 100, "v_min": 70},
    "yellow": {"h": [[21, 35]], "s_min": 80, "v_min": 80},
    "green": {"h": [[36, 85]], "s_min": 60, "v_min": 50},
    "blue": {"h": [[86, 125]], "s_min": 60, "v_min": 50},
    "purple": {"h": [[126, 169]], "s_min": 50, "v_min": 40},
}
#: 한 색으로 판정하는 최소 비율 (default: 0.6, vision.yaml block.color_min_share)
COLOR_MIN_SHARE = 0.6
#: 윗면 영역을 가장자리에서 줄이는 픽셀 수 (default: 3, D08 4.1)
INSET_PX = 3
#: 배경 네모에서 어떤 색이든 이 비율을 넘게 잡히면 불합격 (default: 0.10, 이 스크립트의 제안 값)
BG_MAX_SHARE = 0.10
#: 제안 범위 여유: S 하한은 분포 2%에서 이만큼, V 하한은 이 값의 2배만큼 낮춘다 (default: 15)
SV_MARGIN = 15


# ---------------------------------------------------------------------------
# 색 범위 다루기
# ---------------------------------------------------------------------------
def load_vision_yaml(path):
    """vision.yaml에서 colors와 block.color_min_share를 읽는다. path가 없으면 D08 시작값.

    [반환] (colors dict, color_min_share, measured_on 문자열)
    """
    if not path:
        return {k: dict(v) for k, v in DEFAULT_COLORS.items()}, COLOR_MIN_SHARE, ""
    if yaml is None:
        sys.exit("[HSV] PyYAML이 없습니다. sudo apt install python3-yaml")
    with open(os.path.expanduser(path), encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    colors = data.get("colors") or {}
    measured = colors.pop("measured_on", "") if isinstance(colors, dict) else ""
    share = float((data.get("block") or {}).get("color_min_share", COLOR_MIN_SHARE))
    out = {k: colors[k] for k in COLOR_ORDER if k in colors}
    if not out:
        print("[HSV] %s에 colors가 없어 D08 시작값을 씁니다." % path)
        out = {k: dict(v) for k, v in DEFAULT_COLORS.items()}
    return out, share, measured


def hue_mask_of(rng):
    """색 범위 하나의 H 구간들을 길이 180 bool 배열로 바꾼다(빨강처럼 두 구간도 됨)."""
    m = np.zeros(180, bool)
    for lo, hi in rng["h"]:
        m[int(lo):int(hi) + 1] = True
    return m


def classify_pixels(hsv, colors):
    """픽셀마다 어느 색 범위에 드는지 bool 배열들을 돌려준다.

    [인자] hsv: N x 3 (uint8) 또는 H x W x 3. colors: vision.yaml colors 형식
    [반환] dict 색 이름 → bool 배열(입력 모양에서 마지막 축을 뺀 모양)
    [주의] 범위가 겹치면 한 픽셀이 두 색에 동시에 들 수 있다. 보고서의 '겹침'에서 따로 본다.
    """
    h, s, v = hsv[..., 0].astype(int), hsv[..., 1], hsv[..., 2]
    out = {}
    for name, rng in colors.items():
        hm = hue_mask_of(rng)[np.clip(h, 0, 179)]
        out[name] = hm & (s >= rng["s_min"]) & (v >= rng["v_min"])
    return out


def decide_color(hsv_pixels, colors, min_share):
    """D08 4.1 판정: 가장 많은 색이 min_share 이상이면 그 색, 아니면 ''.

    [반환] (판정 색 또는 '', 그 색 비율, 색별 비율 dict)
    """
    n = max(1, hsv_pixels.shape[0])
    shares = {k: float(m.sum()) / n for k, m in classify_pixels(hsv_pixels, colors).items()}
    best = max(shares, key=shares.get) if shares else ""
    return (best if shares.get(best, 0) >= min_share else ""), shares.get(best, 0.0), shares


def ranges_to_text(rng):
    """{h: [[0, 8], [170, 179]], s_min: 100, v_min: 70} 모양의 한 줄 글."""
    return "{h: %s, s_min: %d, v_min: %d}" % (json.dumps([[int(a), int(b)] for a, b in rng["h"]]),
                                              int(rng["s_min"]), int(rng["v_min"]))


def mask_to_intervals(m):
    """길이 180 bool 배열을 [[lo, hi], ...] 구간으로 바꾼다. 0과 179를 함께 가지면 두 구간이 된다(빨강)."""
    out, i = [], 0
    while i < 180:
        if m[i]:
            j = i
            while j + 1 < 180 and m[j + 1]:
                j += 1
            out.append([i, j])
            i = j + 1
        else:
            i += 1
    return out


# ---------------------------------------------------------------------------
# 표본 모으기
# ---------------------------------------------------------------------------
def list_images(folder):
    """폴더 안 사진(png, jpg) 이름 목록. 미리보기 폴더는 뺀다."""
    names = []
    for ext in ("*.png", "*.jpg", "*.jpeg", "*.bmp"):
        names += glob.glob(os.path.join(folder, ext))
    return sorted(os.path.basename(n) for n in names)


def load_labels(folder):
    p = os.path.join(folder, "labels.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_labels(folder, labels):
    with open(os.path.join(folder, "labels.json"), "w", encoding="utf-8") as f:
        json.dump(labels, f, ensure_ascii=False, indent=1)


def roi_pixels(hsv_img, box, inset):
    """네모 안 HSV 픽셀(N x 3). 가장자리에서 inset 픽셀 안쪽만 쓴다(D08 4.1)."""
    x, y, w, h = box
    x0, y0 = max(0, x + inset), max(0, y + inset)
    x1, y1 = min(hsv_img.shape[1], x + w - inset), min(hsv_img.shape[0], y + h - inset)
    if x1 <= x0 or y1 <= y0:
        return np.zeros((0, 3), np.uint8)
    return hsv_img[y0:y1, x0:x1].reshape(-1, 3)


def collect(folder, inset):
    """labels.json의 네모마다 픽셀을 모은다.

    [반환] list of dict: image, label, box, px(N x 3 HSV)
    """
    labels = load_labels(folder)
    if not labels:
        sys.exit("[HSV] %s에 labels.json이 없습니다. 먼저 mark로 네모를 치세요." % folder)
    rois = []
    for name, boxes in labels.items():
        img = cv2.imread(os.path.join(folder, name))
        if img is None:
            print("[HSV] %s를 못 읽어 건너뜁니다." % name)
            continue
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        for b in boxes:
            px = roi_pixels(hsv, b["box"], inset)
            if len(px):
                rois.append({"image": name, "label": b["label"], "box": b["box"], "px": px})
    return rois


# ---------------------------------------------------------------------------
# 범위 제안
# ---------------------------------------------------------------------------
def circular_smooth(hist, sigma=1.5):
    """H 히스토그램(180칸)을 원형으로 부드럽게 한다(179 다음이 0)."""
    k = np.arange(-6, 7)
    w = np.exp(-0.5 * (k / sigma) ** 2)
    w /= w.sum()
    return sum(wi * np.roll(hist, ki) for ki, wi in zip(k, w))


def hue_percentiles(h, lo_p, hi_p):
    """원형 H(0~179)의 lo_p, hi_p 백분위수. 0/179를 걸치는 분포(빨강)도 맞게 구한다.

    [!] 가장 빈 칸이 이음매가 되도록 H를 돌린 뒤 백분위수를 구하고, 다시 원래 자리로 돌린다.
    """
    hist = np.bincount(h, minlength=180)
    seam = int(np.argmin(circular_smooth(hist.astype(float), 3.0)))   # 분포가 없는 쪽
    shifted = (h.astype(int) - seam - 1) % 180
    lo, hi = np.percentile(shifted, [lo_p, hi_p])
    return (int(np.floor(lo)) + seam + 1), (int(np.ceil(hi)) + seam + 1)   # 180을 넘을 수 있음(원형)


def mask_to_arc(m):
    """bool 180칸에서 가장 긴 원형 구간을 (시작, 길이-1)로 돌려준다. [[0, 8], [170, 179]]이면 (170, 18)."""
    if m.all():
        return 0, 179
    best, i0 = (0, -1), int(np.argmin(m))          # False 칸에서 시작하면 구간이 이음매에 잘리지 않는다
    run_start, run_len = None, 0
    for k in range(1, 181):
        b = (i0 + k) % 180
        if m[b]:
            run_start = b if run_len == 0 else run_start
            run_len += 1
            if run_len > best[1] + 1:
                best = (run_start, run_len - 1)
        else:
            run_len = 0
    return best


def _in_arc(b, arc):
    start, length = arc
    return (b - start) % 180 <= length


def _arc_dist(b, arc):
    """H 칸 b에서 원형 구간까지의 거리(안이면 0)."""
    if _in_arc(b, arc):
        return 0
    start, length = arc
    return min((start - b) % 180, (b - (start + length)) % 180)


def suggest_ranges(rois, current, bg_max_share):
    """색마다 관측한 분포로 새 범위를 제안한다.

    [순서]
      1) 색마다 H 1~99% 구간을 구한다. 표본이 없는 색은 지금 범위를 그대로 그 색의 구간으로 본다.
      2) H 0~179 칸을 모두 가장 가까운 색에 나눠 준다. 그래서 색 사이 빈칸은 두 색 구간의 가운데에서 갈린다.
         D08 시작값처럼 H 전체를 빈틈없이 나누는 모양이 되어, 조명이 조금 바뀌어도 '모름'이 덜 나온다.
         두 색 구간이 겹치는 칸은 (부드럽게 한) 히스토그램 비율이 더 큰 색에 준다.
      3) S 하한은 분포 2%에서 SV_MARGIN, V 하한은 2%에서 SV_MARGIN의 2배를 뺀다(V가 자리마다 더 흔들림).
      4) 배경 표본이 있으면, 배경이 그 색으로 잡히는 비율이 bg_max_share 아래가 될 때까지 S 하한을 올린다.
         그 색 표본의 5%를 넘게 올려야 하면 멈추고 경고한다(S만으로 못 가림).
    [반환] (제안 colors dict, 경고 문자열 list)
    """
    warns = []
    by = {}
    for r in rois:
        by.setdefault(r["label"], []).append(r["px"])
    by = {k: np.concatenate(v) for k, v in by.items()}
    bg = by.get("background")
    arcs, dens, sugg = {}, {}, {}
    for name in COLOR_ORDER:
        if name in by:                                   # 1) 표본이 있는 색
            px = by[name]
            h = px[:, 0].astype(int)
            lo, hi = hue_percentiles(h, 1, 99)
            arcs[name] = (lo % 180, hi - lo)
            hist = np.bincount(h, minlength=180).astype(float)
            dens[name] = circular_smooth(hist / max(1.0, hist.sum()))
            sugg[name] = {"s_min": int(max(0, np.percentile(px[:, 1], 2) - SV_MARGIN)),
                          "v_min": int(max(0, np.percentile(px[:, 2], 2) - 2 * SV_MARGIN))}
        else:                                            # 표본 없는 색: 지금 범위 그대로
            cur = current.get(name, DEFAULT_COLORS[name])
            arcs[name] = mask_to_arc(hue_mask_of(cur))
            dens[name] = np.zeros(180)
            sugg[name] = {"s_min": int(cur["s_min"]), "v_min": int(cur["v_min"])}
    # 2) H 칸 나누기
    masks = {n: np.zeros(180, bool) for n in COLOR_ORDER}
    for b in range(180):
        d = {n: _arc_dist(b, arcs[n]) for n in COLOR_ORDER}
        best = min(d.values())
        cands = [n for n in COLOR_ORDER if d[n] == best]
        # lambda n: dens[n][b] 는 '색 이름 n을 받아 그 칸의 히스토그램 값을 돌려주는' 한 줄짜리 이름 없는 함수
        win = max(cands, key=lambda n: dens[n][b]) if len(cands) > 1 else cands[0]
        masks[win][b] = True
    sampled = [n for n in COLOR_ORDER if n in by]
    for i, a in enumerate(sampled):
        for b in sampled[i + 1:]:
            ha, hb = by[a][:, 0].astype(int), by[b][:, 0].astype(int)
            a5, a95 = hue_percentiles(ha, 5, 95)
            b5, b95 = hue_percentiles(hb, 5, 95)
            sa = {v % 180 for v in range(a5, a95 + 1)}
            sb = {v % 180 for v in range(b5, b95 + 1)}
            if sa & sb:
                warns.append("%s와 %s의 H 분포가 겹칩니다(%s: %d~%d, %s: %d~%d). 크기나 S·V로 함께 가려야 합니다."
                             % (a, b, a, a5 % 180, a95 % 180, b, b5 % 180, b95 % 180))
    for name in COLOR_ORDER:
        sugg[name]["h"] = mask_to_intervals(masks[name])
    # 4) 배경과 겹치면 S 하한 올리기
    if bg is not None:
        for name in sampled:
            rng = sugg[name]
            limit = int(np.percentile(by[name][:, 1], 5))
            share = float(classify_pixels(bg, {name: rng})[name].mean())
            while share > bg_max_share and rng["s_min"] < limit:
                rng["s_min"] = min(limit, rng["s_min"] + 5)
                share = float(classify_pixels(bg, {name: rng})[name].mean())
            if share > bg_max_share:
                warns.append("%s: 배경의 %.0f%%가 이 색으로 잡힙니다. S 하한만으로 못 가립니다. 조명이나 배경 색을 보세요."
                             % (name, share * 100))
    ordered = {k: {"h": sugg[k]["h"], "s_min": sugg[k]["s_min"], "v_min": sugg[k]["v_min"]} for k in COLOR_ORDER}
    return ordered, warns


# ---------------------------------------------------------------------------
# 보고서                                                     (D13 6.3, VT-1 예행)
# ---------------------------------------------------------------------------
def evaluate(rois, colors, min_share, bg_max_share):
    """네모마다 판정해 맞은 수를 센다. 블록은 D08 규칙, 배경은 어떤 색도 bg_max_share를 넘지 않아야 맞음.

    [반환] dict 라벨 → {n, ok, worst(가장 낮은 맞는 색 비율 또는 배경의 가장 큰 색 비율), wrong(list)}
    """
    res = {}
    for r in rois:
        d = res.setdefault(r["label"], {"n": 0, "ok": 0, "worst": None, "wrong": []})
        d["n"] += 1
        decided, _, shares = decide_color(r["px"], colors, min_share)
        if r["label"] == "background":
            top = max(shares.values()) if shares else 0.0
            good = top <= bg_max_share
            d["worst"] = top if d["worst"] is None else max(d["worst"], top)
            if not good:
                d["wrong"].append("%s %s: %s %.0f%%" % (r["image"], r["box"], max(shares, key=shares.get), top * 100))
        else:
            mine = shares.get(r["label"], 0.0)
            good = decided == r["label"]
            d["worst"] = mine if d["worst"] is None else min(d["worst"], mine)
            if not good:
                d["wrong"].append("%s %s: 판정 '%s', %s 비율 %.0f%%" % (r["image"], r["box"], decided, r["label"], mine * 100))
        d["ok"] += int(good)
    return res


def report(folder, vision_yaml=None, who="", inset=INSET_PX, bg_max_share=BG_MAX_SHARE,
           preview=False, quiet=False):
    """report 명령: 분포, 지금 범위 판정, 제안 범위, 제안 범위 판정을 적고 제안 파일을 만든다.

    [반환] dict: current(evaluate 결과), suggested(evaluate 결과), colors(제안), passed(bool)
    """
    lines = []

    def log(s=""):
        lines.append(s)
        if not quiet:
            print(s)

    current, min_share, measured = load_vision_yaml(vision_yaml)
    rois = collect(folder, inset)
    log("=" * 72)
    log("색 범위 점검  %s" % dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    log("폴더: %s  (사진 %d장, 네모 %d개)" % (os.path.abspath(folder), len({r['image'] for r in rois}), len(rois)))
    log("기준 범위: %s%s, 판정 비율 %.2f, 가장자리 %d px 뺌"
        % (vision_yaml or "D08 시작값", (" (measured_on %s)" % measured) if measured else "", min_share, inset))
    log("-" * 72)
    log("색별 분포 (H 1~99%, S·V 2% / 50%)")
    for name in COLOR_ORDER + ["background"]:
        px = [r["px"] for r in rois if r["label"] == name]
        if not px:
            log("  %-10s 표본 없음" % name)
            continue
        px = np.concatenate(px)
        lo, hi = hue_percentiles(px[:, 0].astype(int), 1, 99)
        log("  %-10s 네모 %2d, 픽셀 %6d  H %3d~%3d  S %3d/%3d  V %3d/%3d"
            % (name, sum(1 for r in rois if r["label"] == name), len(px), lo % 180, hi % 180,
               np.percentile(px[:, 1], 2), np.percentile(px[:, 1], 50),
               np.percentile(px[:, 2], 2), np.percentile(px[:, 2], 50)))

    def show_eval(title, ev):
        log("-" * 72)
        log(title)
        all_ok = True
        for name in COLOR_ORDER + ["background"]:
            if name not in ev:
                continue
            d = ev[name]
            all_ok &= d["ok"] == d["n"]
            what = "배경의 가장 큰 색 비율" if name == "background" else "가장 낮은 맞는 색 비율"
            log("  %-10s %2d/%2d 맞음  (%s %.0f%%)" % (name, d["ok"], d["n"], what, d["worst"] * 100))
            for w in d["wrong"][:5]:
                log("      틀림: %s" % w)
        log("  → %s" % ("모두 맞음" if all_ok else "틀린 것이 있음"))
        return all_ok

    ev_cur = evaluate(rois, current, min_share, bg_max_share)
    ok_cur = show_eval("지금 범위로 판정 (VT-1 예행)", ev_cur)
    sugg, warns = suggest_ranges(rois, current, bg_max_share)
    ev_new = evaluate(rois, sugg, min_share, bg_max_share)
    ok_new = show_eval("제안 범위로 판정", ev_new)
    log("-" * 72)
    log("제안 범위 (바뀐 색만 표시)")
    changed = []
    for name in COLOR_ORDER:
        old, new = current.get(name), sugg[name]
        if old is None or ranges_to_text(old) != ranges_to_text(new):
            changed.append(name)
            log("  %-8s %s  →  %s" % (name, ranges_to_text(old) if old else "(없음)", ranges_to_text(new)))
    if not changed:
        log("  바뀐 색 없음")
    for w in warns:
        log("[경고] %s" % w)
    missing = [c for c in COLOR_ORDER if not any(r["label"] == c for r in rois)]
    if missing:
        log("[경고] 표본이 없는 색: %s (S·V는 지금 값, H는 지금 범위를 기준으로 이웃 색과의 빈칸만 나눠 받음)"
            % ", ".join(missing))
    if not any(r["label"] == "background" for r in rois):
        log("[경고] 배경 네모가 없습니다. 보관 판, 상자, 작업대, 그림자를 'k'로 몇 개 치세요(D13 6.3 3번).")
    _write_suggest(folder, current, sugg, changed, who, len({r['image'] for r in rois}))
    log("제안 파일: %s" % os.path.join(folder, "hsv_suggest.yaml"))
    if preview:
        n = write_previews(folder, sugg)
        log("미리보기 %d장: %s" % (n, os.path.join(folder, "preview")))
    passed = ok_new and not missing and not warns
    log("종합: %s" % ("합격, vision.yaml에 옮기고 VT-1을 돌리세요" if passed else "확인 필요 (위 경고와 틀린 것)"))
    with open(os.path.join(folder, "hsv_report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return {"current": ev_cur, "suggested": ev_new, "colors": sugg, "passed": passed,
            "current_ok": ok_cur, "warnings": warns}


def _write_suggest(folder, current, sugg, changed, who, n_images):
    """vision.yaml colors 형식으로 제안 파일을 쓴다. 바뀐 색 위에는 [이력] 줄을 미리 적어 둔다(D08 8절)."""
    today = dt.date.today()
    mmdd, name = today.strftime("%m-%d"), (who or "이름")
    lines = ["# hsv_check.py 제안 (%s). vision.yaml의 colors에 옮긴다. 옮긴 뒤 VT-1을 돌린다." % today.isoformat(),
             "colors:                     # OpenCV HSV, 셀 조명에서 맞춘 뒤 날짜 기록",
             "  # [이력] %s %s \"\" → \"%s\" (D13 6.3 색 범위, 사진 %d장)" % (mmdd, name, today.isoformat(), n_images),
             '  measured_on: "%s"' % today.isoformat()]
    for c in COLOR_ORDER:
        if c in changed and c in current:
            lines.append("  # [이력] %s %s %s → %s (D13 6.3)" % (mmdd, name, ranges_to_text(current[c]),
                                                                 ranges_to_text(sugg[c])))
        lines.append("  %-7s %s" % (c + ":", ranges_to_text(sugg[c])))
    with open(os.path.join(folder, "hsv_suggest.yaml"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def write_previews(folder, colors):
    """사진마다 '원본 | 색 판정 지도'를 나란히 그린 그림을 preview/에 저장한다. 배경이 색으로 잡히는지 눈으로 본다."""
    out = os.path.join(folder, "preview")
    os.makedirs(out, exist_ok=True)
    n = 0
    for name in list_images(folder):
        img = cv2.imread(os.path.join(folder, name))
        if img is None:
            continue
        cls = classify_pixels(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), colors)
        mapimg = np.zeros_like(img)
        for c in COLOR_ORDER:
            mapimg[cls[c]] = DRAW_BGR[c]
        both = np.hstack([img, mapimg])
        cv2.imwrite(os.path.join(out, name.rsplit(".", 1)[0] + "_map.png"), both)
        n += 1
    return n


# ---------------------------------------------------------------------------
# mark: 네모 치고 색 이름 붙이기
# ---------------------------------------------------------------------------
def mark(folder):
    """사진 폴더를 한 장씩 보여 주고 네모와 색 이름을 받는다. labels.json에 바로 저장한다."""
    names = list_images(folder)
    if not names:
        sys.exit("[HSV] %s에 사진이 없습니다." % folder)
    labels = load_labels(folder)
    state = {"drag": None, "box": None}
    win = "hsv_check mark"

    def on_mouse(ev, x, y, flags, _):
        if ev == cv2.EVENT_LBUTTONDOWN:
            state["drag"], state["box"] = (x, y), None
        elif ev in (cv2.EVENT_MOUSEMOVE, cv2.EVENT_LBUTTONUP) and state["drag"]:
            x0, y0 = state["drag"]
            state["box"] = [min(x0, x), min(y0, y), abs(x - x0), abs(y - y0)]
        if ev == cv2.EVENT_LBUTTONUP and state["drag"]:
            state["drag"] = None
            if state["box"] and (state["box"][2] < 8 or state["box"][3] < 8):
                state["box"] = None          # 너무 작은 네모는 실수로 본다

    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(win, on_mouse)
    i = 0
    print("[HSV] 끌어서 네모 → r/o/y/g/b/p/k. Space 다음, Backspace 앞, z 지우기, q 끝.")
    while True:
        name = names[i]
        img = cv2.imread(os.path.join(folder, name))
        boxes = labels.get(name, [])
        view = img.copy()
        for b in boxes:
            x, y, w, h = b["box"]
            cv2.rectangle(view, (x, y), (x + w, y + h), DRAW_BGR[b["label"]], 2)
            cv2.putText(view, b["label"], (x, max(12, y - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, DRAW_BGR[b["label"]], 1)
        if state["box"]:
            x, y, w, h = state["box"]
            cv2.rectangle(view, (x, y), (x + w, y + h), (255, 255, 255), 1)
        counts = {}
        for bl in labels.values():
            for b in bl:
                counts[b["label"]] = counts.get(b["label"], 0) + 1
        top = "%d/%d %s  boxes %d  | " % (i + 1, len(names), name, len(boxes)) + \
              " ".join("%s:%d" % (k[:3], counts.get(k, 0)) for k in COLOR_ORDER + ["background"])
        cv2.rectangle(view, (0, 0), (view.shape[1], 26), (0, 0, 0), -1)
        cv2.putText(view, top, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.imshow(win, view)
        k = cv2.waitKey(30) & 0xFF
        ch = chr(k) if k < 128 else ""
        if ch in LABEL_KEYS and state["box"]:
            labels.setdefault(name, []).append({"label": LABEL_KEYS[ch], "box": [int(v) for v in state["box"]]})
            state["box"] = None
            save_labels(folder, labels)
        elif k == 27:
            state["box"] = None
        elif ch == "z" and boxes:
            boxes.pop()
            save_labels(folder, labels)
        elif k in (32, ord("n")):
            i = min(len(names) - 1, i + 1)
            state["box"] = None
        elif k == 8:
            i = max(0, i - 1)
            state["box"] = None
        elif ch == "q":
            break
    save_labels(folder, labels)
    cv2.destroyAllWindows()
    print("[HSV] labels.json 저장. 다음: python3 hsv_check.py report %s" % folder)


# ---------------------------------------------------------------------------
# grab: ROS 2로 사진 찍기                                         (D13 6.3 1번)
# ---------------------------------------------------------------------------
def image_to_bgr(msg):
    """sensor_msgs/Image → BGR. hand_eye_capture.py에도 같은 함수가 있다(이 파일만 따로 써도 되게 둠)."""
    enc = msg.encoding.lower()
    buf = np.frombuffer(bytes(msg.data), dtype=np.uint8)
    if enc in ("rgb8", "bgr8"):
        img = buf.reshape(msg.height, msg.step)[:, :msg.width * 3].reshape(msg.height, msg.width, 3)
        return cv2.cvtColor(img, cv2.COLOR_RGB2BGR) if enc == "rgb8" else img.copy()
    if enc in ("yuv422_yuy2", "yuyv", "yuv422"):
        img = buf.reshape(msg.height, msg.step)[:, :msg.width * 2].reshape(msg.height, msg.width, 2)
        return cv2.cvtColor(img, cv2.COLOR_YUV2BGR_YUY2)
    return None


def grab(out, topic, prefix):
    """D435 컬러 영상을 보여 주고 Space로 저장한다. q로 끝."""
    try:
        import rclpy
        from rclpy.node import Node
        from rclpy.qos import QoSProfile, ReliabilityPolicy
        from sensor_msgs.msg import Image
    except ImportError:
        sys.exit("[HSV] rclpy가 없습니다. source /opt/ros/humble/setup.bash 후 다시 실행하세요.")
    os.makedirs(out, exist_ok=True)
    latest = {"img": None}
    lock = threading.Lock()

    rclpy.init()
    node = Node("hsv_grab")

    def on_img(msg):
        bgr = image_to_bgr(msg)
        if bgr is not None:
            with lock:
                latest["img"] = bgr

    # [!] 영상은 RELIABLE로 받는다 (11/26). D435 드라이버가 영상을 RELIABLE로 보내는데, best effort(sensor_data)로
    #     받으면 VirtualBox VM에서 한 장 약 2.7 MB인 영상이 조각 하나만 빠져도 버려져 한 장도 안 들어왔다.
    #     드라이버 QoS를 SENSOR_DATA(best effort)로 바꿔 켰다면 여기도 qos_profile_sensor_data로 되돌린다.
    node.create_subscription(Image, topic, on_img, QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
    threading.Thread(target=rclpy.spin, args=(node,), daemon=True).start()
    existing = [n for n in list_images(out) if n.startswith(prefix + "_")]
    k = len(existing)
    print("[HSV] %s 를 기다립니다. Space 저장, q 끝 (이미 %d장)" % (topic, k))
    try:
        while rclpy.ok():
            with lock:
                img = None if latest["img"] is None else latest["img"].copy()
            if img is None:
                time.sleep(0.1)
                continue
            view = img.copy()
            cv2.putText(view, "%s saved %d  [Space] save  [Q] quit" % (prefix, k), (12, 28),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 4, cv2.LINE_AA)
            cv2.putText(view, "%s saved %d  [Space] save  [Q] quit" % (prefix, k), (12, 28),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 1, cv2.LINE_AA)
            cv2.imshow("hsv_check grab", view)
            key = cv2.waitKey(30) & 0xFF
            if key == 32:
                name = "%s_%03d.png" % (prefix, k)
                while os.path.exists(os.path.join(out, name)):
                    k += 1
                    name = "%s_%03d.png" % (prefix, k)
                cv2.imwrite(os.path.join(out, name), img)
                k += 1
                print("[HSV] %s 저장 (%d장)" % (name, k))
            elif key in (ord("q"), 27):
                break
    finally:
        cv2.destroyAllWindows()
        node.destroy_node()
        rclpy.shutdown()
    print("[HSV] 다음: python3 hsv_check.py mark %s" % out)


# ---------------------------------------------------------------------------
# selftest: 합성 사진으로 report 점검
# ---------------------------------------------------------------------------
def selftest(keep=None):
    """색을 아는 합성 블록 사진을 만들어 report가 맞게 동작하는지 본다.

    [!] 일부러 지금 범위(D08 시작값)와 어긋난 주황(H 22 근처)을 넣어, 제안 범위가 그것을 고치는지도 본다.
    [반환] 통과 0, 실패 1
    """
    folder = keep or tempfile.mkdtemp(prefix="hsv_selftest_")
    os.makedirs(folder, exist_ok=True)
    rng = np.random.default_rng(3)
    true_hsv = {"red": (178, 200, 150), "orange": (22, 210, 220), "yellow": (31, 190, 230),
                "green": (62, 160, 120), "blue": (108, 170, 130), "purple": (140, 110, 100)}
    labels = {}
    for k in range(6):
        hsv = np.zeros((480, 640, 3), np.uint8)
        hsv[..., 0], hsv[..., 1], hsv[..., 2] = 20, 25, 200                  # 흰 보관 판(채도 낮음)
        boxes = []
        for j, (name, (h, s, v)) in enumerate(true_hsv.items()):
            x, y = 40 + (j % 3) * 200, 60 + (j // 3) * 200
            hh = (h + rng.normal(0, 1.2, (80, 80))) % 180
            hsv[y:y + 80, x:x + 80, 0] = hh.astype(np.uint8)
            hsv[y:y + 80, x:x + 80, 1] = np.clip(s + rng.normal(0, 12, (80, 80)), 0, 255)
            hsv[y:y + 80, x:x + 80, 2] = np.clip(v + rng.normal(0, 12, (80, 80)), 0, 255)
            boxes.append({"label": name, "box": [x + 5, y + 5, 70, 70]})
        boxes.append({"label": "background", "box": [450, 400, 120, 60]})
        name = "SLOT_VIEW_%03d.png" % k
        cv2.imwrite(os.path.join(folder, name), cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR))
        labels[name] = boxes
    save_labels(folder, labels)
    res = report(folder, None, "selftest", quiet=True)
    ok = (not res["current_ok"]) and res["passed"]            # 지금 범위는 주황을 틀리고, 제안 범위는 모두 맞아야 함
    print("[selftest] 지금 범위: %s, 제안 범위: %s" % ("모두 맞음" if res["current_ok"] else "틀림 있음(의도한 것)",
                                                    "모두 맞음" if res["passed"] else "실패"))
    print("[selftest] 제안 orange %s, yellow %s" % (ranges_to_text(res["colors"]["orange"]),
                                                   ranges_to_text(res["colors"]["yellow"])))
    print("[selftest] %s  (폴더: %s)" % ("통과" if ok else "실패", folder))
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# 명령줄
# ---------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="블록 색 범위(HSV) 재기와 확인 (D13 6.3)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grab", help="D435 영상을 보며 사진 저장 (ROS 2)")
    g.add_argument("--out", default=os.path.join("hsv", dt.date.today().isoformat()))
    g.add_argument("--topic", default="/camera/camera/color/image_raw")
    g.add_argument("--prefix", default="SLOT_VIEW", help="파일 이름 앞 (SLOT_VIEW, BOX_VIEW 등)")
    m = sub.add_parser("mark", help="사진에 네모 치고 색 이름 붙이기")
    m.add_argument("folder")
    r = sub.add_parser("report", help="분포, 판정, 제안 범위")
    r.add_argument("folder")
    r.add_argument("--vision-yaml", default=None, help="지금 vision.yaml (없으면 D08 시작값)")
    r.add_argument("--who", default="", help="[이력] 줄에 넣을 이름")
    r.add_argument("--inset", type=int, default=INSET_PX)
    r.add_argument("--bg-max-share", type=float, default=BG_MAX_SHARE)
    r.add_argument("--preview", action="store_true", help="preview/에 색 판정 지도를 저장")
    t = sub.add_parser("selftest", help="합성 사진으로 report 점검")
    t.add_argument("--keep", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "grab":
        grab(a.out, a.topic, a.prefix)
        return 0
    if a.cmd == "mark":
        mark(a.folder)
        return 0
    if a.cmd == "report":
        return 0 if report(a.folder, a.vision_yaml, a.who, a.inset, a.bg_max_share, a.preview)["passed"] else 2
    return selftest(a.keep)


if __name__ == "__main__":      # 직접 실행할 때만 main()을 부른다
    sys.exit(main())
