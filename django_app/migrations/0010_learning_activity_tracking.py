import uuid

import django.db.models
import django.utils.timezone
from django.db import migrations, models


def normalize_activity_durations(apps, schema_editor):
    PracticeAttempt = apps.get_model('django_app', 'PracticeAttempt')
    MockExamResultModel = apps.get_model('django_app', 'MockExamResultModel')
    PracticeAttempt.objects.filter(time_spent_seconds__lt=0).update(time_spent_seconds=0)
    PracticeAttempt.objects.filter(time_spent_seconds__gt=86400).update(time_spent_seconds=86400)
    MockExamResultModel.objects.filter(time_taken_seconds__lt=0).update(time_taken_seconds=0)
    MockExamResultModel.objects.filter(time_taken_seconds__gt=86400).update(time_taken_seconds=86400)


class Migration(migrations.Migration):
    dependencies = [('django_app', '0009_dailyquestschedule')]

    operations = [
        migrations.CreateModel(
            name='LearningActivity',
            fields=[
                ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ('activity_type', models.CharField(max_length=40)),
                ('module_type', models.CharField(max_length=50)),
                ('duration_seconds', models.PositiveIntegerField(default=0)),
                ('client_event_id', models.UUIDField(null=True, blank=True)),
                ('occurred_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('user', models.ForeignKey(to='django_app.user', on_delete=django.db.models.deletion.CASCADE, related_name='learning_activities')),
            ],
            options={'app_label': 'django_app'},
        ),
        migrations.AddIndex(
            model_name='learningactivity',
            index=models.Index(fields=['user', 'occurred_at'], name='learnact_user_time_idx'),
        ),
        migrations.AddField(
            model_name='practiceattempt',
            name='client_event_id',
            field=models.UUIDField(null=True, blank=True),
        ),
        migrations.AddConstraint(
            model_name='practiceattempt',
            constraint=models.CheckConstraint(
                check=models.Q(time_spent_seconds__gte=0, time_spent_seconds__lte=86400),
                name='practice_duration_24h_chk',
            ),
        ),
        migrations.AddConstraint(
            model_name='practiceattempt',
            constraint=models.UniqueConstraint(
                fields=('user', 'client_event_id'),
                condition=models.Q(client_event_id__isnull=False),
                name='uniq_practice_client_event',
            ),
        ),
        migrations.AddField(
            model_name='mockexamresultmodel',
            name='client_event_id',
            field=models.UUIDField(null=True, blank=True),
        ),
        migrations.AddIndex(
            model_name='mockexamresultmodel',
            index=models.Index(fields=['user', 'created_at'], name='mock_user_created_idx'),
        ),
        migrations.RunPython(normalize_activity_durations, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='learningactivity',
            constraint=models.CheckConstraint(
                check=models.Q(duration_seconds__lte=86400),
                name='learn_activity_duration_max',
            ),
        ),
        migrations.AddConstraint(
            model_name='mockexamresultmodel',
            constraint=models.CheckConstraint(
                check=models.Q(time_taken_seconds__gte=0, time_taken_seconds__lte=86400),
                name='mock_duration_24h_chk',
            ),
        ),
        migrations.AddConstraint(
            model_name='mockexamresultmodel',
            constraint=models.UniqueConstraint(
                fields=('user', 'client_event_id'),
                condition=models.Q(client_event_id__isnull=False),
                name='uniq_mock_exam_client_event',
            ),
        ),
        migrations.AddConstraint(
            model_name='learningactivity',
            constraint=models.UniqueConstraint(
                fields=('user', 'client_event_id'),
                condition=models.Q(client_event_id__isnull=False),
                name='uniq_learn_act_client_event',
            ),
        ),
        migrations.AlterUniqueTogether(
            name='analyticsdailysummary',
            unique_together=set(),
        ),
        migrations.AddConstraint(
            model_name='analyticsdailysummary',
            constraint=models.UniqueConstraint(fields=('user', 'date'), name='uniq_analytics_user_date'),
        ),
    ]
