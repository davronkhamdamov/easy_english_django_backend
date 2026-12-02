from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('django_app', '0010_learning_activity_tracking')]

    operations = [
        migrations.AddField(
            model_name='grammartopicmodel',
            name='type',
            field=models.CharField(db_index=True, default='grammar', max_length=50),
        ),
    ]
