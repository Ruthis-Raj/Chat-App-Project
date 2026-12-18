from django.db import models
from django.contrib.auth.models import User


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    last_seen = models.DateTimeField(auto_now=True)
    is_online = models.BooleanField(default=False)

    def __str__(self):
        return f'{self.user.username} profile'


class Room(models.Model):
    """Auto-created direct chat room between 2 users."""
    name = models.CharField(max_length=200, unique=True)
    user1 = models.ForeignKey(User, on_delete=models.CASCADE, related_name='rooms_as_user1')
    user2 = models.ForeignKey(User, on_delete=models.CASCADE, related_name='rooms_as_user2')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.user1.username} ↔ {self.user2.username}'

    @staticmethod
    def get_or_create_dm(user_a, user_b):
        if user_a.id == user_b.id:
            return None
        u1, u2 = (user_a, user_b) if user_a.id < user_b.id else (user_b, user_a)
        name = f'{u1.username}__{u2.username}'
        room, _ = Room.objects.get_or_create(
            name=name,
            defaults={'user1': u1, 'user2': u2}
        )
        return room


class Message(models.Model):
    room = models.ForeignKey(Room, related_name='messages', on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    content = models.TextField(blank=True)
    file = models.FileField(upload_to='chat_files/', blank=True, null=True)
    file_type = models.CharField(max_length=20, blank=True)
    delivered = models.BooleanField(default=False)
    is_read = models.BooleanField(default=False)

    deleted_for = models.ManyToManyField(
        User, related_name='deleted_messages', blank=True
    )
    deleted_for_everyone = models.BooleanField(default=False)

    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['timestamp']

    def __str__(self):
        return f'{self.user.username}: {self.content[:20]}'