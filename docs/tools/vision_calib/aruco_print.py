#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
==============================================================================
aruco_print.py  -  셀 ArUco 마커를 실제 크기(mm)로 A4에 놓아 PDF/PNG로 저장
==============================================================================
기준 마커와 상자 마커(D08 6절)를 AI 없이 노트북에서 직접 만든다. 인터넷이 필요 없다.
- 마커를 A4 왼쪽 위부터 격자로 놓고, 자를 자리에 회색 모서리 표시를 그린다.
- 용지 아래에 100 mm 눈금자를 넣어, 100%로 인쇄되었는지 자로 확인할 수 있게 한다.
- 저장한 뒤 같은 그림을 OpenCV로 다시 읽어 ID와 한 변 길이(mm)가 맞는지 바로 확인한다.

[출처]  강의 08 'A4 용지에 ArUco 마커를 실제 크기(mm) 기준으로 배치해서 PDF로 저장하는 파이썬 소스'의
        aruco_print.py (2026-07-07). 마커를 그리는 방법(generateImageMarker / drawMarker)과
        격자 배치 계산은 강의와 같다. 강의 원본은 같은 폴더의 aruco_print_lesson08.py에 둔다.
[연결]  읽음: 없음 (명령줄 옵션만)
        씀:   --output 파일 하나 (.pdf, .png, .jpg). 확인용 PNG는 따로 만들지 않아도 된다(--check가 메모리에서 확인)
        뒤에 쓰는 곳: marker_compare.py가 이 파일의 함수를 가져다 비교 카드를 만든다 (같은 폴더에 둔다)
[순서]  (매뉴얼 0.6, 1.2)
  1) 만들 마커를 고른다: --preset ref | box | box15, 또는 옵션을 직접 준다.
  2) 실행하면 파일을 저장하고, [확인] 줄에 찾은 ID와 한 변 길이를 찍는다. '통과'가 아니면 인쇄하지 않는다.
  3) 프린터에서 '실제 크기(100%)'로 인쇄하고 '페이지에 맞춤'은 끈다. 무광 종이를 쓴다 (D08 6절).
  4) 용지 아래 100 mm 눈금자를 자로 잰다. 100 ± 0.5 mm가 아니면 프린터 배율부터 고친다.
  5) 회색 모서리 표시를 이은 선을 따라 자른다. 1.2에서 검은 사각형 한 변을 캘리퍼스로 잰다.
[사용]
  python3 aruco_print.py                         # 아무 옵션 없음 = --preset box (상자 마커 ID 10, 11, 30 mm)
  python3 aruco_print.py --preset box15          # 2-A 시험 (11/24): 상자 마커 ID 10, 11, 15 mm
  python3 aruco_print.py --preset ref            # 기준 마커 ID 0, 40 mm
  python3 aruco_print.py --start-id 13 --count 1 --size-mm 15        # 그 밖은 옵션을 직접 준다
  python3 aruco_print.py --preset box15 --output markers/box_check.png   # PNG로 저장
  강의 방식 옵션(--dict, --start-id, --count, --size-mm, --margin-mm, --gap-mm, --dpi, --border-bits,
  --no-label)도 그대로 받으므로 매뉴얼 0.6의 명령은 고치지 않고 돌아간다.
[설정]  우리 값 (D08 6절, 11/24 기준)
  사전 DICT_4X4_50 / 기준 마커 ID 0, 40 mm / 상자 마커 ID 10 BASIC, 11 PREMIUM, 30 mm (2-A 시험은 15 mm)
  마커 크기 = 검은 바깥 사각형 한 변이다 (강의 07). 흰 여백은 들어가지 않는다.

[!] 강의 08의 설치 줄 'pip install opencv-contrib-python pillow numpy'는 하지 않는다.
    노트북은 인터넷이 없고, pip로 NumPy 2가 들어오면 apt OpenCV 4.5.4가 깨진다 (매뉴얼 0.2).
[!] 마커 둘레 흰 여백(quiet zone)이 칸 하나 이상이어야 검출된다. 칸 = 한 변 / 6
    (4x4 무늬 + 양쪽 검은 테두리 1칸씩). 30 mm는 5 mm, 15 mm는 2.5 mm다. 자를 선은 이 여백 바깥에 둔다.
[!] 이 파일은 vision.yaml을 고치지 않는다. 1.2에서 잰 값을 사람이 markers.*_size_mm에 적는다.
[주의] 300 dpi에서 15 mm는 177화소라 6칸으로 똑같이 나뉘지 않는다(칸마다 29~30화소). 차이는 0.1 mm 아래라 무시한다.

[설계서와의 차이 / 강의와 다른 점]
  * 기본값: 사전 DICT_6X6_250 → DICT_4X4_50, ID 0부터 12개 → ID 10부터 2개, 40 mm → 30 mm (D08 6절 상자 마커).
  * 마커 사이 간격 기본: 8 mm → 칸 3개 (30 mm면 15 mm, 15 mm면 7.5 mm).
    자른 뒤에도 둘레에 칸 하나 이상 흰 여백이 남도록 한다. --gap-mm을 주면 그 값을 쓴다.
  * ID 글자: 강의는 기본으로 켜서 마커 바로 아래 1.5 mm(흰 여백 안)에 찍는다 → 기본 끔.
    --label로 켜면 흰 여백 바깥에 찍는다. 강의의 --no-label도 받는다(기본이 이미 끔).
  * 더한 것: --preset, 자를 자리 표시, 100 mm 눈금자, 저장 뒤 검출 확인(--check), ID 범위 검사,
    확장자를 그리기 전에 먼저 검사, 기본 저장 이름을 마커 내용으로 짓기.
  * 강의의 'except:'(모든 예외를 삼킴)를 'except OSError:'(글꼴 파일이 없을 때만)로 좁혔다.

의존성: Python 3.8 이상, numpy, OpenCV(apt 4.5.4 또는 4.7 이상), Pillow. ROS 2는 필요 없다.
작성: 11-24 (A 파트 도구). 저장소에 넣을 때는 kitting_bringup/scripts/aruco_print.py (D13).
==============================================================================
"""

import argparse
import os
import sys

import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont


# ---------------- 용지 ----------------
#: A4 용지 가로. mm
A4_WIDTH_MM = 210
#: A4 용지 세로. mm
A4_HEIGHT_MM = 297

# ---------------- 우리 마커 값 ----------------    (D08 6절, FR-308)
#: 셀 마커 사전. 기준 마커와 상자 마커가 같이 쓴다. 격자가 커서 가까운 거리에서 잘 읽힌다
DEFAULT_DICT = "DICT_4X4_50"

#: --preset 이름 → (시작 ID, 개수, 한 변 mm, 기본 저장 이름)
#: 새 프리셋은 아래에 한 줄씩 더한다. 이름은 매뉴얼에도 적히므로 있던 이름은 바꾸지 않는다
PRESETS = {
    "ref":   (0, 1, 40.0, "markers/ref_id0_40mm.pdf"),        # 기준 마커 (작업대 고정, D13 CT-4·5)
    "box":   (10, 2, 30.0, "markers/box_id10_11_30mm.pdf"),   # 상자 마커 ID 10 BASIC, 11 PREMIUM (설계값)
    "box15": (10, 2, 15.0, "markers/box_id10_11_15mm.pdf"),   # 2-A 시험 (11/24): 상자 가운데에 15 mm 한 장
}
#: 프리셋도 ID·크기 옵션도 없을 때 쓰는 프리셋 (default: box)
DEFAULT_PRESET = "box"

# ---------------- 배치 ----------------
#: 용지 가장자리 여백. mm (default: 10, 강의와 같음)
DEFAULT_MARGIN_MM = 10.0
#: 출력 해상도. dpi (default: 300, 강의와 같음). 1 mm = 약 11.8화소
DEFAULT_DPI = 300
#: 검은 테두리 칸 수 (default: 1). 바꾸면 검출 쪽 설정도 같이 바꿔야 하므로 그대로 둔다
DEFAULT_BORDER_BITS = 1
#: 마커 사이 간격 기본값. 칸 개수 (default: 3 = 양쪽 흰 여백 1칸씩 + 자를 여유 1칸)
GAP_CELLS = 3.0
#: 흰 여백(quiet zone). 칸 개수 (default: 1, D08 6절 '격자 하나 이상'). 자를 자리 표시를 이만큼 바깥에 그린다
QUIET_CELLS = 1.0
#: 자를 자리 모서리 표시 한 획의 최대 길이. mm
CUT_TICK_MM = 3.0
#: ID 글자 높이. mm (--label일 때만)
LABEL_MM = 3.5
#: 눈금자 길이. mm
SCALE_BAR_MM = 100.0
#: 눈금자가 차지하는 용지 아래쪽 높이. mm (마커는 이 위까지만 놓는다)
SCALE_BAR_AREA_MM = 14.0

# ---------------- 확인 ----------------
#: 저장 뒤 확인에서 한 변 길이 허용 차이. mm
#: 모서리 점 사이를 재므로 약 1화소(300 dpi에서 0.085 mm) 작게 나오는 것까지 넣은 값
CHECK_TOL_MM = 0.2
#: 자를 자리 표시와 눈금자 색 (0 검정 ~ 255 흰색). 옅게 해서 검출에 섞이지 않게 한다
GUIDE_GRAY = 140


# ---------------- 단위와 사전 ----------------
def mm_to_px(mm, dpi):
    """mm를 화소 수로 바꾼다. 300 dpi에서 1 mm = 약 11.8화소. [반환] 반올림한 정수."""
    return int(round(mm / 25.4 * dpi))


def get_dictionary(dictionary_name):
    """사전 이름(예: 'DICT_4X4_50')으로 OpenCV ArUco 사전을 가져온다.

    [예외] ValueError: cv2.aruco에 그런 이름이 없음 (오타가 가장 흔하다)
    """
    aruco = cv2.aruco
    # hasattr(모듈, 이름): 모듈에 그 이름이 있으면 True. OpenCV 판마다 있는 함수가 달라 자주 쓴다
    if not hasattr(aruco, dictionary_name):
        raise ValueError(f"지원하지 않는 dictionary 이름입니다: {dictionary_name}")
    return aruco.getPredefinedDictionary(getattr(aruco, dictionary_name))


def cells_per_side(dictionary_name, border_bits=DEFAULT_BORDER_BITS):
    """마커 한 변의 칸 수. 4x4 사전에 테두리 1칸이면 4 + 2 = 6칸."""
    return get_dictionary(dictionary_name).markerSize + 2 * border_bits


def dictionary_size(dictionary_name):
    """사전에 든 마커 개수. DICT_4X4_50이면 50이고, 쓸 수 있는 ID는 0~49다."""
    return get_dictionary(dictionary_name).bytesList.shape[0]


# ---------------- 마커 그리기 ----------------
def generate_aruco_marker(dictionary_name, marker_id, marker_px, border_bits=DEFAULT_BORDER_BITS):
    """마커 한 장을 marker_px × marker_px 흑백 그림으로 만든다 (강의 함수와 같음).

    [호출] create_aruco_print_sheet(), marker_compare.py의 비교 카드
    [인자] dictionary_name: 'DICT_4X4_50'처럼 cv2.aruco의 이름 그대로
           marker_id: 사전 안의 번호. marker_px: 검은 바깥 사각형 한 변의 화소 수
    [반환] PIL RGB 그림 (용지에 붙이기 좋게 RGB로 바꿈)
    [!] OpenCV 4.7부터 drawMarker가 generateImageMarker로 이름이 바뀌었다. 노트북 4.5.4는 drawMarker 쪽을 탄다.
    """
    aruco = cv2.aruco
    dictionary = get_dictionary(dictionary_name)

    if hasattr(aruco, "generateImageMarker"):            # OpenCV 4.7 이상
        marker_img = aruco.generateImageMarker(dictionary, marker_id, marker_px, borderBits=border_bits)
    elif hasattr(aruco, "drawMarker"):                   # OpenCV 4.6 이하 (노트북 4.5.4)
        marker_img = np.zeros((marker_px, marker_px), dtype=np.uint8)
        aruco.drawMarker(dictionary, marker_id, marker_px, marker_img, border_bits)
    else:
        raise RuntimeError("cv2.aruco.generateImageMarker 또는 drawMarker를 찾을 수 없습니다.")

    # Image.fromarray: numpy 배열을 PIL 그림으로 바꾼다
    return Image.fromarray(marker_img).convert("RGB")


def load_font(size_px):
    """글자용 글꼴. DejaVuSans가 없으면 PIL 기본 글꼴(작음)을 쓴다.

    [주의] DejaVuSans에는 한글이 없어서 용지 글자는 영어로 쓴다.
    """
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size_px)
    except OSError:                       # 글꼴 파일이 없을 때만 (강의는 모든 예외를 삼켰다)
        return ImageFont.load_default()


def fit_font(draw, text, max_w_px, size_px):
    """text가 max_w_px 너비 안에 들어갈 때까지 글자 크기를 줄인 글꼴을 돌려준다 (작은 마커의 글자가 겹치지 않게)."""
    font = load_font(size_px)
    # textlength: 글자를 그렸을 때의 너비(화소). Pillow 8 이상에 있다 (노트북 apt Pillow 9.0)
    while size_px > 8 and hasattr(draw, "textlength") and draw.textlength(text, font=font) > max_w_px:
        size_px = int(size_px * 0.9)
        font = load_font(size_px)
    return font


def draw_cut_ticks(draw, x0, y0, x1, y1, tick_px, width_px):
    """자를 사각형 (x0, y0)-(x1, y1)의 네 모서리에 바깥쪽으로 'ㄱ'자 표시를 그린다.

    [!] 획은 사각형 바깥으로만 뻗는다. 안쪽(흰 여백)에 선이 들어가면 검출을 방해할 수 있다.
        네 모서리를 이은 선을 따라 자르면 마커 둘레에 흰 여백이 칸 하나 남는다.
    """
    if tick_px <= 0:
        return
    c = (GUIDE_GRAY,) * 3
    for (cx, cy, sx, sy) in ((x0, y0, -1, -1), (x1, y0, 1, -1), (x1, y1, 1, 1), (x0, y1, -1, 1)):
        draw.line([(cx, cy), (cx + sx * tick_px, cy)], fill=c, width=width_px)   # 가로 획
        draw.line([(cx, cy), (cx, cy + sy * tick_px)], fill=c, width=width_px)   # 세로 획


def draw_scale_bar(draw, page_w_px, page_h_px, margin_px, dpi, font, note=""):
    """용지 아래쪽에 100 mm 눈금자를 그린다. 10 mm마다 짧은 눈금, 양 끝과 50 mm는 긴 눈금.

    [호출] create_aruco_print_sheet(), marker_compare.py의 비교 카드
    [사용] 인쇄한 뒤 자로 양 끝 긴 눈금 사이를 재서 100 ± 0.5 mm면 배율이 맞다.
    """
    c = (GUIDE_GRAY - 60,) * 3                             # 눈금자는 조금 더 진하게 (자로 읽기 쉽게)
    x0 = margin_px
    y = page_h_px - margin_px - mm_to_px(4, dpi)
    x1 = x0 + mm_to_px(SCALE_BAR_MM, dpi)
    w = max(1, mm_to_px(0.25, dpi))
    draw.line([(x0, y), (x1, y)], fill=c, width=w)
    for k in range(int(SCALE_BAR_MM // 10) + 1):
        x = x0 + mm_to_px(10 * k, dpi)
        h = mm_to_px(4 if k in (0, 5, int(SCALE_BAR_MM // 10)) else 2, dpi)
        draw.line([(x, y - h), (x, y)], fill=c, width=w)
    draw.text((x1 + mm_to_px(4, dpi), y - mm_to_px(4, dpi)), f"{SCALE_BAR_MM:.0f} mm (print at 100%)", fill=c, font=font)
    if note:                                               # 무엇을 인쇄한 용지인지 눈금자 아래에 적는다
        draw.text((x0, y + mm_to_px(1.5, dpi)), note, fill=c, font=font)


# ---------------- 확인 ----------------
def detect_markers(gray, dictionary_name, refine="none"):
    """흑백 그림에서 ArUco 마커를 찾는다. OpenCV 4.5(옛 함수)와 4.7 이상(ArucoDetector) 둘 다 된다.

    [호출] check_page(), marker_compare.py
    [인자] refine: 'none'(OpenCV 기본, 모서리가 정수 화소), 'subpix'(모서리 둘레 밝기로 화소보다 잘게 다듬음),
                   'contour'(변을 따라 직선을 맞춰 다듬음)
    [반환] (corners, ids). corners는 마커마다 (1, 4, 2) 배열(왼쪽 위부터 시계 방향), ids는 (N, 1) 또는 None
    """
    aruco = cv2.aruco
    d = get_dictionary(dictionary_name)
    if hasattr(aruco, "ArucoDetector"):                    # OpenCV 4.7 이상
        params = aruco.DetectorParameters()
    else:                                                  # 노트북 4.5.4
        params = aruco.DetectorParameters_create()
    if refine == "subpix":
        params.cornerRefinementMethod = aruco.CORNER_REFINE_SUBPIX
    elif refine == "contour":
        params.cornerRefinementMethod = aruco.CORNER_REFINE_CONTOUR
    if hasattr(aruco, "ArucoDetector"):
        corners, ids, _ = aruco.ArucoDetector(d, params).detectMarkers(gray)
    else:
        corners, ids, _ = aruco.detectMarkers(gray, d, parameters=params)
    return corners, ids


def side_px(corner):
    """마커 모서리 4점에서 네 변 길이의 평균(화소)."""
    p = np.asarray(corner, dtype=float).reshape(4, 2)
    return float(np.mean([np.linalg.norm(p[k] - p[k - 1]) for k in range(4)]))


def check_page(page, dictionary_name, dpi, expected):
    """저장한 그림을 OpenCV로 다시 읽어 ID와 한 변 길이를 확인한다 (매뉴얼 0.6 확인 코드와 같은 일).

    [인자] page: PIL 그림. expected: {마커 ID: 한 변 mm}
    [반환] 모두 찾고 크기가 CHECK_TOL_MM 안이면 True
    """
    gray = np.array(page.convert("L"))                     # PIL → numpy 흑백 배열
    corners, ids = detect_markers(gray, dictionary_name)
    found = {} if ids is None else {int(i): side_px(c) / dpi * 25.4 for c, i in zip(corners, ids.ravel())}
    ok = sorted(found) == sorted(expected)
    print(f"[확인] 찾은 ID: {sorted(found)}  (기대 {sorted(expected)})")
    for mid in sorted(expected):
        if mid in found:
            diff = found[mid] - expected[mid]
            good = abs(diff) <= CHECK_TOL_MM
            ok = ok and good
            print(f"[확인] ID {mid}  한 변 {found[mid]:.2f} mm (기대 {expected[mid]:.1f} ± {CHECK_TOL_MM})"
                  f"  {'맞음' if good else '다름'}")
    print(f"[확인] {'통과' if ok else '실패: 인쇄하지 말고 옵션을 다시 보세요'}")
    return ok


# ---------------- A4 한 장 만들기 ----------------    (D08 6절, 매뉴얼 0.6)
def create_aruco_print_sheet(
    output_path,
    dictionary_name=DEFAULT_DICT,
    start_id=10,
    count=2,
    marker_size_mm=30.0,
    margin_mm=DEFAULT_MARGIN_MM,
    gap_mm=None,
    dpi=DEFAULT_DPI,
    border_bits=DEFAULT_BORDER_BITS,
    show_id=False,
    cut_marks=True,
    scale_bar=True,
    check=True,
):
    """A4 한 장에 start_id부터 count개의 마커를 왼쪽 위부터 격자로 놓고 저장한다.

    [호출] main()
    [인자] gap_mm: 마커 사이 간격. None이면 칸 GAP_CELLS개 (30 mm 마커면 15 mm)
           show_id: 마커 아래 흰 여백 바깥에 'DICT / ID / mm' 글자를 찍는다 (자르면 떨어져 나간다)
           cut_marks, scale_bar: 자를 자리 표시, 100 mm 눈금자를 그린다
           check: 저장 뒤 검출 확인을 한다
    [반환] check를 했으면 그 결과(True/False), 안 했으면 True
    [예외] ValueError: 확장자, 사전 이름, ID 범위가 틀림
    [주의] ID는 start_id부터 연속이다. ID 0과 10처럼 떨어진 ID는 따로 실행한다.
    """
    # 1) 입력 검사: 그리기 전에 한다 (강의는 다 그린 뒤 저장할 때 확장자를 봤다)
    ext = os.path.splitext(output_path)[1].lower()
    if ext not in (".pdf", ".png", ".jpg", ".jpeg"):
        raise ValueError("출력 파일 확장자는 .pdf, .png, .jpg 중 하나를 사용하세요.")
    n_dict = dictionary_size(dictionary_name)
    if start_id < 0 or start_id + count > n_dict:
        raise ValueError(f"{dictionary_name}의 ID는 0~{n_dict - 1}입니다 (요청 {start_id}~{start_id + count - 1}).")

    # 2) 크기 계산 (화소)
    cells = cells_per_side(dictionary_name, border_bits)
    cell_mm = marker_size_mm / cells
    if gap_mm is None:
        gap_mm = GAP_CELLS * cell_mm
    quiet_mm = QUIET_CELLS * cell_mm
    if gap_mm < 2 * quiet_mm:
        print(f"[경고] 간격 {gap_mm:.1f} mm는 흰 여백 2칸({2 * quiet_mm:.1f} mm)보다 작습니다. 자르면 여백이 모자랍니다.")

    page_w_px = mm_to_px(A4_WIDTH_MM, dpi)
    page_h_px = mm_to_px(A4_HEIGHT_MM, dpi)
    margin_px = mm_to_px(margin_mm, dpi)
    gap_px = mm_to_px(gap_mm, dpi)
    marker_px = mm_to_px(marker_size_mm, dpi)
    quiet_px = mm_to_px(quiet_mm, dpi)
    label_h_px = mm_to_px(LABEL_MM + 2.0, dpi) if show_id else 0
    bottom_px = mm_to_px(SCALE_BAR_AREA_MM, dpi) if scale_bar else 0

    # 칸 하나(마커 + 간격)의 크기. 글자를 켜면 그 높이만큼 세로 칸이 커진다
    cell_w_px = marker_px + gap_px
    cell_h_px = marker_px + label_h_px + gap_px
    # 첫 마커는 여백 + 흰 여백 안쪽에서 시작한다 (자를 자리 표시가 용지 여백 안에 들어오게)
    usable_w_px = page_w_px - 2 * margin_px - 2 * quiet_px + gap_px
    usable_h_px = page_h_px - 2 * margin_px - 2 * quiet_px - bottom_px + gap_px

    # // 는 나눈 몫(정수). max(1, …)로 적어도 한 줄, 한 칸은 놓는다
    cols = max(1, usable_w_px // cell_w_px)
    rows = max(1, usable_h_px // cell_h_px)
    max_markers_per_page = cols * rows
    if count > max_markers_per_page:
        print(f"[경고] 현재 설정에서는 A4 한 장에 {max_markers_per_page}개만 들어갑니다.")
        print(f"[정보] 요청 개수 {count}개 중 {max_markers_per_page}개만 생성합니다.")
        count = max_markers_per_page

    # 3) 용지에 마커, 자를 자리 표시, 글자를 놓는다
    page = Image.new("RGB", (page_w_px, page_h_px), "white")
    draw = ImageDraw.Draw(page)
    tick_px = max(0, min(mm_to_px(CUT_TICK_MM, dpi), (gap_px - 2 * quiet_px) // 2 - 2))   # 옆 마커 여백에 닿지 않게
    tick_w = max(1, mm_to_px(0.2, dpi))
    expected = {}

    for i in range(count):
        marker_id = start_id + i
        row, col = divmod(i, cols)                        # divmod(a, b) = (a // b, a % b)
        x = margin_px + quiet_px + col * cell_w_px
        y = margin_px + quiet_px + row * cell_h_px

        marker = generate_aruco_marker(dictionary_name, marker_id, marker_px, border_bits)
        page.paste(marker, (x, y))
        expected[marker_id] = marker_size_mm

        if cut_marks:
            draw_cut_ticks(draw, x - quiet_px, y - quiet_px, x + marker_px + quiet_px, y + marker_px + quiet_px,
                           tick_px, tick_w)
        if show_id:
            # 글자는 흰 여백 바깥에 찍는다 (강의는 마커 아래 1.5 mm, 여백 안이었다).
            # 사전 이름은 눈금자 아래에 한 번만 적고, 여기에는 ID와 크기만 짧게 적는다
            text = f"ID {marker_id}  {marker_size_mm:g} mm"
            draw.text((x, y + marker_px + quiet_px + mm_to_px(1.0, dpi)), text, fill="black",
                      font=fit_font(draw, text, cell_w_px - mm_to_px(3.0, dpi), mm_to_px(LABEL_MM, dpi)))

    if scale_bar:
        note = f"{dictionary_name}  ID {start_id}-{start_id + count - 1}  {marker_size_mm:g} mm"
        draw_scale_bar(draw, page_w_px, page_h_px, margin_px, dpi, load_font(mm_to_px(3, dpi)), note)

    # 4) 저장
    # exist_ok=True: 폴더가 이미 있어도 오류를 내지 않는다. 'or "."'는 폴더 없이 파일 이름만 줬을 때
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    if ext == ".pdf":
        page.save(output_path, "PDF", resolution=dpi)    # resolution=dpi라야 PDF 용지가 A4(210 × 297 mm)로 맞는다
    else:
        page.save(output_path, dpi=(dpi, dpi))

    print(f"[완료] 저장됨: {output_path}")
    print(f"[설정] dictionary={dictionary_name}, start_id={start_id}, count={count}")
    print(f"[설정] marker_size={marker_size_mm:g}mm (그린 값 {marker_px * 25.4 / dpi:.2f} mm), "
          f"칸 {cell_mm:.2f} mm, 간격 {gap_mm:.1f} mm, dpi={dpi}, A4={A4_WIDTH_MM}x{A4_HEIGHT_MM}mm")

    # 5) 확인: 저장한 그림 그대로 OpenCV가 읽는지 본다
    return check_page(page, dictionary_name, dpi, expected) if check else True


# ---------------- 명령줄 ----------------
def default_output(dictionary_name, start_id, count, size_mm):
    """프리셋이 아닌 조합의 기본 저장 이름. 예: markers/aruco_4x4_id13_15mm.pdf"""
    short = dictionary_name.replace("DICT_", "").lower().rsplit("_", 1)[0]
    ids = f"id{start_id}" if count == 1 else f"id{start_id}-{start_id + count - 1}"
    return f"markers/aruco_{short}_{ids}_{size_mm:g}mm.pdf"


def main(argv=None):
    """옵션을 읽어 마커 용지를 만든다. [반환] 종료 코드 (0 통과, 1 확인 실패, 2 입력 오류)

    [!] 옵션을 직접 주면 프리셋 값보다 앞선다. ID·개수·크기를 하나도 안 주고 --preset도 없으면 box를 쓴다.
    """
    parser = argparse.ArgumentParser(description="A4 ArUco 마커 인쇄용 PDF/이미지 생성기 (우리 기본값, D08 6절)")
    parser.add_argument("--preset", choices=sorted(PRESETS), default=None,
                        help="ref: ID 0 40 mm / box: ID 10·11 30 mm / box15: ID 10·11 15 mm (default: box)")
    parser.add_argument("--output", default=None, help="출력 파일명 (default: 프리셋 이름 또는 내용으로 지음)")
    parser.add_argument("--dict", default=DEFAULT_DICT, help=f"ArUco dictionary 이름 (default: {DEFAULT_DICT})")
    # default=None: 사람이 옵션을 줬는지 알아보려고 비워 둔다. 안 줬으면 프리셋 값을 쓴다
    parser.add_argument("--start-id", type=int, default=None, help="시작 마커 ID (default: 프리셋)")
    parser.add_argument("--count", type=int, default=None, help="생성할 마커 개수 (default: 프리셋)")
    parser.add_argument("--size-mm", type=float, default=None, help="검은 사각형 한 변 mm (default: 프리셋)")
    parser.add_argument("--margin-mm", type=float, default=DEFAULT_MARGIN_MM, help="A4 여백 mm (default: 10)")
    parser.add_argument("--gap-mm", type=float, default=None, help=f"마커 간격 mm (default: 칸 {GAP_CELLS:g}개)")
    parser.add_argument("--dpi", type=int, default=DEFAULT_DPI, help="출력 DPI (default: 300)")
    parser.add_argument("--border-bits", type=int, default=DEFAULT_BORDER_BITS, help="검은 테두리 칸 수 (default: 1)")
    parser.add_argument("--label", action="store_true", help="흰 여백 바깥에 ID 글자를 찍는다 (default: 끔)")
    parser.add_argument("--no-label", action="store_true", help="강의 옵션. 기본이 이미 끔이라 있어도 없어도 같다")
    parser.add_argument("--no-cut-marks", action="store_true", help="자를 자리 표시를 그리지 않는다")
    parser.add_argument("--no-scale-bar", action="store_true", help="100 mm 눈금자를 그리지 않는다")
    parser.add_argument("--no-check", action="store_true", help="저장 뒤 검출 확인을 하지 않는다")
    args = parser.parse_args(argv)

    # 프리셋 고르기: --preset이 없고 ID·개수·크기도 안 줬으면 기본 프리셋
    use_preset = args.preset or (DEFAULT_PRESET if args.start_id is None and args.count is None
                                 and args.size_mm is None else None)
    # 프리셋 없이 일부 옵션만 줬으면 빠진 값은 기본 프리셋(box)에서 채운다. 예: --size-mm 15만 주면 ID 10, 11
    p_start, p_count, p_size, p_out = PRESETS[use_preset or DEFAULT_PRESET]
    p_out = p_out if use_preset else None
    start_id = p_start if args.start_id is None else args.start_id
    count = p_count if args.count is None else args.count
    size_mm = p_size if args.size_mm is None else args.size_mm
    # 옵션으로 하나라도 바꿨으면 프리셋 파일 이름 대신 내용으로 이름을 짓는다 (다른 마커를 같은 이름에 덮어쓰지 않게)
    changed = (args.start_id, args.count, args.size_mm) != (None, None, None) or args.dict != DEFAULT_DICT
    output = args.output or (p_out if (p_out and not changed) else default_output(args.dict, start_id, count, size_mm))

    try:
        ok = create_aruco_print_sheet(
            output_path=output,
            dictionary_name=args.dict,
            start_id=start_id,
            count=count,
            marker_size_mm=size_mm,
            margin_mm=args.margin_mm,
            gap_mm=args.gap_mm,
            dpi=args.dpi,
            border_bits=args.border_bits,
            show_id=args.label and not args.no_label,
            cut_marks=not args.no_cut_marks,
            scale_bar=not args.no_scale_bar,
            check=not args.no_check,
        )
    except ValueError as e:
        print(f"[오류] {e}")
        return 2
    return 0 if ok else 1


# 이 파일을 직접 실행할 때만 main()을 부른다. marker_compare.py가 import할 때는 부르지 않는다
if __name__ == "__main__":
    sys.exit(main())
