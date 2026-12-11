from dataclasses import dataclass, field, asdict
from typing import Dict, List, Any, Optional


@dataclass
class WritingEvaluationResult:
    overall_band: Optional[float]
    task_achievement_score: Optional[float]
    coherence_cohesion_score: Optional[float]
    lexical_resource_score: Optional[float]
    grammar_accuracy_score: Optional[float]
    sub_scores: Dict[str, float] = field(default_factory=dict)
    feedback: Dict[str, Any] = field(default_factory=dict)
    strengths: List[str] = field(default_factory=list)
    weaknesses: List[str] = field(default_factory=list)
    corrected_text: str = ""
    request_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SpeakingEvaluationResult:
    overall_band: Optional[float]
    fluency_coherence_score: Optional[float]
    lexical_resource_score: Optional[float]
    grammatical_range_score: Optional[float]
    pronunciation_score: Optional[float]
    transcript: str = ""
    sub_scores: Dict[str, float] = field(default_factory=dict)
    feedback: Dict[str, Any] = field(default_factory=dict)
    strengths: List[str] = field(default_factory=list)
    weaknesses: List[str] = field(default_factory=list)
    request_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MemorySynthesisResult:
    predicted_overall_band: float
    skill_mastery_vector: Dict[str, float] = field(default_factory=dict)
    retention_rate: float = 0.85
    weak_grammar_topics: List[str] = field(default_factory=list)
    vocabulary_gaps: List[str] = field(default_factory=list)
    critical_weaknesses: List[Dict[str, Any]] = field(default_factory=list)
    scheduled_reviews: List[Dict[str, Any]] = field(default_factory=list)
    remediation_plan: Dict[str, Any] = field(default_factory=dict)
    long_term_memory: Dict[str, Any] = field(default_factory=dict)
    ai_coach_notes: str = ""
    request_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GrammarFeedbackResult:
    category: str
    original_text: str
    corrected_text: str
    explanation: str
    rule_reference: str = ""
    request_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VocabularyGenerationResult:
    word: str
    phonetic: str = ""
    cefr_level: str = "B2"
    meanings: List[Dict[str, Any]] = field(default_factory=list)
    collocations: List[str] = field(default_factory=list)
    examples: List[str] = field(default_factory=list)
    synonyms: List[str] = field(default_factory=list)
    request_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
