import os
import json
import time
import datetime
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent.parent.parent / 'fixtures' / 'practice_content_live.json'

INITIAL_PRACTICE_ITEMS = [
    {
        "id": "prc_spk_101",
        "title": "Technology & Daily Problem Solving",
        "module": "speaking",
        "difficulty": "band_7_plus",
        "question_prompt": "Describe a time you solved a difficult technical problem using a digital tool or software application. You should say what the issue was, what tool you used, and explain how you felt afterwards.",
        "sample_answer": "I'd like to talk about an instance during university when our group database server crashed right before the thesis deadline. I leveraged an open-source command line tool to recover corrupted sectors and reconstructed the database tables.",
        "audio_url": "https://assets.easyielts.local/audio/speaking/tech_problem_solving.mp3",
        "word_count": 220,
        "duration_mins": 15,
        "created_at": "2026-08-01T10:00:00Z"
    },
    {
        "id": "prc_spk_102",
        "title": "Environmental Protection & Climate Action",
        "module": "speaking",
        "difficulty": "hard",
        "question_prompt": "Discuss the most effective policies local governments can implement to combat urban air pollution and encourage renewable energy adoption.",
        "sample_answer": "Local authorities ought to incentivize solar installations through tax exemptions and heavily subsidize electric public transport networks to mitigate carbon emissions.",
        "audio_url": "https://assets.easyielts.local/audio/speaking/environmental_policies.mp3",
        "word_count": 190,
        "duration_mins": 12,
        "created_at": "2026-08-02T11:30:00Z"
    },
    {
        "id": "prc_spk_103",
        "title": "Artificial Intelligence in Modern Medicine",
        "module": "speaking",
        "difficulty": "band_7_plus",
        "question_prompt": "Do you believe artificial intelligence will eventually replace human doctors in specialized diagnostic fields? Provide justifications.",
        "sample_answer": "While neural networks exhibit superior pattern recognition in radiology, the compassionate bedside manner and holistic ethical judgement of medical practitioners remain irreplaceable.",
        "audio_url": "https://assets.easyielts.local/audio/speaking/ai_in_medicine.mp3",
        "word_count": 210,
        "duration_mins": 15,
        "created_at": "2026-08-03T09:15:00Z"
    },
    {
        "id": "prc_spk_104",
        "title": "Traditional Cultural Festivals",
        "module": "speaking",
        "difficulty": "medium",
        "question_prompt": "Describe an important cultural festival in your country that brings communities together. Explain its historical significance.",
        "sample_answer": "Navruz marks the arrival of spring and renewal across Central Asia. Families prepare Sumalak and share feasts to strengthen intergenerational communal bonds.",
        "audio_url": "https://assets.easyielts.local/audio/speaking/cultural_festivals.mp3",
        "word_count": 180,
        "duration_mins": 10,
        "created_at": "2026-08-04T14:20:00Z"
    },
    {
        "id": "prc_wri_201",
        "title": "Task 2: Remote Work & Urban Decentralization",
        "module": "writing",
        "difficulty": "band_7_plus",
        "question_prompt": "With the rise of telecommuting, many workers are migrating from metropolitan centers to rural towns. Do the advantages of this trend outweigh the disadvantages?",
        "sample_answer": "The decentralized demographic shift revitalizes provincial economies and reduces urban traffic congestion, far eclipsing the minor transitional challenges of digital infrastructure deficits.",
        "audio_url": "",
        "word_count": 285,
        "duration_mins": 40,
        "created_at": "2026-08-05T08:00:00Z"
    },
    {
        "id": "prc_wri_202",
        "title": "Task 2: Free University Tuition vs Personal Investment",
        "module": "writing",
        "difficulty": "hard",
        "question_prompt": "Some argue that higher education should be fully funded by the state, whereas others believe students should pay tuition fees. Discuss both views and give your opinion.",
        "sample_answer": "Advocates of state-sponsored tertiary schooling highlight socio-economic mobility, whereas proponents of tuition fees point out university fiscal autonomy. A progressive co-funding model achieves equitable access without draining public treasuries.",
        "audio_url": "",
        "word_count": 310,
        "duration_mins": 40,
        "created_at": "2026-08-06T13:45:00Z"
    },
    {
        "id": "prc_wri_203",
        "title": "Task 1: Global Clean Energy Production Trends",
        "module": "writing",
        "difficulty": "medium",
        "question_prompt": "The line graph illustrates renewable power generation across solar, wind, and hydroelectric sectors in five continents between 2000 and 2025. Summarize the main features and make comparisons.",
        "sample_answer": "Overall, solar and wind power witnessed exponential increases across Europe and Asia, whereas hydroelectric output maintained a steady plateau over the twenty-five-year period.",
        "audio_url": "",
        "word_count": 175,
        "duration_mins": 20,
        "created_at": "2026-08-07T16:10:00Z"
    },
    {
        "id": "prc_wri_204",
        "title": "Task 2: Fast Fashion & Environmental Sustainability",
        "module": "writing",
        "difficulty": "hard",
        "question_prompt": "The mass production of inexpensive clothing leads to severe ecological degradation. Should governments penalize fast fashion manufacturers, or should consumer awareness drive change?",
        "sample_answer": "Stringent regulatory oversight through carbon taxation on synthetic textiles must operate in tandem with grassroots consumer awareness to stem the tide of textile landfill waste.",
        "audio_url": "",
        "word_count": 295,
        "duration_mins": 40,
        "created_at": "2026-08-08T10:30:00Z"
    },
    {
        "id": "prc_rea_301",
        "title": "Cognitive Architecture of Bilingualism",
        "module": "reading",
        "difficulty": "band_7_plus",
        "question_prompt": "Read the academic passage exploring how dual-language acquisition alters executive function in the prefrontal cortex, then complete the True/False/Not Given scanning questions.",
        "sample_answer": "Bilingual individuals demonstrate enhanced cognitive flexibility and delayed onset of neurodegenerative symptoms due to perpetual inhibitory control between linguistic systems.",
        "audio_url": "",
        "word_count": 850,
        "duration_mins": 20,
        "created_at": "2026-08-09T09:00:00Z"
    },
    {
        "id": "prc_rea_302",
        "title": "Deep-Sea Hydrothermal Vents & Chemosynthesis",
        "module": "reading",
        "difficulty": "hard",
        "question_prompt": "Analyze the passage describing abyssal ecosystems supported entirely by geochemical energy rather than sunlight. Match each paragraph to the corresponding scientific thesis.",
        "sample_answer": "Chemoautotrophic bacteria oxidize hydrogen sulfide emitted from mineral plumes, establishing the fundamental trophic tier of vent ecosystems in aphotic marine depths.",
        "audio_url": "",
        "word_count": 920,
        "duration_mins": 20,
        "created_at": "2026-08-10T11:45:00Z"
    },
    {
        "id": "prc_rea_303",
        "title": "Microgrid Resilience in Extreme Weather Events",
        "module": "reading",
        "difficulty": "medium",
        "question_prompt": "Evaluate technical documentation detailing the integration of battery energy storage systems (BESS) into municipal microgrids during severe meteorological disruptions.",
        "sample_answer": "Islanded microgrid configurations prevent cascading blackout failures across regional grids through autonomous load-shedding algorithms.",
        "audio_url": "",
        "word_count": 780,
        "duration_mins": 18,
        "created_at": "2026-08-11T15:20:00Z"
    },
    {
        "id": "prc_rea_304",
        "title": "The Neolithic Agricultural Transition",
        "module": "reading",
        "difficulty": "easy",
        "question_prompt": "Read the historical overview of early sedentary farming communities in the Fertile Crescent and answer the multiple-choice vocabulary context questions.",
        "sample_answer": "The transition from nomadic foraging to cereal cultivation precipitated organized social stratification, pottery development, and demographic expansion.",
        "audio_url": "",
        "word_count": 650,
        "duration_mins": 15,
        "created_at": "2026-08-12T12:00:00Z"
    },
    {
        "id": "prc_grm_401",
        "title": "Inverted Conditional Structures in Formal Writing",
        "module": "grammar",
        "difficulty": "band_7_plus",
        "question_prompt": "Transform standard third conditional sentences into formal inverted constructions without 'if' (e.g. 'Had the authorities intervened...').",
        "sample_answer": "Had comprehensive emissions controls been enforced earlier, marine coral bleaching could have been substantially mitigated.",
        "audio_url": "",
        "word_count": 120,
        "duration_mins": 15,
        "created_at": "2026-08-13T08:30:00Z"
    },
    {
        "id": "prc_grm_402",
        "title": "Nominalization for Academic Tone Precision",
        "module": "grammar",
        "difficulty": "hard",
        "question_prompt": "Convert active verbal clauses into dense nominal phrases to improve academic register in IELTS Task 2 essays.",
        "sample_answer": "The implementation of stringent zoning laws led to a dramatic reduction in suburban sprawl.",
        "audio_url": "",
        "word_count": 135,
        "duration_mins": 15,
        "created_at": "2026-08-14T14:10:00Z"
    },
    {
        "id": "prc_grm_403",
        "title": "Cleft Sentences for Thematic Cohesion",
        "module": "grammar",
        "difficulty": "medium",
        "question_prompt": "Practice formulating 'Wh-cleft' and 'It-cleft' structures to highlight central thesis arguments effectively.",
        "sample_answer": "What policymakers must prioritize is the democratization of high-speed digital infrastructure.",
        "audio_url": "",
        "word_count": 110,
        "duration_mins": 10,
        "created_at": "2026-08-15T16:00:00Z"
    },
    {
        "id": "prc_grm_404",
        "title": "Participle Clauses for Sentence Economy",
        "module": "grammar",
        "difficulty": "hard",
        "question_prompt": "Combine multiple short sentences into concise present and past participial adverbial clauses.",
        "sample_answer": "Having identified critical systemic flaws during initial trials, the engineering squad overhauled the propulsion module.",
        "audio_url": "",
        "word_count": 125,
        "duration_mins": 12,
        "created_at": "2026-08-16T10:45:00Z"
    },
    {
        "id": "prc_plc_501",
        "title": "Placement Diagnostic: Grammar & Lexical Breadth",
        "module": "placement",
        "difficulty": "medium",
        "question_prompt": "Multi-tier diagnostic battery calibrating CEFR level from B1 to C1 through error detection and collocation identification.",
        "sample_answer": "Diagnostic rubric evaluates syntactic complexity, collocational accuracy, and cohesive device deployment.",
        "audio_url": "",
        "word_count": 300,
        "duration_mins": 25,
        "created_at": "2026-08-17T09:20:00Z"
    },
    {
        "id": "prc_plc_502",
        "title": "Placement Diagnostic: Academic Argument Analysis",
        "module": "placement",
        "difficulty": "band_7_plus",
        "question_prompt": "Evaluates candidate aptitude in distinguishing fact from inference and detecting rhetorical bias in complex scholarly abstracts.",
        "sample_answer": "Candidates accurately pinpoint subtle hedging language and statistical extrapolations across peer-reviewed abstracts.",
        "audio_url": "",
        "word_count": 420,
        "duration_mins": 30,
        "created_at": "2026-08-18T13:00:00Z"
    },
    {
        "id": "prc_lis_601",
        "title": "Podcast: Renewable Energy Infrastructure Economics",
        "module": "listening",
        "difficulty": "band_7_plus",
        "question_prompt": "Listen to the university seminar lecture discussing capital expenditure vs levelized cost of electricity (LCOE) in offshore wind farms.",
        "sample_answer": "Economies of scale coupled with high-voltage direct current cabling have compressed offshore LCOE beneath conventional fossil baseloads.",
        "audio_url": "https://assets.easyielts.local/audio/listening/lcoe_offshore_wind.mp3",
        "word_count": 450,
        "duration_mins": 20,
        "created_at": "2026-08-19T11:15:00Z"
    },
    {
        "id": "prc_lis_602",
        "title": "Campus Dialogue: Research Grant Proposal Approval",
        "module": "listening",
        "difficulty": "medium",
        "question_prompt": "A graduate student and department supervisor review research methodology adjustments and budget requisitions for field research.",
        "sample_answer": "The student agreed to narrow the sample cohort to undergraduate STEM scholars to satisfy the ethics committee guidelines.",
        "audio_url": "https://assets.easyielts.local/audio/listening/campus_dialogue_grant.mp3",
        "word_count": 380,
        "duration_mins": 15,
        "created_at": "2026-08-20T15:30:00Z"
    },
    {
        "id": "prc_spk_105",
        "title": "Urban Architecture & Public Living Spaces",
        "module": "speaking",
        "difficulty": "medium",
        "question_prompt": "Describe a public park, library, or architectural landmark in your city that you enjoy visiting. Discuss why well-designed public spaces matter.",
        "sample_answer": "The Central Library's open-concept atrium and landscaped solar rooftop foster civic inclusion and provide peaceful sanctuary from metropolitan bustling.",
        "audio_url": "https://assets.easyielts.local/audio/speaking/public_spaces.mp3",
        "word_count": 195,
        "duration_mins": 12,
        "created_at": "2026-08-21T10:00:00Z"
    },
    {
        "id": "prc_wri_205",
        "title": "Task 1: Demographic Age Distribution Bar Chart",
        "module": "writing",
        "difficulty": "easy",
        "question_prompt": "The bar chart shows the proportion of populations aged 65 and over across six developed nations between 1980 and 2020.",
        "sample_answer": "All six surveyed nations exhibited an aging trajectory, with Japan demonstrating the most pronounced surge from 9% to nearly 29%.",
        "audio_url": "",
        "word_count": 165,
        "duration_mins": 20,
        "created_at": "2026-08-22T14:40:00Z"
    },
    {
        "id": "prc_rea_305",
        "title": "Biomimetic Innovations in High-Speed Transit",
        "module": "reading",
        "difficulty": "medium",
        "question_prompt": "Examine how aerodynamic engineers modeled Japanese bullet train noses after the kingfisher's beak to eliminate tunnel acoustic booms.",
        "sample_answer": "The streamlined profile reduces atmospheric resistance, boosting energy efficiency by 15% and eliminating sonic compression shockwaves.",
        "audio_url": "",
        "word_count": 710,
        "duration_mins": 18,
        "created_at": "2026-08-23T16:15:00Z"
    },
    {
        "id": "prc_grm_405",
        "title": "Subjunctive Mood in Formal Recommendations",
        "module": "grammar",
        "difficulty": "band_7_plus",
        "question_prompt": "Formulate policy suggestions using mandative subjunctive verbs (e.g. 'It is imperative that every citizen have access...').",
        "sample_answer": "It is essential that the committee mandate that transparency protocols be adhered to throughout the review cycle.",
        "audio_url": "",
        "word_count": 115,
        "duration_mins": 10,
        "created_at": "2026-08-24T11:00:00Z"
    }
]


class PracticeContentStore:
    _items = None

    @classmethod
    def _load_data(cls):
        if cls._items is not None:
            return cls._items

        if DATA_FILE.exists():
            try:
                with open(DATA_FILE, 'r', encoding='utf-8') as f:
                    cls._items = json.load(f)
                    return cls._items
            except Exception:
                pass

        cls._items = list(INITIAL_PRACTICE_ITEMS)
        cls._save_data()
        return cls._items

    @classmethod
    def _save_data(cls):
        if cls._items is None:
            return
        try:
            DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(DATA_FILE, 'w', encoding='utf-8') as f:
                json.dump(cls._items, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    @classmethod
    def list_items(cls, module=None, difficulty=None, search=None):
        items = cls._load_data()
        mod_lower = (module or '').strip().lower()
        diff_lower = (difficulty or '').strip().lower()
        search_lower = (search or '').strip().lower()

        results = []
        for item in items:
            if mod_lower and mod_lower != 'all' and item.get('module', '').lower() != mod_lower:
                continue
            if diff_lower and diff_lower != 'all' and item.get('difficulty', '').lower() != diff_lower:
                continue
            if search_lower:
                title_match = search_lower in item.get('title', '').lower()
                prompt_match = search_lower in item.get('question_prompt', '').lower()
                if not title_match and not prompt_match:
                    continue
            results.append(item)
        return results

    @classmethod
    def get_item(cls, item_id):
        items = cls._load_data()
        for item in items:
            if str(item.get('id')) == str(item_id):
                return item
        return None

    @classmethod
    def create_item(cls, data):
        items = cls._load_data()
        mod = data.get('module', 'speaking').lower()
        new_id = f"prc_{mod[:3]}_{int(time.time() * 1000) % 100000}"
        now_str = datetime.datetime.now(datetime.timezone.utc).isoformat()

        new_item = {
            "id": new_id,
            "title": data.get('title', 'Untitled Practice Item'),
            "module": mod,
            "difficulty": data.get('difficulty', 'band_7_plus'),
            "test_series": data.get('test_series') or data.get('testSeries') or '',
            "test_number": data.get('test_number') or data.get('testNumber'),
            "test_name": data.get('test_name') or data.get('testName') or '',
            "exam_type": data.get('exam_type') or data.get('examType') or 'academic',
            "part": data.get('part') or data.get('part_number') or 1,
            "task_type": data.get('task_type') or data.get('taskType') or '',
            "image_url": data.get('image_url') or data.get('imageUrl') or '',
            "question_type": data.get('question_type') or data.get('questionType') or '',
            "question_prompt": data.get('question_prompt') or data.get('questionPrompt') or '',
            "passage_text": data.get('passage_text') or data.get('passageText') or '',
            "cue_card_points": data.get('cue_card_points') or data.get('cueCardPoints') or [],
            "questions": data.get('questions') or [],
            "transcript": data.get('transcript') or '',
            "sample_answer": data.get('sample_answer') or data.get('sampleAnswer') or '',
            "audio_url": data.get('audio_url') or data.get('audioUrl') or '',
            "word_count": data.get('word_count') or data.get('wordCount') or 250,
            "duration_mins": data.get('duration_mins') or data.get('durationMins') or 15,
            "prep_time_seconds": data.get('prep_time_seconds') or data.get('prepTimeSeconds') or 60,
            "speak_time_seconds": data.get('speak_time_seconds') or data.get('speakTimeSeconds') or 120,
            "created_at": now_str,
            "updated_at": now_str,
        }

        # Insert at the beginning
        items.insert(0, new_item)
        cls._save_data()
        return new_item

    @classmethod
    def delete_item(cls, item_id):
        items = cls._load_data()
        initial_len = len(items)
        cls._items = [i for i in items if str(i.get('id')) != str(item_id)]
        cls._save_data()
        return len(cls._items) < initial_len
