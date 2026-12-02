from django.db import migrations, models


def create_categories_for_existing_types(apps, schema_editor):
    Category = apps.get_model('django_app', 'GrammarLessonCategoryModel')
    Topic = apps.get_model('django_app', 'GrammarTopicModel')
    labels = {
        'grammar': ('Grammar', 'Grammar rules and lessons.'),
        'ielts_writing': ('IELTS Writing', 'Writing guides and strategies.'),
        'ielts_speaking': ('IELTS Speaking', 'Speaking guides and strategies.'),
        'tips': ('Tips', 'Study advice and practical learning tips.'),
    }
    known_types = list(Topic.objects.values_list('type', flat=True).distinct())
    next_order = 1
    for category_type in known_types:
        category_type = category_type or 'grammar'
        if category_type in labels:
            name, description = labels[category_type]
        else:
            name = category_type.replace('_', ' ').replace('-', ' ').title()
            description = ''
        Category.objects.get_or_create(
            id=category_type,
            defaults={'name': name, 'description': description, 'order_index': next_order},
        )
        next_order += 1
    for category_type, (name, description) in labels.items():
        Category.objects.get_or_create(
            id=category_type,
            defaults={'name': name, 'description': description, 'order_index': next_order},
        )
        next_order += 1


class Migration(migrations.Migration):
    dependencies = [('django_app', '0012_seed_general_lessons')]

    operations = [
        migrations.CreateModel(
            name='GrammarLessonCategoryModel',
            fields=[
                ('id', models.SlugField(max_length=50, primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=120, unique=True)),
                ('description', models.TextField(blank=True, default='')),
                ('icon_name', models.CharField(default='book', max_length=50)),
                ('order_index', models.PositiveIntegerField(default=1)),
            ],
            options={'app_label': 'django_app', 'ordering': ['order_index', 'name']},
        ),
        migrations.RunPython(create_categories_for_existing_types, migrations.RunPython.noop),
    ]
