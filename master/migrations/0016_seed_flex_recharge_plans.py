from django.db import migrations


FLEX_RECHARGE_PLANS = [
    {
        'name': 'Flex Entry Pack',
        'price': 49.00,
        'credits': 5,
        'duration_days': 0,
        'features': [
            '5 Flex AI Images',
            'Entry pack — No subscription required',
            'Valid for Flex generation only',
            'No expiry on flex credits',
        ],
    },
    {
        'name': 'Flex Starter Pack',
        'price': 99.00,
        'credits': 10,
        'duration_days': 0,
        'features': [
            '10 Flex AI Images',
            'No subscription required',
            'Valid for Flex generation only',
            'No expiry on flex credits',
        ],
    },
    {
        'name': 'Flex Value Pack',
        'price': 199.00,
        'credits': 25,
        'duration_days': 0,
        'features': [
            '25 Flex AI Images',
            'No subscription required',
            'Valid for Flex generation only',
            'No expiry on flex credits',
        ],
    },
    {
        'name': 'Flex Pro Pack',
        'price': 299.00,
        'credits': 50,
        'duration_days': 0,
        'features': [
            '50 Flex AI Images',
            'No subscription required',
            'Valid for Flex generation only',
            'No expiry on flex credits',
        ],
    },
    {
        'name': 'Flex Mega Pack',
        'price': 499.00,
        'credits': 100,
        'duration_days': 0,
        'features': [
            '100 Flex AI Images',
            'No subscription required',
            'Valid for Flex generation only',
            'No expiry on flex credits',
        ],
    },
]


def seed_flex_recharge_plans(apps, schema_editor):
    SubscriptionPlan = apps.get_model('master', 'SubscriptionPlan')
    for plan_data in FLEX_RECHARGE_PLANS:
        SubscriptionPlan.objects.update_or_create(
            name=plan_data['name'],
            defaults={
                'plan_type': 'flex_recharge',
                'price': plan_data['price'],
                'credits': plan_data['credits'],
                'duration_days': plan_data['duration_days'],
                'features': plan_data['features'],
                'is_active': True,
            },
        )


def remove_flex_recharge_plans(apps, schema_editor):
    SubscriptionPlan = apps.get_model('master', 'SubscriptionPlan')
    SubscriptionPlan.objects.filter(
        name__in=[p['name'] for p in FLEX_RECHARGE_PLANS],
        plan_type='flex_recharge',
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('master', '0015_alter_subscriptionplan_options_and_more'),
    ]

    operations = [
        migrations.RunPython(seed_flex_recharge_plans, remove_flex_recharge_plans),
    ]
