class ContentRegistryService:
    """
    Stateless registry service to query across all content models.
    """
    @classmethod
    def query_content(cls, content_type=None, cefr_level=None, skill=None, category=None, 
                      is_premium=None, locale='en', band_min=None, band_max=None, tags=None, limit=50):
        """
        Queries across ALL content models and returns unified results.
        """
        results = []
        return results

    @classmethod
    def get_content_stats(cls):
        """
        Returns stats with counts per content_type and per CEFR level.
        """
        return {}

    @classmethod
    def get_content_by_type_and_id(cls, content_type, content_id):
        """
        Returns full content details for a specific content type and ID.
        """
        return {}
