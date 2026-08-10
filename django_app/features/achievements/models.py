from django.db import models
from django_app.features.identity.models import User


class AchievementModel(models.Model):
    """
    Gamification achievements & milestones.
    """
    id = models.CharField(max_length=100, primary_key=True)
    title = models.CharField(max_length=200)
    description = models.TextField()
    badge_icon = models.CharField(max_length=50, default='trophy')
    category = models.CharField(max_length=50, default='general')
    required_points = models.IntegerField(default=100)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.title} ({self.category})"


class UserAchievementModel(models.Model):
    """
    Tracks unlocked achievements per user.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='achievements')
    achievement = models.ForeignKey(AchievementModel, on_delete=models.CASCADE)
    unlocked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'
        unique_together = ('user', 'achievement')

    def __str__(self):
        return f"{self.user.username} - {self.achievement.title}"
