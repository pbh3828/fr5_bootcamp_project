#!/usr/bin/env python3
"""
==============================================================================
yolo_dataset.py  -  YOLO 학습 자료 준비 (분류 이름, 사진 모으기, 나누기, 검사)
==============================================================================
frame_capture.py 로 찍은 사진을 라벨링 도구에 넣을 수 있게 모으고, 라벨링이 끝난 사진과
라벨을 ultralytics 가 읽는 폴더 모양(images/train, images/val, labels/train, labels/val)과
data.yaml 로 만든다. YOLO 안내서(MakingRobot_YOLO_처음부터_안내_1129.md) 3 ~ 5절의 도구다.

[하위 명령]
  classes   products.yaml·boxes.yaml 에서 분류 이름 11개를 정해 classes.txt 와
            Label Studio 라벨 설정(label_studio.xml)을 쓴다
  gather    frame_capture 폴더 여러 개의 *_color.png 를 한 폴더로 모은다 (이름 겹침 없이)
  split     라벨링한 사진·라벨을 학습(train)·검증(val)으로 나누고 data.yaml 을 쓴다
  check     만든 자료 폴더를 다시 검사하고 분류마다 상자 수를 보여 준다
  selftest  임시 폴더에 가짜 자료를 만들어 classes·gather·split·check 를 돌려 본다

[사용]
  python3 yolo_dataset.py classes \
      --config-dir ~/makingrobot_main_project_03/src/kitting_bringup/config --out ~/yolo/classes
  python3 yolo_dataset.py gather ~/frames/2026-11-30 ~/frames/2026-12-01 --out ~/yolo/to_label
  python3 yolo_dataset.py split --images ~/yolo/export/images --labels ~/yolo/export/labels \
      --classes ~/yolo/export/classes.txt --out ~/yolo/kitting_dataset
  python3 yolo_dataset.py check ~/yolo/kitting_dataset
  python3 yolo_dataset.py selftest

[라벨 파일] 사진 하나에 같은 이름의 .txt 하나. 한 줄에 상자 하나:
  <분류 번호> <중심 x> <중심 y> <너비> <높이>      (네 값은 사진 너비·높이로 나눈 0 ~ 1)
  예: 0 0.512 0.430 0.081 0.094       상자가 없는 사진(배경)은 빈 .txt
[!] 분류 번호의 순서는 라벨링 도구가 내보낸 classes.txt 를 그대로 따른다. split 은 그 파일로
    data.yaml 의 names 를 쓰므로, 도구가 이름 순서를 바꿔 내보내도 번호와 이름이 어긋나지 않는다.
    kitting_vision 은 번호가 아니라 이름(1x1_yellow 등)으로 비교한다 (detector.py).
[주의] .txt 가 없는 사진은 '아직 라벨링 안 함'으로 보고 넣지 않는다 (개수를 알려 줌).
       상자가 없는 사진을 배경으로 넣으려면 빈 .txt 를 두면 된다.
[주의] 학습·검증을 사진 단위로 무작위로 나눈다 (--seed 로 같은 결과). 연속으로 찍은 거의 같은
       사진이 양쪽에 들어가면 검증 점수가 실제보다 좋게 나오므로, 검증 점수는 실물 그림자 기록과
       함께 본다 (안내서 7절).
[근거] D08 4.5 (YOLO, 제안, 학습용 15 ~ 20 % 따로 두기), D08 9.1 (실물 프레임 저장),
       B안 1 안내 3.1 (분류 11개: 품목 9 + box_BASIC, box_PREMIUM), 수업 22 (데이터셋 폴더 검사)
[!] kitting_vision 을 import 하지 않는다. Windows PC(라벨링·학습 PC)에서도 Python 과 PyYAML 만
    있으면 돈다. selftest 의 가짜 사진만 OpenCV 가 있으면 PNG 로, 없으면 빈 파일로 만든다.

[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  YOLO: 사진 한 장에서 물체 상자와 분류를 한 번에 찾는 학습 모델 이름 (You Only Look Once)
  ultralytics: YOLO 를 학습·추론하는 Python 패키지 이름
  train, val: 학습용, 검증용(validation) 사진 묶음. ultralytics 가 정한 폴더 이름
  data.yaml: ultralytics 가 읽는 자료 설명 파일 (path, train, val, names 키)
  Label Studio: 웹 브라우저에서 사진에 상자를 그리는 무료 라벨링 프로그램
  XML: 꺾쇠 태그로 쓰는 글자 형식 (Label Studio 라벨 설정이 이 형식)
  cv2: 영상 처리 패키지 OpenCV 의 Python 모듈 이름
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  dtype: 배열 칸의 자료형(data type). uint8 은 8비트 부호 없는 정수 (0~255)
  PNG, JPG: 사진 파일 형식
  argparse: 명령줄 인자(arguments)를 읽는 표준 모듈. argv 는 그 인자 목록
  shutil: 파일 복사·폴더 지우기 표준 모듈 (shell utilities)
  x, y: 사진 안 가로·세로 위치 (0 ~ 1 로 나눈 값)
==============================================================================
"""

from __future__ import annotations

import argparse
import os
import random
import shutil
import sys
import tempfile
from collections import Counter

import yaml

#: 사진으로 보는 확장자 (소문자)
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")
#: frame_capture 컬러 사진 이름의 끝
COLOR_SUFFIX = "_color.png"
#: frame_capture 기록 파일
CAPTURE_RECORD = "frames.yaml"
#: 상자 분류 이름의 앞부분 (kitting_vision detector.BOX_CLASS_PREFIX 와 같아야 함)
BOX_CLASS_PREFIX = "box_"
#: 분류마다 학습 상자가 이보다 적으면 경고 (제안)
FEW_BOXES = 20
#: 0 ~ 1 값을 검사할 때 허용하는 작은 넘침 (도구가 반올림해 1.0000001 을 쓰는 경우)
EDGE_TOLERANCE = 1e-3


# ---------------- classes ----------------
def class_names_from_config(config_dir: str) -> list[str]:
    """products.yaml 품목 코드(적힌 순서) + boxes.yaml 상자 종류(box_<종류>)."""
    with open(os.path.join(config_dir, "products.yaml"), encoding="utf-8") as file:
        products = (yaml.safe_load(file) or {}).get("products") or []
    with open(os.path.join(config_dir, "boxes.yaml"), encoding="utf-8") as file:
        boxes = (yaml.safe_load(file) or {}).get("boxes") or {}
    names = [str(product["item_code"]) for product in products]
    names += [f"{BOX_CLASS_PREFIX}{box_type}" for box_type in boxes]
    return names


def label_studio_config(names: list[str]) -> str:
    """Label Studio 의 Settings → Labeling Interface → Code 에 붙여 넣을 설정."""
    labels = "\n".join(f'    <Label value="{name}"/>' for name in names)
    return (
        "<View>\n"
        '  <Image name="image" value="$image"/>\n'
        '  <RectangleLabels name="label" toName="image">\n'
        f"{labels}\n"
        "  </RectangleLabels>\n"
        "</View>\n"
    )


def command_classes(arguments: argparse.Namespace) -> int:
    names = class_names_from_config(os.path.expanduser(arguments.config_dir))
    out = os.path.expanduser(arguments.out)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "classes.txt"), "w", encoding="utf-8") as file:
        file.write("\n".join(names) + "\n")
    with open(os.path.join(out, "label_studio.xml"), "w", encoding="utf-8") as file:
        file.write(label_studio_config(names))
    print(f"분류 {len(names)}개를 썼습니다: {out}/classes.txt, {out}/label_studio.xml")
    for index, name in enumerate(names):
        print(f"  {index:2d}  {name}")
    return 0


# ---------------- gather ----------------
def color_images_in_capture(folder: str) -> list[str]:
    """frame_capture 폴더 하나의 컬러 사진 파일 이름들. frames.yaml 이 있으면 그 순서."""
    record_path = os.path.join(folder, CAPTURE_RECORD)
    if os.path.isfile(record_path):
        with open(record_path, encoding="utf-8") as file:
            frames = (yaml.safe_load(file) or {}).get("frames") or []
        names = [str(frame["color_image"]) for frame in frames if frame.get("color_image")]
        return [name for name in names if os.path.isfile(os.path.join(folder, name))]
    return sorted(name for name in os.listdir(folder) if name.endswith(COLOR_SUFFIX))


def command_gather(arguments: argparse.Namespace) -> int:
    out = os.path.expanduser(arguments.out)
    os.makedirs(out, exist_ok=True)
    copied = skipped = 0
    for folder in arguments.folders:
        folder = os.path.expanduser(folder)
        # 폴더 이름(예: 2026-11-30)을 앞에 붙여 다른 날 같은 이름표_번호와 겹치지 않게 한다
        prefix = os.path.basename(os.path.normpath(folder))
        for name in color_images_in_capture(folder):
            target = os.path.join(out, f"{prefix}__{name[: -len(COLOR_SUFFIX)]}.png")
            if os.path.exists(target):
                skipped += 1
                continue
            shutil.copy2(os.path.join(folder, name), target)
            copied += 1
    print(f"사진 {copied}장을 모았습니다 (이미 있어 건너뜀 {skipped}장): {out}")
    return 0


# ---------------- split ----------------
def read_class_names(path: str) -> list[str]:
    """classes.txt (한 줄에 이름 하나, 빈 줄 무시)."""
    with open(path, encoding="utf-8") as file:
        return [line.strip() for line in file if line.strip()]


def check_label_file(path: str, class_count: int) -> tuple[list[int], list[str]]:
    """라벨 파일 하나를 검사한다.

    [반환] (줄마다 분류 번호, 문제 설명 목록). 문제가 없으면 두 번째가 빈 목록
    """
    class_ids, problems = [], []
    with open(path, encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            parts = line.split()
            if not parts:
                continue
            where = f"{os.path.basename(path)}:{line_number}"
            if len(parts) != 5:
                problems.append(f"{where} 숫자가 5개가 아님 ({len(parts)}개, 상자 형식만 받음)")
                continue
            try:
                class_id = int(parts[0])
                center_x, center_y, width, height = (float(part) for part in parts[1:])
            except ValueError:
                problems.append(f"{where} 숫자가 아님: {line.strip()}")
                continue
            if not 0 <= class_id < class_count:
                problems.append(f"{where} 분류 번호 {class_id} 가 0 ~ {class_count - 1} 밖")
            values = (center_x, center_y, width, height)
            if any(value < -EDGE_TOLERANCE or value > 1 + EDGE_TOLERANCE for value in values):
                problems.append(f"{where} 0 ~ 1 밖의 값: {line.strip()}")
            if width <= 0 or height <= 0:
                problems.append(f"{where} 너비·높이가 0 이하")
            class_ids.append(class_id)
    return class_ids, problems


def pair_images_and_labels(images_dir: str, labels_dir: str) -> tuple[list[tuple[str, str]], int]:
    """사진과 같은 이름의 .txt 짝 목록, 그리고 .txt 가 없는 사진 수.

    [!] Label Studio 는 올린 사진 이름 앞에 '8자리-' 를 붙이고(예: 1a2b3c4d-사진.png)
        라벨도 그 이름으로 내보낸다. 같은 이름이 없으면 '<아무 글자>-<사진 이름>.txt' 가
        딱 하나일 때 짝으로 본다. 그래서 사진 폴더로 3절의 to_label 폴더를 줘도 짝이 맞는다.
    """
    label_stems = {
        os.path.splitext(name)[0] for name in os.listdir(labels_dir) if name.endswith(".txt")
    }
    pairs, unlabeled = [], 0
    for name in sorted(os.listdir(images_dir)):
        stem, suffix = os.path.splitext(name)
        if suffix.lower() not in IMAGE_SUFFIXES:
            continue
        if stem not in label_stems:
            prefixed = [label for label in label_stems if label.endswith("-" + stem)]
            if len(prefixed) != 1:
                unlabeled += 1
                continue
            stem = prefixed[0]
        pairs.append((os.path.join(images_dir, name), os.path.join(labels_dir, stem + ".txt")))
    return pairs, unlabeled


def write_data_yaml(out: str, names: list[str]) -> str:
    """ultralytics 가 읽는 data.yaml 을 쓴다.

    [!] path 키를 일부러 적지 않는다. 없으면 ultralytics 가 data.yaml 이 있는 폴더를
        자료 폴더로 본다 (ultralytics 8.4.220 data/utils.py check_det_dataset 에서 확인).
        그래서 이 폴더를 통째로 Docker·Windows PC 로 옮겨도 고칠 것이 없다.
    """
    document = {"train": "images/train", "val": "images/val", "names": dict(enumerate(names))}
    path = os.path.join(out, "data.yaml")
    with open(path, "w", encoding="utf-8") as file:
        file.write("# yolo_dataset.py split 이 만든 파일. 학습: yolo detect train data=<이 파일>\n")
        file.write("# path 가 없으면 이 파일이 있는 폴더가 자료 폴더다 (폴더째 옮겨도 됨)\n")
        yaml.safe_dump(document, file, sort_keys=False, allow_unicode=True)
    return path


def command_split(arguments: argparse.Namespace) -> int:
    images_dir = os.path.expanduser(arguments.images)
    labels_dir = os.path.expanduser(arguments.labels)
    out = os.path.expanduser(arguments.out)
    names = read_class_names(os.path.expanduser(arguments.classes))
    pairs, unlabeled = pair_images_and_labels(images_dir, labels_dir)
    if len(pairs) < 2:
        print(f"[오류] 라벨이 있는 사진이 {len(pairs)}장입니다. 2장 이상 필요합니다")
        return 1
    problems = []
    for _, label_path in pairs:
        problems += check_label_file(label_path, len(names))[1]
    if problems:
        print(f"[오류] 라벨 문제 {len(problems)}개 (앞 20개):")
        for problem in problems[:20]:
            print(f"  {problem}")
        return 1
    if os.path.isdir(out) and os.listdir(out):
        if not arguments.overwrite:
            print(f"[오류] {out} 가 비어 있지 않습니다. 새 폴더를 주거나 --overwrite")
            return 1
        for part in ("images", "labels"):
            shutil.rmtree(os.path.join(out, part), ignore_errors=True)
    random.Random(arguments.seed).shuffle(pairs)
    validation_count = max(1, round(len(pairs) * arguments.val))
    splits = {"val": pairs[:validation_count], "train": pairs[validation_count:]}
    for split, members in splits.items():
        os.makedirs(os.path.join(out, "images", split), exist_ok=True)
        os.makedirs(os.path.join(out, "labels", split), exist_ok=True)
        for image_path, label_path in members:
            shutil.copy2(image_path, os.path.join(out, "images", split))
            # 라벨은 사진과 같은 이름으로 복사한다 (ultralytics 는 이름으로 짝을 찾는다)
            image_stem = os.path.splitext(os.path.basename(image_path))[0]
            shutil.copy2(label_path, os.path.join(out, "labels", split, image_stem + ".txt"))
    data_path = write_data_yaml(out, names)
    print(
        f"학습 {len(splits['train'])}장, 검증 {len(splits['val'])}장으로 나눴습니다 "
        f"(라벨 없는 사진 {unlabeled}장은 뺌): {data_path}"
    )
    return command_check(argparse.Namespace(dataset=out))


# ---------------- check ----------------
def command_check(arguments: argparse.Namespace) -> int:
    dataset = os.path.expanduser(arguments.dataset)
    data_path = os.path.join(dataset, "data.yaml")
    if not os.path.isfile(data_path):
        print(f"[오류] data.yaml 이 없습니다: {data_path}")
        return 1
    with open(data_path, encoding="utf-8") as file:
        document = yaml.safe_load(file) or {}
    names_field = document.get("names") or {}
    names = (
        [str(names_field[index]) for index in sorted(names_field)]
        if isinstance(names_field, dict)
        else [str(name) for name in names_field]
    )
    failed = False
    counts: dict[str, Counter[int]] = {}
    for split in ("train", "val"):
        images_dir = os.path.join(dataset, "images", split)
        labels_dir = os.path.join(dataset, "labels", split)
        if not os.path.isdir(images_dir) or not os.path.isdir(labels_dir):
            print(f"[오류] {split} 폴더가 없습니다 (images/{split}, labels/{split})")
            return 1
        pairs, unlabeled = pair_images_and_labels(images_dir, labels_dir)
        counter: Counter[int] = Counter()
        backgrounds = 0
        for _, label_path in pairs:
            class_ids, problems = check_label_file(label_path, len(names))
            for problem in problems:
                print(f"[오류] {split}: {problem}")
                failed = True
            backgrounds += 0 if class_ids else 1
            counter.update(class_ids)
        counts[split] = counter
        print(
            f"{split}: 사진 {len(pairs)}장 (상자 없는 배경 {backgrounds}장, 라벨 없는 사진 "
            f"{unlabeled}장), 상자 {sum(counter.values())}개"
        )
    print(f"{'번호':>4}  {'분류':<14} {'train':>6} {'val':>5}")
    for index, name in enumerate(names):
        train_count, validation_count = counts["train"][index], counts["val"][index]
        warning = ""
        if train_count < FEW_BOXES:
            warning += f"  학습 상자 {FEW_BOXES}개 미만"
        if validation_count == 0:
            warning += "  검증 상자 없음"
        print(f"{index:>4}  {name:<14} {train_count:>6} {validation_count:>5}{warning}")
    print("검사 실패" if failed else "검사 통과")
    return 1 if failed else 0


# ---------------- selftest ----------------
def _write_image(path: str) -> None:
    """가짜 사진. OpenCV 가 있으면 진짜 PNG, 없으면 빈 파일 (split·check 는 내용을 읽지 않음)."""
    try:
        import cv2
        import numpy as np

        cv2.imwrite(path, np.full((48, 64, 3), 128, dtype=np.uint8))
    except ImportError:
        open(path, "wb").close()


def command_selftest(arguments: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory() as root:
        config_dir = os.path.join(root, "config")
        os.makedirs(config_dir)
        with open(os.path.join(config_dir, "products.yaml"), "w", encoding="utf-8") as file:
            yaml.safe_dump(
                {"products": [{"item_code": "1x1_yellow"}, {"item_code": "2x2_red"}]}, file
            )
        with open(os.path.join(config_dir, "boxes.yaml"), "w", encoding="utf-8") as file:
            yaml.safe_dump({"boxes": {"BASIC": {}, "PREMIUM": {}}}, file)
        names = class_names_from_config(config_dir)
        assert names == ["1x1_yellow", "2x2_red", "box_BASIC", "box_PREMIUM"], names
        assert '<Label value="box_BASIC"/>' in label_studio_config(names)

        capture = os.path.join(root, "2026-11-30")
        os.makedirs(capture)
        frames = []
        for index in range(10):
            name = f"SLOT_VIEW_S1_{index:03d}"
            _write_image(os.path.join(capture, f"{name}_color.png"))
            frames.append({"name": name, "color_image": f"{name}_color.png"})
        with open(os.path.join(capture, CAPTURE_RECORD), "w", encoding="utf-8") as file:
            yaml.safe_dump({"frames": frames}, file)
        gathered = os.path.join(root, "to_label")
        command_gather(argparse.Namespace(folders=[capture], out=gathered))
        assert len(os.listdir(gathered)) == 10

        labels = os.path.join(root, "labels")
        os.makedirs(labels)
        for index, image_name in enumerate(sorted(os.listdir(gathered))):
            if index == 9:
                continue  # 라벨 안 한 사진 하나
            stem = os.path.splitext(image_name)[0]
            if index == 0:
                stem = "1a2b3c4d-" + stem  # Label Studio 가 붙이는 앞글자
            with open(os.path.join(labels, stem + ".txt"), "w", encoding="utf-8") as file:
                if index != 8:  # 8번은 상자 없는 배경
                    file.write(f"{index % 2} 0.5 0.5 0.2 0.3\n2 0.25 0.25 0.1 0.1\n")
        classes_path = os.path.join(root, "classes.txt")
        with open(classes_path, "w", encoding="utf-8") as file:
            file.write("\n".join(names) + "\n")
        dataset = os.path.join(root, "dataset")
        result = command_split(
            argparse.Namespace(
                images=gathered,
                labels=labels,
                classes=classes_path,
                out=dataset,
                val=0.2,
                seed=0,
                overwrite=False,
            )
        )
        assert result == 0
        with open(os.path.join(dataset, "data.yaml"), encoding="utf-8") as file:
            document = yaml.safe_load(file)
        assert document["names"] == {
            0: "1x1_yellow",
            1: "2x2_red",
            2: "box_BASIC",
            3: "box_PREMIUM",
        }
        for split in ("train", "val"):
            image_stems = {
                os.path.splitext(name)[0]
                for name in os.listdir(os.path.join(dataset, "images", split))
            }
            label_stems = {
                os.path.splitext(name)[0]
                for name in os.listdir(os.path.join(dataset, "labels", split))
            }
            assert image_stems == label_stems, image_stems ^ label_stems
        train_count = len(os.listdir(os.path.join(dataset, "images", "train")))
        validation_count = len(os.listdir(os.path.join(dataset, "images", "val")))
        assert (train_count, validation_count) == (7, 2), (train_count, validation_count)

        # 틀린 라벨은 split 이 받지 않는다
        with open(
            os.path.join(labels, sorted(os.listdir(labels))[0]), "a", encoding="utf-8"
        ) as file:
            file.write("7 0.5 0.5 0.1 0.1\n")
        result = command_split(
            argparse.Namespace(
                images=gathered,
                labels=labels,
                classes=classes_path,
                out=os.path.join(root, "dataset2"),
                val=0.2,
                seed=0,
                overwrite=False,
            )
        )
        assert result == 1
    print("자체 점검 통과")
    return 0


# ---------------- 명령줄 ----------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="YOLO 학습 자료 준비 (kitting, 11-29)")
    commands = parser.add_subparsers(dest="command", required=True)

    classes = commands.add_parser("classes", help="분류 이름 11개와 Label Studio 설정 쓰기")
    classes.add_argument("--config-dir", required=True, help="kitting_bringup/config 폴더")
    classes.add_argument("--out", default=".", help="쓸 폴더 (default: 지금 폴더)")
    classes.set_defaults(handler=command_classes)

    gather = commands.add_parser("gather", help="frame_capture 폴더들의 컬러 사진 모으기")
    gather.add_argument("folders", nargs="+", help="frame_capture 저장 폴더 (여러 개)")
    gather.add_argument("--out", required=True, help="모을 폴더 (라벨링 도구에 넣을 사진)")
    gather.set_defaults(handler=command_gather)

    split = commands.add_parser("split", help="학습·검증으로 나누고 data.yaml 쓰기")
    split.add_argument("--images", required=True, help="라벨링한 사진 폴더")
    split.add_argument("--labels", required=True, help="라벨 .txt 폴더 (사진과 같은 이름)")
    split.add_argument("--classes", required=True, help="라벨링 도구가 내보낸 classes.txt")
    split.add_argument("--out", required=True, help="만들 자료 폴더")
    split.add_argument("--val", type=float, default=0.2, help="검증 비율 (default: 0.2)")
    split.add_argument("--seed", type=int, default=0, help="무작위 나누기 씨앗 (default: 0)")
    split.add_argument(
        "--overwrite", action="store_true", help="--out 안의 images·labels 다시 만들기"
    )
    split.set_defaults(handler=command_split)

    check = commands.add_parser("check", help="자료 폴더 검사")
    check.add_argument("dataset", help="split 이 만든 폴더 (data.yaml 이 있는 곳)")
    check.set_defaults(handler=command_check)

    selftest = commands.add_parser("selftest", help="가짜 자료로 자체 점검")
    selftest.set_defaults(handler=command_selftest)

    arguments = parser.parse_args(argv)
    return arguments.handler(arguments)


if __name__ == "__main__":
    sys.exit(main())
