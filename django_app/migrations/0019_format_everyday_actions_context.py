from django.db import migrations


def format_close_question(apps, schema_editor):
    words = apps.get_model('django_app', 'VocabularyTestWord').objects.using(schema_editor.connection.alias)
    words.filter(
        category__lesson_id='vocab_everyday_actions',
        word__iexact='close',
        context_sentence='Please close the window. It is cold in here.',
    ).update(context_sentence='Please ==close== the window. It is cold in here.')


class Migration(migrations.Migration):
    dependencies = [('django_app', '0018_vocabulary_test_lesson')]

    operations = [migrations.RunPython(format_close_question, migrations.RunPython.noop)]
