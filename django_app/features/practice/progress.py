"""Pure progress calculations for the unified practice progress endpoints.

These builders operate on plain model instance lists so the ORM and graph
backends return identical payloads. Data fetching lives in ``store.py``.
"""

import datetime

from django.utils import timezone

from .models import PracticeAttempt
from .store import attempt_local_date


def round_ielts_band(raw_val: float) -> float:
    val = max(1.0, min(9.0, raw_val))
    base = int(val)
    frac = val - base
    if frac < 0.25:
        return float(base)
    elif frac < 0.75:
        return float(base) + 0.5
    else:
        return float(base) + 1.0


def trend_window(timeframe_raw: str | None):
    timeframe = ('30d' if timeframe_raw is None else timeframe_raw).lower().strip()
    days_count = 30
    if timeframe == '7d':
        days_count = 7
    elif timeframe == '90d':
        days_count = 90
    elif timeframe == 'all':
        days_count = 180
    today = timezone.now().date()
    start_date = today - datetime.timedelta(days=days_count - 1)
    return timeframe, days_count, today, start_date


def _avg(values):
    values = list(values)
    if not values:
        return None
    return sum(values) / float(len(values))


def build_progress_overview(*, profile, attempts, recent_mock, diagnostic, mistakes) -> dict:
    attempts = list(attempts)
    mistakes = list(mistakes)

    skills_list = ['reading', 'listening', 'writing', 'speaking', 'grammar', 'vocabulary']
    band_breakdown = {}

    for sk in ['reading', 'listening', 'writing', 'speaking']:
        sk_bands = [
            att.band_score
            for att in attempts
            if att.skill == sk and att.band_score is not None
        ]
        if sk_bands:
            band_breakdown[sk] = round_ielts_band(_avg(sk_bands))
        elif recent_mock and getattr(recent_mock, f"{sk}_band", 0.0) > 0:
            band_breakdown[sk] = round_ielts_band(getattr(recent_mock, f"{sk}_band"))
        elif diagnostic and diagnostic.skill_breakdown and diagnostic.skill_breakdown.get(sk.capitalize()):
            band_breakdown[sk] = round_ielts_band(float(diagnostic.skill_breakdown.get(sk.capitalize())))
        elif diagnostic and getattr(diagnostic, f"{sk}_band", 0.0) > 0:
            band_breakdown[sk] = round_ielts_band(getattr(diagnostic, f"{sk}_band"))
        else:
            default_bands = {'reading': 6.5, 'listening': 6.5, 'writing': 6.0, 'speaking': 6.0}
            band_breakdown[sk] = default_bands.get(sk, 6.0)

    grammar_attempts = [att for att in attempts if att.skill == 'grammar']
    if grammar_attempts:
        avg_acc = _avg([att.accuracy_rate for att in grammar_attempts]) or 70.0
        band_breakdown['grammar'] = round_ielts_band(4.0 + (avg_acc / 100.0) * 5.0)
    elif diagnostic:
        band_breakdown['grammar'] = round_ielts_band(diagnostic.grammar_band)
    else:
        band_breakdown['grammar'] = 6.0

    vocab_attempts = [att for att in attempts if att.skill == 'vocabulary']
    if vocab_attempts:
        avg_acc = _avg([att.accuracy_rate for att in vocab_attempts]) or 70.0
        band_breakdown['vocabulary'] = round_ielts_band(4.0 + (avg_acc / 100.0) * 5.0)
    elif diagnostic:
        band_breakdown['vocabulary'] = round_ielts_band(diagnostic.vocabulary_band)
    else:
        band_breakdown['vocabulary'] = 6.5

    raw_overall = sum([band_breakdown[s] for s in ['reading', 'listening', 'writing', 'speaking']]) / 4.0
    overall_estimated_band = round_ielts_band(raw_overall)

    target_overall = profile.target_overall_band or 7.0
    target_bands = {
        'reading': profile.target_reading_band or 7.0,
        'listening': profile.target_listening_band or 7.0,
        'writing': profile.target_writing_band or 7.0,
        'speaking': profile.target_speaking_band or 7.0,
        'grammar': 7.5,
        'vocabulary': 7.5,
    }

    skill_growth_curves = []
    for sk in skills_list:
        sk_attempts = [att for att in attempts if att.skill == sk]
        oldest_att = sk_attempts[0] if sk_attempts else None
        if oldest_att and oldest_att.band_score:
            baseline_band = oldest_att.band_score
        elif diagnostic and getattr(diagnostic, f"{sk}_band", 0.0) > 0:
            baseline_band = getattr(diagnostic, f"{sk}_band")
        else:
            baseline_band = max(4.0, band_breakdown[sk] - 0.5)

        curr_band = band_breakdown[sk]
        tgt_band = target_bands.get(sk, target_overall)
        growth_pct = round(((curr_band - baseline_band) / max(1.0, baseline_band)) * 100.0, 1)

        if curr_band > baseline_band:
            status_str = 'improving'
        elif curr_band >= tgt_band:
            status_str = 'mastered'
        elif curr_band < tgt_band - 1.0:
            status_str = 'needs_focus'
        else:
            status_str = 'stable'

        skill_growth_curves.append({
            'skill': sk,
            'baseline_band': float(baseline_band),
            'current_band': float(curr_band),
            'target_band': float(tgt_band),
            'growth_rate_pct': float(growth_pct),
            'status': status_str,
        })

    all_attempts_acc = _avg([att.accuracy_rate for att in attempts])
    overall_accuracy_rate = round(float(all_attempts_acc), 1) if all_attempts_acc is not None else 72.5

    skill_accuracy = {}
    for sk in skills_list:
        sk_acc = _avg([att.accuracy_rate for att in attempts if att.skill == sk])
        skill_accuracy[sk] = round(float(sk_acc), 1) if sk_acc is not None else 70.0

    module_accuracy = {}
    for mod_code, _mod_label in PracticeAttempt.PRACTICE_TYPES:
        mod_acc = _avg([att.accuracy_rate for att in attempts if att.practice_type == mod_code])
        module_accuracy[mod_code] = round(float(mod_acc), 1) if mod_acc is not None else 70.0

    accuracy_rates = {
        'overall': overall_accuracy_rate,
        'skills': skill_accuracy,
        'modules': module_accuracy,
    }

    weakness_map = {}
    for att in attempts:
        tags = att.weakness_tags or []
        if not tags:
            continue
        for tag in tags:
            tag_clean = str(tag).strip()
            if tag_clean:
                weakness_map[tag_clean] = weakness_map.get(tag_clean, 0) + 1

    for mistake in mistakes:
        cat = str(mistake.category).strip()
        weakness_map[cat] = weakness_map.get(cat, 0) + mistake.occurrence_count

    if diagnostic and diagnostic.weaknesses:
        for weakness in diagnostic.weaknesses:
            w_str = str(weakness).strip()
            weakness_map[w_str] = weakness_map.get(w_str, 0) + 2

    if not weakness_map:
        weakness_map = {
            'Complex Grammatical Structures & Conditionals': 4,
            'True/False/Not Given Scanning Precision': 3,
            'Academic Lexical Collocations (C1/C2)': 2,
            'Task 2 Coherence & Paragraph Linking': 2,
        }

    weakness_matrix = []
    for topic_name, count in weakness_map.items():
        if count >= 5:
            severity = 'High'
        elif count >= 2:
            severity = 'Medium'
        else:
            severity = 'Low'

        topic_lower = topic_name.lower()
        if 'gramm' in topic_lower or 'condition' in topic_lower or 'verb' in topic_lower:
            sk = 'grammar'
            action_str = f"Complete Grammar Lessons on {topic_name} and solve 10 targeted exercises."
        elif 'vocab' in topic_lower or 'collocat' in topic_lower or 'lexical' in topic_lower:
            sk = 'vocabulary'
            action_str = f"Review 15 C1 Academic Flashcards tagged with {topic_name} in Word Bank."
        elif 'read' in topic_lower or 'scann' in topic_lower or 'true/false' in topic_lower:
            sk = 'reading'
            action_str = f"Solve 1 Reading Passage focused on {topic_name} under timed exam conditions."
        elif 'listen' in topic_lower or 'audio' in topic_lower:
            sk = 'listening'
            action_str = f"Listen to Podcast Lesson with transcript tracking for {topic_name}."
        elif 'writ' in topic_lower or 'task' in topic_lower or 'coher' in topic_lower:
            sk = 'writing'
            action_str = f"Submit 1 Writing Task response & run AI Examiner feedback."
        else:
            sk = 'speaking'
            action_str = f"Record 2-min speaking response focusing on {topic_name}."

        weakness_matrix.append({
            'topic': topic_name,
            'skill': sk,
            'error_count': count,
            'severity': severity,
            'remediation_action': action_str,
        })

    weakness_matrix.sort(key=lambda item: item['error_count'], reverse=True)

    total_attempts = len(attempts)
    total_time_secs = sum((att.time_spent_seconds or 0) for att in attempts)
    total_time_hours = round(total_time_secs / 3600.0, 1)
    total_questions = sum((att.total_questions or 0) for att in attempts)

    today = timezone.now().date()
    today_attempts = [att for att in attempts if attempt_local_date(att) == today]
    today_seconds = sum((att.time_spent_seconds or 0) for att in today_attempts)
    today_minutes = int(today_seconds / 60)
    daily_goal_mins = profile.daily_goal_minutes or 30
    daily_completion_pct = round(min(100.0, (today_minutes / max(1, daily_goal_mins)) * 100.0), 1)

    study_stats = {
        'total_practice_attempts': total_attempts,
        'total_time_spent_seconds': total_time_secs,
        'total_time_spent_hours': total_time_hours,
        'total_questions_answered': total_questions,
        'daily_goal_minutes': daily_goal_mins,
        'today_time_spent_minutes': today_minutes,
        'daily_goal_completion_pct': daily_completion_pct,
    }

    return {
        'overall_estimated_band': overall_estimated_band,
        'target_overall_band': target_overall,
        'band_breakdown': band_breakdown,
        'skill_growth_curves': skill_growth_curves,
        'accuracy_rates': accuracy_rates,
        'weakness_matrix': weakness_matrix[:8],
        'study_stats': study_stats,
    }


def build_progress_trends(*, profile, attempts, timeframe, days_count, start_date) -> dict:
    attempts_by_day = {}
    for att in attempts:
        d_str = att.created_at.date().strftime('%Y-%m-%d')
        attempts_by_day.setdefault(d_str, []).append(att)

    base_reading = 6.0
    base_listening = 6.0
    base_writing = 5.5
    base_speaking = 5.5

    curr_r = base_reading
    curr_l = base_listening
    curr_w = base_writing
    curr_s = base_speaking

    daily_trends = []
    for i in range(days_count):
        d = start_date + datetime.timedelta(days=i)
        d_str = d.strftime('%Y-%m-%d')
        day_atts = attempts_by_day.get(d_str, [])

        attempts_count = len(day_atts)
        time_spent = sum([att.time_spent_seconds for att in day_atts])

        if day_atts:
            day_acc = sum([att.accuracy_rate for att in day_atts]) / float(attempts_count)
            for att in day_atts:
                band = att.band_score or (4.0 + (att.accuracy_rate / 100.0) * 5.0)
                if att.skill == 'reading':
                    curr_r = round((curr_r * 0.7 + band * 0.3), 2)
                elif att.skill == 'listening':
                    curr_l = round((curr_l * 0.7 + band * 0.3), 2)
                elif att.skill == 'writing':
                    curr_w = round((curr_w * 0.7 + band * 0.3), 2)
                elif att.skill == 'speaking':
                    curr_s = round((curr_s * 0.7 + band * 0.3), 2)
        else:
            day_acc = 70.0 + (i % 5) * 1.5

        r_band = round_ielts_band(curr_r)
        l_band = round_ielts_band(curr_l)
        w_band = round_ielts_band(curr_w)
        s_band = round_ielts_band(curr_s)
        o_band = round_ielts_band((r_band + l_band + w_band + s_band) / 4.0)

        daily_trends.append({
            'date': d_str,
            'overall_band': float(o_band),
            'reading_band': float(r_band),
            'listening_band': float(l_band),
            'writing_band': float(w_band),
            'speaking_band': float(s_band),
            'accuracy_rate': round(float(day_acc), 1),
            'attempts_count': attempts_count,
            'time_spent_seconds': time_spent,
        })

    first_band = daily_trends[0]['overall_band']
    last_band = daily_trends[-1]['overall_band']
    band_diff = last_band - first_band
    weeks = days_count / 7.0
    velocity = round(band_diff / weeks, 2)
    if velocity <= 0.0:
        velocity = 0.15

    target_band = profile.target_overall_band or 7.0
    remaining_band = max(0.0, target_band - last_band)
    est_days = int((remaining_band / velocity) * 7.0) if velocity > 0 else 30

    historical_milestones = [
        f"Placement Diagnostic Completed (Baseline Band {first_band})",
        f"Achieved Active Practice Milestone",
        f"Reached Band {last_band} Overall Estimated Band",
        f"Target Band {target_band} Projected in {est_days} Days"
    ]

    return {
        'timeframe': timeframe,
        'band_velocity_per_week': velocity,
        'estimated_days_to_target': est_days,
        'daily_trends': daily_trends,
        'historical_milestones': historical_milestones,
    }
