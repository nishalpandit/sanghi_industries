"""Build masked poster edits and restore original, user-selected face pixels.

No face recognition or generative face replacement is used. Coordinates refer to
the EXIF-oriented upload, expressed as fractions of its width and height.
"""

import base64
import hashlib
import io
import json
import math
from itertools import permutations

import cv2
import numpy as np

from PIL import Image, ImageDraw

from .openai_images import OpenAIImageError
from .face_alignment import alignment_transform, detect_faces, head_matte, selected_face


class FaceSelectionError(ValueError):
    pass


def png_bytes(image):
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def image_data_url(image):
    return "data:image/png;base64," + base64.b64encode(png_bytes(image)).decode("ascii")


def parse_face_regions(raw, images):
    """Validate all client geometry before making a paid provider request."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError) as exc:
            raise FaceSelectionError("Invalid face selection. Mark the face again.") from exc
    if not isinstance(raw, list) or not 1 <= len(raw) <= 8:
        raise FaceSelectionError("Mark the main photo's face before generating. Select up to 8 faces.")
    result = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            raise FaceSelectionError("Invalid face selection.")
        index = item.get("reference_index")
        if type(index) is not int or not 0 <= index < len(images) or index in seen:
            raise FaceSelectionError("Each face must refer to a different attached photo.")
        seen.add(index)
        values = [item.get(key) for key in ("x", "y", "width", "height")]
        if any(type(value) not in (float, int) or not math.isfinite(value) for value in values):
            raise FaceSelectionError("Invalid face coordinates.")
        x, y, width, height = values
        if x < 0 or y < 0 or width <= 0 or height <= 0 or x + width > 1.000001 or y + height > 1.000001:
            raise FaceSelectionError("Keep the face selection inside the photo.")
        iw, ih = images[index].size
        box = (round(x * iw), round(y * ih), min(iw, round((x + width) * iw)), min(ih, round((y + height) * ih)))
        if box[2] - box[0] < 32 or box[3] - box[1] < 32:
            raise FaceSelectionError("The selected face is too small. Use a clearer photo and include the whole face.")
        result.append({"reference_index": index, "source_box": box})
    # First selected face is the main portrait. Other photos are references only
    # unless they also have a face selection.
    return result


class PreservedFacePoster:
    """Own the lossless source canvas, mask, and audit geometry for one request."""

    def __init__(self, images, regions, size):
        self.size = tuple(int(value) for value in size.split("x"))
        self.canvas = Image.new("RGB", self.size, (235, 233, 229))
        self.mask = Image.new("RGBA", self.size, (0, 0, 0, 0))
        self.regions = []
        self.originals = []
        cw, ch = self.size
        # Main portrait is on the right; the left is available for event copy.
        slots = [(int(cw * .51), int(ch * .28), int(cw * .46), int(ch * .68))]
        count = len(regions) - 1
        if count:
            gap = max(4, int(cw * .012))
            slot_width = min(int(cw * .19), (int(cw * .92) - gap * (count - 1)) // count)
            for i in range(count):
                slots.append((int(cw * .04) + i * (slot_width + gap), int(ch * .04), slot_width, int(ch * .21)))

        for selection, slot in zip(regions, slots):
            index = selection["reference_index"]
            image = images[index]
            try:
                source_face = selected_face(image, selection["source_box"])
                source_matte = head_matte(image, selection["source_box"], source_face)
            except ValueError as exc:
                raise FaceSelectionError(str(exc)) from exc
            self.originals.append((image, source_face, source_matte))
            left, top, right, bottom = selection["source_box"]
            fw, fh = right - left, bottom - top
            # Retain body context to help the editor join clothing to the head.
            crop_box = (
                max(0, left - round(fw * .9)), max(0, top - round(fh * .25)),
                min(image.width, right + round(fw * .9)), min(image.height, bottom + round(fh * 2.6)),
            )
            crop = image.crop(crop_box)
            sx, sy, sw, sh = slot
            scale = min(sw / crop.width, sh / crop.height)
            tw, th = max(1, round(crop.width * scale)), max(1, round(crop.height * scale))
            tile = crop.resize((tw, th), Image.Resampling.LANCZOS)
            dx, dy = sx + (sw - tw) // 2, sy + sh - th
            self.canvas.paste(tile, (dx, dy))
            # Map with the actual rounded resize ratios, not the nominal scale.
            tx, ty = tw / crop.width, th / crop.height
            box = (
                dx + round((left - crop_box[0]) * tx), dy + round((top - crop_box[1]) * ty),
                dx + round((right - crop_box[0]) * tx), dy + round((bottom - crop_box[1]) * ty),
            )
            if box[2] - box[0] < 12 or box[3] - box[1] < 12:
                raise FaceSelectionError("This photo would make the face too small on the poster. Choose a closer portrait.")
            ImageDraw.Draw(self.mask).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=(255, 255, 255, 255))
            self.regions.append({
                "reference_index": index,
                "source_box": list(selection["source_box"]),
                "poster_box": list(box),
                "prepared_box": list(box),
                "source_pixel_sha256": hashlib.sha256(self.canvas.crop(box).tobytes()).hexdigest(),
            })

    def instructions(self):
        boxes = "; ".join(f"photo {item['reference_index'] + 1}: {item['poster_box']}" for item in self.regions)
        return (
            "\nORIGINAL FACE COMPOSITION: Input image 1 is the prepared poster canvas, not an extra person. "
            "The remaining input images are the user's original uploads, in upload order (photo 1 is input image 2). "
            f"Locked face rectangles in canvas pixel coordinates [left, top, right, bottom]: {boxes}. "
            "Preserve the exact position, dimensions, head angle and identity of every locked face. "
            "Do not move, rotate, relight, beautify, redraw or cover these rectangles. "
            "The original selected pixels will be restored there after the edit. "
            "Build natural shoulders, appropriate clothing and body proportions around the existing heads. "
            "Replace the source photo backgrounds and compose a finished event flex with decorations and "
            "typography appropriate to the user's brief. Place the main message in the open left area. "
            "Do not add portraits of people from unselected reference photos or duplicate the main person. "
            "Only the selected portraits belong in the flex. Keep text, logos and ornaments clear of the locked faces. "
            "Adjust the surrounding scene to match the original face lighting, rather than changing the faces. "
            "Respect the full user brief and all applicable content policies."
        )

    def restore(self, generated_bytes):
        try:
            with Image.open(io.BytesIO(generated_bytes)) as generated:
                if generated.size != self.size:
                    raise OpenAIImageError("The provider returned a different canvas size. No credit was deducted; please retry.")
                result = generated.convert("RGB")
        except (OSError, ValueError) as exc:
            raise OpenAIImageError("The provider returned an unreadable poster. No credit was deducted.") from exc
        faces = detect_faces(result)
        if len(faces) != len(self.regions):
            raise OpenAIImageError(
                "The generated poster did not contain exactly the selected faces. "
                "Please retry with clearer portraits or a simpler layout. No credit was deducted."
            )

        def placement_cost(order):
            cost = 0
            for region, face in zip(self.regions, order):
                left, top, right, bottom = region["prepared_box"]
                center = np.array([(left + right) / 2, (top + bottom) / 2])
                target = face[:2] + face[2:4] / 2
                cost += float(np.linalg.norm((center - target) / np.array(self.size)))
                cost += .12 * abs(math.log(max(1, float(face[2] * face[3])) / ((right - left) * (bottom - top))))
            return cost

        order = min(permutations(faces), key=placement_cost)
        output = np.array(result)
        protected_so_far = np.zeros(output.shape[:2], dtype=bool)
        for region, original, target in zip(self.regions, self.originals, order):
            image, source_face, source_matte = original
            transform = alignment_transform(source_face, target)
            pixels = cv2.warpAffine(np.array(image), transform, self.size, flags=cv2.INTER_CUBIC)
            alpha = cv2.warpAffine(source_matte, transform, self.size, flags=cv2.INTER_LINEAR)
            protected = alpha == 255
            if np.count_nonzero(protected) < 100 or np.any(protected_so_far & (alpha > 0)):
                raise OpenAIImageError("The generated portraits overlap or are too small. No credit was deducted; please use a simpler layout.")
            weights = alpha[:, :, None].astype(np.float32) / 255
            output = np.round(output * (1 - weights) + pixels * weights).astype(np.uint8)
            # Exact integer copy inside the opaque matte prevents floating-point
            # blending from changing any original facial pixel.
            output[protected] = pixels[protected]
            protected_so_far |= protected
            x, y, w, h = cv2.boundingRect((alpha > 0).astype(np.uint8))
            box = [x, y, x + w, y + h]
            local_protected = Image.fromarray((protected[y:y + h, x:x + w] * 255).astype(np.uint8))
            region.update({
                "poster_box": box,
                "protected_mask_png": base64.b64encode(png_bytes(local_protected)).decode("ascii"),
                "source_pixel_sha256": hashlib.sha256(pixels[protected].tobytes()).hexdigest(),
                "protected_pixel_count": int(np.count_nonzero(protected)),
                "alignment": transform.tolist(),
            })

        for region in self.regions:
            left, top, right, bottom = region["poster_box"]
            mask = np.array(Image.open(io.BytesIO(base64.b64decode(region["protected_mask_png"])))) == 255
            digest = hashlib.sha256(output[top:bottom, left:right][mask].tobytes()).hexdigest()
            if digest != region["source_pixel_sha256"]:
                raise OpenAIImageError("Original face preservation failed. No credit was deducted.")
        return png_bytes(Image.fromarray(output))

    @property
    def metadata(self):
        return {"mode": "original_faces", "version": 2, "canvas_size": list(self.size), "faces": self.regions}
