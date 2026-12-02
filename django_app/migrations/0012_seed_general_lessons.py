from django.db import migrations


LESSONS = [
    {
        'id': 'writing_task2_structure', 'type': 'ielts_writing', 'title': 'Task 2 essay structure',
        'description': 'Build a clear, well-organised essay.', 'category': 'Essay Writing', 'order_index': 1,
        'markdown_content': '''# Task 2 essay structure

A strong essay answers the question directly and makes each paragraph easy to follow.

## A simple four-part plan
1. **Introduction:** paraphrase the topic and give your position.
2. **Body paragraph 1:** make one main point, explain it, and give an example.
3. **Body paragraph 2:** develop a second point or address another part of the question.
4. **Conclusion:** restate your answer briefly. Do not add a new argument.

Spend a few minutes identifying the task type, choosing your position, and noting one example for each main idea.''',
    },
    {
        'id': 'writing_task1_charts', 'type': 'ielts_writing', 'title': 'Describing charts in Task 1',
        'description': 'Select key trends instead of listing every number.', 'category': 'Task 1 Reports', 'order_index': 2,
        'markdown_content': '''# Describing charts in Task 1

Your overview identifies the main pattern before you report details.

## A useful order
- Introduce what the chart shows, including the time period and units.
- Give an overview of the biggest trends, peaks, or contrasts.
- Support the overview with a few accurate comparisons and figures.

Use verbs such as **rose**, **declined**, and **remained stable**. Compare related figures instead of describing each one separately.''',
    },
    {
        'id': 'speaking_part1_answers', 'type': 'ielts_speaking', 'title': 'Extend your Part 1 answers',
        'description': 'Give a direct answer plus a useful detail.', 'category': 'Speaking Part 1', 'order_index': 1,
        'markdown_content': '''# Extend your Part 1 answers

Part 1 questions are familiar, but a one-word answer gives you little chance to show your English.

Try **answer + reason or detail**:

> Do you enjoy cooking? — Yes, especially on weekends, because I like trying recipes from different countries.

Keep responses natural and brief. Add one relevant detail, then let the examiner continue.''',
    },
    {
        'id': 'speaking_part2_story', 'type': 'ielts_speaking', 'title': 'Tell a clear Part 2 story',
        'description': 'Organise your one-minute notes around a simple timeline.', 'category': 'Speaking Part 2', 'order_index': 2,
        'markdown_content': '''# Tell a clear Part 2 story

Use your preparation minute to note keywords, not full sentences.

1. **Set the scene:** who, where, and when.
2. **Describe what happened:** choose two or three important details.
3. **Finish with a reflection:** explain how you felt or why it mattered.

If you forget a detail, keep going with what you remember. Clear, connected speech is more useful than reciting a memorised answer.''',
    },
    {
        'id': 'tips_study_routine', 'type': 'tips', 'title': 'Build a realistic study routine',
        'description': 'Use short focused sessions and review them.', 'category': 'Study Habits', 'order_index': 1,
        'markdown_content': '''# Build a realistic study routine

Choose a small daily target, such as one listening exercise or a short writing plan.

## Make each session count
- Pick one skill and one specific goal.
- Work without distractions for 20–30 minutes.
- Note one thing you learned and one thing to revisit.
- Review older notes later in the week.

Track completed sessions and adjust the plan when it becomes difficult to maintain.''',
    },
    {
        'id': 'tips_learn_from_mistakes', 'type': 'tips', 'title': 'Learn from your mistakes',
        'description': 'Turn corrections into a personal review list.', 'category': 'Study Habits', 'order_index': 2,
        'markdown_content': '''# Learn from your mistakes

After an exercise, record:
1. The sentence or answer you got wrong.
2. The corrected version.
3. A short note explaining the pattern.
4. One new example you create yourself.

Review the list after a few days and try the examples again without looking. Group similar errors to spot patterns in your learning.''',
    },
]


def seed_general_lessons(apps, schema_editor):
    GrammarTopic = apps.get_model('django_app', 'GrammarTopicModel')
    for lesson in LESSONS:
        GrammarTopic.objects.get_or_create(id=lesson['id'], defaults={
            **lesson,
            'cefr_level': 'B1',
            'prerequisite_ids': [],
            'icon_name': 'book',
            'rules_data': [],
            'exercises_data': [],
        })


def remove_seed_general_lessons(apps, schema_editor):
    GrammarTopic = apps.get_model('django_app', 'GrammarTopicModel')
    GrammarTopic.objects.filter(id__in=[lesson['id'] for lesson in LESSONS]).delete()


class Migration(migrations.Migration):
    dependencies = [('django_app', '0011_grammartopicmodel_type')]

    operations = [migrations.RunPython(seed_general_lessons, remove_seed_general_lessons)]
