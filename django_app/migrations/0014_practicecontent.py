from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('django_app', '0013_grammarlessoncategorymodel')]

    operations = [
        migrations.CreateModel(
            name='PracticeContent',
            fields=[
                ('id', models.CharField(max_length=100, primary_key=True, serialize=False)),
                ('module', models.CharField(db_index=True, max_length=50)),
                ('title', models.CharField(max_length=255)),
                ('difficulty', models.CharField(blank=True, default='', max_length=50)),
                ('payload', models.JSONField(default=dict)),
                ('is_published', models.BooleanField(db_index=True, default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={'ordering': ['module', 'title', 'id']},
        ),
    ]
