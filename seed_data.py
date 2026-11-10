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
    print("\nSeeding GrammarTopicModel roadmap data with DSRichMarkdown content...")
    topics_data = [
        {
            "id": "g_articles",
            "title": "English Articles: A, An, The & Zero Article",
            "description": "Master when to specify with 'the', generalize with 'a/an', or omit articles for IELTS Band 7.0+ accuracy.",
            "category": "Determiners & Nouns",
            "cefr_level": "B1",
            "order_index": 1,
            "prerequisite_ids": [],
            "icon_name": "menu_book",
            "markdown_content": """# 📚 Master English Articles: A, An, The & Zero Article

Articles are among the most frequent words in English, yet they present continuous hurdles for second-language learners. Understanding when to specify with **the**, generalize with **a/an**, or omit articles entirely is crucial for achieving high accuracy in academic writing and IELTS Band 7.0+.

---

## 1. The Indefinite Articles: "A" vs "An"

Indefinite articles refer to **non-specific** or **singular countable nouns** introduced for the first time.

> [!IMPORTANT] Phonetic Rule: Sound, Not Spelling!
> The choice between **a** and **an** is determined by the ==initial phonetic sound== of the following word, *not* the written vowel letter.

| Rule Condition | Correct Form | Example Phrase | Common Pitfall |
| :--- | :--- | :--- | :--- |
| **Consonant Sound** | Use `a` | `a university` (/juː/), `a European`, `a one-way street` | ❌ *an university* |
| **Vowel Sound** | Use `an` | `an honest man` (/ɒ/), `an hour`, `an MBA graduate` | ❌ *a hour* |
| **Uncountable Nouns** | **No a/an** | `information`, `advice`, `research`, `furniture` | ❌ *an advice* |

```text
// Quick rule formula:
// [A / An] + [Singular Countable Noun] = First mention or any member of a group
// Example: "She is conducting an investigation into urban mobility."
```

---

## 2. The Definite Article: "The"

Use **the** when both the speaker/writer and the listener/reader know the exact identity of the noun, or when the noun is **unique**.

### Key Usage Scenarios:
1. **Uniqueness:** Objects of which there is only one.
   - `The sun`, `the moon`, `the Internet`, `the atmosphere`.
2. **Second Mention:** When a noun has already been introduced.
   - *We conducted ==a preliminary survey==. **The survey** revealed compelling trends.*
3. **Superlatives & Ordinal Numbers:**
   - `The highest band score`, `the third chapter`, `the most influential factor`.
4. **Specified with Post-Modifiers (of-phrases / relative clauses):**
   - *The impact ==of climate change== on biodiversity.*

> [!TIP] IELTS Academic Writing Strategy
> In Task 1 data descriptions, always specify trends and variables with definite articles:
> `The percentage of car commuters...` (Specific data series)
> `The sharpest increase occurred in 2024...` (Superlative modifier)

---

## 3. Geographic Names: When to Use "The"

Geographical article rules follow precise syntactic structures:

| Category | Rule | Examples | Status |
| :--- | :--- | :--- | :--- |
| **Singular Countries** | No article (Zero) | `Uzbekistan`, `Germany`, `Japan`, `Canada` | [badge:neutral:Zero Article] |
| **Plural / Union Countries** | Use `The` | `The United Kingdom`, `The Netherlands`, `The USA` | [badge:primary:Use "The"] |
| **Mountain Ranges** | Use `The` | `The Himalayas`, `The Alps`, `The Andes` | [badge:primary:Use "The"] |
| **Individual Mountain Peaks** | No article | `Mount Everest`, `Mount Fuji`, `Kilimanjaro` | [badge:neutral:Zero Article] |
| **Oceans, Seas & Rivers** | Use `The` | `The Pacific Ocean`, `The Thames`, `The Nile` | [badge:primary:Use "The"] |

---

## 4. The Zero Article (No Article Needed)

The **Zero Article** (omission of an article) is applied in generalized academic statements:

> [!NOTE] Generalizing Principle
> When talking about things, concepts, or plural nouns **in general**, do **not** use `the`.

- ✅ *`Researchers` analyze data to discover patterns.* (General researchers everywhere)
- ❌ *`The researchers` analyze data to discover patterns.* (Incorrect unless referring to a specific previously mentioned team)
- ✅ *`Education` is the cornerstone of economic prosperity.* (Abstract uncountable noun)
- ❌ *`The education` is the cornerstone...* (Incorrect generalisation)

---

## 5. Summary Checklist for Writing & Speaking

- [x] Check every singular countable noun has an article or determiner (`a`, `an`, `the`, `my`, `this`).
- [x] Verify `a` vs `an` based on spoken initial phonetics (e.g., `an hour` vs `a historic day`).
- [x] Avoid using `the` with abstract uncountable nouns used in a general sense (`science`, `health`, `society`).
- [ ] Review country names and ensure unions/plurals include `The`.
""",
            "rules_data": [
                {
                    "id": "rule_art_01",
                    "topic_id": "g_articles",
                    "title": "Phonetic Sound vs Written Letter",
                    "summary": "The choice between 'a' and 'an' depends solely on the initial spoken phonetic sound.",
                    "detailed_explanation": "Use `a` before consonant sounds (even if spelled with a vowel letter, like ==a university==) and `an` before vowel sounds (even if spelled with a consonant letter, like ==an hour==).\n\n> [!IMPORTANT] Phonetic Rule\n> Initial sound determines the determiner: `/juː/` takes `a`, `/ɒ/` takes `an`.",
                    "explanation": "Initial phonetic sound determines the article: 'a university' (/juː/), 'an hour' (/ɒ/).",
                    "examples": ["a university", "a European city", "an honest opinion", "an hour"],
                    "common_pitfalls": ["Writing 'an university' due to the visual 'u' letter."],
                    "tip": "Say the word aloud; if it begins with a vowel sound, choose 'an'."
                },
                {
                    "id": "rule_art_02",
                    "topic_id": "g_articles",
                    "title": "Specific vs General Academic Nouns",
                    "summary": "Omit 'the' when generalizing with plural or uncountable nouns in academic essays.",
                    "detailed_explanation": "Generalizations in IELTS Academic Task 2 require the ==Zero Article==.\n\n> [!WARNING] Common Generalization Error\n> ❌ *The technology improves modern life.*\n> ✅ *Technology improves modern life.*",
                    "explanation": "Do not use 'the' with abstract nouns or plural nouns when referring to them in general.",
                    "examples": ["Education empowers communities.", "Pollution threatens biodiversity."],
                    "common_pitfalls": ["Adding 'the' before abstract academic concepts."],
                    "tip": "Ask yourself: Am I speaking of ALL education in general, or one specific system?"
                }
            ],
            "exercises_data": [
                {
                    "id": "ex_art_1",
                    "topic_id": "g_articles",
                    "type": "multiple_choice",
                    "prompt": "Choose the correct sentence regarding article phonetics:",
                    "question": "Choose the correct sentence regarding article phonetics:",
                    "sentence_with_blank": "She applied for a scholarship at _____ university.",
                    "options": [
                        "She applied for an scholarship at an university.",
                        "She applied for a scholarship at a university.",
                        "She applied for a scholarship at an university.",
                        "She applied for the scholarship at the university in general."
                    ],
                    "correct_answer": "She applied for a scholarship at a university.",
                    "answer": "She applied for a scholarship at a university.",
                    "explanation": "> [!IMPORTANT] Consonant Sound Rule\n> `University` begins with the consonant glide sound ==/j/== (y-sound), so it takes **a university**, not *an*.",
                    "difficulty_score": 1
                },
                {
                    "id": "ex_art_2",
                    "topic_id": "g_articles",
                    "type": "multiple_choice",
                    "prompt": "Select the correct article for the blank:",
                    "question": "Fill in the blank: _____ research requires patience and meticulous methodology.",
                    "sentence_with_blank": "_____ research requires patience and meticulous methodology.",
                    "options": [
                        "A",
                        "An",
                        "The",
                        "Zero Article (No article)"
                    ],
                    "correct_answer": "Zero Article (No article)",
                    "answer": "Zero Article (No article)",
                    "explanation": "> [!NOTE] Uncountable Generalization\n> `Research` is an uncountable abstract noun used in a general statement, requiring the **Zero Article**.",
                    "difficulty_score": 2
                }
            ]
        },
        {
            "id": "g_conditionals",
            "title": "Conditional Sentences: Zero to 3rd & Mixed",
            "description": "Utilize 2nd, 3rd, and mixed conditionals with formal inversion structures for academic argumentation.",
            "category": "Complex Sentences",
            "cefr_level": "B2",
            "order_index": 2,
            "prerequisite_ids": ["g_articles"],
            "icon_name": "functions",
            "markdown_content": """# ⚡ Conditional Sentences: From Zero to Mixed

Conditional clauses express hypothetical scenarios, cause-effect relationships, and speculative reasoning in formal English.

---

## 1. Quick Structure & Formula Matrix

| Type | Condition Clause (If) | Result Clause | Function | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Zero** | `If + Present Simple` | `Present Simple` | Universal scientific facts & truths | [badge:neutral:Fact] |
| **First** | `If + Present Simple` | `Will + Base Verb` | Real & likely future possibilities | [badge:primary:Likely] |
| **Second** | `If + Past Simple` | `Would + Base Verb` | Hypothetical / unreal present or future | [badge:warning:Unreal Present] |
| **Third** | `If + Past Perfect` | `Would have + Past Participle` | Imaginary past events & regrets | [badge:danger:Unreal Past] |

```text
// Advanced Inversion (Band 8.0+ Academic Structure):
// Standard: "If the government had enacted the policy..."
// Inverted: "Had the government enacted the policy, societal outcomes would have improved."
```

> [!TIP] IELTS Band 8.5 Tip: Formal Inversions
> In formal academic essays, replace standard `if` with inverted structures:
> - `Were governments to subsidize renewable energy...` (2nd Conditional Inversion)
> - `Had researchers conducted longitudinal trials...` (3rd Conditional Inversion)

---

## 2. Common Pitfall: "Would" in the If-Clause

> [!WARNING] Common Grammatical Slip
> Never place `would` or `will` inside the conditional *if-clause*!
> - ❌ *If you will study hard, you will pass.*
> - ✅ *If you study hard, you will pass.*
> - ❌ *If I would have known, I would have intervened.*
> - ✅ *If I had known, I would have intervened.*

---

## 3. Mixed Conditionals (Past Cause, Present Result)

Combine 3rd conditional condition with 2nd conditional result:
- **Structure:** `If + Past Perfect, Subject + Would + Base Verb`
- *If she ==had taken the medical test earlier==, she ==would be healthy today==.*
""",
            "rules_data": [
                {
                    "id": "rule_cond_01",
                    "topic_id": "g_conditionals",
                    "title": "Formal Conditional Inversion",
                    "summary": "Omit 'if' and invert subject with auxiliary verb for Band 8.0+ academic style.",
                    "detailed_explanation": "Replace `If + subject + had + V3` with ==Had + subject + V3==.\n\n> [!TIP] Inversion Formula\n> *Had municipal authorities invested earlier, the damage would have been mitigated.*",
                    "explanation": "Inverted third conditional: 'Had + Subject + Past Participle ..., Subject + would have + Past Participle'.",
                    "examples": [
                        "Had governments acted swiftly, emissions would have declined.",
                        "Were funding available, the research team would expand."
                    ],
                    "common_pitfalls": ["Writing 'Had we recognized... we would mitigated' (missing 'have')."],
                    "tip": "Use inverted conditionals in IELTS Writing Task 2 for complex grammatical range."
                }
            ],
            "exercises_data": [
                {
                    "id": "ex_cond_1",
                    "topic_id": "g_conditionals",
                    "type": "multiple_choice",
                    "prompt": "Which sentence correctly demonstrates formal conditional inversion?",
                    "question": "Which sentence correctly demonstrates formal conditional inversion?",
                    "sentence_with_blank": "_____ the warning signs, we would have mitigated the risks.",
                    "options": [
                        "Had we recognized the warning signs, we would have mitigated the risks.",
                        "If we had recognized the warning signs, we would mitigated the risks.",
                        "Were we recognized the warning signs, we would have mitigated the risks.",
                        "Had we recognize the warning signs, we would have mitigated the risks."
                    ],
                    "correct_answer": "Had we recognized the warning signs, we would have mitigated the risks.",
                    "answer": "Had we recognized the warning signs, we would have mitigated the risks.",
                    "explanation": "> [!IMPORTANT] Inverted Third Conditional\n> ==Had we recognized...== is the correct inverted third conditional form replacing *If we had recognized...*.",
                    "difficulty_score": 3
                }
            ]
        },
        {
            "id": "g_subject_verb",
            "title": "Subject-Verb Agreement: Advanced Diagnostics",
            "description": "Master intervening prepositional phrases, collective nouns, and indefinite pronoun concord.",
            "category": "Syntax & Accuracy",
            "cefr_level": "B2",
            "order_index": 3,
            "prerequisite_ids": ["g_conditionals"],
            "icon_name": "rule",
            "markdown_content": """# 🔍 Subject-Verb Agreement Rules & Pitfalls

Subject-verb agreement seems straightforward, yet intervening prepositional phrases and collective nouns frequently trigger grammatical slips.

---

## 1. Intervening Modifiers Trap

The verb agrees with the **core subject head noun**, *not* with the noun inside the intervening prepositional phrase.

> [!IMPORTANT] Core Subject Rule
> Ignore the words between subject and verb:
> - *The collection ==of historic artifacts== **is** on exhibition.* (`collection` is singular)
> - *The participants ==in the clinical study== **are** monitored weekly.* (`participants` is plural)

---

## 2. Indefinite Pronouns Rule

| Pronoun Class | Examples | Governed Verb | Status |
| :--- | :--- | :--- | :--- |
| **Always Singular** | `Each`, `Every`, `Everyone`, `Neither`, `Either` | **Singular Verb** | [badge:primary:Singular] |
| **Always Plural** | `Both`, `Few`, `Several`, `Many` | **Plural Verb** | [badge:success:Plural] |
| **Variable (SANAM)** | `Some`, `Any`, `None`, `All`, `More` | Depends on context noun | [badge:warning:Variable] |

> [!WARNING] Pitfall: Neither / Either
> ❌ *Neither of the candidate solutions are viable.*
> ✅ *Neither of the candidate solutions **is** viable.*
""",
            "rules_data": [
                {
                    "id": "rule_sva_01",
                    "topic_id": "g_subject_verb",
                    "title": "Intervening Prepositional Phrases",
                    "summary": "Identify the head noun before the preposition to determine singular vs plural verb agreement.",
                    "detailed_explanation": "Words between the subject and verb (e.g., *as well as*, *together with*, *of*) do not change the number of the subject.\n\n> [!IMPORTANT]\n> *The rapid growth ==of suburban developments== **has** placed pressure on infrastructure.*",
                    "explanation": "Head noun governs agreement, not the noun in prepositional modifier.",
                    "examples": [
                        "The quality of the research papers was exceptional.",
                        "Changes in the climate pattern affect agriculture."
                    ],
                    "common_pitfalls": ["Matching the verb with the nearest plural noun inside the prepositional phrase."],
                    "tip": "Bracket out prepositional phrases to easily isolate the true head subject."
                }
            ],
            "exercises_data": [
                {
                    "id": "ex_sva_1",
                    "topic_id": "g_subject_verb",
                    "type": "multiple_choice",
                    "prompt": "Select the grammatically accurate sentence:",
                    "question": "Select the grammatically accurate sentence:",
                    "sentence_with_blank": "The bouquet of freshly picked flowers _____ wonderful.",
                    "options": [
                        "The bouquet of freshly picked flowers smell wonderful.",
                        "The bouquet of freshly picked flowers smells wonderful.",
                        "Each of the students have submitted their assignment.",
                        "A wide range of technological innovations are being demonstrated."
                    ],
                    "correct_answer": "The bouquet of freshly picked flowers smells wonderful.",
                    "answer": "The bouquet of freshly picked flowers smells wonderful.",
                    "explanation": "> [!IMPORTANT] Head Noun Agreement\n> **The bouquet** is the singular head noun, requiring the singular verb form **smells**.",
                    "difficulty_score": 2
                }
            ]
        },
        {
            "id": "g_passive_voice",
            "title": "Passive Voice & Impersonal Academic Structures",
            "description": "Deploy objective academic passives and reporting verb formulas for IELTS Writing Task 1 & 2.",
            "category": "Academic Register",
            "cefr_level": "B2",
            "order_index": 4,
            "prerequisite_ids": ["g_subject_verb"],
            "icon_name": "psychology",
            "markdown_content": """# 🏛️ Passive Voice & Impersonal Academic Structures

In academic writing, objectivity is paramount. Using the passive voice allows researchers to emphasize the **action and result** rather than the actor.

---

## 1. Impersonal Passive Reporting Structures

Band 8.0+ essays frequently employ impersonal passives to introduce claims objectively:

| Structure Formula | Example Phrase | Register |
| :--- | :--- | :--- |
| `It is + Past Participle + that` | `It is widely believed that...` | [badge:primary:Academic Formal] |
| `It is + argued / claimed that` | `It is asserted that renewable energy...` | [badge:primary:Academic Formal] |
| `Subject + is said / known to` | `The climate is projected to warm...` | [badge:success:High Cohesion] |

> [!NOTE] When to Omit the Agent
> Omit the agent (`by + noun`) when:
> 1. The agent is unknown or irrelevant (*Water samples were collected at dawn*).
> 2. The agent is obvious (*The law was passed by parliament*).
> 3. Emphasizing the process in Task 1 diagram reports.

---

## 2. Modal Passives

- **Structure:** `Modal + be + Past Participle`
- *Substantial resources ==must be dedicated== to healthcare modernization.*
- ❌ *Resources must dedicate to healthcare.*
""",
            "rules_data": [
                {
                    "id": "rule_pass_01",
                    "topic_id": "g_passive_voice",
                    "title": "Modal Passive Construction",
                    "summary": "Modal passives require 'modal + be + past participle'.",
                    "detailed_explanation": "When constructing modal passives, ensure the auxiliary `be` is retained before the past participle verb.",
                    "explanation": "Modal passive structure: modal + be + past participle.",
                    "examples": [
                        "Measures must be implemented immediately.",
                        "The proposal should be evaluated by external auditors."
                    ],
                    "common_pitfalls": ["Omitting 'be': *Measures must implemented*."],
                    "tip": "Always verify that both 'be' and the 3rd verb form (V3) are present."
                }
            ],
            "exercises_data": [
                {
                    "id": "ex_pass_1",
                    "topic_id": "g_passive_voice",
                    "type": "multiple_choice",
                    "prompt": "Complete the sentence with the correct modal passive form:",
                    "question": "Complete the sentence with the correct modal passive form:",
                    "sentence_with_blank": "Substantial financial resources _____ to upgrading national healthcare facilities.",
                    "options": [
                        "must dedicate to upgrading",
                        "must be dedicated to upgrading",
                        "must have dedicated to upgrading",
                        "must dedicating to upgrading"
                    ],
                    "correct_answer": "must be dedicated to upgrading",
                    "answer": "must be dedicated to upgrading",
                    "explanation": "> [!IMPORTANT] Modal Passive Formula\n> Modal passive structure requires `modal verb + be + Past Participle`: ==must be dedicated==.",
                    "difficulty_score": 2
                }
            ]
        },
        {
            "id": "g_dependent_clauses",
            "title": "Complex Clauses & Subordination",
            "description": "Construct non-defining relative clauses, participial reductions, and avoid double conjunction traps.",
            "category": "Cohesion & Coherence",
            "cefr_level": "C1",
            "order_index": 5,
            "prerequisite_ids": ["g_passive_voice"],
            "icon_name": "account_tree",
            "markdown_content": """# 🌲 Complex Clauses & Subordination

Sentence variety is evaluated directly under **Grammatical Range and Accuracy**. Combining clauses with appropriate subordinators distinguishes Band 7.0+ candidates.

---

## 1. The Double Conjunction Trap

> [!WARNING] High-Frequency Error
> Never use both a subordinating conjunction (`Although`, `Even though`, `Because`) and a coordinating conjunction (`but`, `so`) in the same sentence!
> - ❌ *Although automation boosts output, **but** it displaces workers.*
> - ✅ *Although automation boosts output, it displaces workers.*
> - ❌ *Because the cost rose, **so** consumers bought less.*
> - ✅ *Because the cost rose, consumers bought less.*

---

## 2. Defining vs Non-Defining Relative Clauses

| Clause Type | Purpose | Punctuation | Pronoun Rule |
| :--- | :--- | :--- | :--- |
| **Defining** | Essential identification | **No commas** | Can use `that` or `which` |
| **Non-Defining** | Extra background info | **Separated by commas** | Must use `which` (never `that`) |

- *The research paper ==which was published last month== won an award.* (Defining)
- *The Thames Barrier, ==which protects London from tidal surges==, underwent maintenance.* (Non-defining)
""",
            "rules_data": [
                {
                    "id": "rule_sub_01",
                    "topic_id": "g_dependent_clauses",
                    "title": "Avoid Dual Connectors",
                    "summary": "Do not combine 'Although' with 'but' in the same sentence.",
                    "detailed_explanation": "Subordinators like `Although` subordinate the clause, making coordinating conjunctions like `but` syntactically redundant.",
                    "explanation": "A sentence requires only one linker to establish a contrast relationship between two clauses.",
                    "examples": [
                        "Although the project was delayed, it achieved outstanding results."
                    ],
                    "common_pitfalls": ["Writing 'Although..., but...' in Task 2 argumentation."],
                    "tip": "Pick either 'Although' at the start, or 'but' in the middle—never both."
                }
            ],
            "exercises_data": [
                {
                    "id": "ex_sub_1",
                    "topic_id": "g_dependent_clauses",
                    "type": "multiple_choice",
                    "prompt": "Identify the grammatically correct clause connection:",
                    "question": "Identify the grammatically correct clause connection:",
                    "sentence_with_blank": "_____ automation increases industrial productivity, it frequently leads to job displacement.",
                    "options": [
                        "Although automation increases industrial productivity, but it frequently leads",
                        "Although automation increases industrial productivity, it frequently leads",
                        "Because automation increases industrial productivity, but it frequently leads",
                        "Despite automation increases industrial productivity, it frequently leads"
                    ],
                    "correct_answer": "Although automation increases industrial productivity, it frequently leads",
                    "answer": "Although automation increases industrial productivity, it frequently leads",
                    "explanation": "> [!IMPORTANT] Dual Connector Elimination\n> Do not use both a subordinating conjunction (`Although`) and a coordinating conjunction (`but`) to connect the same two clauses.",
                    "difficulty_score": 3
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
