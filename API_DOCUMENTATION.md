# Smart Flex — Mobile App API Documentation

**Base URL (Production):** `https://smartflexapp.com`  
**Base URL (Local):** `http://127.0.0.1:8000`

> **Note:** Every response below was captured directly from the live local database by hitting each endpoint. Mutating Razorpay test calls (`create-order`, `verify`, `webhook`) were executed inside a rolled-back database transaction so no live data was altered.

## Authentication

Pass the JWT access token in the header for protected endpoints:

```http
Authorization: Bearer <access_token>
Content-Type: application/json
```

---

## 1. Plans & Pricing (Public)

### 1.1 List All Plans
`GET /api/master/subscription-plans/` — **Public** — **HTTP 200**

```json
[
  {
    "id": 4,
    "name": "Flex Entry Pack",
    "plan_type": "flex_recharge",
    "features": [
      "5 Flex AI Images",
      "Entry pack — No subscription required",
      "Valid for Flex generation only",
      "No expiry on flex credits"
    ],
    "price": "49.00",
    "duration_days": 0,
    "credits": 5,
    "price_per_credit": 9.8
  },
  {
    "id": 5,
    "name": "Flex Starter Pack",
    "plan_type": "flex_recharge",
    "features": [
      "10 Flex AI Images",
      "No subscription required",
      "Valid for Flex generation only",
      "No expiry on flex credits"
    ],
    "price": "99.00",
    "duration_days": 0,
    "credits": 10,
    "price_per_credit": 9.9
  },
  {
    "id": 6,
    "name": "Flex Value Pack",
    "plan_type": "flex_recharge",
    "features": [
      "25 Flex AI Images",
      "No subscription required",
      "Valid for Flex generation only",
      "No expiry on flex credits"
    ],
    "price": "199.00",
    "duration_days": 0,
    "credits": 25,
    "price_per_credit": 7.96
  },
  {
    "id": 7,
    "name": "Flex Pro Pack",
    "plan_type": "flex_recharge",
    "features": [
      "50 Flex AI Images",
      "No subscription required",
      "Valid for Flex generation only",
      "No expiry on flex credits"
    ],
    "price": "299.00",
    "duration_days": 0,
    "credits": 50,
    "price_per_credit": 5.98
  },
  {
    "id": 8,
    "name": "Flex Mega Pack",
    "plan_type": "flex_recharge",
    "features": [
      "100 Flex AI Images",
      "No subscription required",
      "Valid for Flex generation only",
      "No expiry on flex credits"
    ],
    "price": "499.00",
    "duration_days": 0,
    "credits": 100,
    "price_per_credit": 4.99
  },
  {
    "id": 3,
    "name": "FREE",
    "plan_type": "subscription",
    "features": [
      "FREE"
    ],
    "price": "0.00",
    "duration_days": 30,
    "credits": 5,
    "price_per_credit": 0.0
  },
  {
    "id": 2,
    "name": "PRO",
    "plan_type": "subscription",
    "features": [
      "Half Access",
      "50 Credits"
    ],
    "price": "900.00",
    "duration_days": 30,
    "credits": 50,
    "price_per_credit": 18.0
  },
  {
    "id": 1,
    "name": "PREMIUM",
    "plan_type": "subscription",
    "features": [
      "full access",
      "Customization",
      "Tag"
    ],
    "price": "10000.00",
    "duration_days": 30,
    "credits": 500,
    "price_per_credit": 20.0
  }
]
```

### 1.2 List Flex Recharge Packs Only
`GET /api/master/subscription-plans/?plan_type=flex_recharge` — **Public** — **HTTP 200**

```json
[
  {
    "id": 4,
    "name": "Flex Entry Pack",
    "plan_type": "flex_recharge",
    "features": [
      "5 Flex AI Images",
      "Entry pack — No subscription required",
      "Valid for Flex generation only",
      "No expiry on flex credits"
    ],
    "price": "49.00",
    "duration_days": 0,
    "credits": 5,
    "price_per_credit": 9.8
  },
  {
    "id": 5,
    "name": "Flex Starter Pack",
    "plan_type": "flex_recharge",
    "features": [
      "10 Flex AI Images",
      "No subscription required",
      "Valid for Flex generation only",
      "No expiry on flex credits"
    ],
    "price": "99.00",
    "duration_days": 0,
    "credits": 10,
    "price_per_credit": 9.9
  },
  {
    "id": 6,
    "name": "Flex Value Pack",
    "plan_type": "flex_recharge",
    "features": [
      "25 Flex AI Images",
      "No subscription required",
      "Valid for Flex generation only",
      "No expiry on flex credits"
    ],
    "price": "199.00",
    "duration_days": 0,
    "credits": 25,
    "price_per_credit": 7.96
  },
  {
    "id": 7,
    "name": "Flex Pro Pack",
    "plan_type": "flex_recharge",
    "features": [
      "50 Flex AI Images",
      "No subscription required",
      "Valid for Flex generation only",
      "No expiry on flex credits"
    ],
    "price": "299.00",
    "duration_days": 0,
    "credits": 50,
    "price_per_credit": 5.98
  },
  {
    "id": 8,
    "name": "Flex Mega Pack",
    "plan_type": "flex_recharge",
    "features": [
      "100 Flex AI Images",
      "No subscription required",
      "Valid for Flex generation only",
      "No expiry on flex credits"
    ],
    "price": "499.00",
    "duration_days": 0,
    "credits": 100,
    "price_per_credit": 4.99
  }
]
```

### 1.3 List Normal Subscription Plans Only
`GET /api/master/subscription-plans/?plan_type=subscription` — **Public** — **HTTP 200**

```json
[
  {
    "id": 3,
    "name": "FREE",
    "plan_type": "subscription",
    "features": [
      "FREE"
    ],
    "price": "0.00",
    "duration_days": 30,
    "credits": 5,
    "price_per_credit": 0.0
  },
  {
    "id": 2,
    "name": "PRO",
    "plan_type": "subscription",
    "features": [
      "Half Access",
      "50 Credits"
    ],
    "price": "900.00",
    "duration_days": 30,
    "credits": 50,
    "price_per_credit": 18.0
  },
  {
    "id": 1,
    "name": "PREMIUM",
    "plan_type": "subscription",
    "features": [
      "full access",
      "Customization",
      "Tag"
    ],
    "price": "10000.00",
    "duration_days": 30,
    "credits": 500,
    "price_per_credit": 20.0
  }
]
```

---

## 2. Subscription & Credit Wallets (JWT Required)

### 2.1 Check Subscription & Balances
`GET /api/users/check-subscription/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "is_subscribed": false,
  "plan_name": "PRO",
  "days_left": 0,
  "credits_available": 0,
  "flex_credits_available": 9,
  "has_flex_credits": true
}
```

> Expired normal subscription credits automatically reset to `0`. `flex_credits_available` never expires and works even when `is_subscribed` is `false`.

### 2.2 Get Subscription Details
`GET /api/users/subscription/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": {
    "plan_name": "PRO",
    "end_date": "2026-11-23T18:04:10.687681+05:30",
    "credits_available": 0,
    "flex_credits_available": 9,
    "is_active": true,
    "days_left": 0,
    "is_expired": true
  }
}
```

### 2.3 Direct Subscription Activation (Blocked for Paid Plans)
`POST /api/users/subscription/` — **JWT** — **HTTP 402** (for paid / Flex Recharge plans)

**Request:**
```json
{
  "plan_id": 4
}
```

**Response:**
```json
{
  "success": false,
  "error_code": "payment_required",
  "message": "Paid plans and Flex Recharge packs require verified Razorpay checkout via /api/users/payment/create-order/ and /api/users/payment/verify/."
}
```

---

## 3. Razorpay Payments (JWT Required, except Webhook)

### 3.1 Create Razorpay Order
`POST /api/users/payment/create-order/` — **JWT** — **HTTP 201**

**Request:**
```json
{
  "plan_id": 4
}
```

**Response (real Razorpay Test Mode order):**
```json
{
  "success": true,
  "data": {
    "order_id": "order_UIFHTtgHk9phVo",
    "amount": 4900,
    "amount_rupees": 49.0,
    "currency": "INR",
    "key_id": "rzp_test_UIDhsH2iMUyoLj",
    "plan": {
      "id": 4,
      "name": "Flex Entry Pack",
      "plan_type": "flex_recharge",
      "credits": 5,
      "duration_days": 0,
      "price": 49.0
    },
    "prefill": {
      "name": "Nihal Pandit",
      "email": "rohit@email.com",
      "contact": "7631414263"
    }
  }
}
```

### 3.2 Verify Razorpay Payment
`POST /api/users/payment/verify/` — **JWT**

**Request:**
```json
{
  "razorpay_order_id": "order_UIFHTtgHk9phVo",
  "razorpay_payment_id": "pay_DOC_SAMPLE_ONLY",
  "razorpay_signature": "<hmac_sha256_signature_from_razorpay_sdk>"
}
```

**Response (Valid Signature — First Call) — HTTP 200:**
```json
{
  "success": true,
  "already_processed": false,
  "message": "Payment verified and credits added successfully.",
  "transaction_type": "flex_recharge",
  "data": {
    "plan_name": "PRO",
    "end_date": "2026-11-23T18:04:10.687681+05:30",
    "credits_available": 0,
    "flex_credits_available": 14,
    "is_active": true,
    "days_left": 0,
    "is_expired": true
  }
}
```

**Response (Replay / Already Verified — Idempotent) — HTTP 200:**
```json
{
  "success": true,
  "already_processed": true,
  "message": "Payment already verified.",
  "transaction_type": "flex_recharge",
  "data": {
    "plan_name": "PRO",
    "end_date": "2026-11-23T18:04:10.687681+05:30",
    "credits_available": 0,
    "flex_credits_available": 14,
    "is_active": true,
    "days_left": 0,
    "is_expired": true
  }
}
```

**Response (Invalid Signature) — HTTP 400:**
```json
{
  "success": false,
  "message": "Invalid Razorpay payment signature."
}
```

### 3.3 Razorpay Webhook (Server-to-Server Only)
`POST /api/users/payment/webhook/` — **Verified via `X-Razorpay-Signature` header** — **HTTP 200**

Configure in **Razorpay Dashboard → Webhooks** for events: `payment.captured`, `order.paid`, `payment.failed`.

**Response (Already fulfilled via verify — no double credit):**
```json
{
  "success": true,
  "event": "payment.captured",
  "newly_fulfilled": false
}
```

### 3.4 Legacy Payment Endpoint (Deprecated / Disabled)
`POST /api/users/payment/` — **JWT** — **HTTP 410**

```json
{
  "success": false,
  "error_code": "deprecated_endpoint",
  "message": "Unverified direct payment endpoint is disabled. Use /api/users/payment/create-order/ and /api/users/payment/verify/ with Razorpay checkout."
}
```

---

## 4. User Profile, Brand Kits & Generated Posters (JWT Required)

### 4.1 Get User Profile
`GET /api/users/profile/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": {
    "id": 2,
    "mobile_number": "7631414263",
    "first_name": "Nihal",
    "last_name": "Pandit",
    "email": "rohit@email.com",
    "date_of_birth": "2005-05-15",
    "business_name": "Sanghi Industries",
    "business_types": [],
    "business_category": null,
    "city": {
      "id": 1,
      "name": "banglore",
      "state": "karnatka"
    },
    "profile_picture": "http://testserver/media/profiles/nihal.webp",
    "subscription": {
      "plan_name": "PRO",
      "end_date": "2026-11-23T18:04:10.687681+05:30",
      "credits_available": 0,
      "flex_credits_available": 9,
      "is_active": true,
      "days_left": 0,
      "is_expired": true
    },
    "designs_count": 23,
    "templates_count": 50,
    "downloads_count": 23
  }
}
```

### 4.2 List Brand Kits
`GET /api/users/brand-kits/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": [
    {
      "id": 1,
      "name": "Brand",
      "logo": "http://testserver/media/brand_logos/tokyo-ghoul-.jpg",
      "brand_colors": [
        "#FF0000",
        "#FF7F00",
        "#FFFF00",
        "#00FF00",
        "#0000FF",
        "#4B0082",
        "#9400D3"
      ],
      "phone_number": "7631414263",
      "website": "https://kingjacqai.com",
      "email": "example@gmail.com",
      "address": "Banglore"
    }
  ]
}
```

### 4.3 List Generated Posters *(3 of 23 shown)*
`GET /api/users/generated-posters/list/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": [
    {
      "id": 32,
      "image": "http://testserver/media/generated_posters/openai_poster_e838d4d2.png",
      "created_at": "2026-12-30T17:04:36.104805+05:30"
    },
    {
      "id": 30,
      "image": "http://testserver/media/generated_posters/openai_poster_64584160.png",
      "created_at": "2026-11-09T12:03:28.041388+05:30"
    },
    {
      "id": 29,
      "image": "http://testserver/media/generated_posters/openai_poster_54c6a45e.png",
      "created_at": "2026-11-09T11:56:16.456585+05:30"
    }
  ]
}
```

---

## 5. Master Content APIs (JWT Required)

> Calling these without `Authorization: Bearer <access_token>` returns **HTTP 401**:
> ```json
> {
>   "detail": "Authentication credentials were not provided."
> }
> ```

### 5.1 Flex Designs
`GET /api/master/flex-designs/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": [
    {
      "id": 3,
      "name": "Amit Shah",
      "image": "http://testserver/media/flex_designs/ChatGPT_Image_Aug_7_2026_03_08_07_PM.png",
      "created_at": "2026-08-07T15:08:25.996525+05:30"
    },
    {
      "id": 2,
      "name": "Narendra Modi",
      "image": "http://testserver/media/flex_designs/modi.png",
      "created_at": "2026-08-07T15:06:55.604723+05:30"
    },
    {
      "id": 1,
      "name": "yogi_adityanath",
      "image": "http://testserver/media/flex_designs/yogi.png",
      "created_at": "2026-08-07T15:06:27.195590+05:30"
    }
  ]
}
```

### 5.2 Trending Templates *(3 of 4 shown)*
`GET /api/master/trending-templates/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": [
    {
      "id": 4,
      "name": "recepie",
      "image": "http://testserver/media/trending_templates/Screenshot_2026-07-03_105306.png",
      "created_at": "2026-07-16T22:36:13.061479+05:30"
    },
    {
      "id": 3,
      "name": "festival",
      "image": "http://testserver/media/trending_templates/Screenshot_2026-07-09_152812.png",
      "created_at": "2026-07-15T17:00:52.006902+05:30"
    },
    {
      "id": 2,
      "name": "furniture",
      "image": "http://testserver/media/trending_templates/Gemini_Generated_Image_cs1r6cs1r6cs1r6c.png",
      "created_at": "2026-07-15T16:58:53.498915+05:30"
    }
  ]
}
```

### 5.3 Template Categories *(3 of 7 shown)*
`GET /api/master/categories/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": [
    {
      "id": 6,
      "name": "Education",
      "image": "http://testserver/media/template_categories/tokyo-ghoul-.jpg",
      "parent_category": null
    },
    {
      "id": 13,
      "name": "Technology",
      "image": "http://testserver/media/template_categories/Screenshot_2026-07-03_104136.png",
      "parent_category": null
    },
    {
      "id": 2,
      "name": "buisness",
      "image": "http://testserver/media/template_categories/kira-wallpaper2.webp",
      "parent_category": null
    }
  ]
}
```

### 5.4 Template Subcategories *(3 of 6 shown)*
`GET /api/master/subcategories/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": [
    {
      "id": 12,
      "name": "Ads",
      "image": "http://testserver/media/template_categories/Screenshot_2026-07-03_105306.png",
      "parent_category": 3,
      "templates": []
    },
    {
      "id": 9,
      "name": "Holi",
      "image": "http://testserver/media/template_categories/Screenshot_2026-06-27_144857_B6x72Jr.png",
      "parent_category": 1,
      "templates": []
    },
    {
      "id": 10,
      "name": "restaurant",
      "image": "http://testserver/media/template_categories/Screenshot_2026-07-02_172021.png",
      "parent_category": 5,
      "templates": []
    }
  ]
}
```

### 5.5 Templates
`GET /api/master/templates/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": [
    {
      "id": 1,
      "name": "Test",
      "category": 1,
      "description": "hiii test",
      "file": "http://testserver/media/templates/tokyo-ghoul-.jpg",
      "status": "published",
      "usage_count": 0
    }
  ]
}
```

### 5.6 Business Types *(3 of 4 shown)*
`GET /api/master/business-types/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": [
    {
      "id": 1,
      "name": "Manufacturer"
    },
    {
      "id": 2,
      "name": "Retailer"
    },
    {
      "id": 4,
      "name": "Service Provider"
    }
  ]
}
```

### 5.7 Business Categories *(3 of 5 shown)*
`GET /api/master/business-categories/` — **JWT** — **HTTP 200**

```json
{
  "success": true,
  "data": [
    {
      "id": 4,
      "name": "E-commerce"
    },
    {
      "id": 3,
      "name": "Education"
    },
    {
      "id": 5,
      "name": "Food & Beverage"
    }
  ]
}
```

---

## Integration Notes for App Developer
1. Media URLs return `http://testserver/media/...` in local test client calls and will automatically return `https://smartflexapp.com/media/...` in production.
2. **All `/api/master/*` endpoints except `/api/master/subscription-plans/` require JWT authentication.**
3. **Important:** `POST /user-dashboard/ai-generation/generate/` currently uses Django session auth (web). If the mobile app needs a JWT AI generation endpoint, request a dedicated `/api/users/ai-generate/` endpoint.
