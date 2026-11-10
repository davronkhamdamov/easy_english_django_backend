import time
import logging
from celery import Task
from django_app.shared.ai.exceptions import (
    AIEngineUnavailable,
    AIEngineTimeout,
    AIEngineRateLimited,
)

logger = logging.getLogger(__name__)

RETRYABLE_EXCEPTIONS = (
    AIEngineUnavailable,
    AIEngineTimeout,
    AIEngineRateLimited,
    ConnectionError,
    TimeoutError,
    OSError,
)


class BaseTask(Task):
    """
    Base Celery Task class providing:
      - Observability: Logs task_id, request_id, and execution timing
      - Bounded Retry Policy: Automatic exponential backoff for retryable network/service errors
      - Clean Exception Handling: Does not retry non-retryable logical errors
    """
    abstract = True
    max_retries = 3
    default_retry_delay = 5  # Initial 5s delay

    def __call__(self, *args, **kwargs):
        task_id = self.request.id or 'eager'
        request_id = kwargs.get('request_id') or 'N/A'
        task_name = self.name

        logger.info(f"[Celery Start] Task={task_name} task_id={task_id} request_id={request_id}")
        start_time = time.time()

        try:
            result = super().__call__(*args, **kwargs)
            duration = round(time.time() - start_time, 3)
            logger.info(f"[Celery Success] Task={task_name} task_id={task_id} request_id={request_id} duration={duration}s")
            return result
        except RETRYABLE_EXCEPTIONS as exc:
            duration = round(time.time() - start_time, 3)
            retry_count = self.request.retries
            logger.warning(f"[Celery Retry] Task={task_name} task_id={task_id} request_id={request_id} attempt={retry_count + 1}/{self.max_retries} duration={duration}s error={exc}")
            # Exponential backoff retry: 5s, 10s, 20s
            countdown = self.default_retry_delay * (2 ** retry_count)
            raise self.retry(exc=exc, countdown=countdown)
        except Exception as exc:
            duration = round(time.time() - start_time, 3)
            logger.error(f"[Celery Failure] Task={task_name} task_id={task_id} request_id={request_id} duration={duration}s error={exc}", exc_info=True)
            raise
