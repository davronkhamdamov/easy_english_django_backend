from django.db import migrations, models
import django.db.models.deletion


def link_existing_tests(apps, schema_editor):
    alias = schema_editor.connection.alias
    categories = apps.get_model('django_app', 'VocabularyTestCategory').objects.using(alias)
    lessons = apps.get_model('django_app', 'GrammarTopicModel').objects.using(alias)
    for title, lesson_id in (
        ('Everyday Actions (A1)', 'vocab_everyday_actions'),
        ('Getting Around (A2)', 'vocab_getting_around'),
    ):
        if lessons.filter(id=lesson_id, type='vocabulary').exists():
            categories.filter(title__iexact=title, lesson__isnull=True).update(lesson_id=lesson_id)


class Migration(migrations.Migration):
    dependencies = [('django_app', '0017_seed_vocabulary_lessons')]

    operations = [
        migrations.AddField(
            model_name='vocabularytestcategory',
            name='lesson',
            field=models.ForeignKey(
                blank=True,
                limit_choices_to={'type': 'vocabulary'},
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to='django_app.grammartopicmodel',
            ),
        ),
        migrations.RunPython(link_existing_tests, migrations.RunPython.noop),
    ]
