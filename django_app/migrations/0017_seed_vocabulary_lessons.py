from django.db import migrations


LESSONS = [
    {
        'id': 'vocab_everyday_actions',
        'title': 'Everyday Actions',
        'description': 'Learn six verbs for doors, objects, and simple instructions.',
        'category': 'Daily Life',
        'cefr_level': 'A1',
        'order_index': 1,
        'markdown_content': '''Use these verbs to understand and give simple instructions.

### open /ˈəʊ.pən/
Move a door, window, or lid so you can go through it or reach inside. *Please open the window.*

### close /kləʊz/
Shut a door, window, or lid. *Please close the door when you leave.*

### wait /weɪt/
Stay somewhere until something happens or someone comes. *Please wait here. I’ll be back in a minute.*

### bring /brɪŋ/
Come with a person or thing. *Please bring your notebook to class.*

### put /pʊt/
Move something to a place and leave it there. *Put your bag under the chair.*

### turn off /tɜːn ˈɒf/
Stop a light or machine from working. *Turn off the lights before you go out.*

Use **wait for** before a person or thing. *I’ll wait for you outside.*''',
    },
    {
        'id': 'vocab_getting_around',
        'title': 'Getting Around',
        'description': 'Learn what to say when travelling by bus or train.',
        'category': 'Travel',
        'cefr_level': 'A2',
        'order_index': 2,
        'markdown_content': '''### catch /kætʃ/
Get on a bus or train in time to travel. *We need to leave now to catch the eight o’clock train.*

### miss /mɪs/
Arrive too late to catch a bus or train. *I missed the last bus, so I walked home.*

### get on /ɡet ˈɒn/
Enter a bus or train. *Get on the bus outside the library.*

### get off /ɡet ˈɒf/
Leave a bus or train. *Get off at the next stop.*

### change /tʃeɪndʒ/
Leave one bus or train and take another one. *Change trains at the next station.*

### platform /ˈplæt.fɔːm/
The place where you wait next to the railway tracks. *The train leaves from platform three.*

Use **get on** and **get off** with buses and trains. With a taxi, say **get in** and **get out of**.''',
    },
    {
        'id': 'vocab_making_plans',
        'title': 'Making Plans',
        'description': 'Learn how to set a time, agree to a plan, and change it when needed.',
        'category': 'Work and Study',
        'cefr_level': 'B1',
        'order_index': 3,
        'markdown_content': '''### arrange /əˈreɪndʒ/
Make plans for something to happen. *Can we arrange a meeting for next week?*

### available /əˈveɪ.lə.bəl/
Free to do something at a particular time. *I’m available after three.*

### convenient /kənˈviː.ni.ənt/
Easy to fit into your plans. *Would Friday morning be convenient for you?*

### confirm /kənˈfɜːm/
Say that a plan or detail is definite. *Please confirm by email that you can come.*

### postpone /pəˈspəʊn/
Move something to a later time or date. *We had to postpone the meeting until Friday.*

### deadline /ˈded.laɪn/
The latest time or date by which something must be done. *The deadline for handing in the essay is Friday at noon.*

Use **by Friday** for the latest time to do something and **until Friday** for how long a situation lasts. *Please reply by Friday. I’ll be away until Friday.*''',
    },
    {
        'id': 'vocab_multiple_meanings',
        'title': 'Words with Multiple Meanings',
        'description': 'Use nearby words to recognise six common verbs in different contexts.',
        'category': 'Meaning in Context',
        'cefr_level': 'B2',
        'order_index': 4,
        'markdown_content': '''Look at the words around a verb. The object of the verb often tells you which meaning fits.

### address /əˈdres/
- **Address an audience** means speak to a group. *The director addressed the audience before the film.*
- **Address a problem** means do something about it. *The council added more buses to address overcrowding.*

### charge /tʃɑːdʒ/
- **Charge a device** means put electrical energy into its battery. *I need to charge my phone.*
- **Charge a fee** means ask someone to pay. *The shop charges a fee for same-day delivery.*

### draw /drɔː/
- **Draw a map** means make a picture of an area. *She drew a map of the neighbourhood.*
- **Draw a conclusion** means decide what the evidence shows. *We need more data before we can draw a conclusion.*

### issue /ˈɪʃ.uː/
- **Issue a card** means officially give someone a card. *The library issues new cards at the front desk.*
- **Issue a warning** means officially tell people about a risk. *The weather service issued a warning about heavy rain.*

### raise /reɪz/
- **Raise prices** means increase the amount people pay. *The café raised its prices last month.*
- **Raise a concern** means tell others about a worry. *Two residents raised concerns about road safety.*

### run /rʌn/
- **Run a race** means move quickly on foot as part of a competition. *She ran her first race last year.*
- **Run a business** means manage the business. *Her family runs a small bakery.*''',
    },
    {
        'id': 'vocab_academic_arguments',
        'title': 'Writing Academic Arguments',
        'description': 'Learn to describe the strength of evidence, limits of a study, and opposing views.',
        'category': 'Academic Writing',
        'cefr_level': 'C1',
        'order_index': 5,
        'markdown_content': '''### compelling /kəmˈpel.ɪŋ/
Very convincing. *The repeat trials provided compelling evidence for the new method.*

### substantiate /səbˈstæn.ʃi.eɪt/
Support a claim with evidence. *The authors used hospital records to substantiate their claim about waiting times.*

### undermine /ˌʌn.dəˈmaɪn/
Make something less convincing or less effective. *Missing records undermine the authors’ central argument.*

### plausible /ˈplɔː.zə.bəl/
Reasonable enough to be true. *Shorter opening hours are a plausible explanation for the drop in visits.*

### tentative /ˈten.tə.tɪv/
Provisional and open to change. *After a week of observation, the team reached a tentative conclusion.*

### concede /kənˈsiːd/
Acknowledge a point that weakens your position. *The authors concede that the study was small, but they argue that its findings merit further investigation.*

Use **a plausible explanation** when a proposed cause makes sense. Use **a tentative conclusion** when you have reached a provisional judgement and may revise it after gathering more evidence.''',
    },
]


def seed_vocabulary_lessons(apps, schema_editor):
    alias = schema_editor.connection.alias
    categories = apps.get_model('django_app', 'GrammarLessonCategoryModel').objects.using(alias)
    topics = apps.get_model('django_app', 'GrammarTopicModel').objects.using(alias)

    categories.get_or_create(id='vocabulary', defaults={
        'name': 'Vocabulary',
        'description': 'Word meanings, usage, and examples in context.',
        'icon_name': 'book',
        'order_index': 5,
    })
    for lesson in LESSONS:
        topics.get_or_create(id=lesson['id'], defaults={**lesson, 'type': 'vocabulary'})


class Migration(migrations.Migration):
    dependencies = [('django_app', '0016_vocabulary_tests')]

    operations = [migrations.RunPython(seed_vocabulary_lessons, migrations.RunPython.noop)]
