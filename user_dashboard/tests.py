import base64
import json
import tempfile
from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from users.models import GeneratedPoster, Profile
from .openai_images import OpenAIImageError, OpenAISafetyError, generate_openai_image
from .views import OPENAI_IMAGE_SIZES, resolve_openai_image_size


@override_settings(
    OPENAI_API_KEY="test-key",
    OPENAI_IMAGE_MODEL="gpt-image-2.5-sunburst",
    OPENAI_IMAGE_QUALITY="high",
)
class OpenAIImageClientTests(TestCase):
    @patch("user_dashboard.openai_images.requests.post")
    def test_safety_rejection_keeps_request_id_without_inventing_reason(self, mock_post):
        mock_post.return_value = Mock(status_code=400, headers={"x-request-id": "req-test"})
        mock_post.return_value.json.return_value = {"error": {
            "code": "content_policy_violation", "message": "Request rejected."
        }}
        with self.assertRaises(OpenAISafetyError) as caught:
            generate_openai_image("spiderman", "1536x864")
        self.assertEqual(caught.exception.request_id, "req-test")
        self.assertNotIn("politicians", str(caught.exception))

    @patch("user_dashboard.openai_images.requests.post")
    def test_live_moderation_blocked_code_preserves_provider_explanation(self, mock_post):
        mock_post.return_value = Mock(status_code=400, headers={"x-request-id": "req-live"})
        mock_post.return_value.json.return_value = {"error": {
            "code": "moderation_blocked", "type": "image_generation_user_error",
            "message": "Your request was rejected by the safety system."
        }}
        with self.assertRaises(OpenAISafetyError) as caught:
            generate_openai_image("spiderman", "1536x864")
        self.assertEqual(caught.exception.request_id, "req-live")
        self.assertIn("Your request was rejected by the safety system.", str(caught.exception))

    @patch("user_dashboard.openai_images.requests.post")
    def test_other_provider_error_mentioning_policy_is_not_a_safety_rejection(self, mock_post):
        mock_post.return_value = Mock(status_code=403, headers={})
        mock_post.return_value.json.return_value = {"error": {
            "code": "permission_denied", "message": "Project content policy configuration unavailable."
        }}
        with self.assertRaises(OpenAIImageError) as caught:
            generate_openai_image("spiderman", "1536x864")
        self.assertNotIsInstance(caught.exception, OpenAISafetyError)

    @patch("user_dashboard.openai_images.requests.post")
    def test_generates_png_with_expected_openai_payload(self, mock_post):
        expected_image = b"generated-png-bytes"
        response = Mock(status_code=200)
        response.json.return_value = {
            "data": [{"b64_json": base64.b64encode(expected_image).decode("ascii")}]
        }
        mock_post.return_value = response

        result = generate_openai_image(
            prompt="A polished festival poster",
            size="864x1536",
            safety_identifier="hashed-user-id",
        )

        self.assertEqual(result, expected_image)
        _, kwargs = mock_post.call_args
        self.assertEqual(kwargs["json"]["model"], "gpt-image-2.5-sunburst")
        self.assertEqual(kwargs["json"]["size"], "864x1536")
        self.assertEqual(kwargs["json"]["quality"], "high")
        self.assertEqual(kwargs["json"]["output_format"], "png")
        self.assertEqual(kwargs["json"]["safety_identifier"], "hashed-user-id")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-key")

    @patch("user_dashboard.openai_images.requests.post")
    def test_reference_uses_edit_endpoint_with_real_image(self, mock_post):
        mock_post.return_value = Mock(status_code=200)
        mock_post.return_value.json.return_value = {"data": [{"b64_json": base64.b64encode(b"png").decode()}]}
        generate_openai_image("same face", "1024x1024", reference_image="data:image/jpeg;base64,YQ==")
        args, kwargs = mock_post.call_args
        self.assertEqual(args[0], "https://api.openai.com/v1/images/edits")
        self.assertEqual(kwargs["json"]["images"], [{"image_url": "data:image/jpeg;base64,YQ=="}])
        self.assertNotIn("input_fidelity", kwargs["json"])


@override_settings(
    OPENAI_API_KEY="test-key",
    OPENAI_IMAGE_MODEL="gpt-image-2.5-sunburst",
    OPENAI_IMAGE_QUALITY="high",
)
class AIGenerationViewTests(TestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        self.media_override = override_settings(MEDIA_ROOT=self.media_directory.name)
        self.media_override.enable()

        self.user = User.objects.create_user(username="poster-user", password="password")
        self.profile = Profile.objects.create(user=self.user, mobile_number="9876543210")
        self.subscription = self.profile.subscription
        self.subscription.plan_name = "Pro"
        self.subscription.credits_available = 2
        self.subscription.save()
        self.client.force_login(self.user)

    def tearDown(self):
        self.media_override.disable()
        self.media_directory.cleanup()

    def test_ai_generation_route_renders_openai_ui(self):
        response = self.client.get("/user-dashboard/ai-generation/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Create your poster")
        self.assertContains(response, "Generating with OpenAI...")
        self.assertContains(response, 'id="categoryPickerLabel">Category</label>')
        self.assertContains(response, 'id="categoryCardsTrack"')
        self.assertContains(response, 'data-category="birthday"')
        self.assertContains(response, 'data-category="political"')
        self.assertContains(response, 'data-category="business"')
        self.assertContains(response, 'id="eventType" name="event_type"')
        self.assertContains(response, "Choose a canvas")
        self.assertContains(response, 'id="aiGenerationNote"')
        self.assertContains(response, "Please select category")
        self.assertContains(response, "For a correct image, write these properly:")
        self.assertContains(response, "Don't change face with AI")
        self.assertContains(response, 'name="reference_images" multiple')
        self.assertNotContains(response, "For best face consistency")
        self.assertNotContains(response, "Add a clear face photo")
        self.assertContains(response, "864 × 1536 px")
        self.assertNotContains(response, 'id="styleInput"')
        self.assertNotContains(response, 'id="faceEditor"')
        self.assertNotContains(response, 'id="preserveFaces"')
        self.assertNotContains(response, 'Mark face')

    @patch('user_dashboard.views.generate_openai_image', return_value=b'png')
    def test_wallpaper_forwards_exact_prompt_without_unrelated_poster_rules(self, generate):
        prompt = 'create a mindblowing spiderman wallpaper'
        response = self.client.post('/user-dashboard/ai-generation/generate/', {'prompt': prompt, 'aspect_ratio': '9:16'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(generate.call_args.kwargs['prompt'], prompt)

    @patch("user_dashboard.views.generate_openai_image", return_value=b"exact-provider-bytes-12345")
    def test_multipart_reference_is_forwarded_and_poster_saved(self, mock_generate):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        output = io.BytesIO()
        Image.new("RGB", (48, 64), "red").save(output, format="PNG")
        response = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "my pic diwali poster gold happy diwali",
            "reference_image": SimpleUploadedFile("face.png", output.getvalue(), content_type="image/png"),
        })
        self.assertEqual(response.status_code, 200)
        kwargs = mock_generate.call_args.kwargs
        self.assertTrue(kwargs["reference_images"][0].startswith("data:image/jpeg;base64,"))
        self.assertEqual(len(kwargs["reference_images"]), 1)
        self.assertNotIn("mask_image", kwargs)
        self.assertIn("IDENTITY & LIKENESS", kwargs["prompt"])
        self.assertIn("NO CUTOUT OR COMPOSITING ARTIFACTS", kwargs["prompt"])
        self.assertIn("my pic diwali poster gold happy diwali", kwargs["prompt"])
        
        poster = GeneratedPoster.objects.filter(profile=self.profile).first()
        self.assertIsNotNone(poster)
        with poster.image.open("rb") as f:
            self.assertEqual(f.read(), b"exact-provider-bytes-12345")
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.credits_available, 1)

    @patch("user_dashboard.views.generate_openai_image", return_value=b"multi-ref-bytes")
    def test_multiple_references_keep_upload_order(self, mock_generate):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        files = []
        for color in ["red", "blue"]:
            output = io.BytesIO()
            Image.new("RGB", (48, 64), color).save(output, format="PNG")
            files.append(SimpleUploadedFile(color + ".png", output.getvalue(), content_type="image/png"))
        response = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "use image 1 person and image 2 background", "reference_images": files,
        })
        self.assertEqual(response.status_code, 200)
        refs = mock_generate.call_args.kwargs["reference_images"]
        self.assertEqual(len(refs), 2)
        self.assertNotEqual(refs[0], refs[1])
        self.assertNotIn("mask_image", mock_generate.call_args.kwargs)
        self.assertIn("GROUP PHOTOS & PEOPLE ASSIGNMENT", mock_generate.call_args.kwargs["prompt"])
        poster = GeneratedPoster.objects.filter(profile=self.profile).first()
        with poster.image.open("rb") as f:
            self.assertEqual(f.read(), b"multi-ref-bytes")

    @patch("user_dashboard.views.generate_openai_image", return_value=b"group-photo-poster-bytes")
    def test_group_photo_forwarded_directly_without_synthetic_mask(self, mock_generate):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        output = io.BytesIO()
        # Group photo (e.g. 3 people)
        Image.new("RGB", (800, 500), "teal").save(output, format="JPEG")
        response = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "create a birthday poster for our friend group",
            "event_type": "birthday",
            "reference_images": [SimpleUploadedFile("group.jpg", output.getvalue(), content_type="image/jpeg")],
        })
        self.assertEqual(response.status_code, 200)
        kwargs = mock_generate.call_args.kwargs
        self.assertEqual(len(kwargs["reference_images"]), 1)
        self.assertNotIn("mask_image", kwargs)
        self.assertIn("Never mix up heads, swap faces between people", kwargs["prompt"])
        self.assertIn("Do not paste rectangular photo patches", kwargs["prompt"])
        poster = GeneratedPoster.objects.filter(profile=self.profile).first()
        self.assertIsNotNone(poster)
        with poster.image.open("rb") as f:
            self.assertEqual(f.read(), b"group-photo-poster-bytes")

    @patch("user_dashboard.views.generate_openai_image", return_value=b"eight-ref-bytes")
    def test_up_to_eight_references_supported(self, mock_generate):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        files = []
        for i in range(8):
            output = io.BytesIO()
            Image.new("RGB", (64, 64), (i * 30, 100, 150)).save(output, format="PNG")
            files.append(SimpleUploadedFile(f"ref_{i}.png", output.getvalue(), content_type="image/png"))
        response = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "celebration flex with 8 team photos",
            "reference_images": files,
        })
        self.assertEqual(response.status_code, 200)
        refs = mock_generate.call_args.kwargs["reference_images"]
        self.assertEqual(len(refs), 8)
        self.assertNotIn("mask_image", mock_generate.call_args.kwargs)
        poster = GeneratedPoster.objects.filter(profile=self.profile).first()
        with poster.image.open("rb") as f:
            self.assertEqual(f.read(), b"eight-ref-bytes")

    @patch("user_dashboard.views.generate_openai_image")
    def test_too_many_references_rejected_without_provider_call(self, mock_generate):
        from django.core.files.uploadedfile import SimpleUploadedFile
        files = [SimpleUploadedFile(str(i) + ".png", b"image") for i in range(9)]
        response = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "poster", "reference_images": files,
        })
        self.assertEqual(response.status_code, 400)
        mock_generate.assert_not_called()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.credits_available, 2)

    @patch("user_dashboard.views.generate_openai_image")
    def test_invalid_reference_rejected_without_charge(self, mock_generate):
        from django.core.files.uploadedfile import SimpleUploadedFile
        response = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "my poster",
            "reference_image": SimpleUploadedFile("fake.png", b"not an image", content_type="image/png"),
        })
        self.assertEqual(response.status_code, 400)
        mock_generate.assert_not_called()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.credits_available, 2)

    def test_all_ratio_presets_meet_openai_size_constraints(self):
        for aspect_ratio, size in OPENAI_IMAGE_SIZES.items():
            with self.subTest(aspect_ratio=aspect_ratio):
                width, height = (int(value) for value in size.split("x"))
                self.assertEqual(width % 16, 0)
                self.assertEqual(height % 16, 0)
                self.assertGreaterEqual(width * height, 655_360)
                self.assertGreaterEqual(width / height, 1 / 3)
                self.assertLessEqual(width / height, 3)

        self.assertEqual(resolve_openai_image_size("unknown"), "1024x1024")

    @patch("user_dashboard.views.generate_openai_image", return_value=b"png-bytes")
    def test_success_saves_image_and_deducts_one_credit(self, mock_generate):
        response = self.client.post(
            "/user-dashboard/ai-generation/generate/",
            data=json.dumps({
                "prompt": "A modern Diwali sale poster",
                "aspect_ratio": "9:16",
                "color_theme": "#663399",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["credits_available"], 1)
        self.assertEqual(GeneratedPoster.objects.filter(profile=self.profile).count(), 1)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.credits_available, 1)
        self.assertEqual(mock_generate.call_args.kwargs["size"], "864x1536")
        self.assertIn("polished poster design", mock_generate.call_args.kwargs["prompt"])

        download = self.client.get(payload["download_url"])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], "image/png")

    @patch(
        "user_dashboard.views.generate_openai_image",
        side_effect=OpenAIImageError("provider unavailable"),
    )
    def test_openai_failure_does_not_deduct_credit(self, _mock_generate):
        response = self.client.post(
            "/user-dashboard/ai-generation/generate/",
            data=json.dumps({"prompt": "A professional launch poster"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 502)
        self.assertFalse(response.json()["success"])
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.credits_available, 2)
        self.assertFalse(GeneratedPoster.objects.filter(profile=self.profile).exists())

    @patch("user_dashboard.views.generate_openai_image", side_effect=OpenAISafetyError("Declined", "req-test"))
    def test_safety_failure_returns_request_id_without_charging(self, _mock_generate):
        response = self.client.post("/user-dashboard/ai-generation/generate/", {"prompt": "spiderman"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["request_id"], "req-test")
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.credits_available, 2)
        self.assertFalse(GeneratedPoster.objects.filter(profile=self.profile).exists())

class MyDesignsDeleteTests(TestCase):
    def setUp(self):
        from users.models import Profile, GeneratedPoster
        from django.contrib.auth.models import User
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.user = User.objects.create_user(username="9999999999", password="password")
        self.profile = Profile.objects.create(user=self.user, mobile_number="9999999999")
        if hasattr(self.profile, 'subscription') and self.profile.subscription:
            self.sub = self.profile.subscription
            self.sub.plan_name = "Pro"
            self.sub.credits_available = 5
            self.sub.save()

        self.client.force_login(self.user)
        self.poster = GeneratedPoster.objects.create(
            profile=self.profile,
            image=SimpleUploadedFile("my_design.png", b"sample-bytes", content_type="image/png")
        )

    def tearDown(self):
        if self.poster and self.poster.image:
            try:
                self.poster.image.delete(save=False)
            except Exception:
                pass

    def test_design_delete_via_ajax_returns_json(self):
        from users.models import GeneratedPoster
        resp = self.client.post(
            f"/user-dashboard/my-designs/delete/{self.poster.id}/",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ACCEPT="application/json"
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["design_id"], self.poster.id)
        self.assertFalse(GeneratedPoster.objects.filter(id=self.poster.id).exists())

    def test_design_delete_via_form_redirects(self):
        from users.models import GeneratedPoster
        resp = self.client.post(f"/user-dashboard/my-designs/delete/{self.poster.id}/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.url, "/user-dashboard/my-designs/")
        self.assertFalse(GeneratedPoster.objects.filter(id=self.poster.id).exists())

    def test_design_delete_nonexistent_returns_404_json(self):
        resp = self.client.post(
            "/user-dashboard/my-designs/delete/999999/",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ACCEPT="application/json"
        )
        self.assertEqual(resp.status_code, 404)
        data = resp.json()
        self.assertFalse(data["success"])


@override_settings(
    OPENAI_API_KEY="test-key",
    OPENAI_IMAGE_MODEL="gpt-image-2.5-sunburst",
    OPENAI_IMAGE_QUALITY="high",
)
class FlexRechargePlanTests(TestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        self.media_override = override_settings(MEDIA_ROOT=self.media_directory.name)
        self.media_override.enable()

        self.user = User.objects.create_user(username="flex-user", password="password")
        self.profile = Profile.objects.create(user=self.user, mobile_number="9123456789")
        self.sub = self.profile.subscription
        self.sub.plan_name = "Free"
        self.sub.credits_available = 0
        self.sub.flex_credits_available = 0
        self.sub.save()
        self.client.force_login(self.user)

    def tearDown(self):
        self.media_override.disable()
        self.media_directory.cleanup()

    def test_seeded_flex_recharge_plans_match_exact_pricing(self):
        from master.models import SubscriptionPlan
        flex_plans = list(
            SubscriptionPlan.objects.filter(plan_type="flex_recharge", is_active=True)
            .order_by("price")
            .values_list("price", "credits", "duration_days")
        )
        self.assertEqual(
            [(int(p), c, d) for p, c, d in flex_plans],
            [
                (49, 5, 0),
                (99, 10, 0),
                (199, 25, 0),
                (299, 50, 0),
                (499, 100, 0),
            ],
        )

    def test_manage_subscription_shows_separate_flex_and_subscription_sections(self):
        resp = self.client.get("/user-dashboard/profile/manage-subscription/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Flex Recharge Packs")
        self.assertContains(resp, "Flex Only · No Subscription Required")
        self.assertContains(resp, "₹49")
        self.assertContains(resp, "<strong>5</strong>")
        self.assertContains(resp, "Flex Images")
        self.assertContains(resp, "₹499")
        self.assertContains(resp, "<strong>100</strong>")
        self.assertContains(resp, "Normal Image Generations")

    def test_direct_select_blocks_paid_flex_recharge_without_razorpay(self):
        from master.models import SubscriptionPlan
        from users.models import Transaction
        entry_plan = SubscriptionPlan.objects.get(plan_type="flex_recharge", price=49)

        resp = self.client.post(f"/user-dashboard/profile/manage-subscription/select/{entry_plan.id}/")
        self.assertEqual(resp.status_code, 302)

        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan_name, "Free")
        self.assertIsNone(self.sub.end_date)
        self.assertEqual(self.sub.credits_available, 0)
        self.assertEqual(self.sub.flex_credits_available, 0)
        self.assertFalse(Transaction.objects.filter(profile=self.profile).exists())

    @patch("user_dashboard.views.generate_openai_image", return_value=b"flex-png-bytes")
    def test_flex_generation_works_without_subscription_and_uses_only_flex_credits(self, mock_generate):
        self.sub.plan_name = "Free"
        self.sub.credits_available = 0
        self.sub.flex_credits_available = 5
        self.sub.save()

        resp = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "Birthday flex banner",
            "event_type": "birthday",
            "generation_mode": "flex",
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["generation_mode"], "flex")
        self.assertEqual(data["flex_credits_available"], 4)
        self.assertEqual(data["credits_available"], 0)

        self.sub.refresh_from_db()
        self.assertEqual(self.sub.flex_credits_available, 4)
        self.assertEqual(self.sub.credits_available, 0)

    @patch("user_dashboard.views.generate_openai_image")
    def test_flex_and_normal_credits_are_strictly_isolated(self, mock_generate):
        # Has normal credits only -> flex mode must be blocked
        self.sub.credits_available = 5
        self.sub.flex_credits_available = 0
        self.sub.save()
        resp = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "Political flex",
            "generation_mode": "flex",
        })
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["error_code"], "flex_credits_exhausted")
        mock_generate.assert_not_called()

        # Has flex credits only -> normal mode must be blocked
        self.sub.credits_available = 0
        self.sub.flex_credits_available = 5
        self.sub.save()
        resp = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "Normal wallpaper",
            "generation_mode": "normal",
        })
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["error_code"], "normal_credits_exhausted")
        mock_generate.assert_not_called()

    def test_ai_generation_page_activates_flex_mode_from_query_param(self):
        resp = self.client.get("/user-dashboard/ai-generation/?mode=flex")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'name="generation_mode" id="generationModeInput" value="flex"')
        self.assertContains(resp, "Generate flex")
        self.assertContains(resp, "No credits available. Please recharge!")

    @patch("user_dashboard.views.generate_openai_image", return_value=b"flex-png-bytes")
    def test_flex_entry_pack_allows_five_images_then_blocks_with_recharge_message(self, mock_generate):
        self.sub.plan_name = "Free"
        self.sub.credits_available = 0
        self.sub.flex_credits_available = 5
        self.sub.save()

        for expected_remaining in (4, 3, 2, 1, 0):
            resp = self.client.post("/user-dashboard/ai-generation/generate/", {
                "prompt": f"Flex image {expected_remaining}",
                "generation_mode": "flex",
            })
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["flex_credits_available"], expected_remaining)

        sixth = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "Flex image 6",
            "generation_mode": "flex",
        })
        self.assertEqual(sixth.status_code, 403)
        data = sixth.json()
        self.assertEqual(data["error_code"], "flex_credits_exhausted")
        self.assertIn("No credits available. Please recharge!", data["message"])
        self.assertEqual(mock_generate.call_count, 5)


@override_settings(
    RAZORPAY_KEY_ID="rzp_test_key123",
    RAZORPAY_KEY_SECRET="test_secret_456",
    RAZORPAY_WEBHOOK_SECRET="webhook_secret_789",
    RAZORPAY_CURRENCY="INR",
)
class RazorpayPaymentTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="pay-user", email="pay@example.com", password="password")
        self.profile = Profile.objects.create(user=self.user, mobile_number="9876501234")
        self.sub = self.profile.subscription
        self.sub.plan_name = "Free"
        self.sub.credits_available = 0
        self.sub.flex_credits_available = 0
        self.sub.save()

        self.other_user = User.objects.create_user(username="other-user", password="password")
        self.other_profile = Profile.objects.create(user=self.other_user, mobile_number="9876509999")

        self.client.force_login(self.user)

    @staticmethod
    def _sign_checkout(order_id, payment_id, secret="test_secret_456"):
        import hashlib, hmac
        return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _sign_webhook(raw_bytes, secret="webhook_secret_789"):
        import hashlib, hmac
        return hmac.new(secret.encode(), raw_bytes, hashlib.sha256).hexdigest()

    @patch("users.payments.get_razorpay_client")
    def test_web_create_order_uses_server_price_and_creates_pending_tx(self, mock_get_client):
        from master.models import SubscriptionPlan
        from users.models import Transaction
        plan = SubscriptionPlan.objects.get(plan_type="flex_recharge", price=49)

        fake_client = Mock()
        fake_client.order.create.return_value = {"id": "order_flex_001"}
        mock_get_client.return_value = fake_client

        resp = self.client.post(f"/user-dashboard/profile/manage-subscription/razorpay/create-order/{plan.id}/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["order_id"], "order_flex_001")
        self.assertEqual(data["amount"], 4900)
        self.assertEqual(data["key_id"], "rzp_test_key123")
        self.assertNotIn("secret", json.dumps(data).lower())

        sent_data = fake_client.order.create.call_args.kwargs["data"]
        self.assertEqual(sent_data["amount"], 4900)
        self.assertEqual(sent_data["currency"], "INR")

        tx = Transaction.objects.get(razorpay_order_id="order_flex_001")
        self.assertEqual(tx.status, "pending")
        self.assertEqual(tx.transaction_type, "flex_recharge")
        self.assertEqual(tx.credits_granted, 5)
        self.assertEqual(tx.plan_id, plan.id)

    def test_web_verify_valid_signature_fulfills_flex_without_subscription(self):
        from master.models import SubscriptionPlan
        from users.models import Transaction
        plan = SubscriptionPlan.objects.get(plan_type="flex_recharge", price=49)
        tx = Transaction.objects.create(
            profile=self.profile, plan=plan, plan_name=plan.name,
            transaction_type="flex_recharge", amount=plan.price, credits_granted=plan.credits,
            status="pending", payment_method="razorpay_web", razorpay_order_id="order_flex_002",
        )
        sig = self._sign_checkout("order_flex_002", "pay_flex_002")

        resp = self.client.post(
            "/user-dashboard/profile/manage-subscription/razorpay/verify/",
            data=json.dumps({
                "razorpay_order_id": "order_flex_002",
                "razorpay_payment_id": "pay_flex_002",
                "razorpay_signature": sig,
            }),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertFalse(data["already_processed"])
        self.assertEqual(data["flex_credits_available"], 5)
        self.assertEqual(data["credits_available"], 0)

        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan_name, "Free")
        self.assertIsNone(self.sub.end_date)
        self.assertEqual(self.sub.flex_credits_available, 5)
        tx.refresh_from_db()
        self.assertEqual(tx.status, "completed")
        self.assertEqual(tx.razorpay_payment_id, "pay_flex_002")

        # Replay verify -> idempotent, must NOT double-credit
        replay = self.client.post(
            "/user-dashboard/profile/manage-subscription/razorpay/verify/",
            data=json.dumps({
                "razorpay_order_id": "order_flex_002",
                "razorpay_payment_id": "pay_flex_002",
                "razorpay_signature": sig,
            }),
            content_type="application/json",
        )
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["already_processed"])
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.flex_credits_available, 5)

    def test_web_verify_invalid_signature_and_wrong_owner_are_rejected(self):
        from master.models import SubscriptionPlan
        from users.models import Transaction
        plan = SubscriptionPlan.objects.get(plan_type="flex_recharge", price=49)
        tx = Transaction.objects.create(
            profile=self.profile, plan=plan, plan_name=plan.name,
            transaction_type="flex_recharge", amount=plan.price, credits_granted=plan.credits,
            status="pending", payment_method="razorpay_web", razorpay_order_id="order_flex_003",
        )

        # Invalid signature -> 400, marked failed, zero credits
        bad = self.client.post(
            "/user-dashboard/profile/manage-subscription/razorpay/verify/",
            data=json.dumps({
                "razorpay_order_id": "order_flex_003",
                "razorpay_payment_id": "pay_bad",
                "razorpay_signature": "invalid_sig",
            }),
            content_type="application/json",
        )
        self.assertEqual(bad.status_code, 400)
        tx.refresh_from_db()
        self.assertEqual(tx.status, "failed")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.flex_credits_available, 0)

        # Other user cannot verify owner's order
        self.client.force_login(self.other_user)
        good_sig = self._sign_checkout("order_flex_003", "pay_other")
        steal = self.client.post(
            "/user-dashboard/profile/manage-subscription/razorpay/verify/",
            data=json.dumps({
                "razorpay_order_id": "order_flex_003",
                "razorpay_payment_id": "pay_other",
                "razorpay_signature": good_sig,
            }),
            content_type="application/json",
        )
        self.assertEqual(steal.status_code, 404)

    def test_webhook_fulfills_once_and_rejects_bad_signature(self):
        from master.models import SubscriptionPlan
        from users.models import Transaction
        plan = SubscriptionPlan.objects.get(plan_type="flex_recharge", price=99)
        tx = Transaction.objects.create(
            profile=self.profile, plan=plan, plan_name=plan.name,
            transaction_type="flex_recharge", amount=plan.price, credits_granted=plan.credits,
            status="pending", payment_method="razorpay_api", razorpay_order_id="order_wh_001",
        )
        payload = json.dumps({
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_wh_001", "order_id": "order_wh_001"}}},
        }).encode("utf-8")

        # Bad signature rejected
        bad = self.client.post(
            "/api/users/payment/webhook/",
            data=payload,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="bad_signature",
        )
        self.assertEqual(bad.status_code, 400)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.flex_credits_available, 0)

        # Valid signature fulfills once
        good_sig = self._sign_webhook(payload)
        ok1 = self.client.post(
            "/api/users/payment/webhook/",
            data=payload,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=good_sig,
        )
        self.assertEqual(ok1.status_code, 200)
        self.assertTrue(ok1.json()["newly_fulfilled"])

        # Duplicate webhook -> no double-credit
        ok2 = self.client.post(
            "/api/users/payment/webhook/",
            data=payload,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=good_sig,
        )
        self.assertEqual(ok2.status_code, 200)
        self.assertFalse(ok2.json()["newly_fulfilled"])

        self.sub.refresh_from_db()
        self.assertEqual(self.sub.flex_credits_available, 10)
        self.assertEqual(self.sub.credits_available, 0)
        tx.refresh_from_db()
        self.assertEqual(tx.status, "completed")

    def test_subscription_webhook_updates_only_normal_wallet(self):
        from master.models import SubscriptionPlan
        from users.models import Transaction
        pro_plan, _ = SubscriptionPlan.objects.get_or_create(
            name="PRO",
            defaults={
                "plan_type": "subscription",
                "price": 900.00,
                "credits": 50,
                "duration_days": 30,
                "is_active": True,
            },
        )
        self.sub.flex_credits_available = 3
        self.sub.save()
        Transaction.objects.create(
            profile=self.profile, plan=pro_plan, plan_name=pro_plan.name,
            transaction_type="subscription", amount=pro_plan.price, credits_granted=pro_plan.credits,
            status="pending", payment_method="razorpay_api", razorpay_order_id="order_sub_001",
        )
        payload = json.dumps({
            "event": "order.paid",
            "payload": {"payment": {"entity": {"id": "pay_sub_001", "order_id": "order_sub_001"}}},
        }).encode("utf-8")
        resp = self.client.post(
            "/api/users/payment/webhook/",
            data=payload,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=self._sign_webhook(payload),
        )
        self.assertEqual(resp.status_code, 200)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan_name, pro_plan.name)
        self.assertEqual(self.sub.credits_available, pro_plan.credits)
        self.assertEqual(self.sub.flex_credits_available, 3)
        self.assertIsNotNone(self.sub.end_date)

    def test_api_check_subscription_and_locked_direct_endpoints(self):
        from rest_framework_simplejwt.tokens import RefreshToken
        from master.models import SubscriptionPlan
        token = str(RefreshToken.for_user(self.user).access_token)
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"}

        self.sub.flex_credits_available = 5
        self.sub.save()

        check_resp = self.client.get("/api/users/check-subscription/", **headers)
        self.assertEqual(check_resp.status_code, 200)
        data = check_resp.json()
        self.assertFalse(data["is_subscribed"])
        self.assertEqual(data["flex_credits_available"], 5)
        self.assertTrue(data["has_flex_credits"])

        # Legacy unverified payment endpoint is locked down
        legacy = self.client.post("/api/users/payment/", {"plan_id": 4, "amount": 49, "payment_mode": "upi"}, **headers)
        self.assertEqual(legacy.status_code, 410)

        # Direct subscription endpoint blocks paid plans
        paid = SubscriptionPlan.objects.get(plan_type="flex_recharge", price=49)
        direct = self.client.post("/api/users/subscription/", {"plan_id": paid.id}, **headers)
        self.assertEqual(direct.status_code, 402)
        self.assertEqual(direct.json()["error_code"], "payment_required")

    @patch("user_dashboard.views.generate_openai_image", return_value=b"flex-ok-bytes")
    def test_expired_subscription_clears_normal_credits_but_keeps_flex_credits(self, mock_generate):
        from datetime import timedelta
        from django.utils import timezone
        from users.models import CreditTransactionLedger

        self.sub.plan_name = "PRO"
        self.sub.credits_available = 41
        self.sub.flex_credits_available = 5
        self.sub.end_date = timezone.now() - timedelta(days=10)
        self.sub.is_active = True
        self.sub.save()

        # Visiting profile clears expired normal credits to 0 while keeping flex credits
        prof_resp = self.client.get("/user-dashboard/profile/")
        self.assertEqual(prof_resp.status_code, 200)
        self.assertContains(prof_resp, "0 Normal Credits")
        self.assertContains(prof_resp, "5 Flex Credits")

        self.sub.refresh_from_db()
        self.assertEqual(self.sub.credits_available, 0)
        self.assertEqual(self.sub.flex_credits_available, 5)
        ledger = CreditTransactionLedger.objects.filter(user=self.user).order_by("-timestamp").first()
        self.assertIsNotNone(ledger)
        self.assertEqual(ledger.amount_delta, -41)
        self.assertEqual(ledger.balance_after, 0)

        # Normal generation is blocked
        normal_resp = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "Normal poster",
            "generation_mode": "normal",
        })
        self.assertEqual(normal_resp.status_code, 403)
        self.assertEqual(normal_resp.json()["error_code"], "normal_credits_exhausted")

        # Flex generation still succeeds because Flex credits never expire
        flex_resp = self.client.post("/user-dashboard/ai-generation/generate/", {
            "prompt": "Flex banner",
            "generation_mode": "flex",
        })
        self.assertEqual(flex_resp.status_code, 200)
        self.assertEqual(flex_resp.json()["flex_credits_available"], 4)

    def test_subscription_expiring_in_few_hours_is_not_expired_early(self):
        from datetime import timedelta
        from django.utils import timezone
        self.sub.plan_name = "PRO"
        self.sub.credits_available = 10
        self.sub.end_date = timezone.now() + timedelta(hours=5)
        self.sub.save()
        self.assertFalse(self.sub.is_expired)
        self.assertEqual(self.sub.effective_credits_available, 10)


class LoginTermsConditionsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="9876543211", password="password")
        self.profile = Profile.objects.create(user=self.user, mobile_number="9876543211")

    def test_step2_renders_disabled_button_checkbox_and_bilingual_terms(self):
        self.client.post("/user-dashboard/login/", {
            "action": "send_otp",
            "identifier": "9876543211",
        })
        resp = self.client.get("/user-dashboard/login/?step=2")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="acceptTermsCheckbox"')
        self.assertContains(resp, 'id="verifyLoginBtn" class="btn-submit" disabled')
        self.assertContains(resp, "Terms &amp; Conditions")
        self.assertContains(resp, "हिंदी (Hindi)")
        self.assertContains(resp, "English")
        self.assertContains(resp, "किसी भी प्रकार का गलत फोटो")
        self.assertContains(resp, "no liability for any refund")

    def test_verify_otp_requires_terms_acceptance_server_side(self):
        self.client.post("/user-dashboard/login/", {
            "action": "send_otp",
            "identifier": "9876543211",
        })
        otp = self.client.session["testing_otp"]

        # Without checkbox -> blocked
        blocked = self.client.post("/user-dashboard/login/", {
            "action": "verify_otp",
            "otp": otp,
        })
        self.assertEqual(blocked.status_code, 200)
        self.assertContains(blocked, "Please read and accept the Terms")
        self.assertNotIn("_auth_user_id", self.client.session)

        # With checkbox -> logs in
        ok = self.client.post("/user-dashboard/login/", {
            "action": "verify_otp",
            "otp": otp,
            "accept_terms": "on",
        })
        self.assertEqual(ok.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)
