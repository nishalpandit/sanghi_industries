# Smart Flex

A Django web application for creating and downloading customized business marketing posters, banners, and promotional designs.

## Features

- Poster Generation: Generate custom posters and banners using templates or AI prompts.
- Brand Kit: Save business details, contact information, logos, and brand colors to apply to designs.
- Template Management: Browse and manage template categories for different business types and events.
- Admin Dashboard: Manage users, categories, templates, subscriptions, and platform activity.
- User Dashboard: View saved designs, update profile information, and manage subscription credits.
- Authentication: User login and registration with mobile verification.

## Tech Stack

- Python and Django
- Django REST Framework
- SQLite (Development)
- Pillow
- HTML, CSS, JavaScript

## Setup Instructions

1. Clone the repository:
   git clone https://github.com/nishalpandit/sanghi_industries.git
   cd sanghi_industries

2. Create and activate a virtual environment:
   python -m venv env
   .\env\Scripts\activate

3. Install dependencies:
   pip install -r requirements.txt

4. Set up environment variables:
   Copy .env.example to .env and configure your keys if using OpenAI generation.

5. Apply migrations:
   python manage.py migrate

6. Run the local development server:
   python manage.py runserver

## Reference-guided AI Poster Generation

Upload up to eight photos to guide poster generation. There are no manual face-cropping, bounding-box, or compositing controls; the system forwards normalized photos directly to OpenAI's image edits endpoint as identity references.

The entire poster—including people, faces, bodies, clothing, lighting, background, and typography—is generated together as a cohesive artwork. No synthetic face cutouts or pasted rectangular patches are composited onto the generated image.

Key capabilities:
- Support for up to 8 uploaded reference images (single portraits, group photos, products, logos).
- Prompt engineering instructs the AI model to preserve recognizable identities and keep each face associated with the correct body in group photos.
- Automatic credit accounting: exactly 1 credit is deducted per successful generation via an atomic database transaction. Failed or rejected requests never deduct credits.
- Provider safety rejections are handled transparently with provider request IDs, distinct from application errors.

### API Endpoint

`POST /user-dashboard/ai-generation/generate/`
- `prompt`: Text description of the poster.
- `aspect_ratio`: One of `1:1`, `9:16`, `16:9`, `4:5`, `3:4`, `A4`.
- `event_type`: Optional occasion (`birthday`, `wedding`, `festival`, `political`, `business`, `other`).
- `color_theme`: Optional custom RGB palette description.
- `reference_images`: Up to 8 uploaded files (repeated multipart key `reference_images` or `reference_image`).
  Limits: 10 MB per file, 30 MB total, JPEG/PNG/WebP, up to 25 megapixels per image.

Verification: `python manage.py test`.
