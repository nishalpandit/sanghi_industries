import base64
import hashlib
import io
import json
import tempfile
from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image, ImageDraw
import cv2
import numpy as np

from users.models import GeneratedPoster, Profile
from .face_preservation import FaceSelectionError, PreservedFacePoster, parse_face_regions, png_bytes
from .openai_images import OpenAIImageError, OpenAISafetyError, generate_openai_image


def portrait(color="orange"):
    image = Image.new("RGB", (400, 600), color)
    draw = ImageDraw.Draw(image)
    for x in range(100, 260, 4):
        draw.line((x, 60, x + 20, 240), fill=(x % 255, 80, 190), width=2)
    return image


def selection(index=0):
    return {"reference_index": index, "x": .25, "y": .1, "width": .4, "height": .3}


def mock_geometry(test):
    """Synthetic pictures have no real faces; supply explicit detector geometry.

    Production detector/segmentation are exercised by the opt-in live browser
    check. These tests isolate compositing, placement and transaction invariants.
    """
    def selected(_image, box):
        x, y, right, bottom = box
        w, h = right - x, bottom - y
        return np.array([x + .1*w, y + .2*h, .8*w, .75*h,
                         x + .3*w, y + .4*h, x + .65*w, y + .4*h,
                         x + .45*w, y + .6*h, x + .3*w, y + .8*h,
                         x + .65*w, y + .8*h, .99], dtype=np.float32)

    def matte(image, box, _face):
        result = np.zeros((image.height, image.width), np.uint8)
        x, y, right, bottom = box
        result[y:bottom, x:right] = 255
        return result

    init = PreservedFacePoster.__init__
    def remember(composition, *args, **kwargs):
        init(composition, *args, **kwargs)
        test.composition = composition

    def detected(_image):
        rows = []
        for region, original in zip(test.composition.regions, test.composition.originals):
            row = original[1].copy()
            x, y, right, bottom = region["source_box"]
            px, py, pr, pb = region["prepared_box"]
            sx, sy = (pr - px) / (right - x), (pb - py) / (bottom - y)
            row[:2] = (row[:2] - [x, y]) * [sx, sy] + [px, py]
            row[2:4] *= [sx, sy]
            row[4:14] = ((row[4:14].reshape(5, 2) - [x, y]) * [sx, sy] + [px, py]).flatten()
            rows.append(row)
        return rows

    for patcher in [patch('user_dashboard.face_preservation.selected_face', side_effect=selected),
                    patch('user_dashboard.face_preservation.head_matte', side_effect=matte),
                    patch.object(PreservedFacePoster, '__init__', new=remember),
                    patch('user_dashboard.face_preservation.detect_faces', side_effect=detected)]:
        patcher.start()
        test.addCleanup(patcher.stop)


def saved_face_digest(image, face):
    mask = np.array(Image.open(io.BytesIO(base64.b64decode(face["protected_mask_png"])))) == 255
    return hashlib.sha256(np.array(image.crop(face["poster_box"]))[mask].tobytes()).hexdigest()


class FaceCompositionTests(SimpleTestCase):
    def setUp(self):
        mock_geometry(self)

    def test_eight_people_keep_every_selected_pixel_and_leave_scene_editable(self):
        images = [portrait((index * 30, 120, 80)) for index in range(8)]
        regions = parse_face_regions([selection(index) for index in range(8)], images)
        composition = PreservedFacePoster(images, regions, "1536x864")
        output = Image.open(io.BytesIO(composition.restore(png_bytes(Image.new("RGB", composition.size, "blue")))))
        self.assertEqual(output.getpixel((0, 0)), (0, 0, 255))
        for region in composition.regions:
            box = region["poster_box"]
            self.assertEqual(saved_face_digest(output, region), region["source_pixel_sha256"])
            # Verify against the actual source image, not only a stored digest.
            pixels = cv2.warpAffine(np.array(images[region["reference_index"]]), np.array(region["alignment"]), composition.size, flags=cv2.INTER_CUBIC)
            local_mask = np.array(Image.open(io.BytesIO(base64.b64decode(region["protected_mask_png"])))) == 255
            x, y, right, bottom = box
            self.assertEqual(np.array(output.crop(box))[local_mask].tobytes(), pixels[y:bottom, x:right][local_mask].tobytes())
        self.assertEqual(composition.mask.getpixel((0, 0))[3], 0)

    def test_reference_photos_do_not_create_duplicate_portraits(self):
        images = [portrait() for _ in range(8)]
        composition = PreservedFacePoster(images, parse_face_regions([selection(5)], images), "864x1536")
        self.assertEqual(len(composition.regions), 1)
        self.assertEqual(composition.regions[0]["reference_index"], 5)

    def test_rejects_malformed_or_unsafe_geometry(self):
        cases = [None, "bad-json", {}, [], [selection(-1)], [selection(9)],
                 [selection(), selection()], [{**selection(), "x": float("nan")}],
                 [{**selection(), "x": True}], [{**selection(), "width": .9}],
                 [{**selection(), "width": .001}], [{**selection(), "reference_index": False}]]
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(FaceSelectionError):
                parse_face_regions(raw, [portrait()])

    def test_different_output_dimensions_fail_instead_of_misaligning_faces(self):
        composition = PreservedFacePoster([portrait()], parse_face_regions([selection()], [portrait()]), "1024x1024")
        with self.assertRaises(OpenAIImageError):
            composition.restore(png_bytes(Image.new("RGB", (512, 512))))
        with self.assertRaises(OpenAIImageError):
            composition.restore(b"invalid provider image")

    def test_moved_generated_head_is_aligned_instead_of_duplicated_at_old_position(self):
        composition = PreservedFacePoster([portrait()], parse_face_regions([selection()], [portrait()]), "1024x1024")
        target = composition.originals[0][1].copy()
        target[:2] = target[:2] * 1.2 + [150, 250]
        target[2:4] *= 1.2
        target[4:14] = (target[4:14].reshape(5, 2) * 1.2 + [150, 250]).flatten()
        with patch('user_dashboard.face_preservation.detect_faces', return_value=[target]):
            image = Image.open(io.BytesIO(composition.restore(png_bytes(Image.new('RGB', composition.size, 'blue')))))
        region = composition.regions[0]
        self.assertNotEqual(region['poster_box'], region['prepared_box'])
        old = region['prepared_box']
        self.assertEqual(image.getpixel(((old[0] + old[2]) // 2, (old[1] + old[3]) // 2)), (0, 0, 255))
        self.assertEqual(saved_face_digest(image, region), region['source_pixel_sha256'])

    def test_wrong_face_count_fails_before_compositing(self):
        composition = PreservedFacePoster([portrait()], parse_face_regions([selection()], [portrait()]), '1024x1024')
        with patch('user_dashboard.face_preservation.detect_faces', return_value=[]), self.assertRaises(OpenAIImageError):
            composition.restore(png_bytes(Image.new('RGB', composition.size)))


@override_settings(OPENAI_API_KEY="test-key", MOCK_AI_GENERATION=False)
class MaskedProviderTests(SimpleTestCase):
    @patch("user_dashboard.openai_images.requests.post")
    def test_mask_is_sent_as_json_reference_on_first_image(self, post):
        post.return_value = Mock(status_code=200)
        post.return_value.json.return_value = {"data": [{"b64_json": base64.b64encode(b"png").decode()}]}
        generate_openai_image("Keep original face", "1024x1024", reference_images=["canvas", "original"], mask_image="mask")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.openai.com/v1/images/edits")
        self.assertEqual(kwargs["json"]["images"][0], {"image_url": "canvas"})
        self.assertEqual(kwargs["json"]["mask"], {"image_url": "mask"})


class OriginalFaceGenerationTests(TestCase):
    def setUp(self):
        mock_geometry(self)
        self.media = tempfile.TemporaryDirectory()
        self.settings_override = override_settings(MEDIA_ROOT=self.media.name)
        self.settings_override.enable()
        self.user = User.objects.create_user(username="original-face-user")
        self.profile = Profile.objects.create(user=self.user, mobile_number="9111111111")
        self.subscription = self.profile.subscription
        self.subscription.credits_available = 3
        self.subscription.save()
        self.client.force_login(self.user)

    def tearDown(self):
        self.settings_override.disable()
        self.media.cleanup()

    def upload(self, index=0):
        return SimpleUploadedFile(f"portrait-{index}.png", png_bytes(portrait()), content_type="image/png")

    def data(self, count=1):
        return {
            "prompt": 'Happy Birthday "Ravi". Change shirt to a blue suit.',
            "event_type": "birthday", "aspect_ratio": "16:9",
            "reference_images": [self.upload(index) for index in range(count)],
            "face_regions": json.dumps([selection()]),
        }

    @patch("user_dashboard.views.generate_openai_image")
    def test_eight_references_save_original_face_hash_and_charge_once(self, generate):
        generate.return_value = png_bytes(Image.new("RGB", (1536, 864), "blue"))
        response = self.client.post("/user-dashboard/ai-generation/generate/", self.data(8))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["face_preservation"], {"enabled": True, "count": 1})
        self.assertEqual(len(generate.call_args.kwargs["reference_images"]), 9)
        self.assertTrue(generate.call_args.kwargs["mask_image"].startswith("data:image/png;base64,"))
        self.assertIn('Happy Birthday "Ravi"', generate.call_args.kwargs["prompt"])
        poster = GeneratedPoster.objects.get(pk=response.json()["poster_id"])
        self.assertEqual(poster.generation_metadata["event_type"], "birthday")
        with Image.open(poster.image.path) as saved:
            for face in poster.generation_metadata["faces"]:
                self.assertEqual(saved_face_digest(saved, face), face["source_pixel_sha256"])
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.credits_available, 2)
        download = self.client.get(response.json()["download_url"])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], "image/png")

    @patch("user_dashboard.views.generate_openai_image")
    def test_missing_selection_never_silently_redraws_face(self, generate):
        data = self.data()
        data.pop("face_regions")
        response = self.client.post("/user-dashboard/ai-generation/generate/", data)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error_code"], "face_selection_required")
        generate.assert_not_called()
        self.assert_no_charge_or_poster()

    @patch('user_dashboard.views.generate_openai_image')
    @patch('user_dashboard.face_preservation.selected_face', side_effect=ValueError('No clear face'))
    def test_unusable_source_is_rejected_before_paid_generation(self, _selected, generate):
        response = self.client.post('/user-dashboard/ai-generation/generate/', self.data())
        self.assertEqual(response.status_code, 400)
        generate.assert_not_called()
        self.assert_no_charge_or_poster()

    @patch('user_dashboard.views.generate_openai_image')
    def test_credit_used_by_another_request_cannot_be_spent_again(self, generate):
        def complete(**_kwargs):
            type(self.subscription).objects.filter(pk=self.subscription.pk).update(credits_available=0)
            return png_bytes(Image.new('RGB', (1536, 864), 'blue'))
        generate.side_effect = complete
        response = self.client.post('/user-dashboard/ai-generation/generate/', self.data())
        self.assertEqual(response.status_code, 502)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.credits_available, 0)
        self.assertFalse(GeneratedPoster.objects.filter(profile=self.profile).exists())

    @patch("user_dashboard.views.generate_openai_image")
    def test_provider_refusal_has_no_fallback_no_charge_and_no_saved_poster(self, generate):
        generate.side_effect = OpenAISafetyError("Declined", "req-test")
        response = self.client.post("/user-dashboard/ai-generation/generate/", self.data())
        self.assertEqual(response.status_code, 400)
        generate.assert_called_once()
        self.assert_no_charge_or_poster()

    @patch("user_dashboard.views.generate_openai_image")
    def test_bad_provider_image_is_not_saved_or_charged(self, generate):
        generate.return_value = b"not an image"
        response = self.client.post("/user-dashboard/ai-generation/generate/", self.data())
        self.assertEqual(response.status_code, 502)
        self.assert_no_charge_or_poster()

    @patch("user_dashboard.views.GeneratedPoster.save", side_effect=OSError("storage failure"))
    @patch("user_dashboard.views.generate_openai_image")
    def test_failed_database_save_rolls_back_credit_and_removes_file(self, generate, _save):
        from pathlib import Path
        generate.return_value = png_bytes(Image.new("RGB", (1536, 864), "blue"))
        response = self.client.post("/user-dashboard/ai-generation/generate/", self.data())
        self.assertEqual(response.status_code, 500)
        self.assert_no_charge_or_poster()
        self.assertEqual(list(Path(self.media.name).rglob("*.png")), [])

    @patch("user_dashboard.views.generate_openai_image")
    def test_exif_coordinates_match_browser_oriented_photo(self, generate):
        generate.return_value = png_bytes(Image.new("RGB", (1536, 864), "blue"))
        image = portrait()
        exif = image.getexif()
        exif[274] = 6
        output = io.BytesIO()
        image.save(output, format="JPEG", exif=exif)
        data = self.data()
        data["reference_images"] = [SimpleUploadedFile("rotated.jpg", output.getvalue(), content_type="image/jpeg")]
        response = self.client.post("/user-dashboard/ai-generation/generate/", data)
        self.assertEqual(response.status_code, 200, response.content)
        poster = GeneratedPoster.objects.get(pk=response.json()["poster_id"])
        self.assertEqual(poster.generation_metadata["faces"][0]["source_box"], [150, 40, 390, 160])

    def assert_no_charge_or_poster(self):
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.credits_available, 3)
        self.assertFalse(GeneratedPoster.objects.filter(profile=self.profile).exists())
