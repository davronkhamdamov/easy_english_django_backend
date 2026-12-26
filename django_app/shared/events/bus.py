"""
Shared EventBus implementation for cross-feature decoupled event publishing and handling.
"""

class EventBus:
    _handlers = {}

    @classmethod
    def register(cls, event_type, handler_fn):
        if event_type not in cls._handlers:
            cls._handlers[event_type] = []
        cls._handlers[event_type].append(handler_fn)

    @classmethod
    def publish(cls, event_type, user, payload=None, module_type='', content_id=''):
        payload = payload or {}
        
        # Lazy import of LearningEvent model from features.analytics.models
        from django_app.features.analytics.models import LearningEvent
        from django_app.shared.graph import graph_backend_enabled

        if graph_backend_enabled():
            from django_app.shared.graph_repository import GraphRepository

            event = GraphRepository(LearningEvent).create(
                user=user,
                event_type=event_type,
                module_type=module_type,
                content_id=content_id,
                payload=payload,
            )
        else:
            event = LearningEvent.objects.create(
                user=user,
                event_type=event_type,
                module_type=module_type,
                content_id=content_id,
                payload=payload
            )
        handlers = cls.get_handlers(event_type)
        for handler in handlers:
            try:
                handler(event)
            except Exception:
                import logging
                logging.getLogger(__name__).exception(
                    'EventBus handler failed for event type %s', event_type
                )
        return event

    @classmethod
    def get_handlers(cls, event_type):
        return cls._handlers.get(event_type, [])
