import os
import sys
import django

# Setup Django environment
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
django.setup()

from django_app.models import WordBankItem, GrammarTopicModel

def seed_vocabulary():
    print("Seeding WordBankItem vocabulary data...")
    words_data = [
        {
            "word": "ubiquitous",
            "phonetic": "/juːˈbɪk.wə.təs/",
            "cefr_level": "C1",
            "meanings": [{"part_of_speech": "adjective", "definition": "Present, appearing, or found everywhere."}],
            "word_family": ["ubiquity", "ubiquitously"],
            "collocations": ["ubiquitous presence", "become ubiquitous", "ubiquitous technology"],
            "synonyms": ["omnipresent", "pervasive", "universal"],
            "examples": ["Mobile phones have become ubiquitous in modern society."]
        },
        {
            "word": "detrimental",
            "phonetic": "/ˌdet.rəˈmen.təl/",
            "cefr_level": "B2",
            "meanings": [{"part_of_speech": "adjective", "definition": "Tending to cause harm or damage."}],
            "word_family": ["detriment", "detrimentally"],
            "collocations": ["detrimental effect", "detrimental impact", "highly detrimental"],
            "synonyms": ["harmful", "damaging", "injurious"],
            "examples": ["Excessive screen time can have a detrimental effect on children's sleep patterns."]
        },
        {
            "word": "corroborate",
            "phonetic": "/kəˈrɒb.ə.reɪt/",
            "cefr_level": "C2",
            "meanings": [{"part_of_speech": "verb", "definition": "Confirm or give support to a statement, theory, or finding."}],
            "word_family": ["corroboration", "corroborative"],
            "collocations": ["corroborate evidence", "corroborate findings", "further corroborate"],
            "synonyms": ["validate", "substantiate", "verify"],
            "examples": ["Recent scientific studies corroborate the hypothesis that global temperatures are rising."]
        },
        {
            "word": "mitigate",
            "phonetic": "/ˈmɪt.ɪ.ɡeɪt/",
            "cefr_level": "C1",
            "meanings": [{"part_of_speech": "verb", "definition": "Make less severe, serious, or painful."}],
            "word_family": ["mitigation", "mitigating"],
            "collocations": ["mitigate risks", "mitigate climate change", "mitigate negative impacts"],
            "synonyms": ["alleviate", "reduce", "diminish"],
            "examples": ["Governments must adopt renewable energy sources to mitigate environmental degradation."]
        },
        {
            "word": "exacerbate",
            "phonetic": "/ɪɡˈzæs.ə.beɪt/",
            "cefr_level": "C2",
            "meanings": [{"part_of_speech": "verb", "definition": "Make a problem, bad situation, or negative feeling worse."}],
            "word_family": ["exacerbation"],
            "collocations": ["exacerbate the problem", "exacerbate inequalities", "further exacerbate"],
            "synonyms": ["worsen", "aggravate", "intensify"],
            "examples": ["Unplanned urbanization can exacerbate traffic congestion and air pollution."]
        }
    ]

    for item in words_data:
        obj, created = WordBankItem.objects.update_or_create(
            word=item["word"],
            defaults=item
        )
        status = "Created" if created else "Updated"
        print(f"  [{status}] {obj.word} ({obj.cefr_level})")

def seed_grammar_topics():
    print("\nSeeding GrammarTopicModel roadmap data...")
    topics_data = [
        {
            "id": "g_articles",
            "title": "Mastering Definite & Indefinite Articles",
            "description": "Learn accurate usage of 'a', 'an', and 'the' in IELTS Academic Writing.",
            "cefr_level": "B1",
            "order_index": 1,
            "prerequisite_ids": [],
            "icon_name": "menu_book",
            "rules_data": [
                {"title": "Specific vs General Nouns", "rule": "Use 'the' when referring to a specific item known to the reader. Use 'a/an' for non-specific singular countable nouns."}
            ],
            "exercises_data": [
                {
                    "id": "ex_art_1",
                    "question": "Choose the correct article: _____ internet has revolutionized global communication.",
                    "options": ["A", "An", "The", "No article"],
                    "answer": "The",
                    "explanation": "Use 'the' with unique singular entities and public technology infrastructure like 'the internet'."
                }
            ]
        },
        {
            "id": "g_conditionals",
            "title": "Complex Conditional Structures",
            "description": "Utilize 2nd, 3rd, and mixed conditionals for hypothetical argumentation.",
            "cefr_level": "B2",
            "order_index": 2,
            "prerequisite_ids": ["g_articles"],
            "icon_name": "functions",
            "rules_data": [
                {"title": "Unreal Past Conditionals", "rule": "If + past perfect, would have + past participle (e.g. If governments had invested earlier, pollution would have decreased)."}
            ],
            "exercises_data": [
                {
                    "id": "ex_cond_1",
                    "question": "Complete: If cities _____ better public transit, fewer citizens would drive cars.",
                    "options": ["have", "had", "would have", "having"],
                    "answer": "had",
                    "explanation": "Second conditional uses past simple in the 'if' clause for hypothetical present/future states."
                }
            ]
        }
    ]

    for item in topics_data:
        obj, created = GrammarTopicModel.objects.update_or_create(
            id=item["id"],
            defaults=item
        )
        status = "Created" if created else "Updated"
        print(f"  [{status}] {obj.title} ({obj.cefr_level})")

if __name__ == "__main__":
    print("=== Easy IELTS Database Seeder ===")
    seed_vocabulary()
    seed_grammar_topics()
    print("\nDatabase seeding completed successfully!")
