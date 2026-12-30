"""Opt-in local browser/provider verification. Requires playwright in the venv.

Example (one real, billable provider request):
python scripts/verify_original_faces.py --live --source path/to/portrait.jpg \
    --face 25 10 40 30 --base-url http://127.0.0.1:8011

Creates an isolated local review account and leaves its generated poster saved
for inspection. Never point this helper at a production database.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Allow one billable provider request")
    parser.add_argument("--ui-only", action="store_true", help="Check browser controls without calling the provider")
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--face", nargs=4, type=float, required=True, metavar=("LEFT", "TOP", "WIDTH", "HEIGHT"))
    parser.add_argument("--base-url", default="http://127.0.0.1:8011")
    args = parser.parse_args()
    if not (args.live or args.ui_only) or not args.base_url.startswith("http://127.0.0.1:"):
        parser.error("Use --live or --ui-only and a local 127.0.0.1 development server only.")
    import django
    django.setup()
    from django.conf import settings
    from django.contrib.auth.models import User
    from django.test import Client
    from PIL import Image
    import base64
    import io
    import numpy as np
    from playwright.sync_api import sync_playwright
    from users.models import GeneratedPoster, Profile

    if getattr(settings, "MOCK_AI_GENERATION", False) or os.getenv("MOCK_AI_GENERATION", "").lower() in {"true", "1", "yes"}:
        raise RuntimeError("Disable mock generation for live verification.")
    user, created = User.objects.get_or_create(username="original-face-local-review")
    if created:
        user.set_unusable_password()
        user.save()
    profile, _ = Profile.objects.get_or_create(user=user, defaults={"mobile_number": "review-face-local"})
    subscription = profile.subscription
    subscription.plan_name = "Local review"
    subscription.is_active = True
    if created or (args.live and subscription.credits_available <= 0):
        subscription.credits_available = 3
    subscription.save()
    credits_before = subscription.credits_available
    before_count = GeneratedPoster.objects.filter(profile=profile).count()
    client = Client()
    client.force_login(user)
    cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
    output_dir = ROOT / "artifacts" / "face-preservation"
    output_dir.mkdir(parents=True, exist_ok=True)
    browser_errors = []
    source = str(args.source.resolve())
    result = {}
    with sync_playwright() as playwright:
        # Installed Chrome can be used without downloading a new test browser.
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 1100})
        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": args.base_url}])
        page = context.new_page()
        page.on("pageerror", lambda error: browser_errors.append(str(error)))
        response = page.goto(args.base_url + "/user-dashboard/ai-generation/")
        assert response.status == 200
        assert page.locator('#eventType').get_attribute('class') == 'form-select'
        assert page.locator('#uploadPreview').evaluate('(element) => getComputedStyle(element).maxHeight') == '420px'
        assert page.locator('a[href="/user-dashboard/ai-generation/"]').is_visible()
        asset = context.request.get(args.base_url + "/static/user_dashboard/face_references.js")
        assert asset.status == 200 and "FaceReferenceUploads" in asset.text()
        page.locator("#eventType").select_option("birthday")
        page.locator("#prompt").fill(
            'Make an elegant birthday flex. Use the selected original face and its exact head angle. '
            'Change the shirt to a well-fitted navy blue suit. Use a refined navy and gold celebration '
            'background, gentle warm highlights and generous spacing. The only poster text is "Happy Birthday". '
            'One person only; the other photos are reference angles of that same person.'
        )
        page.locator('[data-ratio="16:9"]').click()
        page.locator("#referenceImage").set_input_files([source] * 8)
        assert page.locator("#uploadPreview > div").count() == 8
        # Generation without a selection must open the editor, never call AI.
        page.locator("#generatePosterBtn").click()
        page.wait_for_function("document.getElementById('faceEditor').hidden === false")
        page.wait_for_function("window.faceReferenceUploads.image !== null")
        for field, value in zip(("faceX", "faceY", "faceW", "faceH"), args.face):
            page.locator("#" + field).fill(str(value))
        page.locator("#saveFaceSelection").click()
        assert page.locator("#faceEditor").is_hidden()
        assert page.get_by_text("Original face selected", exact=True).count() == 1
        page.screenshot(path=str(output_dir / "desktop-before.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.locator("#generatePosterBtn").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
        page.screenshot(path=str(output_dir / "mobile-before.png"), full_page=True)
        page.set_viewport_size({"width": 1440, "height": 1100})
        if args.ui_only:
            assert not browser_errors, browser_errors
            print("Desktop/mobile controls, 8 uploads, source selection and static assets passed; no provider call.")
            browser.close()
            return
        print("Browser controls, 8 uploads, face selection and responsive layout passed. Calling provider...", flush=True)
        with page.expect_response(lambda response: response.url.endswith("/ai-generation/generate/"), timeout=240000) as pending:
            page.locator("#generatePosterBtn").click()
        api = pending.value
        result = api.json()
        page.wait_for_function("!document.querySelector('.ai-spinner')")
        page.screenshot(path=str(output_dir / "desktop-result.png"), full_page=True)
        if result.get("success"):
            page.locator("#previewAiImage").wait_for(state="visible")
            download = context.request.get(args.base_url + result["download_url"])
            assert download.status == 200 and download.headers["content-type"] == "image/png"
            (output_dir / "downloaded-poster.png").write_bytes(download.body())
            page.get_by_role("link", name="My Designs", exact=True).click()
            page.wait_for_url("**/my-designs/")
            assert page.locator('img[src="' + result["image_url"] + '"]').count() >= 1
            page.screenshot(path=str(output_dir / "saved-designs.png"), full_page=True)
        browser.close()
    subscription.refresh_from_db()
    assert not browser_errors, browser_errors
    proof = {"response": result, "browser_errors": browser_errors, "credits_before": credits_before, "credits_after": subscription.credits_available}
    if result.get("success"):
        assert subscription.credits_available == credits_before - 1
        assert GeneratedPoster.objects.filter(profile=profile).count() == before_count + 1
        poster = GeneratedPoster.objects.get(pk=result["poster_id"], profile=profile)
        with Image.open(poster.image.path) as image:
            for face in poster.generation_metadata["faces"]:
                mask = np.array(Image.open(io.BytesIO(base64.b64decode(face["protected_mask_png"])))) == 255
                assert hashlib.sha256(np.array(image.crop(face["poster_box"]))[mask].tobytes()).hexdigest() == face["source_pixel_sha256"]
        proof.update({"poster_path": str(Path(poster.image.path).resolve()), "metadata": poster.generation_metadata, "face_pixels_verified": True})
    else:
        assert subscription.credits_available == credits_before
        assert GeneratedPoster.objects.filter(profile=profile).count() == before_count
        proof["face_pixels_verified"] = False
    (output_dir / "verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof, indent=2), flush=True)
    if not result.get("success"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
