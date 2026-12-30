"""Local face location and head mattes; no recognition or identity embeddings."""
from pathlib import Path

import cv2
import numpy as np

from .openai_images import OpenAIImageError

MODEL_PATH = Path(__file__).with_name("assets") / "face_detection_yunet_2023mar.onnx"


def detect_faces(image):
    scale = min(1, 1280 / max(image.size))
    rgb = np.array(image.resize((round(image.width * scale), round(image.height * scale))))
    try:
        detector = cv2.FaceDetectorYN.create(str(MODEL_PATH), "", (rgb.shape[1], rgb.shape[0]), .8, .3, 5000)
        _, faces = detector.detect(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    except cv2.error as exc:
        raise OpenAIImageError("The local face alignment service is unavailable. No credit was deducted.") from exc
    if faces is None:
        return []
    result = []
    for row in faces:
        row = row.copy()
        row[:14] /= scale
        result.append(row)
    return result


def selected_face(image, box):
    left, top, right, bottom = box
    candidates = []
    for face in detect_faces(image):
        x, y, w, h = face[:4]
        overlap = max(0, min(right, x + w) - max(left, x)) * max(0, min(bottom, y + h) - max(top, y))
        if overlap / (w * h) >= .95:
            candidates.append(face)
    if len(candidates) != 1:
        raise ValueError("Select exactly one clear face, including the hair and chin. Try another photo if the face is obscured.")
    return candidates[0]


def head_matte(image, box, face):
    """Remove background around the selected head, preserving original RGB.

    GrabCut estimates only an alpha mask. The face core is forced opaque; no
    colour, skin detail or facial feature is synthesized or retouched.
    """
    left, top, right, bottom = box
    # A small context margin provides actual background samples for GrabCut.
    margin = max(8, round((right - left) * .12))
    extent = (max(0, left - margin), max(0, top - margin), min(image.width, right + margin), min(image.height, bottom + margin))
    rgb = np.array(image.crop(extent))
    height, width = rgb.shape[:2]
    mask = np.full((height, width), cv2.GC_PR_BGD, np.uint8)
    lx, ly, rx, by = left - extent[0], top - extent[1], right - extent[0], bottom - extent[1]
    mask[ly:by, lx:rx] = cv2.GC_PR_FGD
    mask[:2, :] = mask[-2:, :] = cv2.GC_BGD
    mask[:, :2] = mask[:, -2:] = cv2.GC_BGD
    # Protect skin and features inside the detected face, plus its eyes/glasses.
    fx, fy, fw, fh = face[:4]
    core = np.zeros((height, width), np.uint8)
    center = (round(fx + fw * .51 - extent[0]), round(fy + fh * .52 - extent[1]))
    axes = (max(1, round(fw * .45)), max(1, round(fh * .47)))
    cv2.ellipse(core, center, axes, 0, 0, 360, 255, -1)
    eyes = face[4:8].reshape(2, 2) - np.array(extent[:2])
    eye_distance = float(np.linalg.norm(eyes[0] - eyes[1]))
    for eye in eyes:
        cv2.ellipse(core, tuple(np.round(eye).astype(int)), (max(2, round(eye_distance * .5)), max(2, round(eye_distance * .27))), 0, 0, 360, 255, -1)
    selected = np.zeros_like(core)
    selected[ly:by, lx:rx] = 255
    core = cv2.bitwise_and(core, selected)
    mask[core == 255] = cv2.GC_FGD
    try:
        cv2.grabCut(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), mask, None, np.zeros((1, 65)), np.zeros((1, 65)), 5, cv2.GC_INIT_WITH_MASK)
    except cv2.error as exc:
        raise ValueError("Could not isolate this head. Mark the whole head with a little background around it, or choose a clearer portrait.") from exc
    matte = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    matte = cv2.bitwise_and(matte, selected)
    # Fill enclosed holes without extending the head silhouette into background.
    contours, _ = cv2.findContours(matte, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    matte[:] = 0
    cv2.drawContours(matte, contours, -1, 255, -1)
    matte[core == 255] = 255
    alpha = cv2.GaussianBlur(matte, (3, 3), .5)
    # A selection often ends part-way down the neck. Taper that edge below
    # the detected chin so it joins the generated collar without a hard line.
    fade_start = round(fy + fh * 1.06 - extent[1])
    if by > fade_start + 3:
        fade = np.clip((by - 1 - np.arange(height, dtype=np.float32)) / (by - fade_start), 0, 1)
        alpha = np.round(alpha * fade[:, None]).astype(np.uint8)
    alpha[core == 255] = 255
    full_alpha = np.zeros((image.height, image.width), np.uint8)
    full_alpha[extent[1]:extent[3], extent[0]:extent[2]] = alpha
    return full_alpha


def alignment_transform(source_face, target_face):
    """Use eye alignment for uniform scale/rotation; never warp facial shape."""
    source = source_face[4:14].reshape(5, 2)
    target = target_face[4:14].reshape(5, 2)
    a = source[1] - source[0]
    b = target[1] - target[0]
    denominator = float(np.dot(a, a))
    if denominator < 9:
        raise OpenAIImageError("This face is too small to align reliably. Choose a clearer portrait. No credit was deducted.")
    real = float(np.dot(a, b) / denominator)
    imag = float((a[0] * b[1] - a[1] * b[0]) / denominator)
    linear = np.array([[real, -imag], [imag, real]], dtype=np.float64)
    translation = target[0] - linear @ source[0]
    projected = source @ linear.T + translation
    errors = np.linalg.norm(projected - target, axis=1) / max(1, float(target_face[2]))
    if max(errors) > .28 or abs(np.degrees(np.arctan2(imag, real))) > 20:
        raise OpenAIImageError("The generated head pose does not fit your original photo. Try a photo with the requested angle. No credit was deducted.")
    return np.column_stack((linear, translation))
