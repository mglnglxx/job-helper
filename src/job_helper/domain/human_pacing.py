import random

START_DELAY_MIN = 10
START_DELAY_MAX = 120

STEP_PAUSE_MIN = 2
STEP_PAUSE_MAX = 6
LONG_PAUSE_PROBABILITY = 0.1
LONG_PAUSE_MIN = 15
LONG_PAUSE_MAX = 45

READING_WORDS_PER_SECOND = 5
READING_JITTER_MIN = 0.8
READING_JITTER_MAX = 1.2
READING_TIME_MIN = 3
READING_TIME_MAX = 90


def start_delay() -> float:
    return random.uniform(START_DELAY_MIN, START_DELAY_MAX)


def step_pause() -> float:
    if random.random() < LONG_PAUSE_PROBABILITY:
        return random.uniform(LONG_PAUSE_MIN, LONG_PAUSE_MAX)
    return random.uniform(STEP_PAUSE_MIN, STEP_PAUSE_MAX)


def reading_time(text: str) -> float:
    # El factor se toma siempre, también con texto vacío, para que la secuencia
    # de números al azar no dependa de la longitud.
    jitter = random.uniform(READING_JITTER_MIN, READING_JITTER_MAX)
    seconds = len(text.split()) / READING_WORDS_PER_SECOND * jitter
    return float(min(max(seconds, READING_TIME_MIN), READING_TIME_MAX))
