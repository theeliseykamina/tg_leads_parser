# app/signals.py
"""
Модуль сигналов для pre-filter v2.1.
Реализует жёсткую логику: "1 сильный или 2 попадания" + контекстные пары + минус-фильтры.

v2.1 изменения:
- "купить/покупать" требует контекст недвижимости (не ёлки/омывайка)
- "застройщик" в длинных текстах с политиками = news_copypaste
- "приёмка" = post_purchase (уже купил), не HOT
- "ипотека" с прошедшим временем = post_purchase
- "банк" требует контекст ипотеки/кредита
"""
import re
from typing import Dict, List, Tuple, Set, Optional
from datetime import datetime, timedelta


# ============================================================================
# ВЕРСИЯ ФИЛЬТРА
# ============================================================================
FILTER_VERSION = "v2.1"


# ============================================================================
# КОНТЕКСТ НЕДВИЖИМОСТИ (для проверки "купить/покупать/банк")
# ============================================================================

CONTEXT_REALTY = [
    r"\bквартир\w*",
    r"\bстуди\w*",
    r"\bоднушк\w*",
    r"\bдвушк\w*",
    r"\bтрешк\w*",
    r"\bтр[её]шк\w*",
    r"\b[1-4]\s*к\s*кв\w*",
    r"\bкв\b",
    r"\bм[²2]\b",
    r"\bметр\w*",
    r"\bкорпус\w*",
    r"\bэтаж\w*",
    r"\bпланировк\w*",
    r"\bипотек\w*",
    r"\bрассрочк\w*",
    r"\bзастройщик\w*",
    r"\bдду\b",
    r"\bпереуступк\w*",
    r"\bновострой\w*",
    r"\bжк\b",
    # Дополнительные для "брать"
    r"\bсекци\w*",
    r"\bочередь\b",
    r"\bсдач\w*",
]


# ============================================================================
# СИЛЬНЫЕ СИГНАЛЫ (дают право быть кандидатом)
# ============================================================================

# A) Намерение покупки / выбор (самое сильное → HOT)
# УБРАНЫ: покупа*, купить, купили, купим — они требуют контекста (проверка отдельно)
SIGNALS_A_INTENTION = [
    # Явные фразы с контекстом недвижимости
    r"\bвзять\s+квартир\w*",
    r"\bновострой\w*",
    r"\bвыбираем\b",
    r"\bвыбираю\b",
    r"\bрассматрива\w+",
    r"\bсобираюсь\b",
    r"\bсобираемся\b",
    r"\bпланирую\b",
    r"\bпланируем\b",
    r"\bдумаю\s+брать\b",
    r"\bдумаем\s+брать\b",
    r"\bхотим\s+(?:купить|взять|брать)\b",
    r"\bхочу\s+(?:купить|взять|брать)\b",
    r"\bприсматрива\w+",
    r"\bидет\s+сделка\b",
    r"\bид[её]т\s+сделка\b",
    r"\bбер[её]м\s+за\b",
    r"\bберем\s+за\b",
]

# Слова, требующие контекста недвижимости (проверяются отдельно)
SIGNALS_A_NEED_CONTEXT = [
    r"\bпокупа\w*",
    r"\bкупить\b",
    r"\bкупили\b",
    r"\bкупим\b",
    r"\bберем\b",
    r"\bбер[её]м\b",
    r"\bбрать\b",  # добавлено
]

# B) Ипотека / финансы (сильный → HOT если есть вопрос)
# УБРАНЫ: банк* — требует контекста
SIGNALS_B_FINANCE = [
    r"\bипотек\w*",
    r"\bставк\w+",  # ставка, ставки
    r"\bодобр\w+",  # одобрение, одобрили
    r"\bпв\b",
    r"\bпервоначальн\w*",
    r"\bсемейн\w*\s*(?:ипотек|программ)\w*",
    r"\bсубсид\w*",
    r"\bгосподдерж\w*",
    r"\bтранш\w*",
    r"\bрефинанс\w*",
    r"\bрассрочк\w*",
]

# Слова "банк", требующие контекста ипотеки (исключаем банкомат)
SIGNALS_B_BANK_NEED_CONTEXT = [
    r"\bбанк(?!омат)\w*",  # банк, но НЕ банкомат
]

# Контекст для "банк" (должен быть рядом)
CONTEXT_BANK_POSITIVE = [
    r"\bипотек\w*",
    r"\bкредит\w*",
    r"\bодобр\w+",
    r"\bставк\w*",
    r"\bзаявк\w*",
    r"\bподать\b",
    r"\bподавать\b",
    r"\bоформ\w*",
    r"\bсбер\w*",
    r"\bвтб\b",
    r"\bальфа\b",
    r"\bдом\.?\s*рф\b",
]

# C) Сделка / юридическое (сильный → WARM)
# "застройщик" проверяется на news_copypaste отдельно
SIGNALS_C_DEAL = [
    r"\bдду\b",
    r"\bэскроу\b",
    r"\bдоговор\w*",
    r"\bнеустойк\w*",
    r"\bпереуступк\w*",
    r"\bзастройщик\w*",
]

# D) Сдача / ключи (без приёмки — она теперь post_purchase)
# "очередь" требует контекста сдачи (проверяется отдельно)
SIGNALS_D_HANDOVER = [
    r"\bсдача\b",
    r"\bсрок\w*\s+сдач\w*",
    r"\bочередь\s+(?:сдач|корпус|дом)\w*",  # только с контекстом сдачи
    r"\b\d+\s*очередь\b",  # "3 очередь"
    r"\bакт\s+(?:прием|при[её]м)\w*",
]

# E) Характеристики объекта (сильные ТОЛЬКО с контекстом покупки!)
SIGNALS_E_OBJECT = [
    r"\bкорпус\w*",
    r"\bсекци\w*",
    r"\bпланировк\w*",
    r"\bэтаж\w*",
    r"\bметраж\w*",
    r"\bкв\.?\s*м\b",
    r"\bм[²2]\b",
    r"\bквадрат\w*",
    r"\bстуди\w*",
    r"\bевро\s*[23]\w*",
    r"\bевродв\w*",
    r"\bевротр\w*",
    r"\b[1-4]\s*к\s*кв\w*",
    r"\b(?:одно|двух|тр[её]х|четыр[её]х)комнатн\w*",
]


# ============================================================================
# POST_PURCHASE сигналы (уже купил — не горячий лид)
# ============================================================================

SIGNALS_POST_PURCHASE = [
    r"\bприемк\w*",
    r"\bпри[её]мк\w*",
    r"\bприемщик\w*",
    r"\bпри[её]мщик\w*",
    r"\bобмер\w*\s+(?:при|на)\s+приемк\w*",
    r"\bзаказывал\w*\s+приемк\w*",
]

# Ипотека в прошедшем времени = уже взял (ТОЛЬКО утверждения о себе, не вопросы)
# НЕ ловим "кто брал ипотеку" - это вопрос о чужом опыте
SIGNALS_MORTGAGE_PAST = [
    # Утверждения от первого лица
    r"\bя\s+(?:взял|оформил|брал)\s+ипотек\w*",
    r"\bмы\s+(?:взяли|оформили|брали)\s+ипотек\w*",
    r"\bу\s+меня\s+ипотек\w*\s+\d",  # "у меня ипотека 5.5%"
    r"\bу\s+нас\s+ипотек\w*\s+\d",
    r"\bмы\s+(?:взяли|оформили|брали)\s+(?:с\s+)?(?:удорожани|субсиди)\w*",
    r"\bстраховк\w*\s+по\s+ипотек\w*",
    r"\bстраховк\w*\s+ипотечн\w*",
    r"\bплач\w+\s+ипотек\w*",  # "плачу ипотеку"
    r"\bвыплачива\w+\s+ипотек\w*",
]


# ============================================================================
# СЛАБЫЕ СИГНАЛЫ (НЕ дают право быть кандидатом, только усиливают)
# ============================================================================

SIGNALS_WEAK = [
    r"\bподскажите\b",
    r"\bпожалуйста\b",
    r"\bпж\b",
    r"\bплиз\b",
    r"\bкто\s+сталкивал\w*",
    r"\bкто-нибудь\b",
    r"\bкто-то\b",
    r"\bесть\s+опыт\b",
    r"\bкак\s+думаете\b",
    r"\bчто\s+скажете\b",
    r"\bпосоветуйте\b",
    r"\bможет\s+кто\b",
    r"\bпомогите\b",
    r"\bвопрос\b",
]


# ============================================================================
# КОНТЕКСТНЫЕ СЛОВА (для проверки пар)
# ============================================================================

# Контекст покупки для E-сигналов
CONTEXT_PURCHASE = [
    r"\bжк\b", r"\bдом\b", r"\bквартир\w*", r"\bновострой\w*",
    r"\bпокуп\w*", r"\bбер[её]м\b", r"\bрассматрива\w*",
    r"\bипотек\w*", r"\bключ\w*", r"\bсдача\b",
    r"\bдду\b", r"\bэскроу\b", r"\bвыбира\w*",
    # Вопросительные формы тоже считаются контекстом
    r"\bподскажите\b", r"\bпосоветуйте\b", r"\bкто\s+знает\b",
    r"\bкак\s+(?:думаете|считаете)\b",
]

# Контекст для "ключи" - положительный
CONTEXT_KEYS_POSITIVE = [
    r"\bвыда\w*", r"\bполучи\w*", r"\bпереда\w*",
    r"\bот\s+квартир\w*", r"\bсдача\b",
    r"\bакт\b", r"\bпередач\w*", r"\bвведен\b", r"\bввод\b",
]

# Контекст для "ключи" - отрицательный (lifestyle)
CONTEXT_KEYS_NEGATIVE = [
    r"\bпотерял\w*", r"\bнаш[её]л\w*", r"\bбрелок\w*",
    r"\bдомофон\w*", r"\bпаркинг\w*", r"\bоткрыва\w*",
]

# Контекст для "шум" - положительный (выбор)
CONTEXT_NOISE_POSITIVE = [
    r"\bстоит\s+ли\s+брать\b", r"\bпокупать\b",
    r"\bрассматрива\w*", r"\bвыбира\w*", r"\bдумаем\s+брать\b",
]


# ============================================================================
# МИНУС-ФИЛЬТРЫ (жёсткое отбрасывание)
# ============================================================================

# NEWS_FILTER - новости/репосты
FILTER_NEWS = [
    r"\bподписаться\b",
    r"\bприслать\s+новость\b",
    r"\bMash\b",
    r"\bBaza\b",
    r"\bSHOT\b",
    r"\bРИА\b",
    r"\bТАСС\b",
    r"\bИнтерфакс\b",
    r"\bforwarded\b",
    r"\bрепост\b",
    r"\bисточник\b",
    r"https?://",
    r"t\.me/",
]

# NEWS_COPYPASTE - длинные тексты с политиками/госорганами + застройщик
FILTER_NEWS_COPYPASTE_TRIGGERS = [
    r"\bпутин\w*",
    r"\bмишустин\w*",
    r"\bправительств\w*",
    r"\bфас\b",
    r"\bминстро\w*",
    r"\bминфин\w*",
    r"\bцб\b",
    r"\bцентробанк\w*",
    r"\bгосдум\w*",
    r"\bзаконопроект\w*",
    r"\bпоручи\w*",
    r"\bмораторий\w*",
    r"\bнарушивш\w*",
    r"\bпризнал\w*",
    r"\bоштрафов\w*",
    r"\bэксперт\w*\s+(?:считают|полагают|отмечают)",
    r"\bрынок\w*\s+недвижимост\w*",  # общие рассуждения о рынке
]

# Комбинации, которые явно новостные (независимо от длины)
FILTER_NEWS_EXPLICIT = [
    r"\bфас\s+признал\w*",
    r"\bпризнал\w*\s+нарушивш\w*",
    r"\bоштрафов\w*\s+(?:застройщик|компани|пик|лср)\w*",
    r"\b(?:пик|лср|пионер|сетл)\w*\s+(?:нарушил|оштрафован|признан)\w*",
]

# Минимальная длина для news_copypaste
NEWS_COPYPASTE_MIN_LENGTH = 200

# RENT_FILTER - аренда
FILTER_RENT = [
    r"\bснять\b",
    r"\bсниму\b",
    r"\bсдается\b",
    r"\bсда[её]тся\b",
    r"\bсдам\b",
    r"\bсдаю\b",
    r"\bаренд\w*",
    r"\bпосуточн\w*",
]

# ADS_FILTER - объявления о продаже
FILTER_ADS = [
    r"\bпродам\b",
    r"\bпрода[её]тся\b",
    r"\bцена\b",
    r"[₽]",
    r"\d+\s*(?:руб|р\b|₽)",
    r"(?:\+7|8)\s*[\(\-]?\s*9\d{2}\s*[\)\-]?\s*\d{3}\s*[\-]?\s*\d{2}\s*[\-]?\s*\d{2}",
]

# SERVICE/LIFESTYLE_FILTER - эксплуатация/бытовуха
FILTER_SERVICE = [
    r"\bук\b",
    r"\bуправляющ\w*\s*компан\w*",
    r"\bосвещени\w*",
    r"\bтротуар\w*",
    r"\bзаявк\w*",
    r"\bдомофон\w*",
    r"\bвытяжк\w*",
    r"\bдует\b",
    r"\bремонт\w*\s+(?:в\s+)?подъезд\w*",
    r"\bпаркинг\w*\s+открыть\b",
    r"\bпотерял\w*",
    r"\bнаш[её]л\w*",
    r"\bбрелок\w*",
    r"\bшкол\w*",
    r"\bсадик\w*",
    r"\bдетск\w*\s+сад\w*",
]

# NOISE_FILTER - бытовые покупки (ёлки, еда и т.п.)
FILTER_NOISE_PURCHASES = [
    r"\bгде\s+купить\s+(?:ёлк|елк|омыва|творог|молок|хлеб|продукт|мебел|кухн|роутер|номер)\w*",
    r"\bкупить\s+(?:ёлк|елк|омыва|творог|молок|хлеб|продукт|мебел|кухн|роутер|номер)\w*",
    r"\bкупил\w*\s+(?:ёлк|елк|омыва|творог|молок|хлеб|продукт|мебел|кухн|роутер)\w*",
    r"\bпокупа\w*\s+(?:ёлк|елк|омыва|творог|молок|хлеб|продукт|мебел|кухн|роутер)\w*",
    r"\bгде\s+(?:ёлк|елк|омыва|творог)\w*",
    r"\bкакой\s+творог\b",
    r"\bгос\s*номер\b",
]


# ============================================================================
# ФУНКЦИИ
# ============================================================================

def normalize_text(text: str) -> str:
    """Нормализация текста: lowercase, ё→е, убираем лишние пробелы."""
    if not text:
        return ""
    text = text.lower()
    text = text.replace("ё", "е")
    text = re.sub(r'\s+', ' ', text)
    text = text.strip()
    return text


def find_signals(text: str, patterns: List[str]) -> List[str]:
    """Найти все сигналы из списка паттернов в тексте."""
    found = []
    for pattern in patterns:
        matches = re.findall(pattern, text, re.IGNORECASE)
        if matches:
            found.extend(matches)
    return found


def has_any_signal(text: str, patterns: List[str]) -> bool:
    """Проверить, есть ли хотя бы один сигнал."""
    for pattern in patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return True
    return False


def check_context_nearby(text: str, trigger_patterns: List[str], context_patterns: List[str], window: int = 100) -> bool:
    """
    Проверить, есть ли контекст рядом с триггером.
    window - количество символов для поиска контекста.
    """
    for trigger in trigger_patterns:
        for match in re.finditer(trigger, text, re.IGNORECASE):
            start = max(0, match.start() - window)
            end = min(len(text), match.end() + window)
            context_area = text[start:end]
            
            for ctx in context_patterns:
                if re.search(ctx, context_area, re.IGNORECASE):
                    return True
    return False


def check_minus_filters(text: str) -> Tuple[bool, str]:
    """
    Проверить минус-фильтры.
    Возвращает (is_filtered, reason).
    """
    # NOISE_FILTER - бытовые покупки (ёлки, еда) - проверяем ПЕРВЫМ
    if has_any_signal(text, FILTER_NOISE_PURCHASES):
        return True, "noise_purchase"
    
    # NEWS_FILTER
    if has_any_signal(text, FILTER_NEWS):
        return True, "news_filter"
    
    # NEWS_COPYPASTE - длинные тексты с политиками + застройщик
    if len(text) > NEWS_COPYPASTE_MIN_LENGTH and has_any_signal(text, FILTER_NEWS_COPYPASTE_TRIGGERS):
        return True, "news_copypaste"
    
    # Явные новостные паттерны (независимо от длины)
    if has_any_signal(text, FILTER_NEWS_EXPLICIT):
        return True, "news_explicit"
    
    # RENT_FILTER
    if has_any_signal(text, FILTER_RENT):
        return True, "rent_filter"
    
    # ADS_FILTER
    if has_any_signal(text, FILTER_ADS):
        return True, "ads_filter"
    
    # SERVICE_FILTER - только если нет намерения покупки
    if has_any_signal(text, FILTER_SERVICE):
        if not has_any_signal(text, SIGNALS_A_INTENTION) and not has_any_signal(text, SIGNALS_B_FINANCE):
            return True, "service_filter"
    
    return False, None


def check_post_purchase(text: str) -> Tuple[bool, str]:
    """
    Проверить, является ли сообщение post_purchase (уже купил).
    Возвращает (is_post_purchase, reason).
    """
    # Приёмка = уже купил
    if has_any_signal(text, SIGNALS_POST_PURCHASE):
        return True, "post_purchase_priemka"
    
    # Ипотека в прошедшем времени = уже взял
    if has_any_signal(text, SIGNALS_MORTGAGE_PAST):
        return True, "post_purchase_mortgage_past"
    
    return False, None


def check_buy_context(text: str) -> bool:
    """
    Проверить контекст для слов "купить/покупать/берём".
    Возвращает True, если есть контекст недвижимости.
    """
    buy_patterns = SIGNALS_A_NEED_CONTEXT
    
    if not has_any_signal(text, buy_patterns):
        return True  # нет слов "купить" - не проверяем
    
    # Есть контекст недвижимости рядом? (увеличен window для коротких сообщений)
    if check_context_nearby(text, buy_patterns, CONTEXT_REALTY, window=150):
        return True
    
    # Для коротких текстов проверяем весь текст
    if len(text) < 100 and has_any_signal(text, CONTEXT_REALTY):
        return True
    
    return False  # "купить" без контекста недвижимости


def check_bank_context(text: str) -> List[str]:
    """
    Проверить контекст для слова "банк".
    Возвращает найденные сигналы "банк" только если есть контекст ипотеки.
    """
    if not has_any_signal(text, SIGNALS_B_BANK_NEED_CONTEXT):
        return []  # нет слова "банк"
    
    # Есть контекст ипотеки/кредита?
    if check_context_nearby(text, SIGNALS_B_BANK_NEED_CONTEXT, CONTEXT_BANK_POSITIVE, window=80):
        return find_signals(text, SIGNALS_B_BANK_NEED_CONTEXT)
    
    return []  # "банк" без контекста ипотеки = игнор


def check_keys_context(text: str) -> bool:
    """Проверить контекст для слова 'ключи'."""
    keys_pattern = [r"\bключ\w*"]
    
    if not has_any_signal(text, keys_pattern):
        return True  # нет ключей - не проверяем
    
    # Есть негативный контекст?
    if check_context_nearby(text, keys_pattern, CONTEXT_KEYS_NEGATIVE, window=50):
        return False  # lifestyle контекст
    
    # Есть позитивный контекст?
    if check_context_nearby(text, keys_pattern, CONTEXT_KEYS_POSITIVE, window=50):
        return True
    
    # Нет явного контекста - пропускаем с осторожностью
    return True


def check_noise_context(text: str) -> bool:
    """Проверить контекст для слова 'шум'."""
    noise_pattern = [r"\bшум\w*", r"\bшумоизоляц\w*"]
    
    if not has_any_signal(text, noise_pattern):
        return True  # нет шума - не проверяем
    
    # Есть контекст выбора?
    if check_context_nearby(text, noise_pattern, CONTEXT_NOISE_POSITIVE, window=100):
        return True
    
    # Есть контекст покупки вообще?
    if has_any_signal(text, SIGNALS_A_INTENTION) or has_any_signal(text, SIGNALS_B_FINANCE):
        return True
    
    return False  # шум без контекста покупки


def check_object_signals_context(text: str) -> bool:
    """
    Проверить контекст для E-сигналов (корпус/этаж/планировка).
    Они валидны только в контексте покупки.
    """
    if not has_any_signal(text, SIGNALS_E_OBJECT):
        return True  # нет E-сигналов - не проверяем
    
    # Есть контекст покупки?
    if check_context_nearby(text, SIGNALS_E_OBJECT, CONTEXT_PURCHASE, window=150):
        return True
    
    # Есть явное намерение?
    if has_any_signal(text, SIGNALS_A_INTENTION):
        return True
    
    if has_any_signal(text, SIGNALS_B_FINANCE):
        return True
    
    if has_any_signal(text, SIGNALS_C_DEAL):
        return True
    
    if has_any_signal(text, SIGNALS_D_HANDOVER):
        return True
    
    return False  # E-сигналы без контекста покупки


def analyze_message(text: str) -> Dict:
    """
    Анализирует сообщение по логике v2.1.
    
    Правило: "1 сильный или 2 попадания"
    
    Новое в v2.1:
    - "купить" требует контекст недвижимости
    - "банк" требует контекст ипотеки
    - "приёмка" = post_purchase (уже купил)
    - "ипотека взял/оформил" = post_purchase
    - Длинные тексты с политиками = news_copypaste
    
    Возвращает:
    {
        "text_normalized": str,
        "has_question_mark": bool,
        "signals_a": [...],
        "signals_b": [...],
        "signals_c": [...],
        "signals_d": [...],
        "signals_e": [...],
        "signals_weak": [...],
        "matched_signals": [...],
        "signal_score": float,
        "status": "candidate_hot" | "candidate_warm" | "post_purchase" | "discarded",
        "reason_category": str
    }
    """
    if not text:
        return {
            "text_normalized": "",
            "has_question_mark": False,
            "signals_a": [], "signals_b": [], "signals_c": [],
            "signals_d": [], "signals_e": [], "signals_weak": [],
            "matched_signals": [],
            "signal_score": 0.0,
            "status": "discarded",
            "reason_category": "empty_text"
        }
    
    normalized = normalize_text(text)
    has_question = "?" in text
    
    # SHORT_FILTER
    if len(normalized) < 15:
        # Проверяем, есть ли хотя бы сильные сигналы
        if not has_any_signal(normalized, SIGNALS_A_INTENTION + SIGNALS_B_FINANCE):
            return {
                "text_normalized": normalized,
                "has_question_mark": has_question,
                "signals_a": [], "signals_b": [], "signals_c": [],
                "signals_d": [], "signals_e": [], "signals_weak": [],
                "matched_signals": [],
                "signal_score": 0.0,
                "status": "discarded",
                "reason_category": "short_filter"
            }
    
    # МИНУС-ФИЛЬТРЫ
    is_filtered, filter_reason = check_minus_filters(normalized)
    if is_filtered:
        return {
            "text_normalized": normalized,
            "has_question_mark": has_question,
            "signals_a": [], "signals_b": [], "signals_c": [],
            "signals_d": [], "signals_e": [], "signals_weak": [],
            "matched_signals": [],
            "signal_score": 0.0,
            "status": "discarded",
            "reason_category": filter_reason
        }
    
    # POST_PURCHASE (приёмка, ипотека в прошлом)
    is_post, post_reason = check_post_purchase(normalized)
    if is_post:
        # Собираем сигналы для статистики
        signals_a = find_signals(normalized, SIGNALS_A_INTENTION)
        signals_b = find_signals(normalized, SIGNALS_B_FINANCE)
        signals_d = find_signals(normalized, SIGNALS_D_HANDOVER)
        all_signals = signals_a + signals_b + signals_d
        
        return {
            "text_normalized": normalized,
            "has_question_mark": has_question,
            "signals_a": signals_a, "signals_b": signals_b, "signals_c": [],
            "signals_d": signals_d, "signals_e": [], "signals_weak": [],
            "matched_signals": all_signals,
            "signal_score": 1.0,  # низкий скор для post_purchase
            "status": "post_purchase",
            "reason_category": post_reason
        }
    
    # КОНТЕКСТНЫЕ ПРОВЕРКИ
    
    # "купить/покупать" без контекста недвижимости = мусор
    if not check_buy_context(normalized):
        return {
            "text_normalized": normalized,
            "has_question_mark": has_question,
            "signals_a": [], "signals_b": [], "signals_c": [],
            "signals_d": [], "signals_e": [], "signals_weak": [],
            "matched_signals": [],
            "signal_score": 0.0,
            "status": "discarded",
            "reason_category": "buy_no_realty_context"
        }
    
    if not check_keys_context(normalized):
        return {
            "text_normalized": normalized,
            "has_question_mark": has_question,
            "signals_a": [], "signals_b": [], "signals_c": [],
            "signals_d": [], "signals_e": [], "signals_weak": [],
            "matched_signals": [],
            "signal_score": 0.0,
            "status": "discarded",
            "reason_category": "keys_lifestyle_context"
        }
    
    if not check_noise_context(normalized):
        return {
            "text_normalized": normalized,
            "has_question_mark": has_question,
            "signals_a": [], "signals_b": [], "signals_c": [],
            "signals_d": [], "signals_e": [], "signals_weak": [],
            "matched_signals": [],
            "signal_score": 0.0,
            "status": "discarded",
            "reason_category": "noise_no_purchase_context"
        }
    
    # НАХОДИМ СИГНАЛЫ
    
    # A-сигналы: базовые + контекстные (купить с контекстом)
    signals_a = find_signals(normalized, SIGNALS_A_INTENTION)
    # Добавляем "купить/покупать" если есть контекст (уже проверили выше)
    if has_any_signal(normalized, SIGNALS_A_NEED_CONTEXT) and check_buy_context(normalized):
        signals_a.extend(find_signals(normalized, SIGNALS_A_NEED_CONTEXT))
    
    # B-сигналы: базовые + банк с контекстом
    signals_b = find_signals(normalized, SIGNALS_B_FINANCE)
    bank_signals = check_bank_context(normalized)
    signals_b.extend(bank_signals)
    
    signals_c = find_signals(normalized, SIGNALS_C_DEAL)
    signals_d = find_signals(normalized, SIGNALS_D_HANDOVER)
    signals_e = find_signals(normalized, SIGNALS_E_OBJECT)
    signals_weak = find_signals(normalized, SIGNALS_WEAK)
    
    # E-сигналы валидны только с контекстом
    e_valid = check_object_signals_context(normalized)
    if not e_valid:
        signals_e = []  # обнуляем E-сигналы без контекста
    
    # Считаем сильные сигналы
    strong_count = len(signals_a) + len(signals_b) + len(signals_c) + len(signals_d)
    if e_valid:
        strong_count += len(signals_e)
    
    weak_count = len(signals_weak)
    total_signals = strong_count + weak_count
    
    all_signals = signals_a + signals_b + signals_c + signals_d
    if e_valid:
        all_signals += signals_e
    all_signals += signals_weak
    
    # ПРАВИЛО ДОПУСКА: "1 сильный или 2 попадания"
    is_candidate = False
    status = "discarded"
    reason = "no_signals"
    
    # Условие 1: есть хотя бы 1 сильный сигнал из A/B/C/D
    if signals_a or signals_b or signals_c or signals_d:
        is_candidate = True
        reason = "strong_signal_abcd"
    
    # Условие 2: 2 попадания, хотя бы один из недвижимости
    elif total_signals >= 2 and (signals_a or signals_b or signals_c or signals_d or (e_valid and signals_e)):
        is_candidate = True
        reason = "two_signals_rule"
    
    # E-сигналы с контекстом тоже могут быть кандидатом
    elif e_valid and signals_e and (has_question or signals_weak):
        is_candidate = True
        reason = "object_with_context"
    
    if not is_candidate:
        return {
            "text_normalized": normalized,
            "has_question_mark": has_question,
            "signals_a": signals_a, "signals_b": signals_b, "signals_c": signals_c,
            "signals_d": signals_d, "signals_e": signals_e if e_valid else [],
            "signals_weak": signals_weak,
            "matched_signals": all_signals,
            "signal_score": 0.0,
            "status": "discarded",
            "reason_category": reason
        }
    
    # ОПРЕДЕЛЯЕМ HOT vs WARM
    is_hot = False
    
    # HOT: есть намерение покупки (A)
    if signals_a:
        is_hot = True
        reason = "intention_A"
    
    # HOT: ипотека/банк (B) + вопрос
    elif signals_b and (has_question or signals_weak):
        is_hot = True
        reason = "finance_B_with_question"
    
    # HOT: "выбираю между" + характеристики (E с контекстом)
    elif re.search(r"выбира\w*\s+(?:между|либо|или)", normalized) and e_valid and signals_e:
        is_hot = True
        reason = "choosing_between_objects"
    
    # Иначе WARM
    if is_hot:
        status = "candidate_hot"
    else:
        status = "candidate_warm"
        if signals_c:
            reason = "deal_signals_C"
        elif signals_d:
            reason = "handover_signals_D"
        elif e_valid and signals_e:
            reason = "object_signals_E_context"
    
    # SCORE
    score = 0.0
    score += len(signals_a) * 5.0  # намерение - самое важное
    score += len(signals_b) * 4.0  # финансы
    score += len(signals_c) * 3.0  # сделка
    score += len(signals_d) * 2.0  # сдача/ключи (понижен с 3.0)
    if e_valid:
        score += len(signals_e) * 2.0  # объект с контекстом
    score += len(signals_weak) * 0.5  # слабые
    if has_question:
        score += 1.0
    
    return {
        "text_normalized": normalized,
        "has_question_mark": has_question,
        "signals_a": signals_a,
        "signals_b": signals_b,
        "signals_c": signals_c,
        "signals_d": signals_d,
        "signals_e": signals_e if e_valid else [],
        "signals_weak": signals_weak,
        "matched_signals": all_signals,
        "signal_score": score,
        "status": status,
        "reason_category": reason
    }


def upgrade_by_repeat(current_status: str, repeat_after_6h: bool) -> str:
    """Апгрейд статуса по повторяемости."""
    if not repeat_after_6h:
        return current_status
    
    if current_status == "candidate_warm":
        return "candidate_hot"
    elif current_status == "candidate_hot":
        return "candidate_hot_priority"
    
    return current_status


def detect_jk_from_text(text: str, jk_dictionary: List[Tuple[str, str]]) -> Optional[str]:
    """Определить ЖК из текста по словарю."""
    if not text:
        return None
    
    normalized = normalize_text(text)
    for pattern, jk_name in jk_dictionary:
        if pattern in normalized:
            return jk_name
    return None


def is_forwarded_news(text: str, is_forwarded: bool) -> bool:
    """Проверить, является ли сообщение пересланной новостью."""
    if not is_forwarded:
        return False
    
    if has_any_signal(text.lower() if text else "", FILTER_NEWS):
        return True
    
    return False


def is_spam_message(text: str) -> bool:
    """Проверить, является ли сообщение спамом."""
    if not text:
        return False
    
    # Много эмодзи
    emoji_pattern = re.compile(
        "["
        "\U0001F600-\U0001F64F"
        "\U0001F300-\U0001F5FF"
        "\U0001F680-\U0001F6FF"
        "\U0001F1E0-\U0001F1FF"
        "\U00002702-\U000027B0"
        "\U000024C2-\U0001F251"
        "]+", 
        flags=re.UNICODE
    )
    
    emojis = emoji_pattern.findall(text)
    total_emoji_chars = sum(len(e) for e in emojis)
    
    if len(text) > 0 and total_emoji_chars / len(text) > 0.3:
        return True
    
    # Много повторяющихся символов
    if re.search(r'(.)\1{5,}', text):
        return True
    
    return False


# ============================================================================
# ТЕСТИРОВАНИЕ
# ============================================================================

if __name__ == "__main__":
    test_messages = [
        # Должны быть HOT
        ("Подскажите, кто брал ипотеку в Сбере на новостройку? Какая сейчас ставка?", "HOT"),
        ("Рассматриваем квартиру в ЖК Северная долина, корпус 5", "HOT"),
        ("Думаем брать квартиру, выбираем между Кудрово и Девяткино", "HOT"),
        ("Хотим купить двушку, какой корпус лучше?", "HOT"),
        ("Какие сейчас ставки по ипотеке?", "HOT"),
        ("Какой банк лучше для ипотеки?", "HOT"),
        ("Какой этаж лучше брать?", "HOT"),
        ("Купить квартиру в этом ЖК - хорошая идея?", "HOT"),
        
        # Должны быть WARM
        ("А что по срокам сдачи 3 очереди?", "WARM"),
        ("ДДУ уже можно подписывать или ждать?", "WARM"),
        ("Подскажите по планировкам в 5 корпусе?", "WARM"),
        
        # Должны быть POST_PURCHASE (уже купил)
        ("Кто на приемку ходил, как там с недоделками?", "POST_PURCHASE"),
        ("Заказывали приёмку квартиры?", "POST_PURCHASE"),
        ("У меня ипотека 5.5%, страховку делать?", "POST_PURCHASE"),
        ("Мы взяли ипотеку с удорожанием", "POST_PURCHASE"),
        
        # Должны быть DISCARDED
        ("Сдам 1к квартиру в Мурино, 25000 в месяц", "DISCARDED"),
        ("Продам студию в Парнасе, срочно!", "DISCARDED"),
        ("Привет всем!", "DISCARDED"),
        ("На 3 этаже слышно крики соседей", "DISCARDED"),
        ("Потерял ключи от паркинга, кто нашёл?", "DISCARDED"),
        ("Шум от соседей достал, ремонт делают", "DISCARDED"),
        ("УК не отвечает на заявки", "DISCARDED"),
        ("https://t.me/news какая-то новость", "DISCARDED"),
        
        # v2.1: Бытовые покупки = DISCARDED
        ("Где купить ёлку?", "DISCARDED"),
        ("Где купить омывайку?", "DISCARDED"),
        ("Какой творог покупаете?", "DISCARDED"),
        ("Купил кухню в икее", "DISCARDED"),
        ("Покупали роутер, какой лучше?", "DISCARDED"),
        ("Купить гос номер где можно?", "DISCARDED"),
        
        # v2.1: "банк" без контекста = DISCARDED
        ("Где банкомат сбера?", "DISCARDED"),
        ("В отделении банка очередь", "DISCARDED"),
        
        # v2.1: Новостные копипасты = DISCARDED
        ("Путин поручил не продлевать мораторий застройщикам на выплату неустойки. Это означает, что с 1 июля застройщики будут обязаны платить неустойку за просрочку сдачи домов. Многие эксперты считают это позитивным сигналом для рынка.", "DISCARDED"),
        ("ФАС признала ПИК нарушившей закон о защите конкуренции. Компания была оштрафована на крупную сумму. Это уже не первое нарушение застройщика.", "DISCARDED"),
    ]
    
    print("=== ТЕСТИРОВАНИЕ СИГНАЛОВ v2.1 ===\n")
    
    correct = 0
    total = len(test_messages)
    
    for msg, expected in test_messages:
        result = analyze_message(msg)
        
        actual = result["status"].upper().replace("CANDIDATE_", "")
        if actual == expected:
            mark = "✓"
            correct += 1
        else:
            mark = "✗"
        
        print(f"{mark} [{expected}→{actual}] {msg[:60]}...")
        if actual != expected:
            print(f"   Reason: {result['reason_category']}")
            print(f"   Signals: A={result['signals_a']}, B={result['signals_b']}, E={result['signals_e']}")
        print()
    
    print(f"\nРезультат: {correct}/{total} ({100*correct/total:.0f}%)")
